"""SYNTHETIC GIE AGSI+ data for tests: rows laid out like GIE's (every value a string), numbers made up.

FakeAgsi answers AGSI+ requests from these rows through httpx.MockTransport, so the daily job and the
paging run end to end without the network. Tests change its rows to build the failure cases (a missing
day, an out-of-range % full, a stale latest day).

The layouts copy what the real API returned on 2026-12-08: storage rows (fixtures/agsi_eu_last30d.json),
Ireland's "no data" rows (status N, "-" everywhere) and the LNG-style rows of members without storage.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import httpx

WORKING_GAS_TWH = 1100.0  # synthetic EU working gas volume


def synthetic_full(day: date) -> float:
    """A made-up seasonal % full: low in spring, high in autumn, shifted a little each year."""
    season = math.cos(2 * math.pi * (day.timetuple().tm_yday - 300) / 365.25)
    return round(60 + 30 * season + day.year % 7, 2)


def storage_row(day: date, full: float, *, code: str = "eu", name: str = "EU", status: str = "C",
                working_gas_twh: float = WORKING_GAS_TWH) -> dict[str, Any]:
    return {
        "name": name, "code": code, "url": code, "updatedAt": "2026-12-07 21:43:14",
        "gasDayStart": day.isoformat(), "gasDayEnd": (day + timedelta(days=1)).isoformat(),
        "gasInStorage": f"{working_gas_twh * full / 100:.4f}", "consumption": "-", "consumptionFull": "-",
        "injection": "100.00", "withdrawal": "900.0", "netWithdrawal": "800.0",
        "workingGasVolume": f"{working_gas_twh:.4f}", "injectionCapacity": "-", "withdrawalCapacity": "-",
        "contractedCapacity": "-", "availableCapacity": "-", "coveredCapacity": "100",
        "status": status, "trend": "-0.10", "full": f"{full:.2f}", "info": [],
    }


def no_data_row(day: date, code: str, name: str) -> dict[str, Any]:
    """Ireland's layout on 2026-12-08: storage fields present, every value "-", status N."""
    row = storage_row(day, 0.0, code=code, name=name, status="N")
    for field in ("gasInStorage", "injection", "withdrawal", "netWithdrawal", "workingGasVolume", "full", "trend"):
        row[field] = "-"
    return row


def lng_only_row(day: date, code: str) -> dict[str, Any]:
    """The layout of a member without storage on 2026-12-08 (e.g. CY): LNG-style fields, no storage fields."""
    return {"name": code, "code": code, "url": code, "gasDayStart": day.isoformat(), "inventory": "-",
            "sendOut": "-", "dtmi": "-", "dtrs": "-", "info": [], "status": "N"}


def eu_history(first: date, last: date) -> dict[date, dict[str, Any]]:
    """EU rows for every gas day from first to last; the last 30 days are E (estimated), older ones C."""
    rows = {}
    day = first
    while day <= last:
        rows[day] = storage_row(day, synthetic_full(day), status="E" if (last - day).days < 30 else "C")
        day += timedelta(days=1)
    return rows


def countries(last: date) -> dict[str, list[dict[str, Any]]]:
    """A few countries' latest 7 days: DE and IT with data (IT's % full without decimals, as published),
    IE with no data, CY without storage. Every other code gets no rows."""
    days = [last - timedelta(days=i) for i in range(7)]
    return {
        "DE": [storage_row(d, 47.43, code="DE", name="Germany", status="E", working_gas_twh=247.3563) for d in days],
        "IT": [{**storage_row(d, 79.0, code="IT", name="Italy", working_gas_twh=200.0), "full": "79"} for d in days],
        "IE": [no_data_row(d, "IE", "Ireland") for d in days],
        "CY": [lng_only_row(d, "CY") for d in days],
    }


class FakeAgsi:
    """httpx.MockTransport handler that answers like AGSI+: type=eu (from/to/size/page) and country=XX."""

    def __init__(self, eu_rows: dict[date, dict[str, Any]], country_rows: dict[str, list[dict[str, Any]]],
                 key: str) -> None:
        self.eu_rows = eu_rows
        self.country_rows = country_rows
        self.key = key
        self.requests: list[dict[str, str]] = []
        self.override: dict[str, Any] | None = None  # a payload to return instead, for every request

    def __call__(self, request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        self.requests.append(params)
        if request.headers.get("x-key") != self.key:
            return httpx.Response(200, json={"error": "access denied", "message": "Invalid or missing API key"})
        if self.override is not None:
            return httpx.Response(200, json=self.override)
        size = int(params.get("size", 30))
        if params.get("type") == "eu":
            first, last = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
            rows = [self.eu_rows[d] for d in sorted(self.eu_rows, reverse=True) if first <= d <= last]
            page = int(params.get("page", 1))
            last_page = max(1, math.ceil(len(rows) / size))
            chunk = rows[(page - 1) * size: page * size]
            return httpx.Response(200, json=_payload(chunk, last_page, "EU"))
        rows = self.country_rows.get(params.get("country", ""), [])[:size]
        return httpx.Response(200, json=_payload(rows, 1 if rows else 0, params.get("country", "")))


def _payload(rows: list[dict[str, Any]], last_page: int, dataset: str) -> dict[str, Any]:
    return {"last_page": last_page, "total": len(rows), "dataset": dataset,
            "gas_day": rows[0]["gasDayStart"] if rows else None, "data": rows}
