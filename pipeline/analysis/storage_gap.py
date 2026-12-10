"""Phase 3, B2: the storage gap, EU % full minus its 5-year average for the same calendar day.

StorageGap(d) = EU aggregate % full on gas day d minus the mean of % full on the same calendar day in the 5 calendar
years before d's year (pipeline/transform/storage.py, five_year_bands, which storage.json also uses: same rule, same
29 February handling). For an event the day is the gas day before day 0 (event_gap_day): storage moves slowly
(a few tenths of a point a day) and the outage cannot have changed it yet. GIE publishes a gas day on the evening
after it ends, so this can be up to one day newer than what the market had seen: stated, not corrected.

Data: GIE AGSI+ EU aggregate (type=eu) from 2016-01-01, so the events from December 2021 have five full years
before them. Fetched with pipeline/sources/gie.py (key from GIE_API_KEY, every body cached in data/raw/gie/) and
committed as data/history/gie_eu_daily.csv. Credit: "Data: GIE (Gas Infrastructure Europe) AGSI+".
"""

from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from pipeline.sources import gie
from pipeline.transform import storage

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
HISTORY_PATH = REPO_ROOT / "data" / "history" / "gie_eu_daily.csv"
HISTORY_START = date(2016, 1, 1)  # five full calendar years before the first unplanned UMM (2021-12-01)
COLUMNS = ["gas_day", "status", "full_pct", "gas_in_storage_twh", "working_gas_volume_twh"]
CREDIT = "Data: GIE (Gas Infrastructure Europe) AGSI+"


def fetch_history(end: date, start: date = HISTORY_START) -> pd.DataFrame:
    """The EU aggregate from AGSI+, one row per gas day, oldest first (COLUMNS). Raises on gaps or repeats."""
    with gie.AgsiClient(gie.api_key()) as api:
        rows = gie.fetch_eu_history(api, start, end)
    days = gie.parse_days(rows)
    return tidy_history(days)


def tidy_history(days: pd.DataFrame) -> pd.DataFrame:
    """parse_days output -> COLUMNS, oldest first; every calendar day once from the first to the last."""
    frame = days.copy()
    frame["gas_day"] = [pd.Timestamp(d).date() for d in frame["gas_day"]]
    frame = frame.sort_values("gas_day").reset_index(drop=True)
    repeated = frame["gas_day"][frame["gas_day"].duplicated()]
    if not repeated.empty:
        raise ValueError(f"AGSI+ EU history repeats gas days: {sorted(set(repeated))[:5]}")
    expected = pd.date_range(frame["gas_day"].iloc[0], frame["gas_day"].iloc[-1], freq="D").date
    missing = sorted(set(expected) - set(frame["gas_day"]))
    if missing:
        raise ValueError(f"AGSI+ EU history misses {len(missing)} gas day(s), first {missing[:5]}")
    return frame[COLUMNS]


def write_history(frame: pd.DataFrame, path: Path | None = None) -> Path:
    path = path or HISTORY_PATH
    out = frame.copy()
    out["gas_day"] = [d.isoformat() for d in out["gas_day"]]
    out.to_csv(path, index=False, lineterminator="\n", float_format="%.4f")
    return path


def load_history(path: Path | None = None) -> pd.DataFrame:
    frame = pd.read_csv(path or HISTORY_PATH)
    frame["gas_day"] = [date.fromisoformat(d) for d in frame["gas_day"]]
    return frame


def gap_by_day(history: pd.DataFrame, days: list[date]) -> dict[date, float]:
    """StorageGap in percentage points for each day; NaN when the day or its 5-year band has no value."""
    full = {d: float(v) for d, v in zip(history["gas_day"], history["full_pct"], strict=True) if not math.isnan(v)}
    bands = storage.five_year_bands(full, days)
    out: dict[date, float] = {}
    for day in days:
        band = bands.get(day)
        value = full.get(day)
        out[day] = math.nan if band is None or value is None else round(value - band.avg, 2)
    return out


def event_gap_day(day0: date) -> date:
    """The gas day whose storage gap an event gets: the calendar day before day 0 (see the module docstring)."""
    return day0 - timedelta(days=1)
