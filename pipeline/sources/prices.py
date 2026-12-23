"""TTF front-month daily closes from Yahoo Finance (`TTF=F`, via yfinance) -> prices.json (Phase 2.5).

Why this source: decided in Phase 0 (docs/plan.md; notebooks/00_data_check.ipynb, section 6). It is free and
unofficial: Yahoo lists the contract on NYMEX (`NYM`, "Dutch TTF Natural Gas Calendar"), in EUR, one continuous
front-month series with no contract month per row, on the US trading calendar (US holidays have no row). Yahoo's
terms on reuse are quoted in the Phase 2.5 report; whether the series stays on the public site is Conrad's call.
The site credits it as publish.PRICES_CREDIT.

Rules:
1. One request for the whole series from HISTORY_START (2021-01-01) to today; the raw frame is cached as CSV in
   data/raw/prices/ (gitignored) before anything is parsed.
2. A row counts as final from FINAL_AFTER_UTC_HOUR (10:00 UTC) on the day after it; earlier rows are dropped. Until
   the session ends the row is an intraday quote (Phase 0: the 2026-12-07 row read 74.680 at 15:22 UTC, the final
   close was 74.510), and Yahoo keeps the last trade as the "close" for hours after midnight UTC: the four closes
   published between 01:40 and 03:31 UTC (2026-12-16, 17, 18 and 21) were all revised later, by 0.1 to 3.0%. The six
   published at 09:58 UTC or later (2026-12-08 to 15) were not. The exact hour in between is not known.
3. Closes are rounded to 3 decimals, the precision Yahoo shows; yfinance returns them as float32 values
   (74.510002...).
4. Roll days. The front month of ICE Endex TTF futures stops trading two business days before its delivery month
   (docs/data-sources.md; Mon-Fri, exchange holidays not modelled). The first row after each such expiry is a roll
   day: its change from the previous row compares two different contracts. Check: the rule gives 2026-12-30 for
   the January 2027 contract, and Yahoo's own expireDate for the contract TTF=F showed on 2026-12-07 (TTFF27.NYM)
   was 2026-12-30 (notebook 00).

Checks (PricesCheckError, prices.json left as it was): no rows; a close that is not a finite number > 0; a repeated
date; a weekend row; a first row more than MAX_START_GAP_DAYS after HISTORY_START; a last row more than
MAX_AGE_DAYS before the run.
"""

from __future__ import annotations

import io
import logging
import math
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from pipeline.models import PricePoint, PricesFile

logger = logging.getLogger(__name__)

TICKER = "TTF=F"
HISTORY_START = date(2021, 1, 1)
SOURCE = "Yahoo Finance TTF=F"
LABEL = "TTF front-month, ICE Endex, via Yahoo Finance (TTF=F), end-of-day, unofficial"
UNIT = "EUR/MWh"
ROUND_DECIMALS = 3
EXPIRY_BUSINESS_DAYS = 2  # ICE Endex TTF: trading ceases two business days before the delivery month
MAX_START_GAP_DAYS = 14  # the first row may come this long after HISTORY_START (2021-01-01 was a Friday holiday)
FINAL_AFTER_UTC_HOUR = 10  # rule 2: a row is final from this hour (UTC) on the day after it
MAX_AGE_DAYS = 7  # the newest close may be at most this old (covers a long weekend plus a holiday)

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "prices"


class PricesCheckError(ValueError):
    """Yahoo's data fails a check; prices.json must not be written from it."""


def utc_now() -> datetime:
    """The run's clock (tests fix it): the cut for closes that are not final and the staleness check depend on it."""
    return datetime.now(UTC).replace(microsecond=0)


# ---------------------------------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------------------------------


def fetch_ttf(today: date, *, raw_dir: Path | None = None, retries: int = 3, backoff_s: float = 5.0) -> str:
    """Download TTF=F daily bars from HISTORY_START to `today` (inclusive) and return them as CSV text.

    yfinance is imported here, so only the daily job needs it. It returns an empty frame instead of raising when
    Yahoo refuses or rate-limits, so an empty result is retried (5, 10, 20 s) and then raised. The CSV is cached in
    data/raw/prices/ first. Columns as yfinance names them: Date, Adj Close, Close, High, Low, Open, Volume.
    """
    import yfinance as yf  # unofficial Yahoo client; a runtime dependency of the daily job only

    raw_dir = raw_dir or RAW_DIR
    frame = pd.DataFrame()
    for attempt in range(retries + 1):
        # `end` is exclusive in yfinance: ask for tomorrow so today's row (dropped later, rule 2) is in the cache.
        frame = yf.download(TICKER, start=HISTORY_START.isoformat(), end=(today + timedelta(days=1)).isoformat(),
                            interval="1d", auto_adjust=False, progress=False)
        if frame is not None and not frame.empty:
            break
        if attempt < retries:
            wait_s = backoff_s * 2**attempt
            logger.warning("Yahoo returned no rows for %s: retry %d/%d in %.0f s", TICKER, attempt + 1, retries, wait_s)
            time.sleep(wait_s)
    if frame is None or frame.empty:
        raise PricesCheckError(f"Yahoo returned no rows for {TICKER} after {retries} retries")
    if isinstance(frame.columns, pd.MultiIndex):  # (field, ticker) columns even for one ticker
        tickers = set(frame.columns.get_level_values(1))
        if tickers != {TICKER}:
            raise PricesCheckError(f"unexpected tickers in Yahoo's columns: {sorted(tickers)}")
        frame.columns = frame.columns.get_level_values(0)
    frame.columns.name = None
    frame.index.name = "Date"
    text = frame.to_csv()
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"ttf_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.csv"
    path.write_text(text, encoding="utf-8")
    logger.info("Yahoo %s: %d rows, %s to %s, cached at %s", TICKER, len(frame), frame.index[0].date(),
                frame.index[-1].date(), path)
    return text


