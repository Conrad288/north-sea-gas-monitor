"""EU gas storage from GIE AGSI+ (https://agsi.gie.eu): EU aggregate history and the latest day per country.

GIE requires credit: "GIE AGSI+" must be named as the source wherever this data appears, or the API key
can be disabled. pipeline/transform/storage.py and publish.py carry the credit into storage.json and meta.json.

API facts (GIE API manual v013, quoted in notebooks/00_data_check.ipynb section 4, plus a probe on 2026-12-08):
- GET https://agsi.gie.eu/api with the key in the `x-key` header. The key comes from the GIE_API_KEY
  environment variable and is never logged, cached or put in an error message.
- type=eu: EU aggregate. country=<ISO-2>: one country (probe: country=DE returned name "Germany", code "DE").
- from / to: gas day start, both inclusive. size: rows per page, at most 300. page: from 1.
- Response: {"last_page", "total", "dataset", "gas_day", "data": [rows]}, rows newest first. `total` is the
  number of rows in this response, not in the whole result (probe: total 3 with last_page 1940), so
  completeness is checked on the gas days themselves (pipeline/transform/storage.py), never on `total`.
- Every value is a string ("694.5028"). Units as published: gasInStorage and workingGasVolume TWh,
  full %, injection and withdrawal GWh/d. status: E estimated, C confirmed, N no data.
- Recent days are E and get revised, so every run fetches the whole history it needs again.
- 60 calls per minute: requests are spaced REQUEST_INTERVAL_S apart, retries included.

Every response body is cached in data/raw/gie/ (gitignored), bodies only: no request headers, and a body
that contains the key is refused instead of written.
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pandas as pd

logger = logging.getLogger(__name__)

API_URL = "https://agsi.gie.eu/api"
KEY_ENV_VAR = "GIE_API_KEY"
USER_AGENT = "north-sea-gas-monitor/0.1 (student portfolio project; GIE AGSI+ storage, daily)"
TIMEOUT_S = 30.0
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})  # same policy as pipeline/sources/gassco.py
PAGE_SIZE = 300  # the API's maximum
MAX_PAGES = 40  # about 33 years of days; more means the paging is not doing what we think
# 60 calls/minute allowed; 1.5 s apart keeps a run at 40/minute at most, retries included.
REQUEST_INTERVAL_S = 1.5
COUNTRY_DAYS = 7  # rows asked per country: the latest day with data is normally the first

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "gie"  # gitignored cache of every response body

# The 27 EU member states (ISO 3166-1 alpha-2). The EU aggregate (type=eu) sums the members that have
# storage; a member without storage returns no rows and is left out of by_country (logged).
EU_COUNTRIES: tuple[str, ...] = (
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU",
    "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK",
)


class GieError(RuntimeError):
    """The AGSI+ response is not what this module was written for. Nothing downstream is written."""


def api_key() -> str:
    """The AGSI+ key from the environment (a .env file locally, an Actions secret in CI)."""
    key = os.environ.get(KEY_ENV_VAR, "").strip()
    if not key:
        raise GieError(f"{KEY_ENV_VAR} is not set: add it to .env (see .env.example) or the job's secrets")
    return key


class AgsiClient:
    """GETs against the AGSI+ API: spacing, retries, the body cache and in-body error checks in one place.

    Retry policy is the other sources': 429 and 5xx are retried with exponential back-off (2, 4, 8, 16 s),
    each retry logged, the HTTP error raised after the last one. Timeouts and connection errors are
    retried the same way: a country request timed out once after 30 s in the first live run (2026-12-08).
    Every response body, retried ones too, is cached before anything else looks at it.
    """

    def __init__(
        self,
        key: str,
        *,
        http: httpx.Client | None = None,
        raw_dir: Path | None = None,
        interval_s: float = REQUEST_INTERVAL_S,
        retries: int = 4,
        backoff_s: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._key = key
        self._owns_http = http is None
        self._http = http or httpx.Client(
            timeout=TIMEOUT_S, follow_redirects=False, headers={"User-Agent": USER_AGENT}
        )
        self.raw_dir = raw_dir or RAW_DIR
        self._interval_s = interval_s
        self._retries = retries
        self._backoff_s = backoff_s
        self._sleep = sleep
        self._clock = clock
        self._last_request: float | None = None
        self.requests = 0  # every HTTP request sent, retries included

    def __enter__(self) -> AgsiClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def get(self, params: dict[str, Any], label: str) -> dict[str, Any]:
        """One API call; returns the JSON object after checking it is a data response."""
        attempt = 0
        while True:
            self._wait_turn()
            self.requests += 1
            try:
                resp = self._http.get(API_URL, params=params, headers={"x-key": self._key})
            except httpx.TransportError as exc:  # timeout, connection reset; the message has no headers
                if attempt == self._retries:
                    raise
                problem = f"{type(exc).__name__}"
            else:
                cache_path = self._cache(resp.content, label)
                if resp.status_code not in RETRY_STATUSES or attempt == self._retries:
                    break
                problem = f"HTTP {resp.status_code} (response cached at {cache_path.name})"
            wait_s = self._backoff_s * 2**attempt
            logger.warning("AGSI+ %s for %s: retry %d/%d in %.0f s",
                           problem, label, attempt + 1, self._retries, wait_s)
            self._sleep(wait_s)
            attempt += 1
        resp.raise_for_status()
        return _check_payload(resp, label)

    def _wait_turn(self) -> None:
        if self._last_request is not None:
            remaining = self._interval_s - (self._clock() - self._last_request)
            if remaining > 0:
                self._sleep(remaining)
        self._last_request = self._clock()

    def _cache(self, body: bytes, label: str) -> Path:
        """Write the body to data/raw/gie/agsi_<label>_<UTC time>.json; never a body containing the key."""
        if self._key.encode() in body:
            raise GieError(f"AGSI+ response for {label} contains the API key; not cached, not used")
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        path = self.raw_dir / f"agsi_{label}_{stamp}.json"
        n = 1
        while path.exists():
            path = self.raw_dir / f"agsi_{label}_{stamp}_{n}.json"
            n += 1
        path.write_bytes(body)
        return path


def _check_payload(resp: httpx.Response, label: str) -> dict[str, Any]:
    try:
        payload = resp.json()
    except json.JSONDecodeError:
        raise GieError(f"AGSI+ {label}: response is not JSON. Starts with: {resp.text[:200]!r}") from None
    if not isinstance(payload, dict):
        raise GieError(f"AGSI+ {label}: expected a JSON object, got {type(payload).__name__}")
    if payload.get("error"):  # e.g. {"error": "access denied", "message": "Invalid or missing API key"}
        raise GieError(f"AGSI+ {label}: {payload.get('error')} / {payload.get('message')}")
    if not isinstance(payload.get("data"), list) or "last_page" not in payload:
        raise GieError(f"AGSI+ {label}: no 'data' list or 'last_page' in response (keys: {sorted(payload)})")
    return payload


# ---------------------------------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------------------------------


def fetch_eu_history(api: AgsiClient, start: date, end: date) -> list[dict[str, Any]]:
    """Every EU aggregate row with gas day start in [start, end], all pages. Raw rows, newest first."""
    rows: list[dict[str, Any]] = []
    page, last_page = 1, 1
    while page <= last_page:
        params = {"type": "eu", "from": start.isoformat(), "to": end.isoformat(), "size": PAGE_SIZE, "page": page}
        payload = api.get(params, label=f"eu_{start}_{end}_p{page}")
        last_page = _last_page(payload, f"EU history page {page}")
        rows.extend(payload["data"])
        page += 1
    logger.info("AGSI+ EU history %s to %s: %d rows in %d page(s)", start, end, len(rows), last_page)
    return rows


def fetch_countries(api: AgsiClient, countries: Iterable[str] = EU_COUNTRIES) -> list[dict[str, Any]]:
    """The latest COUNTRY_DAYS rows of each country (one request each). Raw rows; empty for no storage."""
    rows: list[dict[str, Any]] = []
    empty: list[str] = []
    for code in countries:
        payload = api.get({"country": code, "size": COUNTRY_DAYS}, label=f"country_{code}")
        if not payload["data"]:
            empty.append(code)
        rows.extend(payload["data"])
    if empty:
        logger.info("AGSI+ countries with no rows (no storage reported): %s", ", ".join(empty))
    return rows


def _last_page(payload: dict[str, Any], where: str) -> int:
    try:
        last_page = int(payload["last_page"])
    except (TypeError, ValueError):
        raise GieError(f"AGSI+ {where}: last_page is not a number: {payload['last_page']!r}") from None
    if not 0 <= last_page <= MAX_PAGES:
        raise GieError(f"AGSI+ {where}: last_page {last_page} is outside 0-{MAX_PAGES}")
    return last_page


# ---------------------------------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------------------------------

# Row field -> column; units as published, nothing converted.
NUMERIC_FIELDS: dict[str, str] = {
    "gasInStorage": "gas_in_storage_twh",  # TWh
    "workingGasVolume": "working_gas_volume_twh",  # TWh
    "full": "full_pct",  # % of working gas volume
    "injection": "injection_gwh_d",  # GWh/d
    "withdrawal": "withdrawal_gwh_d",  # GWh/d
}
STATUSES: frozenset[str] = frozenset({"E", "C", "N"})  # estimated, confirmed, no data
# What AGSI+ puts in place of a number on a status "N" (no data) row. Seen on 2026-12-08: Ireland's rows
# carry "-" in every storage field, and members without storage (CY, EE, FI, GR, LT, LU) return rows with
# LNG-style fields only ("inventory", "sendOut", "-" everywhere), so the storage fields are absent.
NO_DATA_VALUE = "-"
DAY_COLUMNS: list[str] = ["gas_day", "code", "name", "status", *NUMERIC_FIELDS.values()]


def parse_days(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """AGSI+ rows -> one row per (code, gas day) with typed columns (DAY_COLUMNS).

    Values arrive as strings and are converted explicitly. A value that is not a finite number raises,
    except the documented "no data" case: status N with "-" or the field absent (NO_DATA_VALUE), which
    becomes NaN. A "-" on an E or C row raises: a day that claims data but has none is not "no data".
    gas_day is a pandas Timestamp at midnight (the gas day start date, no time zone: a gas day is a date).
    """
    records = []
    for row in rows:
        where = f"AGSI+ {row.get('code', '?')} {row.get('gasDayStart', '?')}"
        status = row.get("status")
        if status not in STATUSES:
            raise GieError(f"{where}: status {status!r} is not one of {sorted(STATUSES)}")
        try:
            gas_day = date.fromisoformat(str(row.get("gasDayStart")))
        except ValueError:
            raise GieError(f"{where}: gasDayStart is not a date") from None
        record: dict[str, Any] = {
            "gas_day": pd.Timestamp(gas_day), "code": row.get("code"), "name": row.get("name"), "status": status,
        }
        for field, column in NUMERIC_FIELDS.items():
            record[column] = _number(row.get(field), status, f"{where} {field}")
        records.append(record)
    return pd.DataFrame(records, columns=DAY_COLUMNS)


def _number(value: object, status: str, where: str) -> float:
    if status == "N" and (value is None or value == NO_DATA_VALUE):
        return math.nan
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise GieError(f"{where}: {value!r} is not a number (status {status})") from None
    if not math.isfinite(number):
        raise GieError(f"{where}: {value!r} is not finite")
    return number
