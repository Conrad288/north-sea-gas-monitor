"""Phase 4.7: a price outlook for the current TTF front-month contract -> data/public/price_outlook.json.

The specification was frozen in docs/analysis.md ("Price outlook (Phase 4.7): frozen specification", commit
FROZEN_SPEC_COMMIT) before any number here was computed. In short:

- Target: the close of the contract that is front month today, 5 trading days ahead and on its last trading day
  (capped at 23 trading days), never across a roll: the next contract has its own seasonal level, and a range across
  the roll would mix volatility with that step. Contract boundaries are prices.json's `is_roll_day` rows.
- Benchmark (what the site shows): a random walk centred on the last close, with an EWMA volatility of daily
  within-contract log returns (lambda 0.94, RiskMetrics), scaled by sqrt(h), and the empirical quantiles of past
  standardized returns instead of the normal's, so fat tails are kept.
- Backtest: every trading day from 2022-01-03 as an origin, with only what was known that day; coverage, the Kupiec
  test on non-overlapping origins, width in EUR/MWh, coverage by year.
- Challenger: OLS of the outcome on the storage gap to the 5-year average, its 20-day change and delivery-month
  dummies, expanding window, scored out of sample against "the price stays where it is" with Diebold-Mariano. It goes
  on the site only if a rule fixed beforehand says so (models.challenger_passes).

Why a range and not a line: nobody can call TTF's direction from public data, and a trader would say so at once.
What the price has typically done over the horizon, and whether such ranges held as often as they claimed, is
something the data can answer.

Reads committed files only (prices.json, storage.json, data/history/gie_eu_daily.csv): no key, no request.
"""

from __future__ import annotations

import calendar
import logging
import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.tseries.holiday import (
    AbstractHolidayCalendar,
    GoodFriday,
    Holiday,
    USLaborDay,
    USMartinLutherKingJr,
    USMemorialDay,
    USPresidentsDay,
    USThanksgivingDay,
    nearest_workday,
    sunday_to_monday,
)
from scipy import stats

from pipeline.analysis import storage_gap
from pipeline.models import (
    OUTLOOK_LEVELS,
    OUTLOOK_TITLE,
    BacktestRow,
    ChallengerForecast,
    ChallengerRow,
    OutlookBacktest,
    OutlookBand,
    OutlookChallenger,
    OutlookContract,
    OutlookFanPoint,
    OutlookHorizon,
    OutlookVolatility,
    PriceOutlookFile,
    PricesFile,
    StorageCoefficients,
    StorageFile,
    YearCoverage,
    ZQuantile,
    challenger_passes,
)
from pipeline.sources import prices as price_source

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
PRICES_PATH = REPO_ROOT / "data" / "public" / "prices.json"
STORAGE_PATH = REPO_ROOT / "data" / "public" / "storage.json"

# The frozen specification (docs/analysis.md). Changing any constant below is a deviation: say so there.
FROZEN_ON = date(2026, 12, 21)
FROZEN_SPEC_COMMIT = "614351132e60791162a9d23503024ac3009f08e8"
LAMBDA = 0.94  # RiskMetrics daily decay factor (J.P. Morgan/Reuters, RiskMetrics Technical Document, 4th ed., 1996)
EWMA_START_RETURNS = 20  # the EWMA starts from the mean of the first 20 squared returns
MIN_STANDARDIZED = 250  # standardized returns needed before an origin gets a range
TRADING_DAYS_PER_YEAR = 252  # annualization convention
H_WEEK = 5  # trading days
H_CAP = 23  # "to expiry" is capped at this many trading days
BACKTEST_START = date(2022, 1, 3)
CHALLENGER_START = date(2023, 1, 2)  # first out-of-sample forecast (the first trading day on or after it)
GAP_LAG_DAYS = 2  # AGSI+ publishes gas day D on the evening of D + 1, after the TTF close: at t's close, D = t - 2
GAP_CHANGE_DAYS = 20  # gas days
TEST_ALPHA = 0.05  # Kupiec and Diebold-Mariano
# Interval level -> the lower and upper probability of the standardized-return quantiles.
PROBS: dict[int, tuple[float, float]] = {50: (0.25, 0.75), 80: (0.10, 0.90), 95: (0.025, 0.975)}
# Descriptive only (not part of the model): the "last 3 months" realized volatility shown next to the EWMA.
REALIZED_WINDOW = 63

