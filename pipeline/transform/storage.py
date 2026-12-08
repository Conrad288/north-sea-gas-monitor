"""EU gas storage series with 5-year bands: the storage.json content, from GIE AGSI+ rows (Phase 1.4).

Input: parsed AGSI+ rows (pipeline/sources/gie.py, parse_days): the EU aggregate for every gas day from
history_start() on, and the latest days of each EU member state. Output: models.StorageFile.

Values stay in the units GIE publishes (TWh, % full). The only derived numbers are the 5-year band
(mean, min, max of % full; five_year_bands) and as_of (the end of the latest gas day, in UTC).

The checks in build_storage_file raise StorageCheckError, so the daily job fails and storage.json is left
as it was: a chart drawn from stale, gappy or impossible numbers would be worse than yesterday's chart.
"""

from __future__ import annotations

import calendar
import logging
import math
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, time, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

import pandas as pd

from pipeline.models import CountryStorage, StorageFile, StoragePoint, format_utc

logger = logging.getLogger(__name__)

SOURCE = "GIE AGSI+"  # GIE requires this credit wherever the data appears
BAND_YEARS = 5
MAX_AGE_DAYS = 3  # the latest gas day may be at most this many days before the run's UTC date
FULL_MIN_PCT, FULL_MAX_PCT = 0.0, 110.0  # % full outside this range is a data error, not a fact
# A gas day runs 06:00-06:00 CET/CEST (CLAUDE.md). Europe/Brussels is CET in winter and CEST in summer.
GAS_DAY_TZ = ZoneInfo("Europe/Brussels")
GAS_DAY_START = time(6)


class StorageCheckError(ValueError):
    """The AGSI+ data fails a check; storage.json must not be written from it."""


class Band(NamedTuple):
    avg: float
    min: float
    max: float


def utc_now() -> datetime:
    """The run's clock, kept in one place so tests can fix it (the staleness check depends on it)."""
    return datetime.now(UTC).replace(microsecond=0)


# ---------------------------------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------------------------------


def window_start(latest: date) -> date:
    """Rule 1: the series starts on 1 January of the year before the latest gas day.

    "The previous calendar year" is taken relative to the latest gas day, not the run date, so a run on
    1 January (whose latest gas day is still in December) shows the same window as the day before.
    """
    return date(latest.year - 1, 1, 1)


def band_history_start(latest: date) -> date:
    """The first gas day the bands need: 1 January, BAND_YEARS years before the window starts."""
    return date(window_start(latest).year - BAND_YEARS, 1, 1)


def history_start(today: date) -> date:
    """First gas day to fetch for a run on `today` (UTC date), before the latest gas day is known.

    The latest gas day of a run that passes the staleness check is at most MAX_AGE_DAYS before today, so
    its year is that of today or of today - MAX_AGE_DAYS. Starting from the earlier one covers both.
    """
    return band_history_start(today - timedelta(days=MAX_AGE_DAYS))


def gas_day_end_utc(gas_day: date) -> datetime:
    """When a gas day ends: 06:00 Brussels time the next calendar day, converted to UTC (05:00 or 04:00)."""
    return datetime.combine(gas_day + timedelta(days=1), GAS_DAY_START, tzinfo=GAS_DAY_TZ).astimezone(UTC)


def band_source_day(day: date, year: int) -> date:
    """The day in `year` that stands in for `day` in the 5-year band: the same month and day.

    29 February has no counterpart in a year without a leap day; 28 February of that year is used
    (the last day of February, the closest reading in the season).
    """
    if day.month == 2 and day.day == 29 and not calendar.isleap(year):
        return date(year, 2, 28)
    return date(year, day.month, day.day)


# ---------------------------------------------------------------------------------------------------
# 5-year bands
# ---------------------------------------------------------------------------------------------------


