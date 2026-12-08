"""Norwegian pipeline exports per landing point, in mcm/d: the flows.json content, from ENTSOG rows (Phase 1.5).

Input: parsed ENTSOG Physical Flow rows (pipeline/sources/entsog.py, parse_flows) for the last FETCH_DAYS gas
days, and pipeline/config/points.yaml, which says which series make up each landing point and why.
Output: models.FlowsFile.

Rules (the evidence behind the configured series is in points.yaml):
1. Rows used: entry direction, configured (pointKey, operatorKey) series, a value present, and last updated
   after their gas day ended. Operators publish the gas day in progress with a partial value (OGE, Energinet);
   in the 2021-2026 history every such row, and no other, had lastUpdateDateTime before periodTo.
2. A landing point is one or more components. Each component is one physical flow that several series may
   report: the first series in the configured order that has a value is used, and every fallback to a later
   series is logged. rule "pick": one component. rule "sum": the components are different flows (shares of
   the landing point) and are added. A point has a value on a gas day only if every component has one.
3. kWh/d -> mcm/d with the configured factor (mcm/d = kWh/d / kwh_per_m3 / 1,000,000); published rounded to
   0.01 mcm/d. The Norway total is the sum of the points with in_norway_total, from unrounded values.
4. latest_gas_day: the newest gas day on which every in_norway_total point has a value (points missing on
   newer days are logged). history: the HISTORY_DAYS gas days ending with it; a day on which a point in the
   total has no value has a null total.
5. Status of a point: Confirmed only if every series value behind it is Confirmed, else Provisional.

The checks in build_flows_file raise FlowsCheckError, so the daily job fails for flows and flows.json is left
as it was: the latest gas day is more than MAX_AGE_DAYS old; a value is negative; a point exceeds its
capacity by more than CAPACITY_MARGIN; or a point has no value on more than MAX_GAP_DAYS consecutive days of
the history.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Literal, NamedTuple
from zoneinfo import ZoneInfo

import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from pipeline.models import Conversion, FlowDay, FlowsFile, LandingPointFlow, format_utc

logger = logging.getLogger(__name__)

SOURCE = "ENTSOG Transparency Platform"
UNIT = "mcm/d"
HISTORY_DAYS = 90  # gas days in flows.json history, the latest included
MAX_AGE_DAYS = 3  # the latest gas day may be at most this many days before the run's UTC date
MAX_GAP_DAYS = 3  # a point may miss at most this many consecutive gas days in the history
CAPACITY_MARGIN = 0.10  # a flow above capacity x (1 + margin) is a data error (e.g. a duplicate counted twice)
ROUND_DECIMALS = 2  # 0.01 mcm/d, about 0.1 GWh/d: the size of the differences between duplicate series
M3_PER_MCM = 1_000_000
# A gas day runs 06:00-06:00 CET/CEST (CLAUDE.md). Europe/Brussels is CET in winter and CEST in summer.
GAS_DAY_TZ = ZoneInfo("Europe/Brussels")
GAS_DAY_START = time(6)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "pipeline" / "config" / "points.yaml"


class FlowsCheckError(ValueError):
    """The ENTSOG data fails a check; flows.json must not be written from it."""


def utc_now() -> datetime:
    """The run's clock, kept in one place so tests can fix it (the staleness check depends on it)."""
    return datetime.now(UTC).replace(microsecond=0)


def gas_day_end_utc(gas_day: date) -> datetime:
    """When a gas day ends: 06:00 Brussels time the next calendar day, converted to UTC (05:00 or 04:00)."""
    return datetime.combine(gas_day + timedelta(days=1), GAS_DAY_START, tzinfo=GAS_DAY_TZ).astimezone(UTC)


# ---------------------------------------------------------------------------------------------------
# pipeline/config/points.yaml
# ---------------------------------------------------------------------------------------------------


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Series(_Config):
    """One ENTSOG series: a point reported by one operator (entry direction)."""

    point_key: str = Field(pattern=r"^[A-Z]{3}-\d{5}$")  # e.g. ITP-00188
    operator_key: str = Field(pattern=r"^[A-Z]{2}-TSO-\d{4}$")  # e.g. DE-TSO-0005
    label: str  # ENTSOG pointLabel, for logs and readers

    @property
    def key(self) -> tuple[str, str]:
        return self.point_key, self.operator_key