HORIZONS = ("5d", "expiry")
HORIZON_LABELS = {"5d": "1 week (5 trading days)", "expiry": "To the contract's last trading day"}

FORWARD_CURVE_REASON = (
    "No free source of a TTF forward curve allows display on this site: Yahoo, ICE Endex, EEX and CME limit use to "
    "personal viewing or forbid republication (Phase 4.7a probe, docs/data-sources.md). So the outlook covers only "
    "the current contract up to its last trading day."
)
RULE_TEXT = (
    "Fixed before any number existed: the storage challenger is shown only if its out-of-sample mean squared error is "
    "lower than the random walk's at both horizons and the Diebold-Mariano test rejects equal accuracy at 5% at one "
    "horizon or more."
)


class PriceOutlookError(ValueError):
    """The inputs cannot give an honest outlook (too little history, a contract that should have rolled)."""


# ---------------------------------------------------------------------------------------------------
# Yahoo's trading calendar (for days after the last close)
# ---------------------------------------------------------------------------------------------------


class YahooTtfCalendar(AbstractHolidayCalendar):
    """US exchange holidays: the weekdays on which Yahoo's TTF=F has no row (checked against prices.json in a test).

    Only needed for days after the last close (the target dates); every past horizon counts Yahoo's own rows.
    """

    rules = [
        Holiday("New Year's Day", month=1, day=1, observance=sunday_to_monday),  # a Saturday one is not moved
        USMartinLutherKingJr,
        USPresidentsDay,
        GoodFriday,
        USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, start_date="2022-01-01", observance=nearest_workday),
        Holiday("Independence Day", month=7, day=4, observance=nearest_workday),
        USLaborDay,
        USThanksgivingDay,
        Holiday("Christmas", month=12, day=25, observance=nearest_workday),
    ]


def holidays(start: date, end: date) -> set[date]:
    return {d.date() for d in YahooTtfCalendar().holidays(start=pd.Timestamp(start), end=pd.Timestamp(end))}


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and day not in holidays(day, day)


def trading_days_after(day: date, until: date) -> list[date]:
    """Trading days strictly after `day` up to and including `until`, on Yahoo's calendar."""
    if until <= day:
        return []
    closed = holidays(day, until)
    out, current = [], day + timedelta(days=1)
    while current <= until:
        if current.weekday() < 5 and current not in closed:
            out.append(current)
        current += timedelta(days=1)
    return out


def last_trading_day_on_or_before(day: date) -> date:
    while not is_trading_day(day):
        day -= timedelta(days=1)
    return day


# ---------------------------------------------------------------------------------------------------
# Prices: contracts, returns, EWMA volatility, standardized returns
# ---------------------------------------------------------------------------------------------------