# ---------------------------------------------------------------------------------------------------
# Parse and build
# ---------------------------------------------------------------------------------------------------


def parse_closes(csv_text: str) -> pd.Series:
    """The Close column of the cached CSV as a Series of floats indexed by date (as published, not yet checked)."""
    frame = pd.read_csv(io.StringIO(csv_text))
    missing = [c for c in ("Date", "Close") if c not in frame.columns]
    if missing:
        raise PricesCheckError(f"Yahoo CSV lacks column(s) {missing}; has {list(frame.columns)}")
    dates = pd.to_datetime(frame["Date"], format="%Y-%m-%d", errors="coerce")
    if dates.isna().any():
        raise PricesCheckError(f"Yahoo CSV has dates that are not YYYY-MM-DD: {frame['Date'][dates.isna()].tolist()[:5]}")
    closes = pd.to_numeric(frame["Close"], errors="coerce")
    return pd.Series(closes.to_numpy(), index=pd.Index([d.date() for d in dates], name="date"), name="close")


def expiry(delivery_month: date) -> date:
    """Last trading day of a delivery month's contract: two business days (Mon-Fri) before its first day."""
    return (pd.Timestamp(delivery_month) - pd.offsets.BDay(EXPIRY_BUSINESS_DAYS)).date()


def roll_days(days: list[date]) -> set[date]:
    """Rule 4: the first row strictly after each expiry that falls between the first and the last row."""
    if not days:
        return set()
    first, last = days[0], days[-1]
    months = pd.date_range(pd.Timestamp(first).replace(day=1), pd.Timestamp(last).replace(day=1) + pd.DateOffset(months=2),
                           freq="MS")
    rolls: set[date] = set()
    for month in months:
        cut = expiry(month.date())
        if first <= cut < last:
            rolls.add(next(d for d in days if d > cut))
    return rolls


def first_not_final(now: datetime) -> date:
    """Rule 2: the first date whose close is not final at `now`: today, or yesterday before FINAL_AFTER_UTC_HOUR."""
    return (now.astimezone(UTC) - timedelta(hours=FINAL_AFTER_UTC_HOUR)).date()


def build_prices_file(closes: pd.Series, now: datetime, start: date | None = None) -> PricesFile:
    """Rules 2-4 and the checks of the module docstring. `start` defaults to HISTORY_START (read at call time)."""
    start = start or HISTORY_START
    today = now.astimezone(UTC).date()
    cut = first_not_final(now)
    dropped = [(d, v) for d, v in closes.items() if d >= cut]
    if dropped:
        logger.info("Dropped %d row(s) dated %s or later (not final yet): %s", len(dropped), cut,
                    ", ".join(f"{d} {v}" for d, v in dropped))
    closes = closes[[d < cut for d in closes.index]]
    if closes.empty:
        raise PricesCheckError(f"no final TTF rows (before {cut})")
    days = list(closes.index)
    repeated = sorted({d for d in days if days.count(d) > 1})
    if repeated:
        raise PricesCheckError(f"repeated dates: {repeated[:5]}")
    if days != sorted(days):
        raise PricesCheckError("rows are not in date order")
    bad = [(d, v) for d, v in closes.items() if not (isinstance(v, float) and math.isfinite(v) and v > 0)]
    if bad:
        raise PricesCheckError(f"closes that are not finite numbers > 0: {bad[:5]}")
    weekend = [d for d in days if d.weekday() >= 5]
    if weekend:
        raise PricesCheckError(f"weekend rows (not seen in Yahoo's TTF=F before): {weekend[:5]}")
    if (days[0] - start).days > MAX_START_GAP_DAYS:
        raise PricesCheckError(f"first row {days[0]} is more than {MAX_START_GAP_DAYS} days after {start}")
    if (today - days[-1]).days > MAX_AGE_DAYS:
        raise PricesCheckError(f"newest close {days[-1]} is more than {MAX_AGE_DAYS} days before {today}")

    rolls = roll_days(days)
    series = [PricePoint(date=d, close=round(float(v), ROUND_DECIMALS), is_roll_day=d in rolls) for d, v in closes.items()]
    return PricesFile(
        generated_at=now,
        as_of=datetime.combine(days[-1], datetime.min.time(), tzinfo=UTC),
        source=SOURCE,
        label=LABEL,
        unit=UNIT,
        series=series,
    )