class Component(_Config):
    """One physical flow; `series` are reports of that same flow, in order of preference."""

    name: str
    series: list[Series] = Field(min_length=1)


class LandingPoint(_Config):
    id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    name: str
    country: str = Field(pattern=r"^[A-Z]{2}$")  # ISO 3166-1 alpha-2
    in_norway_total: bool
    rule: Literal["pick", "sum"]
    components: list[Component] = Field(min_length=1)
    capacity_mcmd: float = Field(gt=0)  # for the plausibility check (CAPACITY_MARGIN)
    capacity_source: str
    note: str | None = None

    @model_validator(mode="after")
    def _rule_matches_components(self) -> LandingPoint:
        if self.rule == "pick" and len(self.components) != 1:
            raise ValueError(f"{self.id}: rule 'pick' needs exactly one component, got {len(self.components)}")
        if self.rule == "sum" and len(self.components) < 2:
            raise ValueError(f"{self.id}: rule 'sum' needs two or more components")
        return self


class ConversionConfig(_Config):
    kwh_per_m3: float = Field(gt=0)
    reference: str
    source_url: str
    source_quote: str  # the line of the source the factor comes from, verbatim
    checked: date


class PointsConfig(_Config):
    conversion: ConversionConfig
    landing_points: list[LandingPoint] = Field(min_length=1)

    @model_validator(mode="after")
    def _ids_and_series_unique(self) -> PointsConfig:
        ids = [p.id for p in self.landing_points]
        if len(set(ids)) != len(ids):
            raise ValueError(f"landing point ids repeat: {ids}")
        keys = [s.key for p in self.landing_points for c in p.components for s in c.series]
        repeated = sorted({k for k in keys if keys.count(k) > 1})
        if repeated:
            raise ValueError(f"a series is used twice (it would be counted twice): {repeated}")
        return self

    def point_keys(self) -> list[str]:
        """Every ENTSOG pointKey to fetch, in config order, once each."""
        keys = [s.point_key for p in self.landing_points for c in p.components for s in c.series]
        return list(dict.fromkeys(keys))

    def series_keys(self) -> set[tuple[str, str]]:
        return {s.key for p in self.landing_points for c in p.components for s in c.series}


def load_points(path: Path | None = None) -> PointsConfig:
    """Read and validate points.yaml (unknown keys, a series used twice or a bad rule raise)."""
    with (path or CONFIG_PATH).open(encoding="utf-8") as handle:
        return PointsConfig.model_validate(yaml.safe_load(handle))


# ---------------------------------------------------------------------------------------------------
# Rows -> landing points
# ---------------------------------------------------------------------------------------------------


class PointDays(NamedTuple):
    """Per landing point (columns) and gas day (index): kWh/d (NaN = no value) and Confirmed flags."""

    kwh: pd.DataFrame
    confirmed: pd.DataFrame
    fallbacks: list[str]  # one line per (point, component, gas day) that used a later series


def usable_rows(flows: pd.DataFrame, config: PointsConfig, now: datetime) -> pd.DataFrame:
    """Rule 1, plus the negative-value check on every configured entry row that has a value."""
    entry = flows[flows["direction"] == "entry"]
    configured = entry[_in_series(entry, config.series_keys())]
    _log_unconfigured(entry, config)

    negative = configured[configured["value_kwh_d"] < 0]
    if not negative.empty:
        examples = [f"{r['point_key']} {r['operator_key']} {r['gas_day']} {r['value_kwh_d']}"
                    for r in negative.head(5).to_dict("records")]
        raise FlowsCheckError(f"{len(negative)} negative flow value(s): {'; '.join(examples)}")

    no_value = configured["value_kwh_d"].isna()
    in_progress = configured["last_update_utc"] < configured["period_to_utc"]
    not_ended = configured["period_to_utc"] > now
    for label, mask in (("without a value", no_value), ("last updated before their gas day ended (partial)",
                                                        in_progress & ~no_value)):
        if mask.any():
            dropped = configured[mask]
            logger.info("ENTSOG rows left out, %s: %d (%s)", label, len(dropped),
                        ", ".join(f"{r['point_key']} {r['gas_day']}" for r in dropped.head(6).to_dict("records")))
    return configured[~no_value & ~in_progress & ~not_ended]


