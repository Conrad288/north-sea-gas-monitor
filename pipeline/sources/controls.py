"""Phase 3c: daily closes of the event study's two price controls, Brent and EUA carbon, from Yahoo Finance.

Why these tickers (probes in data/raw/reports/phase-3/b-probe-tickers.txt and b-probe-eua.txt):
- Brent: `BZ=F`, NYMEX "Brent Last Day Financial" futures, USD/bbl, one continuous front-month series. Its roll
  jumps are not removed (Yahoo keeps no expired contracts either); stated as a weakness of the control.
- EUA: no free EUA futures series exists on Yahoo (`EUA=F`, `CO2=F`, `MO=F` and contract tickers return nothing;
  `ECF=F` has one row). `CO2.L` is the SparkChange Physical Carbon EUA ETC on the LSE, in EUR, backed by EUAs held
  in custody, so its price follows the EUA spot price; daily closes from 2021-10-18, 0.1% unchanged closes and
  5.7% zero-volume days since December 2021.

Only log returns of these series enter the model, so their currencies and units do not matter. They are not shown on
the site. Raw CSVs are cached in data/raw/prices/ (gitignored) and the latest cache is reused unless a refresh is
asked for, so an estimate can be re-run without Yahoo.
"""

from __future__ import annotations

import logging
import math
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from pipeline.sources import prices

logger = logging.getLogger(__name__)

TICKERS: dict[str, str] = {"brent": "BZ=F", "eua": "CO2.L"}
HISTORY_START = date(2021, 1, 1)  # the same start as the TTF series
RAW_DIR = prices.RAW_DIR


class ControlsCheckError(ValueError):
    """A control series fails a check; the estimate must not use it."""


def cache_prefix(ticker: str) -> str:
    """File-name prefix of a ticker's cached CSVs ("BZ=F" -> "control_BZ_F_")."""
    return "control_" + ticker.replace("=", "_").replace(".", "_") + "_"


def fetch(ticker: str, today: date, *, raw_dir: Path | None = None, retries: int = 3, backoff_s: float = 5.0) -> Path:
    """Download a ticker's daily bars from HISTORY_START to `today` (inclusive), cache them as CSV, return the path.

    The same call as pipeline/sources/prices.py's fetch_ttf: yfinance returns an empty frame instead of raising when
    Yahoo refuses, so an empty result is retried and then raised.
    """
    import yfinance as yf  # unofficial Yahoo client, as for TTF

    raw_dir = raw_dir or RAW_DIR
    frame = pd.DataFrame()
    for attempt in range(retries + 1):
        frame = yf.download(ticker, start=HISTORY_START.isoformat(), end=(today + timedelta(days=1)).isoformat(),
                            interval="1d", auto_adjust=False, progress=False)
        if frame is not None and not frame.empty:
            break
        if attempt < retries:
            wait_s = backoff_s * 2**attempt
            logger.warning("Yahoo returned no rows for %s: retry %d/%d in %.0f s", ticker, attempt + 1, retries, wait_s)
            time.sleep(wait_s)
    if frame is None or frame.empty:
        raise ControlsCheckError(f"Yahoo returned no rows for {ticker} after {retries} retries")
    if isinstance(frame.columns, pd.MultiIndex):  # (field, ticker) columns even for one ticker
        tickers = set(frame.columns.get_level_values(1))
        if tickers != {ticker}:
            raise ControlsCheckError(f"unexpected tickers in Yahoo's columns: {sorted(tickers)}")
        frame.columns = frame.columns.get_level_values(0)
    frame.columns.name = None
    frame.index.name = "Date"
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"{cache_prefix(ticker)}{datetime.now(UTC):%Y%m%dT%H%M%SZ}.csv"
    path.write_text(frame.to_csv(), encoding="utf-8")
    logger.info("Yahoo %s: %d rows, %s to %s, cached at %s", ticker, len(frame), frame.index[0].date(),
                frame.index[-1].date(), path)
    return path


def latest_cache(ticker: str, raw_dir: Path | None = None) -> Path | None:
    """The newest cached CSV of a ticker (file names carry the UTC fetch time, so they sort by time)."""
    files = sorted((raw_dir or RAW_DIR).glob(f"{cache_prefix(ticker)}*.csv"))
    return files[-1] if files else None


def parse(csv_text: str, ticker: str) -> pd.Series:
    """Cached CSV -> closes indexed by a sorted DatetimeIndex (what market.asof_window_return expects).

    Rows without a close are dropped (Yahoo sometimes lists a day with no price; counted in the log). A repeated date
    or a close that is not > 0 raises: a log return of such a series would be wrong, not just missing.
    """
    closes = prices.parse_closes(csv_text)
    empty = closes.isna()
    if empty.any():
        logger.info("%s: dropped %d row(s) without a close", ticker, int(empty.sum()))
    closes = closes[~empty]
    if closes.empty:
        raise ControlsCheckError(f"{ticker}: no closes")
    if closes.index.duplicated().any():
        raise ControlsCheckError(f"{ticker}: repeated dates {sorted(set(closes.index[closes.index.duplicated()]))[:5]}")
    bad = [(d, v) for d, v in closes.items() if not (math.isfinite(v) and v > 0)]
    if bad:
        raise ControlsCheckError(f"{ticker}: closes that are not > 0: {bad[:5]}")
    series = pd.Series(closes.to_numpy(float), index=pd.DatetimeIndex(pd.to_datetime(list(closes.index))), name=ticker)
    return series.sort_index()


def fetched_on(path: Path) -> date:
    """The UTC date a cached CSV was fetched, from its name (..._20261210T015200Z.csv)."""
    return datetime.strptime(path.stem[-16:], "%Y%m%dT%H%M%SZ").date()


def load(refresh: bool = False, today: date | None = None, raw_dir: Path | None = None) -> dict[str, pd.Series]:
    """Both controls by name ("brent", "eua"): the latest cache, or a fresh download if asked or if none exists.

    Rows dated on or after the fetch's UTC date are dropped, as for TTF: until the session ends that row is an
    intraday quote.
    """
    today = today or datetime.now(UTC).date()
    out: dict[str, pd.Series] = {}
    for name, ticker in TICKERS.items():
        path = None if refresh else latest_cache(ticker, raw_dir)
        if path is None:
            path = fetch(ticker, today, raw_dir=raw_dir)
        series = parse(path.read_text(encoding="utf-8"), ticker)
        out[name] = series[series.index < pd.Timestamp(fetched_on(path))]
        logger.info("Control %s (%s) from %s: %d closes, %s to %s", name, ticker, path.name, len(out[name]),
                    out[name].index[0].date(), out[name].index[-1].date())
    return out
