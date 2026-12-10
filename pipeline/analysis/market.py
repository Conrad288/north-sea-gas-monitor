"""Phase 3, B2: which trading day an event counts from, and front-month returns around it.

The timing rule (evidence in data/raw/reports/phase-3/, report "Timing evidence"):
- ICE Endex's own Operating Time Schedule (Market Rules, Appendix B.1, version 1.66 of 2026-11-16) lists "17:05 Start
  Settlement Window establishing end of day Settlement Prices for all Regulated Market Products" and "17:15
  Establishing end of day Settlement Prices for all Regulated Market Products", in CET (Amsterdam local time; the
  note under the table says daylight-saving changes do not move the Settlement Window). Trading goes on until 23:00.
- Yahoo's daily close for TTF=F (listed on NYMEX) is that settlement, not the last trade: on the 11 days in
  2026-10-02..2026-12-09 with NYMEX trades inside 17:05-17:15 Amsterdam time, their volume-weighted price was within a
  median 0.08 EUR/MWh of Yahoo's close, against 0.40 for the last trade before 17:05 and 0.38 for the day's last
  trade; on 2026-12-08 Yahoo's close moved with no NYMEX trade at all. One quirk: on Fridays Yahoo's row equals the
  last NYMEX trade of the day (seen between 17:00 and 17:50 Amsterdam time).
- Rule: an event first published at or after 17:05 Amsterdam time on a trading day, or on a day with no Yahoo row,
  counts from the next trading day (day 0). The cut-off is the start of the window, not its end, so a price fixed
  partly after the news is never used as the "before" price of a same-day event.
Trading days are Yahoo's rows (prices.json): the US exchange calendar, so a US holiday on which ICE Endex trades has
no row, and an event published that day counts from the next row (stated as a weakness, not modelled).

Returns: front-month log returns over h trading days, from the last close before day 0 (day -1) to the close of day
h-1. Yahoo's TTF=F is one continuous front-month series; Yahoo keeps no history for expired contracts (probe: every
expired TTF contract month returns no rows), so a window that contains a roll day cannot use the same contract on
both sides and is dropped for that h (window_return returns NaN, and roll_dropped says why).
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
PRICES_PATH = REPO_ROOT / "data" / "public" / "prices.json"

SETTLEMENT_TZ = ZoneInfo("Europe/Amsterdam")  # ICE Endex states its times in CET, i.e. Amsterdam local time
SETTLEMENT_WINDOW_START = time(17, 5)  # ICE Endex Market Rules, Appendix B.1: start of the end-of-day window
SETTLEMENT_FIXED = time(17, 15)  # ... and "Establishing end of day Settlement Prices"
HORIZONS: tuple[int, ...] = (1, 3, 5)


def load_ttf(path: Path | None = None) -> pd.DataFrame:
    """prices.json as a frame: date (datetime.date), close (EUR/MWh), is_roll_day; one row per Yahoo trading day."""
    data = json.loads((path or PRICES_PATH).read_text(encoding="utf-8"))
    frame = pd.DataFrame(data["series"])
    frame["date"] = [date.fromisoformat(d) for d in frame["date"]]
    return frame[["date", "close", "is_roll_day"]].reset_index(drop=True)


def day0(published_at_utc: datetime, trading_days: Sequence[date]) -> date | None:
    """The trading day an event counts from: the first trading day whose settlement window opens after publication.

    published_at must carry a time zone. Published on trading day d before 17:05 Amsterdam time -> d; at or after
    17:05, or on a day without a row (weekend, holiday) -> the next trading day. None when the price series has no
    such day yet (the event is newer than the last close).
    """
    if published_at_utc.tzinfo is None:
        raise ValueError("published_at must carry a UTC offset")
    local = published_at_utc.astimezone(SETTLEMENT_TZ)
    cutoff_passed = local.time() >= SETTLEMENT_WINDOW_START
    position = int(np.searchsorted(np.array(trading_days, dtype="datetime64[D]"), np.datetime64(local.date()), side="left"))
    if position < len(trading_days) and trading_days[position] == local.date() and cutoff_passed:
        position += 1
    return trading_days[position] if position < len(trading_days) else None


def published_after_window_start(published_at_utc: datetime) -> bool:
    """True if the local (Amsterdam) clock time is at or after 17:05, whatever the day: the report counts these."""
    return published_at_utc.astimezone(SETTLEMENT_TZ).time() >= SETTLEMENT_WINDOW_START


def window_return(closes: np.ndarray, rolls: np.ndarray, day0_index: int, h: int) -> float:
    """Log return from the close of day -1 to the close of day h-1, or NaN if it cannot be measured cleanly.

    NaN when: day -1 or day h-1 is outside the series, or a roll day falls in days 0..h-1 (the return between two rows
    across an expiry compares two contracts, and Yahoo has no history of the expired one).
    """
    start, end = day0_index - 1, day0_index + h - 1
    if start < 0 or end >= len(closes):
        return math.nan
    if bool(rolls[day0_index : end + 1].any()):
        return math.nan
    return float(math.log(closes[end] / closes[start]))


def window_crosses_roll(rolls: np.ndarray, day0_index: int, h: int) -> bool:
    """True if a roll day is among days 0..h-1 (the reason window_return gave NaN, when the series is long enough)."""
    end = min(day0_index + h - 1, len(rolls) - 1)
    return bool(rolls[day0_index : end + 1].any())


def daily_log_returns(closes: np.ndarray, rolls: np.ndarray) -> np.ndarray:
    """Close-to-close log returns, NaN on the first row and on roll days (two different contracts)."""
    out = np.full(len(closes), np.nan)
    out[1:] = np.log(closes[1:] / closes[:-1])
    out[rolls.astype(bool)] = np.nan
    return out


def asof_window_return(series: pd.Series, start_day: date, end_day: date) -> float:
    """Log return of a control series (Brent, EUA) between the closes at or before two calendar dates.

    Controls trade on other calendars (NYMEX for Brent, the LSE for the EUA ETC), so each side takes the last close
    on or before the TTF window's own start and end dates. NaN when either side has no close or both sides fall on
    the same row (no move can be measured).
    """
    index = series.index
    i = index.searchsorted(pd.Timestamp(start_day), side="right") - 1
    j = index.searchsorted(pd.Timestamp(end_day), side="right") - 1
    if i < 0 or j < 0 or j <= i:
        return math.nan
    return float(math.log(series.iloc[j] / series.iloc[i]))


def utc(value: str | datetime) -> datetime:
    """A timestamp as an aware UTC datetime (CSV text "2021-12-07T21:55:20.157Z" or a datetime)."""
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        raise ValueError(f"timestamp {value!r} has no UTC offset")
    return stamp.tz_convert(UTC).to_pydatetime()