def _log_unconfigured(entry: pd.DataFrame, config: PointsConfig) -> None:
    """An entry series at a fetched point that points.yaml does not use: a new operator report to look at."""
    fetched = entry[entry["point_key"].isin(config.point_keys())]
    other = fetched[~_in_series(fetched, config.series_keys())]
    nonzero = other[other["value_kwh_d"].fillna(0) != 0]
    if not nonzero.empty:
        series = sorted(set(zip(nonzero["point_key"], nonzero["operator_key"], strict=True)))
        logger.warning("ENTSOG entry series not in points.yaml (ignored): %s", series)


def _in_series(rows: pd.DataFrame, keys: set[tuple[str, str]]) -> pd.Series:
    """Boolean mask: the row's (point_key, operator_key) is one of `keys`."""
    pairs = zip(rows["point_key"], rows["operator_key"], strict=True)
    return pd.Series([pair in keys for pair in pairs], index=rows.index, dtype="bool")


def point_days(usable: pd.DataFrame, config: PointsConfig) -> PointDays:
    """Rule 2: each landing point's kWh/d per gas day, picking or summing as configured."""
    days = pd.Index(sorted(set(usable["gas_day"])), name="gas_day")
    rows = usable.set_index(["point_key", "operator_key", "gas_day"]).sort_index()
    kwh = pd.DataFrame(index=days, dtype="float64")
    confirmed = pd.DataFrame(index=days, dtype="bool")
    fallbacks: list[str] = []
    for point in config.landing_points:
        total = pd.Series(0.0, index=days)
        all_confirmed = pd.Series(True, index=days)
        for component in point.components:
            value, status, used = _pick(rows, component, days)
            total = total + value  # NaN if this component has no value that day
            all_confirmed &= status.eq("Confirmed")
            preferred = component.series[0].label
            for day in used.index[used.notna() & (used != preferred)]:
                fallbacks.append(f"{point.id} {day}: {component.name}: {used[day]} (no value from {preferred})")
        kwh[point.id] = total
        confirmed[point.id] = all_confirmed & total.notna()
    for line in fallbacks:
        logger.info("Fallback series used: %s", line)
    return PointDays(kwh=kwh, confirmed=confirmed, fallbacks=fallbacks)


