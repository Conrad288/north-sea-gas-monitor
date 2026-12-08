"""Daily physical gas flows at the Norwegian entry points, from the ENTSOG Transparency Platform.

Which series are fetched, and how they become landing-point flows, is decided in
pipeline/config/points.yaml (with the evidence for each choice). This module only fetches and parses.

API facts (notebooks/00_data_check.ipynb section 3, scripts/backfill_entsog_no.py, probes of 2026-12-08):
- GET https://transparency.entsog.eu/api/v1/operationaldata with pointKey, indicator=Physical Flow,
  periodType=day, timezone=CET, from, to (both inclusive gas days), limit. No key.
- Response: {"meta": {...}, "operationaldata": [rows]}. Unit kWh/d (energy, GCV basis). A row carries its
  period (periodFrom/periodTo, local time with offset, 06:00 to 06:00), directionKey (entry/exit),
  operatorKey, flowStatus (Provisional, later Confirmed) and lastUpdateDateTime.
- A 404 whose body says "No result found" or "archived on a rolling basis" means an empty result.
- Unknown query parameters are silently ignored, so every row is checked against the pointKey and
  indicator asked for (parse_flows). meta.total is unreliable (it differed from the rows returned in 46 of
  71 chunks of the backfill), so a response that fills `limit` is treated as possibly truncated.
- Intermittent 503s and timeouts (2026-12-07): retried with back-off, and requests are spaced
  REQUEST_INTERVAL_S apart (ENTSOG answered 503 at random when called every 0.3 s).
- `value` arrives as an int, a float or a string; a missing value is null or "".
- Operators publish rows for the gas day still in progress (OGE, Energinet: partial values, last updated
  before the period ended). parse_flows keeps them; pipeline/transform/flows.py leaves them out.

Every response body is cached in data/raw/entsog_live/ (gitignored) before anything else reads it.
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, time as dtime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pandas as pd

logger = logging.getLogger(__name__)

API_URL = "https://transparency.entsog.eu/api/v1/operationaldata"
USER_AGENT = "north-sea-gas-monitor/0.1 (student portfolio project; ENTSOG flows, daily)"
TIMEOUT_S = 60.0
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})  # same policy as gie.py and gassco.py
# A 404 with one of these messages is an empty result, not an error (both observed on 2026-12-07).
EMPTY_404_MESSAGES = ("No result found", "archived on a rolling basis")
# At least 1 s between requests (the brief); 1.2 s is what the backfill ran with, without 503s.
REQUEST_INTERVAL_S = 1.2
FETCH_DAYS = 120  # gas days fetched per run: the 90 published plus room for late revisions and gaps
LIMIT = 1000  # rows per request: 121 gas days x 2 directions fit with room to spare
INDICATOR = "Physical Flow"
UNIT = "kWh/d"
FLOW_STATUSES = frozenset({"Provisional", "Confirmed"})
DIRECTIONS = frozenset({"entry", "exit"})
# Gas day: 06:00 to 06:00 CET/CEST (CLAUDE.md). periodFrom is local time with its offset.
GAS_DAY_TZ = ZoneInfo("Europe/Brussels")
GAS_DAY_START = dtime(6)

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "entsog_live"  # gitignored cache of every response body

FLOW_COLUMNS: list[str] = [
    "gas_day", "point_key", "operator_key", "direction", "value_kwh_d", "flow_status",
    "period_from_utc", "period_to_utc", "last_update_utc", "point_label",
]


class EntsogError(RuntimeError):
    """The ENTSOG response is not what this module was written for. Nothing downstream is written."""


class EntsogClient:
    """GETs against operationaldata: spacing, retries, the body cache and the empty-404 rule in one place.

    429 and 5xx answers, timeouts and connection errors are retried with exponential back-off (2, 4, 8,
    16 s), each retry logged; after the last one the error is raised. Every response body, retried ones
    too, is cached before anything else looks at it.
    """

    def __init__(
        self,
        *,
        http: httpx.Client | None = None,
        raw_dir: Path | None = None,
        interval_s: float = REQUEST_INTERVAL_S,
        retries: int = 4,
        backoff_s: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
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

    def __enter__(self) -> EntsogClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def get(self, params: dict[str, Any], label: str) -> list[dict[str, Any]]:
        """One operationaldata call; returns its rows ([] for an "empty" 404)."""
        attempt = 0
        while True:
            self._wait_turn()
            self.requests += 1
            try:
                resp = self._http.get(API_URL, params=params)
            except httpx.TransportError as exc:  # timeout, connection reset
                if attempt == self._retries:
                    raise
                problem = type(exc).__name__
            else:
                cache_path = self._cache(resp.content, label)
                if resp.status_code not in RETRY_STATUSES or attempt == self._retries:
                    break
                problem = f"HTTP {resp.status_code} (response cached at {cache_path.name})"
            wait_s = self._backoff_s * 2**attempt
            logger.warning("ENTSOG %s for %s: retry %d/%d in %.0f s", problem, label, attempt + 1, self._retries, wait_s)
            self._sleep(wait_s)
            attempt += 1
        if resp.status_code == 404 and any(message in resp.text for message in EMPTY_404_MESSAGES):
            logger.info("ENTSOG %s: empty (%s)", label, resp.text[:120])
            return []
        resp.raise_for_status()
        return _rows(resp, label)

    def _wait_turn(self) -> None:
        if self._last_request is not None:
            remaining = self._interval_s - (self._clock() - self._last_request)
            if remaining > 0:
                self._sleep(remaining)
        self._last_request = self._clock()

    def _cache(self, body: bytes, label: str) -> Path:
        """Write the body to data/raw/entsog_live/<label>_<UTC time>.json (no request headers: there are none)."""
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        path = self.raw_dir / f"{label}_{stamp}.json"
        n = 1
        while path.exists():
            path = self.raw_dir / f"{label}_{stamp}_{n}.json"
            n += 1
        path.write_bytes(body)
        return path


def _rows(resp: httpx.Response, label: str) -> list[dict[str, Any]]:
    try:
        payload = resp.json()
    except json.JSONDecodeError:
        raise EntsogError(f"ENTSOG {label}: response is not JSON. Starts with: {resp.text[:200]!r}") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("operationaldata"), list):
        keys = sorted(payload) if isinstance(payload, dict) else type(payload).__name__
        raise EntsogError(f"ENTSOG {label}: no 'operationaldata' list in the response ({keys})")
    return payload["operationaldata"]


# ---------------------------------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------------------------------


def fetch_window(today: date, days: int = FETCH_DAYS) -> tuple[date, date]:
    """The gas days to ask for on a run on `today` (UTC date): the last `days` days, today included.

    Today's gas day is still in progress (or has not started); its rows are dropped in the transform.
    """
    return today - timedelta(days=days), today


def fetch_physical_flows(api: EntsogClient, point_keys: Iterable[str], start: date, end: date) -> list[dict[str, Any]]:
    """Physical Flow rows of every point in [start, end], one request per point. Raw rows, both directions."""
    rows: list[dict[str, Any]] = []
    for point_key in point_keys:
        params = {
            "pointKey": point_key, "indicator": INDICATOR, "periodType": "day", "timezone": "CET",
            "from": start.isoformat(), "to": end.isoformat(), "limit": LIMIT,
        }
        point_rows = api.get(params, label=f"operationaldata_{point_key}_{start}_{end}")
        if len(point_rows) >= LIMIT:
            raise EntsogError(f"ENTSOG {point_key} {start}..{end}: {len(point_rows)} rows fill limit={LIMIT}; "
                              "the result may be truncated")
        _check_keys(point_rows, point_key)
        logger.info("ENTSOG %s %s..%s: %d rows", point_key, start, end, len(point_rows))
        rows.extend(point_rows)
    return rows


def _check_keys(rows: list[dict[str, Any]], point_key: str) -> None:
    """The filters were applied: an ignored parameter would return other points or indicators silently."""
    wrong = [(r.get("pointKey"), r.get("indicator")) for r in rows
             if r.get("pointKey") != point_key or r.get("indicator") != INDICATOR]
    if wrong:
        raise EntsogError(f"ENTSOG asked for {point_key} / {INDICATOR}, got {len(wrong)} other row(s), "
                          f"e.g. {sorted(set(wrong))[:3]}: a query parameter was ignored")


# ---------------------------------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------------------------------


def parse_flows(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Physical Flow rows -> one row per (point, operator, direction, gas day) with typed columns (FLOW_COLUMNS).

    Raises EntsogError on anything this pipeline was not written for, so a changed API stops the job instead
    of publishing wrong numbers: another indicator or unit, an unknown direction or flowStatus, a period that
    is not one gas day from 06:00 local time, a timestamp without an offset, a value that is not a finite
    number, or two rows for one series and gas day. A missing value (null or "") becomes NaN.
    Values stay in kWh/d; times are converted to UTC; gas_day is the local date the period starts on.
    """
    records = []
    for row in rows:
        where = f"ENTSOG {row.get('pointKey', '?')} {row.get('operatorKey', '?')} {row.get('periodFrom', '?')}"
        if row.get("indicator") != INDICATOR or row.get("unit") != UNIT:
            raise EntsogError(f"{where}: indicator/unit {row.get('indicator')!r}/{row.get('unit')!r}, "
                              f"expected {INDICATOR!r}/{UNIT!r}")
        if row.get("directionKey") not in DIRECTIONS:
            raise EntsogError(f"{where}: directionKey {row.get('directionKey')!r} is not entry/exit")
        value = _value(row.get("value"), where)
        status = row.get("flowStatus")
        if status not in FLOW_STATUSES and not (math.isnan(value) and status in (None, "")):
            raise EntsogError(f"{where}: flowStatus {status!r} is not one of {sorted(FLOW_STATUSES)}")
        period_from, period_to = _timestamp(row.get("periodFrom"), where), _timestamp(row.get("periodTo"), where)
        local_from = period_from.astimezone(GAS_DAY_TZ)
        gas_day = local_from.date()
        expected_to = datetime.combine(gas_day + timedelta(days=1), GAS_DAY_START, tzinfo=GAS_DAY_TZ)
        if local_from.time() != GAS_DAY_START or period_to != expected_to:
            raise EntsogError(f"{where}: period {row.get('periodFrom')} to {row.get('periodTo')} is not one gas day "
                              "from 06:00 CET/CEST")
        records.append({
            "gas_day": gas_day,
            "point_key": row.get("pointKey"),
            "operator_key": row.get("operatorKey"),
            "direction": row.get("directionKey"),
            "value_kwh_d": value,
            "flow_status": status or None,
            "period_from_utc": period_from.astimezone(UTC),
            "period_to_utc": period_to.astimezone(UTC),
            "last_update_utc": _timestamp(row.get("lastUpdateDateTime"), where).astimezone(UTC),
            "point_label": row.get("pointLabel"),
        })
    flows = pd.DataFrame(records, columns=FLOW_COLUMNS)
    key = ["point_key", "operator_key", "direction", "gas_day"]
    repeated = flows[flows.duplicated(key, keep=False)]
    if not repeated.empty:
        raise EntsogError(f"ENTSOG: {len(repeated)} rows share a series and gas day, e.g.\n"
                          f"{repeated[key].head(4).to_string(index=False)}")
    return flows


def _value(value: object, where: str) -> float:
    if value is None or value == "":
        return math.nan
    if isinstance(value, bool):  # bool is an int subclass; True is not a flow
        raise EntsogError(f"{where}: value {value!r} is not a number")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise EntsogError(f"{where}: value {value!r} is not a number") from None
    if not math.isfinite(number):
        raise EntsogError(f"{where}: value {value!r} is not finite")
    return number


def _timestamp(value: object, where: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        raise EntsogError(f"{where}: {value!r} is not an ISO 8601 timestamp") from None
    if parsed.tzinfo is None:
        raise EntsogError(f"{where}: timestamp {value!r} has no UTC offset")
    return parsed