def five_year_bands(full_by_day: Mapping[date, float], days: Iterable[date]) -> dict[date, Band | None]:
    """Rule 2: for each day d, the mean, min and max of EU % full on the same day in the 5 years before.

    The 5 years are the calendar years before d's year: for 2026-03-01, 2021-03-01 to 2025-03-01. Calendar
    years, not "the last 1,825 days", so every day of one year is compared with the same five seasons
    (band_source_day explains 29 February). If any of the five has no value for that day (no row, or a
    status N row), the band for d is None: an average of four years would look like an average of five.
    The mean is rounded to 2 decimals, the precision GIE publishes `full` in; min and max are published values.
    """
    bands: dict[date, Band | None] = {}
    for day in days:
        values = [full_by_day.get(band_source_day(day, year)) for year in range(day.year - BAND_YEARS, day.year)]
        if any(v is None or math.isnan(v) for v in values):
            bands[day] = None
            continue
        numbers = [float(v) for v in values]  # type: ignore[arg-type]
        bands[day] = Band(avg=round(sum(numbers) / BAND_YEARS, 2), min=min(numbers), max=max(numbers))
    return bands


# ---------------------------------------------------------------------------------------------------
# storage.json
# ---------------------------------------------------------------------------------------------------


def build_storage_file(eu_days: pd.DataFrame, country_days: pd.DataFrame, now: datetime) -> StorageFile:
    """Rules 1, 2 and 4: check the EU rows, build the series with bands, and the latest day per country.

    Raises StorageCheckError (rule 4) if:
    - the latest gas day with data is more than MAX_AGE_DAYS before now's UTC date;
    - a gas day in the window has no row, or a row without values;
    - any % full is outside 0-110 (EU or country rows);
    - a gas day between band_history_start() and the window has no row (the bands would be built on a
      gap; a row that exists but says N "no data" only nulls the bands that need it, and is counted);
    - a gas day appears twice.
    """
    eu = _one_row_per_day(eu_days)
    _check_full_range(eu_days, "EU")
    _check_full_range(country_days, "country")
    latest = _latest_day_with_data(eu)
    age = (now.astimezone(UTC).date() - latest).days
    if age > MAX_AGE_DAYS:
        raise StorageCheckError(f"Latest EU gas day with data is {latest}, {age} days before {now.date()} "
                                f"(more than {MAX_AGE_DAYS}): AGSI+ has not updated")

    start = window_start(latest)
    window = _days(start, latest)
    missing = [d for d in window if d not in eu.index or eu.loc[d, ["gas_in_storage_twh", "full_pct"]].isna().any()]
    if missing:
        raise StorageCheckError(f"{len(missing)} gas day(s) in the window {start} to {latest} have no data: "
                                f"{_preview(missing)}")
    history = _days(band_history_start(latest), start - timedelta(days=1))
    absent = [d for d in history if d not in eu.index]
    if absent:
        raise StorageCheckError(f"EU history for the bands is incomplete: {len(absent)} gas day(s) between "
                                f"{history[0]} and {history[-1]} have no row: {_preview(absent)}")

    full_by_day = eu["full_pct"].to_dict()
    bands = five_year_bands(full_by_day, window)
    series = [_point(day, eu.loc[day], bands[day]) for day in window]
    null_bands = sum(band is None for band in bands.values())
    by_country = latest_by_country(country_days)
    _log_country_cross_check(by_country, eu, latest)
    last = series[-1]
    logger.info(
        "Storage series %s to %s: %d gas days, %d without a band; latest %s: %.4f TWh, %.2f%% full "
        "(5y avg %s, min %s, max %s), status %s; %d countries",
        start, latest, len(series), null_bands, latest, last.eu_twh, last.eu_pct,
        last.avg5y_pct, last.min5y_pct, last.max5y_pct, last.status, len(by_country),
    )
    return StorageFile(
        generated_at=now, as_of=gas_day_end_utc(latest), source=SOURCE, series=series, by_country=by_country
    )