def _pick(rows: pd.DataFrame, component: Component, days: pd.Index) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Per gas day: value, flowStatus and label of the first series of the component that has a value."""
    value = pd.Series(math.nan, index=days)
    status = pd.Series(None, index=days, dtype="object")
    used = pd.Series(None, index=days, dtype="object")
    for series in component.series:
        if series.key not in rows.index.droplevel("gas_day"):
            continue
        found = rows.loc[series.key].reindex(days)
        fill = value.isna() & found["value_kwh_d"].notna()
        value[fill] = found.loc[fill, "value_kwh_d"]
        status[fill] = found.loc[fill, "flow_status"]
        used[fill] = series.label
    return value, status, used


# ---------------------------------------------------------------------------------------------------
# flows.json
# ---------------------------------------------------------------------------------------------------


def to_mcmd(kwh_per_day: float, kwh_per_m3: float) -> float:
    """kWh/d -> mcm/d (million m3 per day) at the configured energy content per m3."""
    return kwh_per_day / kwh_per_m3 / M3_PER_MCM


def build_flows_file(flows: pd.DataFrame, config: PointsConfig, now: datetime) -> FlowsFile:
    """Rules 1-5 and the checks: ENTSOG rows -> FlowsFile. Raises FlowsCheckError (see the module docstring)."""
    usable = usable_rows(flows, config, now)
    if usable.empty:
        raise FlowsCheckError("No usable ENTSOG rows for the configured series")
    days = point_days(usable, config)
    factor = config.conversion.kwh_per_m3
    mcmd = days.kwh / factor / M3_PER_MCM
    total_ids = [p.id for p in config.landing_points if p.in_norway_total]

    latest = _latest_complete_day(mcmd, total_ids)
    age = (now.astimezone(UTC).date() - latest).days
    if age > MAX_AGE_DAYS:
        raise FlowsCheckError(f"Latest complete gas day is {latest}, {age} days before {now.date()} "
                              f"(more than {MAX_AGE_DAYS}): ENTSOG has not updated")

    window = [latest - timedelta(days=HISTORY_DAYS - 1 - i) for i in range(HISTORY_DAYS)]
    in_window = mcmd.reindex(pd.Index(window, name="gas_day"))
    _check_gaps(in_window)
    _check_capacity(in_window, config)

    history = []
    for day in window:
        row = in_window.loc[day]
        total = None if row[total_ids].isna().any() else _round(float(row[total_ids].sum()))
        history.append(FlowDay(gas_day=day, norway_total_mcmd=total,
                               points={p.id: _round_or_none(row[p.id]) for p in config.landing_points}))
    confirmed = days.confirmed.loc[latest]
    points = [
        LandingPointFlow(
            landing_point_id=p.id, name=p.name, country=p.country,
            flow_mcmd=_round_or_none(in_window.loc[latest, p.id]),
            status=None if pd.isna(in_window.loc[latest, p.id]) else ("Confirmed" if confirmed[p.id] else "Provisional"),
            in_norway_total=p.in_norway_total, note=p.note,
        )
        for p in config.landing_points
    ]
    conversion = Conversion(kwh_per_m3=factor, reference=config.conversion.reference,
                            source_url=config.conversion.source_url)
    flows_file = FlowsFile(
        generated_at=now, as_of=gas_day_end_utc(latest), source=SOURCE, unit=UNIT, conversion=conversion,
        latest_gas_day=latest, norway_total_mcmd=history[-1].norway_total_mcmd, points=points, history=history,
    )
    logger.info("Flows %s to %s: Norway total on %s = %.2f mcm/d; %s; %d fallback(s) in the fetched days",
                window[0], latest, latest, flows_file.norway_total_mcmd,
                ", ".join(f"{p.landing_point_id} {p.flow_mcmd} ({p.status})" for p in points), len(days.fallbacks))
    return flows_file


def _latest_complete_day(mcmd: pd.DataFrame, total_ids: list[str]) -> date:
    complete = mcmd[total_ids].notna().all(axis=1)
    if not complete.any():
        raise FlowsCheckError(f"No gas day on which every point in the Norway total has a value: {total_ids}")
    latest = complete[complete].index.max()
    for day in mcmd.index[mcmd.index > latest]:
        missing = [pid for pid in total_ids if pd.isna(mcmd.loc[day, pid])]
        logger.info("Gas day %s not complete yet: no value for %s", day, ", ".join(missing))
    return latest


def _check_gaps(in_window: pd.DataFrame) -> None:
    for point_id in in_window.columns:
        run = longest = 0
        end: date | None = None
        for day, missing in in_window[point_id].isna().items():
            run = run + 1 if missing else 0
            if run > longest:
                longest, end = run, day
        if longest > MAX_GAP_DAYS:
            raise FlowsCheckError(f"{point_id} has no value on {longest} consecutive gas days ending {end} "
                                  f"(more than {MAX_GAP_DAYS}) in the history {in_window.index[0]} to "
                                  f"{in_window.index[-1]}")
        if longest:
            logger.info("%s: %d gas day(s) without a value in the history (longest run %d)",
                        point_id, int(in_window[point_id].isna().sum()), longest)


def _check_capacity(in_window: pd.DataFrame, config: PointsConfig) -> None:
    for point in config.landing_points:
        limit = point.capacity_mcmd * (1 + CAPACITY_MARGIN)
        over = in_window[point.id][in_window[point.id] > limit]
        if not over.empty:
            day = over.idxmax()
            raise FlowsCheckError(
                f"{point.id}: {len(over)} gas day(s) above capacity {point.capacity_mcmd} mcm/d + "
                f"{CAPACITY_MARGIN:.0%}; highest {over.max():.2f} mcm/d on {day} "
                f"({over.max() / point.capacity_mcmd - 1:+.1%}). A duplicate series counted twice?"
            )
        peak = in_window[point.id].max()
        logger.info("%s: peak %.2f mcm/d in the history = %.1f%% of capacity %.2f mcm/d",
                    point.id, peak, 100 * peak / point.capacity_mcmd, point.capacity_mcmd)


def _round(value: float) -> float:
    return round(value, ROUND_DECIMALS)


def _round_or_none(value: float) -> float | None:
    return None if pd.isna(value) else _round(float(value))


def describe(flows: FlowsFile) -> str:
    """One line for the job log."""
    return (f"{len(flows.history)} gas days to {flows.latest_gas_day}, Norway total {flows.norway_total_mcmd} "
            f"mcm/d, as_of {format_utc(flows.as_of)}")

