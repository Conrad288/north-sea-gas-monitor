"""SYNTHETIC ENTSOG operationaldata for tests: rows laid out like ENTSOG's, numbers made up.

FakeEntsog answers operationaldata requests from these rows through httpx.MockTransport, so the daily job
runs end to end without the network. Tests change its rows to build the failure cases.

The row layout copies what the real API returned on 2026-12-08 (data/raw/entsog_probe, a Physical Flow row
of ITP-00188): periodFrom/periodTo in local time with offset, 06:00 to 06:00; value an int or a float;
flowStatus Provisional or Confirmed; lastUpdateDateTime after the period ended, except on the gas day still
in progress.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from pipeline.transform.flows import PointsConfig

BRUSSELS = ZoneInfo("Europe/Brussels")


def local(day: date, hour: int = 6) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=BRUSSELS)


def flow_row(point_key: str, operator_key: str, day: date, value: float | int | str | None, *,
             status: str = "Confirmed", direction: str = "entry", last_update: datetime | None = None,
             label: str = "SYNTHETIC point", unit: str = "kWh/d", indicator: str = "Physical Flow") -> dict[str, Any]:
    """One Physical Flow row for gas day `day`; last updated 3 h after the day ended unless given."""
    start, end = local(day), local(day + timedelta(days=1))
    updated = last_update or end + timedelta(hours=3)
    return {
        "id": f"SYNTHETIC{indicator}day{day}{operator_key}{point_key}{direction}",
        "dataSet": 1, "indicator": indicator, "periodType": "day",
        "periodFrom": start.isoformat(), "periodTo": end.isoformat(),
        "operatorKey": operator_key, "operatorLabel": "SYNTHETIC operator", "pointKey": point_key,
        "pointLabel": label, "directionKey": direction, "unit": unit, "value": value,
        "lastUpdateDateTime": updated.isoformat(timespec="seconds"), "flowStatus": status,
    }


SeriesRows = dict[tuple[str, str], dict[date, dict[str, Any]]]


def series_rows_for(config: PointsConfig, first: date, last: date, share_of_capacity: float = 0.6) -> SeriesRows:
    """Rows for every configured series from first to last: each component at share_of_capacity of its point's
    capacity divided over its components; duplicate series of one component carry the same value.

    Values are made up but plausible: they pass the capacity check whatever capacities points.yaml holds.
    """
    rows: SeriesRows = {}
    factor = config.conversion.kwh_per_m3
    for point in config.landing_points:
        kwh = point.capacity_mcmd * share_of_capacity * factor * 1e6 / len(point.components)
        for component in point.components:
            for series in component.series:
                rows[series.key] = {}
                day = first
                while day <= last:
                    rows[series.key][day] = flow_row(series.point_key, series.operator_key, day, round(kwh),
                                                     label=series.label)
                    day += timedelta(days=1)
    return rows


class FakeEntsog:
    """httpx.MockTransport handler that answers like ENTSOG operationaldata (pointKey, from, to inclusive)."""

    def __init__(self, rows: SeriesRows) -> None:
        self.rows = rows
        self.requests: list[dict[str, str]] = []
        self.status_override: int | None = None  # answer every request with this HTTP status instead

    def __call__(self, request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        self.requests.append(params)
        if self.status_override is not None:
            return httpx.Response(self.status_override, text="SYNTHETIC failure")
        first, last = date.fromisoformat(params["from"]), date.fromisoformat(params["to"])
        found = [row for (point_key, _), days in sorted(self.rows.items()) if point_key == params.get("pointKey")
                 for day, row in sorted(days.items()) if first <= day <= last]
        if not found:
            return httpx.Response(404, json={"message": "No result found"})
        meta = {"count": len(found), "total": len(found), "query": params}
        return httpx.Response(200, json={"meta": meta, "operationaldata": found})