def latest_by_country(country_days: pd.DataFrame) -> list[CountryStorage]:
    """Each country's newest gas day that has data (not status N, values present), sorted by code.

    Countries with no such day (members without storage, or only N rows) are left out and logged.
    """
    has_data = (country_days["status"] != "N") & country_days[["gas_in_storage_twh", "full_pct"]].notna().all(axis=1)
    with_data = country_days[has_data].sort_values(["code", "gas_day"])
    latest = with_data.groupby("code").tail(1)
    left_out = sorted(set(country_days["code"]) - set(latest["code"]))
    if left_out:
        logger.info("Countries left out of by_country (no gas day with data): %s", ", ".join(left_out))
    return [
        CountryStorage(
            country=row["code"], name=row["name"], date=row["gas_day"].date(), twh=float(row["gas_in_storage_twh"]),
            pct=float(row["full_pct"]), status=row["status"],
        )
        for row in latest.to_dict("records")
    ]


def _point(day: date, row: pd.Series, band: Band | None) -> StoragePoint:
    return StoragePoint(
        date=day,
        eu_twh=float(row["gas_in_storage_twh"]),
        eu_pct=float(row["full_pct"]),
        avg5y_pct=band.avg if band else None,
        min5y_pct=band.min if band else None,
        max5y_pct=band.max if band else None,
        status=row["status"],
    )


def _one_row_per_day(eu_days: pd.DataFrame) -> pd.DataFrame:
    codes = set(eu_days["code"])
    if len(codes) > 1:
        raise StorageCheckError(f"EU rows hold more than one series: codes {sorted(codes)}")
    days = eu_days["gas_day"].dt.date
    repeated = sorted(set(days[days.duplicated()]))
    if repeated:
        raise StorageCheckError(f"EU gas day(s) listed twice: {_preview(repeated)}")
    return eu_days.assign(gas_day=days).set_index("gas_day").sort_index()


def _latest_day_with_data(eu: pd.DataFrame) -> date:
    with_data = eu[(eu["status"] != "N") & eu[["gas_in_storage_twh", "full_pct"]].notna().all(axis=1)]
    if with_data.empty:
        raise StorageCheckError("No EU gas day with data in the AGSI+ response")
    return with_data.index.max()


def _check_full_range(days: pd.DataFrame, what: str) -> None:
    full = days["full_pct"]
    bad = days[full.notna() & ((full < FULL_MIN_PCT) | (full > FULL_MAX_PCT))]
    if not bad.empty:
        examples = [f"{r['code']} {r['gas_day'].date()} {r['full_pct']}" for r in bad.head(5).to_dict("records")]
        raise StorageCheckError(f"{len(bad)} {what} row(s) with % full outside {FULL_MIN_PCT:g}-{FULL_MAX_PCT:g}: "
                                f"{'; '.join(examples)}")


def _log_country_cross_check(by_country: list[CountryStorage], eu: pd.DataFrame, latest: date) -> None:
    """Compare the countries' TWh with the EU aggregate on the latest day: a check that no country is missing."""
    on_latest = [c for c in by_country if c.date == latest]
    behind = sorted(c.country for c in by_country if c.date != latest)
    total = sum(c.twh for c in on_latest)
    eu_twh = float(eu.loc[latest, "gas_in_storage_twh"])
    logger.info("Cross-check %s: %d countries sum to %.4f TWh, EU aggregate %.4f TWh (difference %.4f)%s",
                latest, len(on_latest), total, eu_twh, total - eu_twh,
                f"; countries on another day, not summed: {', '.join(behind)}" if behind else "")


def _days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def _preview(days: list[date], n: int = 5) -> str:
    shown = ", ".join(str(d) for d in days[:n])
    return shown + (f", ... ({len(days) - n} more)" if len(days) > n else "")


def describe(storage: StorageFile) -> str:
    """One line for the job log."""
    return f"{len(storage.series)} gas days to {storage.series[-1].date}, as_of {format_utc(storage.as_of)}"