def add_months(month: date, n: int) -> date:
    index = month.year * 12 + month.month - 1 + n
    return date(index // 12, index % 12 + 1, 1)


def prepare(prices: PricesFile) -> pd.DataFrame:
    """One row per close, with its contract, the contract's end and delivery month, return, EWMA variance and z.

    Columns: date, close, is_roll_day, log_close, contract (0, 1, ...: a new one at each roll day), last_pos (row of
    the contract's last trading day; -1 for the live contract, whose end is not observed yet), delivery_month (first
    day of the month), ret (within-contract log return; NaN on roll days and the first row), var (EWMA variance known
    at that close), z (standardized return: ret / sqrt(var of the row before)).
    """
    frame = pd.DataFrame({
        "date": [p.date for p in prices.series],
        "close": [p.close for p in prices.series],
        "is_roll_day": [p.is_roll_day for p in prices.series],
    })
    frame["log_close"] = np.log(frame["close"])
    frame["contract"] = frame["is_roll_day"].cumsum() - int(frame["is_roll_day"].iloc[0])
    n_contracts = int(frame["contract"].iloc[-1]) + 1
    if n_contracts < 2:
        raise PriceOutlookError("prices.json has no roll day: no contract boundary to work from")
    last_rows = pd.Series(frame.index, index=frame.index).groupby(frame["contract"]).max()
    last_dates = {c: frame.loc[i, "date"] for c, i in last_rows.items()}
    live = n_contracts - 1
    frame["last_pos"] = frame["contract"].map(lambda c: -1 if c == live else int(last_rows[c]))
    delivery: dict[int, date] = {}
    for c in range(n_contracts):
        if c == 0:  # no earlier contract: it delivers in the month after its own last trading day
            delivery[c] = add_months(last_dates[0].replace(day=1), 1)
        else:  # the previous contract stopped trading in the month before its delivery month, this one a month later
            delivery[c] = add_months(last_dates[c - 1].replace(day=1), 2)
    frame["delivery_month"] = frame["contract"].map(delivery)

    ret = frame["log_close"].diff()
    ret[frame["is_roll_day"]] = np.nan  # compares two contracts
    ret.iloc[0] = np.nan
    frame["ret"] = ret
    frame["var"] = ewma_variance(frame["ret"])
    frame["z"] = frame["ret"] / np.sqrt(frame["var"].shift(1))
    return frame


def ewma_variance(returns: pd.Series, lam: float = LAMBDA, start: int = EWMA_START_RETURNS) -> pd.Series:
    """RiskMetrics EWMA variance, zero mean: var_t = lam * var_{t-1} + (1 - lam) * r_t^2.

    It starts on the row of the `start`-th return, at the mean of the first `start` squared returns, and is NaN
    before. A row with no return (a roll day) carries the variance over unchanged.
    """
    out = np.full(len(returns), np.nan)
    squares: list[float] = []
    current = math.nan
    for i, r in enumerate(returns.to_numpy(dtype=float)):
        if math.isnan(current):
            if not math.isnan(r):
                squares.append(r * r)
                if len(squares) == start:
                    current = float(np.mean(squares))
                    out[i] = current
            continue
        if not math.isnan(r):
            current = lam * current + (1 - lam) * r * r
        out[i] = current
    return pd.Series(out, index=returns.index)


def origin_ranges(frame: pd.DataFrame) -> pd.DataFrame:
    """Per row: sigma (daily) and the six standardized-return quantiles from every z up to and including that row.

    NaN where fewer than MIN_STANDARDIZED z exist. Only past and same-day data enter: this is what makes the backtest
    honest (pipeline/tests/test_price_outlook.py perturbs later prices and checks nothing here changes).
    """
    probs = sorted({p for pair in PROBS.values() for p in pair})
    z = frame["z"].to_numpy(dtype=float)
    seen: list[float] = []
    rows = []
    for i in range(len(frame)):
        if not math.isnan(z[i]):
            seen.append(z[i])
        row = {"n_z": len(seen), "sigma": math.sqrt(frame["var"].iloc[i]) if not math.isnan(frame["var"].iloc[i])
               else math.nan}
        quantiles = np.quantile(seen, probs) if len(seen) >= MIN_STANDARDIZED else [math.nan] * len(probs)
        row.update({f"q{p}": float(q) for p, q in zip(probs, quantiles, strict=True)})
        rows.append(row)
    return pd.DataFrame(rows, index=frame.index)


def log_bounds(ranges: pd.Series, h: int, level: int) -> tuple[float, float]:
    """The level% interval of the h-day log return at one origin: q_p x sigma x sqrt(h)."""
    lo_p, hi_p = PROBS[level]
    scale = ranges["sigma"] * math.sqrt(h)
    return ranges[f"q{lo_p}"] * scale, ranges[f"q{hi_p}"] * scale


# ---------------------------------------------------------------------------------------------------
# Outcomes: the horizons each origin has, within its contract
# ---------------------------------------------------------------------------------------------------


def outcomes(frame: pd.DataFrame) -> pd.DataFrame:
    """Every (origin, horizon) whose outcome is observed: pos, date, horizon, h, outcome_pos, R (log return).

    5d: the contract trades at least 5 more days after the origin (for the live contract: the 5th later row exists,
    all rows since its roll being the same contract). expiry: h = trading days left up to the contract's last trading
    day, capped at H_CAP; only for contracts whose last trading day is observed. Never across a roll.
    """
    records = []
    last_row = len(frame) - 1
    log_close = frame["log_close"].to_numpy()
    for pos in range(len(frame)):
        last_pos = int(frame["last_pos"].iloc[pos])
        left = (last_pos - pos) if last_pos >= 0 else (last_row - pos)
        if left >= H_WEEK:
            records.append((pos, "5d", H_WEEK, pos + H_WEEK))
        if last_pos >= 0 and left >= 1:
            h = min(left, H_CAP)
            records.append((pos, "expiry", h, pos + h))
    out = pd.DataFrame(records, columns=["pos", "horizon", "h", "outcome_pos"])
    out["date"] = frame["date"].to_numpy()[out["pos"]]
    out["R"] = log_close[out["outcome_pos"]] - log_close[out["pos"]]
    rolls = frame["is_roll_day"].to_numpy()
    for pos, end in zip(out["pos"], out["outcome_pos"], strict=True):
        if rolls[pos + 1:end + 1].any():  # a bug, not data: the construction above never crosses a roll
            raise PriceOutlookError(f"outcome window from row {pos} to {end} crosses a roll day")
    return out


# ---------------------------------------------------------------------------------------------------
# Backtest
# ---------------------------------------------------------------------------------------------------


def backtest_records(frame: pd.DataFrame, ranges: pd.DataFrame, outs: pd.DataFrame,
                     start: date = BACKTEST_START) -> pd.DataFrame:
    """One row per (origin from `start`, horizon) with a range: the outcome, and per level its bounds and hit."""
    rows = outs[(outs["date"] >= start)].copy()
    rows = rows[ranges["n_z"].to_numpy()[rows["pos"]] >= MIN_STANDARDIZED].reset_index(drop=True)
    closes = frame["close"].to_numpy()
    for level in OUTLOOK_LEVELS:
        bounds = [log_bounds(ranges.iloc[p], h, level) for p, h in zip(rows["pos"], rows["h"], strict=True)]
        rows[f"lo{level}"] = [b[0] for b in bounds]
        rows[f"hi{level}"] = [b[1] for b in bounds]
        rows[f"hit{level}"] = (rows[f"lo{level}"] <= rows["R"]) & (rows["R"] <= rows[f"hi{level}"])
        rows[f"width{level}"] = closes[rows["pos"]] * (np.exp(rows[f"hi{level}"]) - np.exp(rows[f"lo{level}"]))
    return rows


def non_overlapping(records: pd.DataFrame) -> pd.DataFrame:
    """Walk forward from the first origin; take an origin if it is on or after the last taken one's outcome day."""
    taken, next_free = [], -1
    for i, (pos, end) in enumerate(zip(records["pos"], records["outcome_pos"], strict=True)):
        if pos >= next_free:
            taken.append(i)
            next_free = end
    return records.iloc[taken]


def kupiec(n: int, misses: int, level: int) -> tuple[float, float]:
    """Kupiec (1995) proportion-of-failures test: LR statistic and its chi-squared(1) p-value."""
    p = 1 - level / 100

    def loglik(prob: float) -> float:
        hit_part = (n - misses) * math.log(1 - prob) if n > misses else 0.0
        miss_part = misses * math.log(prob) if misses > 0 else 0.0
        return hit_part + miss_part

    lr = max(-2 * (loglik(p) - loglik(misses / n)), 0.0)
    return lr, float(stats.chi2.sf(lr, df=1))


def backtest_table(records: pd.DataFrame) -> list[BacktestRow]:
    rows: list[BacktestRow] = []
    for horizon in HORIZONS:
        sub = records[records["horizon"] == horizon].sort_values("pos")
        test = non_overlapping(sub)
        for level in OUTLOOK_LEVELS:
            hits = int(sub[f"hit{level}"].sum())
            hits_test = int(test[f"hit{level}"].sum())
            lr, p = kupiec(len(test), len(test) - hits_test, level)
            years = sub.groupby(sub["date"].map(lambda d: d.year))[f"hit{level}"]
            rows.append(BacktestRow(
                horizon=horizon, level=level, n=len(sub), hits=hits, coverage=hits / len(sub),
                mean_width=round(float(sub[f"width{level}"].mean()), 2), n_test=len(test), hits_test=hits_test,
                kupiec_lr=round(lr, 3), kupiec_p=round(p, 4), passes=round(p, 4) >= TEST_ALPHA,
                by_year=[YearCoverage(year=int(y), n=int(g.size), coverage=round(float(g.mean()), 4)) for y, g in years],
            ))
    return rows


# ---------------------------------------------------------------------------------------------------
# Challenger: storage gap, its 20-day change, delivery-month dummies
# ---------------------------------------------------------------------------------------------------


def storage_gaps(history: pd.DataFrame, storage_file: StorageFile, first: date) -> dict[date, float]:
    """Storage gap (pp) per gas day from `first`: gie_eu_daily.csv by the storage.json rule, then storage.json's own.

    For days after the CSV's last day, storage.json's eu_pct - avg5y_pct (the daily job's fetch, same rule; rounded to
    2 decimals like storage_gap.gap_by_day).
    """
    csv_days = [d for d in history["gas_day"] if d >= first]
    gaps = {d: g for d, g in storage_gap.gap_by_day(history, csv_days).items() if not math.isnan(g)}
    last_csv = max(history["gas_day"])
    for point in storage_file.series:
        if point.date > last_csv and point.avg5y_pct is not None:
            gaps[point.date] = round(point.eu_pct - point.avg5y_pct, 2)
    return gaps


def regressors(day: date, delivery_month: date, gaps: dict[date, float]) -> np.ndarray | None:
    """[1, gap, 20-day change, 11 delivery-month dummies (January the base)] known at `day`'s close; None if missing."""
    known = day - timedelta(days=GAP_LAG_DAYS)
    gap, before = gaps.get(known), gaps.get(known - timedelta(days=GAP_CHANGE_DAYS))
    if gap is None or before is None:
        return None
    dummies = [1.0 if delivery_month.month == m else 0.0 for m in range(2, 13)]
    return np.array([1.0, gap, gap - before, *dummies])


@dataclass(frozen=True)
class ChallengerResult:
    forecasts: pd.DataFrame  # pos, date, horizon, h, R, forecast (log returns), out of sample
    rows: list[ChallengerRow]
    today: dict[str, float]  # horizon -> forecast log return for today's horizons (computed, shown only if it passes)


def _fit(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    beta, *_ = np.linalg.lstsq(x, y, rcond=None)
    return beta


def challenger_forecasts(frame: pd.DataFrame, outs: pd.DataFrame, gaps: dict[date, float],
                         start: date = CHALLENGER_START) -> pd.DataFrame:
    """Out-of-sample point forecasts of R, refitting at every origin from `start` on the earlier, finished outcomes."""
    data = outs.copy()
    delivery = frame["delivery_month"].to_numpy()
    xs = [regressors(d, delivery[p], gaps) for d, p in zip(data["date"], data["pos"], strict=True)]
    data["x"] = xs
    data = data[[x is not None for x in xs]].reset_index(drop=True)
    data["y"] = data["R"] / data["h"]  # average daily log return: one regression serves every h of "to expiry"
    out = []
    for horizon in HORIZONS:
        sub = data[data["horizon"] == horizon].sort_values("pos").reset_index(drop=True)
        x_all = np.vstack(sub["x"].to_numpy())
        for i in np.flatnonzero((sub["date"] >= start).to_numpy()):
            pos = sub.loc[i, "pos"]
            train = (sub["outcome_pos"] <= pos).to_numpy()  # only outcomes known at the origin's close
            if train.sum() <= x_all.shape[1]:
                continue
            beta = _fit(x_all[train], sub["y"].to_numpy()[train])
            out.append((pos, sub.loc[i, "date"], horizon, int(sub.loc[i, "h"]), float(sub.loc[i, "R"]),
                        float(sub.loc[i, "h"] * x_all[i] @ beta)))
    return pd.DataFrame(out, columns=["pos", "date", "horizon", "h", "R", "forecast"])


def diebold_mariano(d: np.ndarray, lag: int) -> tuple[float, float]:
    """DM statistic on the loss differential d with a Newey-West (Bartlett) long-run variance; two-sided normal p."""
    n = len(d)
    centred = d - d.mean()
    lrv = centred @ centred / n
    for k in range(1, lag + 1):
        lrv += 2 * (1 - k / (lag + 1)) * (centred[k:] @ centred[:-k]) / n
    stat = d.mean() / math.sqrt(lrv / n)
    return float(stat), float(2 * stats.norm.sf(abs(stat)))


def challenger(frame: pd.DataFrame, outs: pd.DataFrame, gaps: dict[date, float],
               today_h: dict[str, int]) -> ChallengerResult:
    forecasts = challenger_forecasts(frame, outs, gaps)
    rows: list[ChallengerRow] = []
    today: dict[str, float] = {}
    delivery = frame["delivery_month"].to_numpy()
    last_pos = len(frame) - 1
    x_today = regressors(frame["date"].iloc[-1], delivery[-1], gaps)
    for horizon in HORIZONS:
        sub = forecasts[forecasts["horizon"] == horizon].sort_values("pos")
        if sub.empty:
            raise PriceOutlookError(f"no out-of-sample challenger forecast for {horizon}")
        r_pct, f_pct = 100 * sub["R"].to_numpy(), 100 * sub["forecast"].to_numpy()
        loss_ch, loss_rw = (r_pct - f_pct) ** 2, r_pct ** 2
        lag = H_WEEK - 1 if horizon == "5d" else H_CAP - 1
        dm, p = diebold_mariano(loss_ch - loss_rw, lag)
        # The last fit: every finished outcome up to today, for the coefficients shown and today's forecast.
        data = outs[(outs["horizon"] == horizon) & (outs["outcome_pos"] <= last_pos)]
        xs = [regressors(d, delivery[q], gaps) for d, q in zip(data["date"], data["pos"], strict=True)]
        keep = [x is not None for x in xs]
        x_fit = np.vstack([x for x in xs if x is not None])
        beta = _fit(x_fit, (data["R"] / data["h"]).to_numpy()[keep])
        if x_today is not None and horizon in today_h:
            today[horizon] = float(today_h[horizon] * x_today @ beta)
        mse_ch, mse_rw = float(loss_ch.mean()), float(loss_rw.mean())
        p = round(p, 4)
        rows.append(ChallengerRow(
            horizon=horizon, n=len(sub), first_origin=sub["date"].iloc[0], last_origin=sub["date"].iloc[-1],
            mse_challenger=round(mse_ch, 4), mse_random_walk=round(mse_rw, 4), ratio=round(mse_ch / mse_rw, 4),
            dm_stat=round(dm, 3), dm_p=p, nw_lag=lag, lower_loss=round(mse_ch, 4) < round(mse_rw, 4),
            dm_rejects=p < TEST_ALPHA,
            last_fit=StorageCoefficients(gap=round(100 * beta[1], 5), gap_change_20d=round(100 * beta[2], 5),
                                         n=int(sum(keep))),
        ))
    return ChallengerResult(forecasts=forecasts, rows=rows, today=today)


def _dm_words(row: ChallengerRow) -> str:
    """The DM result in words: which way the difference went, and whether it is clear at 5%."""
    p = f"p = {row.dm_p:.3f}" if row.dm_p >= 0.001 else "p < 0.001"
    if not row.dm_rejects:
        return f"DM {p}, no clear difference"
    return f"DM {p}, clearly {'better' if row.lower_loss else 'worse'}"


def verdict_text(rows: list[ChallengerRow], shown: bool) -> str:
    by = {r.horizon: r for r in rows}
    numbers = (f"its out-of-sample squared error was {by['5d'].ratio:.2f} times the random walk's at 5 days "
               f"({_dm_words(by['5d'])}) and {by['expiry'].ratio:.2f} times to expiry ({_dm_words(by['expiry'])})")
    if shown:
        return f"The storage challenger passed the pre-set rule: {numbers}. Its point forecast is shown next to the range."
    return (f"The storage challenger did not beat \"the price stays where it is\" under the pre-set rule: {numbers}. "
            f"The site shows only the range.")


# ---------------------------------------------------------------------------------------------------
# Today's outlook
# ---------------------------------------------------------------------------------------------------


def bands_at(ranges: pd.Series, close: float, h: int) -> list[OutlookBand]:
    out = []
    for level in OUTLOOK_LEVELS:
        lo, hi = log_bounds(ranges, h, level)
        out.append(OutlookBand(level=level, low=round(close * math.exp(lo), 2), high=round(close * math.exp(hi), 2)))
    return out


def live_contract(frame: pd.DataFrame) -> tuple[OutlookContract, list[date]]:
    """The live contract and the trading days left in it after the last close (on Yahoo's calendar)."""
    live = frame[frame["contract"] == frame["contract"].iloc[-1]]
    delivery = live["delivery_month"].iloc[0]
    rule_day = price_source.expiry(delivery)
    close_date = frame["date"].iloc[-1]
    # Yahoo sometimes has a row on a US holiday (Thanksgiving 2023): a close on the rule's own day is still this contract.
    expected = rule_day if close_date == rule_day else last_trading_day_on_or_before(rule_day)
    if close_date > expected:
        raise PriceOutlookError(f"the {delivery:%B %Y} contract should have stopped trading on {expected}, but "
                                f"prices.json has no roll day by {close_date}")
    days = trading_days_after(close_date, expected)
    contract = OutlookContract(started_on=live["date"].iloc[0], delivery_month=f"{delivery:%Y-%m}",
                               label=f"{calendar.month_name[delivery.month]} {delivery.year}",
                               expected_last_trading_day=expected, trading_days_left=len(days))
    return contract, days


def horizons_today(contract: OutlookContract, days: list[date], ranges: pd.Series,
                   close: float) -> tuple[list[OutlookHorizon], list[OutlookFanPoint]]:
    fan = [OutlookFanPoint(date=d, h=k, bands=bands_at(ranges, close, k)) for k, d in enumerate(days[:H_CAP], start=1)]
    left = len(days)
    if left >= H_WEEK:
        week = OutlookHorizon(id="5d", label=HORIZON_LABELS["5d"], h=H_WEEK, target_date=days[H_WEEK - 1],
                              bands=fan[H_WEEK - 1].bands)
    else:
        week = OutlookHorizon(id="5d", label=HORIZON_LABELS["5d"], bands=[], unavailable_reason=(
            f"The {contract.label} contract has {left} trading day{'s' if left != 1 else ''} left, fewer than 5, and "
            f"the outlook never crosses into the next contract."))
    if left >= 1:
        label = HORIZON_LABELS["expiry"] if left <= H_CAP else f"{H_CAP} trading days (the contract trades longer)"
        expiry = OutlookHorizon(id="expiry", label=label, h=len(fan), target_date=fan[-1].date, bands=fan[-1].bands)
    else:
        expiry = OutlookHorizon(id="expiry", label=HORIZON_LABELS["expiry"], bands=[], unavailable_reason=(
            f"The {contract.label} contract stops trading today; the outlook for the next contract starts with its "
            f"first close."))
    return [week, expiry], fan


def spec_lines() -> list[str]:
    """The frozen specification in plain lines, from the constants above (docs/analysis.md has the full text)."""
    return [
        f"Target: the close of the current TTF front-month contract {H_WEEK} trading days ahead and on its last trading "
        f"day (at most {H_CAP} days ahead), never across a roll to the next contract.",
        "Contract boundaries: the roll days in prices.json; returns are daily log returns within one contract.",
        f"Central value: the last close (a random walk, no direction). Volatility: EWMA of daily returns, lambda "
        f"{LAMBDA} (RiskMetrics), scaled by the square root of the horizon.",
        f"Fat tails: the bounds use the empirical quantiles of past standardized returns (at least {MIN_STANDARDIZED}), "
        f"not the normal distribution.",
        f"Backtest: every trading day from {BACKTEST_START:%d %B %Y} as a starting point, with only what was known that "
        f"day; the Kupiec test on non-overlapping windows.",
        f"Challenger: storage gap to the 5-year average, its {GAP_CHANGE_DAYS}-day change and delivery-month dummies "
        f"(OLS, expanding window, out of sample from {CHALLENGER_START:%B %Y}), against the random walk with the "
        f"Diebold-Mariano test.",
        f"Frozen on {FROZEN_ON:%d %B %Y} (commit {FROZEN_SPEC_COMMIT[:7]}) before any number was computed.",
    ]


NOT_CLAIMED = [
    "No direction: the centre of the range is the last close, and the range is how far the price has moved, not "
    "where it goes.",
    "No fundamentals beyond storage, and storage only in the challenger, under its rule.",
    "Nothing about news: an outage, a cold spell or a political event can move the price outside any range; the "
    "range assumes the next weeks are like the recent past.",
    "Nothing past the current contract's last trading day: without a forward curve there is no price for the next "
    "contract.",
    "Not advice. The prices are Yahoo's unofficial end-of-day series of the NYMEX TTF contract.",
]


def build_file(prices: PricesFile, history: pd.DataFrame, storage_file: StorageFile,
               generated_at: datetime) -> PriceOutlookFile:
    frame = prepare(prices)
    ranges = origin_ranges(frame)
    today_ranges = ranges.iloc[-1]
    if today_ranges["n_z"] < MIN_STANDARDIZED:
        raise PriceOutlookError(f"only {int(today_ranges['n_z'])} standardized returns, {MIN_STANDARDIZED} needed")
    close, close_date = float(frame["close"].iloc[-1]), frame["date"].iloc[-1]

    contract, days = live_contract(frame)
    horizons, fan = horizons_today(contract, days, today_ranges, close)

    outs = outcomes(frame)
    records = backtest_records(frame, ranges, outs)
    if records.empty:
        raise PriceOutlookError("no backtest origin with a range and an outcome")
    with_range = (frame["date"] >= BACKTEST_START).to_numpy()
    n_without = int((with_range & (ranges["n_z"].to_numpy() < MIN_STANDARDIZED)).sum())
    backtest = OutlookBacktest(start=BACKTEST_START, first_origin=records["date"].min(),
                               last_origin=records["date"].max(), n_without_history=n_without,
                               rows=backtest_table(records))

    gaps = storage_gaps(history, storage_file, first=prices.series[0].date - timedelta(days=60))
    result = challenger(frame, outs, gaps, {h.id: h.h for h in horizons if h.h is not None})
    shown = challenger_passes(result.rows)
    forecasts = None
    if shown:
        forecasts = [ChallengerForecast(horizon=k, log_return_pct=round(100 * v, 3), price=round(close * math.exp(v), 2))
                     for k, v in result.today.items()]

    recent = frame["ret"].dropna().iloc[-REALIZED_WINDOW:]
    sigma = float(today_ranges["sigma"])
    probs = sorted({p for pair in PROBS.values() for p in pair})
    volatility = OutlookVolatility(
        lam=LAMBDA, daily_pct=round(100 * sigma, 3), annualized_pct=round(100 * sigma * math.sqrt(TRADING_DAYS_PER_YEAR), 1),
        realized_3m_annualized_pct=round(100 * float(recent.std(ddof=1)) * math.sqrt(TRADING_DAYS_PER_YEAR), 1),
        n_standardized=int(today_ranges["n_z"]),
        quantiles=[ZQuantile(p=p, z=round(float(today_ranges[f"q{p}"]), 3)) for p in probs],
    )
    return PriceOutlookFile(
        generated_at=generated_at,
        as_of=datetime.combine(close_date, datetime.min.time(), tzinfo=UTC),
        title=OUTLOOK_TITLE,
        frozen_on=FROZEN_ON,
        frozen_spec_commit=FROZEN_SPEC_COMMIT,
        spec=spec_lines(),
        not_claimed=NOT_CLAIMED,
        close_date=close_date,
        close=close,
        contract=contract,
        volatility=volatility,
        horizons=horizons,
        fan=fan,
        backtest=backtest,
        challenger=OutlookChallenger(rule=RULE_TEXT, rows=result.rows, shown=shown,
                                     verdict=verdict_text(result.rows, shown), forecasts=forecasts),
        forward_curve=None,
        forward_curve_reason=FORWARD_CURVE_REASON,
    )


def load_inputs(prices_path: Path | None = None, storage_path: Path | None = None,
                history_path: Path | None = None) -> tuple[PricesFile, pd.DataFrame, StorageFile]:
    prices = PricesFile.model_validate_json((prices_path or PRICES_PATH).read_text(encoding="utf-8"))
    storage_file = StorageFile.model_validate_json((storage_path or STORAGE_PATH).read_text(encoding="utf-8"))
    return prices, storage_gap.load_history(history_path), storage_file


def describe(content: PriceOutlookFile) -> str:
    """A few lines for the job's log."""
    lines = [f"close {content.close} EUR/MWh on {content.close_date}; contract {content.contract.label} (from "
             f"{content.contract.started_on}, expected last trading day {content.contract.expected_last_trading_day}, "
             f"{content.contract.trading_days_left} trading days left)",
             f"EWMA vol {content.volatility.daily_pct}% a day, {content.volatility.annualized_pct}% a year; realized "
             f"3 months {content.volatility.realized_3m_annualized_pct}%"]
    for h in content.horizons:
        if h.h is None:
            lines.append(f"{h.id}: {h.unavailable_reason}")
        else:
            lines.append(f"{h.id} (h = {h.h}, {h.target_date}): " + ", ".join(
                f"{b.level}% {b.low}-{b.high}" for b in h.bands))
    for r in content.backtest.rows:
        lines.append(f"backtest {r.horizon} {r.level}%: coverage {r.coverage:.3f} (n {r.n}), Kupiec p {r.kupiec_p} "
                     f"(n {r.n_test}), width {r.mean_width}")
    lines.append(f"challenger shown: {content.challenger.shown}. {content.challenger.verdict}")
    return "\n".join(lines)
