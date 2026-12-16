"""Phase 3c: the event study, exactly as frozen in docs/analysis.md ("Main specification (frozen 2026-12-10 before
estimation)"). Any departure from it is listed there under "Deviations from the frozen spec".

Model, one row per event (OLS):

    r = alpha + beta * Lost + gamma * (Lost x StorageGap) + delta' X + e

- r: 100 x ln(P[day h-1] / P[day -1]), the TTF front-month log return in % (pipeline/analysis/market.py); a window
  that contains a roll day is dropped for that h.
- Lost: the first message's unavailable capacity in units of LOST_UNIT_MCMD (10 mcm/d), so beta is % per 10 mcm/d.
- StorageGap: EU % full minus its 5-year average, pp, on the gas day before day 0 (pipeline/analysis/storage_gap.py).
- X: Brent and EUA log returns (%) over the same window, month-of-day-0 and weekday-of-day-0 dummies. Every control
  is centred at its sample mean, so alpha is the average move at the average controls with Lost = 0, and the site's
  fitted move alpha + beta L + gamma L G is the move at average controls. Centring changes neither beta nor gamma.
- HC3 standard errors; 95% intervals from the t distribution with the residual degrees of freedom.

Everything is computed from data/history/events.csv (never the UMM stores), data/public/prices.json,
data/history/gie_eu_daily.csv and the two cached control series (pipeline/sources/controls.py). Random draws
(bootstrap, permutation) use fixed seeds, so a re-run gives the same numbers.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

from pipeline.analysis import events as ev
from pipeline.analysis import market, storage_gap
from pipeline.models import (
    Calculator,
    Coefficient,
    CountStep,
    CurvePoint,
    DroppedEvents,
    Estimate,
    EventStudyFile,
    EventStudySample,
    EventTimeCurve,
    PermutationResult,
    PowerResult,
    StudyEvent,
)

logger = logging.getLogger(__name__)

LOST_UNIT_MCMD = 10.0  # beta is the move per 10 mcm/d of lost capacity
MAIN_H = 1
EVENT_TIME_DAYS: tuple[int, ...] = tuple(range(-5, 11))  # relative trading days shown in the event-time picture
N_BOOTSTRAP = 2000
N_PERMUTATIONS = 2000
SEED = 20261210  # the freeze date: fixed, so bootstrap bands and permutation p-values reproduce exactly
ALPHA = 0.05
POWER = 0.80
# Two-sided 5% test with 80% power: z(0.975) + z(0.80) = 1.960 + 0.842 = 2.80 standard errors.
Z_POWER = float(stats.norm.ppf(1 - ALPHA / 2) + stats.norm.ppf(POWER))
CRISIS_FIRST, CRISIS_LAST = date(2021, 12, 1), date(2022, 12, 31)  # robustness: without Dec 2021 - Dec 2022
WINSOR_PCT = (1.0, 99.0)
FROZEN_ON = date(2026, 12, 10)  # docs/analysis.md, "Main specification (frozen 2026-12-10 before estimation)"
FROZEN_COMMIT = "10f620fa4824e1f3ab515f2eef6fbbbad204831c"  # "Phase 3b: event data set and frozen main specification"
# Found after estimation (docs/analysis.md, "Deviations", note 1): ACER dates this event's version 1 to 2021-12-01,
# 14 months after the Hammerfest LNG fire began. It stays in the frozen result; a post-hoc run leaves it out.
NOT_NEWS_EVENTS: tuple[str, ...] = ("2020-16-unplanned",)


# ---------------------------------------------------------------------------------------------------
# Market data in one place
# ---------------------------------------------------------------------------------------------------


@dataclass
class Market:
    """Everything that depends on the date: TTF closes and rolls, the controls, the storage gap per gas day."""

    days: list[date]
    closes: np.ndarray
    rolls: np.ndarray
    controls: dict[str, pd.Series]  # name -> closes on a sorted DatetimeIndex
    storage_gap: dict[date, float]  # gas day -> StorageGap (pp)
    index: dict[date, int] = field(init=False)

    def __post_init__(self) -> None:
        self.index = {d: i for i, d in enumerate(self.days)}

    @classmethod
    def from_frames(cls, ttf: pd.DataFrame, controls: dict[str, pd.Series], history: pd.DataFrame) -> Market:
        days = list(ttf["date"])
        gap_days = [storage_gap.event_gap_day(d) for d in days]
        return cls(days=days, closes=ttf["close"].to_numpy(float), rolls=ttf["is_roll_day"].to_numpy(bool),
                   controls=controls, storage_gap=storage_gap.gap_by_day(history, gap_days))

    def gap_before(self, day0: date) -> float:
        """StorageGap on the gas day before day 0 (the event's StorageGap), NaN if unknown."""
        return self.storage_gap.get(storage_gap.event_gap_day(day0), math.nan)

    def ttf_return_pct(self, i: int, h: int) -> float:
        return 100.0 * market.window_return(self.closes, self.rolls, i, h)

    def control_return_pct(self, name: str, i: int, h: int) -> float:
        """The control's log return (%) between its last closes on or before the TTF window's day -1 and day h-1."""
        if i < 1 or i + h - 1 >= len(self.days):
            return math.nan
        return 100.0 * market.asof_window_return(self.controls[name], self.days[i - 1], self.days[i + h - 1])


def load_market(refresh_controls: bool = False) -> Market:
    """The committed TTF series, GIE history and the cached (or freshly fetched) controls."""
    from pipeline.sources import controls  # yfinance only on a fetch

    return Market.from_frames(market.load_ttf(), controls.load(refresh=refresh_controls), storage_gap.load_history())


def load_events(mkt: Market) -> pd.DataFrame:
    """events.csv with the two internal columns the rules need: _day0_index and _implausible.

    _implausible is the first rule of EXCLUSION_ORDER, so it holds exactly where excluded_reason is
    implausible_volume. _day0_index is recomputed from day0 on the current price series.
    """
    table = ev.read_csv()
    table["_implausible"] = table["excluded_reason"] == "implausible_volume"
    table["_day0_index"] = [mkt.index.get(d, -1) if d is not None else -1 for d in table["day0"]]
    return table


# ---------------------------------------------------------------------------------------------------
# Samples
# ---------------------------------------------------------------------------------------------------


def candidates(events: pd.DataFrame, *, threshold: float = ev.MAIN_THRESHOLD_MCMD, volume: str = "first_volume_mcmd",
               allow_dismissed: bool = False, event_type: str = "unplanned") -> pd.DataFrame:
    """Events that pass every rule but overlap (events.failed_rules with the variant's parameters).

    For the planned placebo (event_type="planned") also: announced at least PLACEBO_MIN_LEAD_DAYS before it starts.
    """
    passes = [not ev.failed_rules(row, threshold=threshold, volume=volume, allow_dismissed=allow_dismissed,
                                  event_type=event_type) for _, row in events.iterrows()]
    out = events[passes].copy()
    if event_type == "planned":
        out = out[out["lead_time_days"] >= ev.PLACEBO_MIN_LEAD_DAYS]
    return out


def without_overlaps(sample: pd.DataFrame) -> pd.DataFrame:
    """The overlap rule (E8): keep the first event of each 5-trading-day window."""
    return sample[~ev.mark_overlaps(sample["_day0_index"])]


def main_sample(events: pd.DataFrame) -> pd.DataFrame:
    """The frozen main sample, re-derived from the rules; it must equal events.csv's excluded_reason == ""."""
    sample = without_overlaps(candidates(events))
    committed = set(events.loc[events["excluded_reason"] == "", "event_id"])
    if set(sample["event_id"]) != committed:
        raise ValueError("the rules no longer give events.csv's main sample: re-run --job event_data first")
    return sample


def same_day_aggregate(sample: pd.DataFrame) -> pd.DataFrame:
    """Robustness 12: events that pass rules 1-7, summed by day 0 (first-message volumes added), then the overlap
    rule on days. One row per day; event_id lists the events of the day."""
    grouped = sample.groupby("_day0_index", sort=True).agg(
        event_id=("event_id", ";".join), first_volume_mcmd=("first_volume_mcmd", "sum"), day0=("day0", "first"),
        first_published_at=("first_published_at", "min"),
    ).reset_index()
    return without_overlaps(grouped)


# ---------------------------------------------------------------------------------------------------
# Design matrix and fit
# ---------------------------------------------------------------------------------------------------


@dataclass
class Design:
    """The regression rows of one run and the counts of events dropped on the way."""

    frame: pd.DataFrame  # r, lost, gap, brent, eua, day0, month, weekday, cluster, event_id
    n_events: int
    dropped_roll: int
    dropped_controls: int
    dropped_other: int  # no StorageGap, or the regressor missing (duration run)


def design(sample: pd.DataFrame, mkt: Market, h: int, *, lost: Callable[[pd.DataFrame], pd.Series] | None = None,
           clusters: pd.Series | None = None) -> Design:
    """One row per event: r (%), lost (units of 10 mcm/d unless `lost` says otherwise), gap, control returns.

    Rows are dropped, and counted, when the window contains a roll day (r is NaN), when a control has no return for
    the window (complete cases, as frozen), or when the gap or the regressor is missing.
    """
    lost_values = lost(sample) if lost is not None else sample["first_volume_mcmd"] / LOST_UNIT_MCMD
    rows = []
    for (idx, row), lost_value in zip(sample.iterrows(), lost_values, strict=True):
        i = int(row["_day0_index"])
        day0: date = row["day0"]
        rows.append({
            "event_id": row["event_id"], "day0": day0, "r": mkt.ttf_return_pct(i, h), "lost": float(lost_value),
            "gap": mkt.gap_before(day0), "brent": mkt.control_return_pct("brent", i, h),
            "eua": mkt.control_return_pct("eua", i, h), "month": day0.month, "weekday": day0.weekday(),
            "cluster": int(clusters[idx]) if clusters is not None else 0,
        })
    frame = pd.DataFrame(rows)
    n = len(frame)
    roll = frame["r"].isna()
    no_controls = ~roll & frame[["brent", "eua"]].isna().any(axis=1)
    other = ~roll & ~no_controls & frame[["gap", "lost"]].isna().any(axis=1)
    keep = ~(roll | no_controls | other)
    return Design(frame=frame[keep].reset_index(drop=True), n_events=n, dropped_roll=int(roll.sum()),
                  dropped_controls=int(no_controls.sum()), dropped_other=int(other.sum()))


def regressors(frame: pd.DataFrame, *, controls: bool = True, gap_main_effect: bool = False) -> pd.DataFrame:
    """The X matrix: const, lost, lost_x_gap, [gap], then centred controls (returns, month and weekday dummies).

    Dummies drop the first month/weekday present, and any column without variation is left out (a month with no
    event in this sample adds nothing).
    """
    X = pd.DataFrame({"const": 1.0, "lost": frame["lost"], "lost_x_gap": frame["lost"] * frame["gap"]},
                     index=frame.index)
    if gap_main_effect:
        X["gap"] = frame["gap"]
    if controls:
        block = pd.concat([
            frame[["brent", "eua"]],
            pd.get_dummies(frame["month"], prefix="m", drop_first=True, dtype=float),
            pd.get_dummies(frame["weekday"], prefix="wd", drop_first=True, dtype=float),
        ], axis=1)
        block = block.loc[:, block.std(ddof=0) > 0]
        X = pd.concat([X, block - block.mean()], axis=1)
    return X


@dataclass
class Fit:
    """One estimate: the three coefficients the site uses, their intervals, and the fit's facts."""

    label: str
    h: int
    n: int
    k: int
    df_resid: float
    params: dict[str, float]
    se: dict[str, float]
    ci: dict[str, tuple[float, float]]
    pvalues: dict[str, float]
    r2: float
    cov: list[list[float]]  # covariance of (const, lost, lost_x_gap), the calculator's three coefficients
    cov_type: str
    max_leverage: float
    n_events: int
    dropped_roll: int
    dropped_controls: int
    dropped_other: int
    lost_range: tuple[float, float]
    gap_range: tuple[float, float]
    note: str = ""

    @property
    def beta(self) -> float:
        return self.params["lost"]

    @property
    def gamma(self) -> float:
        return self.params["lost_x_gap"]

    @property
    def beta_significant(self) -> bool:
        lo, hi = self.ci["lost"]
        return lo > 0 or hi < 0


KEY = ("const", "lost", "lost_x_gap")


def fit(d: Design, label: str, h: int, *, controls: bool = True, gap_main_effect: bool = False,
        cluster: bool = False, note: str = "") -> Fit:
    """OLS with HC3 (or, for the run that keeps overlapping events, standard errors clustered by overlap cluster).

    use_t: intervals and p-values from the t distribution (residual degrees of freedom for HC3; statsmodels uses
    clusters - 1 for clustered errors).
    """
    frame = d.frame
    X = regressors(frame, controls=controls, gap_main_effect=gap_main_effect)
    model = sm.OLS(frame["r"].to_numpy(float), X)
    if cluster:
        result = model.fit(cov_type="cluster", cov_kwds={"groups": frame["cluster"].to_numpy()}, use_t=True)
        cov_type = f"cluster ({frame['cluster'].nunique()} clusters)"
    else:
        result = model.fit(cov_type="HC3", use_t=True)
        cov_type = "HC3"
    leverage = result.get_influence().hat_matrix_diag
    names = list(X.columns)
    conf = result.conf_int(ALPHA)
    shown = [n for n in names if n in (*KEY, "gap")]
    cov = result.cov_params().loc[list(KEY), list(KEY)].to_numpy()
    return Fit(
        label=label, h=h, n=int(result.nobs), k=len(names), df_resid=float(result.df_resid),
        params={n: float(result.params[n]) for n in shown}, se={n: float(result.bse[n]) for n in shown},
        ci={n: (float(conf.loc[n, 0]), float(conf.loc[n, 1])) for n in shown},
        pvalues={n: float(result.pvalues[n]) for n in shown}, r2=float(result.rsquared), cov=cov.tolist(),
        cov_type=cov_type, max_leverage=float(np.max(leverage)), n_events=d.n_events, dropped_roll=d.dropped_roll,
        dropped_controls=d.dropped_controls, dropped_other=d.dropped_other,
        lost_range=(float(frame["lost"].min()), float(frame["lost"].max())),
        gap_range=(float(frame["gap"].min()), float(frame["gap"].max())), note=note,
    )


def fitted_move(f: Fit, lost: float, gap: float) -> tuple[float, float, float]:
    """The site's number: alpha + beta L + gamma L G at average controls, with its 95% interval (t, df_resid).

    The variance is g' V g with g = (1, L, L G) and V the covariance of (alpha, beta, gamma).
    """
    g = np.array([1.0, lost, lost * gap])
    mean = f.params["const"] + f.beta * lost + f.gamma * lost * gap
    se = math.sqrt(float(g @ np.array(f.cov) @ g))
    t = float(stats.t.ppf(1 - ALPHA / 2, f.df_resid))
    return mean, mean - t * se, mean + t * se


# ---------------------------------------------------------------------------------------------------
# Main result, robustness grid
# ---------------------------------------------------------------------------------------------------


def main_fits(events: pd.DataFrame, mkt: Market) -> list[Fit]:
    """The main specification at h = 1 (the result), then h = 3 and 5 with the same rules."""
    sample = main_sample(events)
    return [fit(design(sample, mkt, h), f"main specification, h = {h}", h) for h in market.HORIZONS]


def winsorised(d: Design) -> Design:
    """Robustness 5: returns clipped at the sample's 1st and 99th percentiles."""
    lo, hi = np.percentile(d.frame["r"], WINSOR_PCT)
    frame = d.frame.copy()
    frame["r"] = frame["r"].clip(lo, hi)
    return Design(frame, d.n_events, d.dropped_roll, d.dropped_controls, d.dropped_other)


def lost_times_duration(sample: pd.DataFrame) -> pd.Series:
    """Robustness 6: first-message volume x expected duration (days), in units of 10 mcm (NaN if no duration)."""
    return sample["first_volume_mcmd"] * sample["expected_duration_days"] / LOST_UNIT_MCMD


def robustness(events: pd.DataFrame, mkt: Market) -> list[Fit]:
    """The frozen robustness list, in the frozen order (h = 1 unless the label says otherwise)."""
    main = main_sample(events)
    rows: list[Fit] = []
    for h in (3, 5):
        rows.append(fit(design(main, mkt, h), f"h = {h}", h))
    for threshold in (5.0, 20.0):
        sample = without_overlaps(candidates(events, threshold=threshold))
        rows.append(fit(design(sample, mkt, MAIN_H), f"threshold {threshold:g} mcm/d", MAIN_H))
    crisis = [CRISIS_FIRST <= d <= CRISIS_LAST for d in main["day0"]]
    rows.append(fit(design(main[[not c for c in crisis]], mkt, MAIN_H), "without Dec 2021 - Dec 2022", MAIN_H))
    rows.append(fit(design(main[main["shock_window"] == ""], mkt, MAIN_H), "without the shock windows", MAIN_H))
    rows.append(fit(winsorised(design(main, mkt, MAIN_H)), "returns winsorised 1/99%", MAIN_H))
    rows.append(fit(design(main, mkt, MAIN_H, lost=lost_times_duration), "Lost x expected duration (10 mcm)", MAIN_H,
                    note="beta and gamma are per 10 mcm of expected lost gas, not per 10 mcm/d"))
    rows.append(fit(design(main, mkt, MAIN_H), "without controls", MAIN_H, controls=False))
    pool = candidates(events)
    rows.append(fit(design(pool, mkt, MAIN_H, clusters=ev.overlap_clusters(pool["_day0_index"])),
                    "overlapping kept, clustered SEs", MAIN_H, cluster=True))
    by_max = without_overlaps(candidates(events, volume="max_volume_mcmd"))
    rows.append(fit(design(by_max, mkt, MAIN_H, lost=lambda s: s["max_volume_mcmd"] / LOST_UNIT_MCMD),
                    "max volume of the event", MAIN_H))
    dismissed = without_overlaps(candidates(events, allow_dismissed=True))
    rows.append(fit(design(dismissed, mkt, MAIN_H), "Dismissed included", MAIN_H))
    rows.append(fit(design(main, mkt, MAIN_H), "StorageGap main effect added", MAIN_H, gap_main_effect=True))
    rows.append(fit(design(same_day_aggregate(pool), mkt, MAIN_H), "same-day aggregation", MAIN_H,
                    note="one row per day 0, Lost = the day's summed first-message volumes"))
    return rows


# ---------------------------------------------------------------------------------------------------
# Event-time picture
# ---------------------------------------------------------------------------------------------------


@dataclass
class Curve:
    """Mean cumulative log return (%) from day -5 to +10, 0 at the close of day -1, with a bootstrap band."""

    label: str
    days: list[int]
    mean: list[float]
    lower: list[float]
    upper: list[float]
    n_events: int
    n_per_day: list[int]


def relative_returns(day0_indices: Sequence[int], mkt: Market, rel_days: Sequence[int] = EVENT_TIME_DAYS) -> np.ndarray:
    """Events x relative days: the daily log return (%) of each relative trading day, NaN on roll days or outside
    the series. Day k's return is close[k] over close[k-1]."""
    daily = 100.0 * market.daily_log_returns(mkt.closes, mkt.rolls)
    out = np.full((len(day0_indices), len(rel_days)), np.nan)
    for row, i in enumerate(day0_indices):
        for col, k in enumerate(rel_days):
            j = i + k
            if 0 <= j < len(daily):
                out[row, col] = daily[j]
    return out


def cumulate(mean_daily: np.ndarray, rel_days: Sequence[int] = EVENT_TIME_DAYS) -> np.ndarray:
    """Mean daily returns -> cumulative path relative to the close of day -1 (0 there).

    For k >= 0: the sum of days 0..k. For k <= -2: minus the sum of days k+1..-1 (walking back from day -1).
    Works on the last axis, so a (draws x days) array of bootstrap means is cumulated row by row.
    """
    days = np.asarray(rel_days)
    out = np.zeros_like(mean_daily, dtype=float)
    after = days >= 0
    out[..., after] = np.cumsum(mean_daily[..., after], axis=-1)
    before = np.where(days <= -1)[0]  # positions of days -5..-1, ascending
    # Position p (day k <= -2) gets -(sum of days k+1..-1): a reversed cumulative sum of the days after it.
    tail = mean_daily[..., before]
    reversed_cum = np.cumsum(tail[..., ::-1], axis=-1)[..., ::-1]  # sum of days k..-1 at each position
    shifted = np.concatenate([reversed_cum[..., 1:], np.zeros_like(reversed_cum[..., :1])], axis=-1)
    out[..., before] = -shifted
    return out


def event_time_curve(day0_indices: Sequence[int], mkt: Market, label: str, n_boot: int = N_BOOTSTRAP,
                     seed: int = SEED) -> Curve:
    """The event-time picture: mean daily returns across events per relative day (NaNs left out of that day's
    mean), cumulated; 95% band from a bootstrap over events (percentile)."""
    R = relative_returns(day0_indices, mkt)
    mean = cumulate(np.nanmean(R, axis=0))
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(R), size=(n_boot, len(R)))
    with np.errstate(invalid="ignore"):
        boot = cumulate(np.nanmean(R[draws], axis=1))
    lower, upper = np.nanpercentile(boot, [2.5, 97.5], axis=0)
    return Curve(label=label, days=list(EVENT_TIME_DAYS), mean=mean.tolist(), lower=lower.tolist(),
                 upper=upper.tolist(), n_events=len(R), n_per_day=(~np.isnan(R)).sum(axis=0).astype(int).tolist())


# ---------------------------------------------------------------------------------------------------
# Placebos and power
# ---------------------------------------------------------------------------------------------------


def planned_placebo_sample(events: pd.DataFrame) -> pd.DataFrame:
    """Placebo 1: planned maintenance announced >= 7 days ahead, same rules otherwise, its own overlap rule."""
    return without_overlaps(candidates(events, event_type="planned"))


@dataclass
class Permutation:
    """Placebo 2: where the real beta falls among betas estimated on random dates."""

    beta_real: float
    betas: list[float]
    p_two_sided: float
    percentile: float
    n_draws: int
    n_days_pool: int
    mean_n: float


def day_table(mkt: Market, first: int, last: int, h: int = MAIN_H) -> pd.DataFrame:
    """Every trading day from index first to last with a clean h-day return: r, controls, gap, month, weekday."""
    rows = []
    for i in range(max(first, 1), last + 1):
        r = mkt.ttf_return_pct(i, h)
        if math.isnan(r):
            continue
        day = mkt.days[i]
        rows.append({"i": i, "r": r, "brent": mkt.control_return_pct("brent", i, h),
                     "eua": mkt.control_return_pct("eua", i, h), "gap": mkt.gap_before(day), "month": day.month,
                     "weekday": day.weekday()})
    return pd.DataFrame(rows)


def ols_beta(frame: pd.DataFrame) -> float:
    """beta by least squares on the main model's regressors (point estimate only, for the permutation draws)."""
    X = regressors(frame)
    coef, *_ = np.linalg.lstsq(X.to_numpy(float), frame["r"].to_numpy(float), rcond=None)
    return float(coef[list(X.columns).index("lost")])


def permutation_test(sample: pd.DataFrame, main_fit: Fit, d: Design, mkt: Market, n_draws: int = N_PERMUTATIONS,
                     seed: int = SEED) -> Permutation:
    """Placebo 2, as frozen: each draw gives the events day 0s drawn without replacement from the trading days
    between the first and last real day 0 that have a clean 1-day return; everything that depends on the date is
    recomputed, Lost stays with the event; complete cases as in the main model."""
    first, last = int(sample["_day0_index"].min()), int(sample["_day0_index"].max())
    pool = day_table(mkt, first, last)
    lost = d.frame["lost"].to_numpy(float)
    rng = np.random.default_rng(seed)
    betas, sizes = [], []
    for _ in range(n_draws):
        drawn = pool.iloc[rng.choice(len(pool), size=len(lost), replace=False)].reset_index(drop=True)
        drawn["lost"] = lost
        drawn = drawn.dropna(subset=["brent", "eua", "gap"])
        sizes.append(len(drawn))
        betas.append(ols_beta(drawn))
    arr = np.array(betas)
    real = main_fit.beta
    return Permutation(beta_real=real, betas=arr.tolist(), p_two_sided=float(np.mean(np.abs(arr) >= abs(real))),
                       percentile=float(100.0 * np.mean(arr < real)), n_draws=n_draws, n_days_pool=len(pool),
                       mean_n=float(np.mean(sizes)))


@dataclass
class Power:
    """The smallest beta the design could detect (80% power, two-sided 5% test), two ways."""

    mde_from_se: float
    mde_analytic: float
    sigma_daily_pct: float
    sd_lost: float
    n: int


def power(main_fit: Fit, d: Design, mkt: Market, sample: pd.DataFrame) -> Power:
    """MDE = 2.80 x SE(beta) of the main model; cross-check 2.80 x sigma_r / (sd(Lost) sqrt(n)), with sigma_r the
    standard deviation of every clean daily TTF return between the first and last day 0 (no controls, no
    interaction: a rough check, not the main number)."""
    first, last = int(sample["_day0_index"].min()), int(sample["_day0_index"].max())
    daily = 100.0 * market.daily_log_returns(mkt.closes, mkt.rolls)[first : last + 1]
    sigma = float(np.nanstd(daily, ddof=1))
    sd_lost = float(d.frame["lost"].std(ddof=1))
    n = len(d.frame)
    return Power(mde_from_se=Z_POWER * main_fit.se["lost"], mde_analytic=Z_POWER * sigma / (sd_lost * math.sqrt(n)),
                 sigma_daily_pct=sigma, sd_lost=sd_lost, n=n)


# ---------------------------------------------------------------------------------------------------
# The events beside the model (Phase 4.6: display data, no new definition)
# ---------------------------------------------------------------------------------------------------


def _number(value: object) -> float | None:
    """A float, or None for NaN or a missing value."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return float(value)  # type: ignore[arg-type]


def study_events(sample: pd.DataFrame, mkt: Market, d_main: Design) -> list[StudyEvent]:
    """Every main-sample event with what the front-month did, by day 0.

    The move is the main specification's h = 1 return, computed by the same code (Market.ttf_return_pct, i.e.
    market.window_return): from the close of day -1 to the close of day 0. Its EUR/MWh version is the difference of the
    same two closes, and is null exactly when the return is (a window that crosses a roll). The storage gap is the
    regression's (Market.gap_before). Nothing here enters an estimate.
    """
    used = set(d_main.frame["event_id"])
    out = []
    for _, row in sample.sort_values(["day0", "event_id"]).iterrows():
        i = int(row["_day0_index"])
        pct = _number(mkt.ttf_return_pct(i, MAIN_H))
        eur = None if pct is None else float(mkt.closes[i + MAIN_H - 1] - mkt.closes[i - 1])
        topology_id = row["topology_id"] if isinstance(row["topology_id"], str) and row["topology_id"] else None
        duration = _number(row["expected_duration_days"])
        out.append(StudyEvent(
            event_id=row["event_id"], asset_name=row["asset_name"], topology_id=topology_id, day0=row["day0"],
            first_volume_mcmd=float(row["first_volume_mcmd"]),
            expected_duration_days=None if duration is None else _r(duration, 3),
            storage_gap_pp=None if (gap := _number(mkt.gap_before(row["day0"]))) is None else _r(gap, 3),
            move_pct=None if pct is None else _r(pct, 4), move_eur_mwh=None if eur is None else _r(eur, 4),
            in_regression=row["event_id"] in used,
        ))
    return out


# ---------------------------------------------------------------------------------------------------
# Everything at once
# ---------------------------------------------------------------------------------------------------


@dataclass
class Results:
    main: list[Fit]
    robustness: list[Fit]
    placebo: Fit
    curve_main: Curve
    curve_placebo: Curve
    permutation: Permutation
    power: Power
    today_gap: float
    today_gap_day: date
    counts: list[tuple[str, int]]
    post_hoc: list[Fit]
    last_close_day: date  # the newest TTF close the estimation could use
    first_day0: date
    last_day0: date
    n_main_events: int
    median_lost_mcmd: float  # the main regression's median first-message volume
    events: list[StudyEvent]  # every main-sample event with its move (display data, Phase 4.6)


def run(mkt: Market | None = None, events: pd.DataFrame | None = None, n_boot: int = N_BOOTSTRAP,
        n_perm: int = N_PERMUTATIONS) -> Results:
    """The whole study on the committed data, in the frozen order."""
    mkt = mkt or load_market()
    events = events if events is not None else load_events(mkt)
    sample = main_sample(events)
    mains = main_fits(events, mkt)
    d_main = design(sample, mkt, MAIN_H)
    placebo_sample = planned_placebo_sample(events)
    placebo = fit(design(placebo_sample, mkt, MAIN_H), "placebo: planned, announced >= 7 days ahead", MAIN_H)
    history = storage_gap.load_history()
    last_day = history["gas_day"].iloc[-1]
    today_gap = storage_gap.gap_by_day(history, [last_day]).get(last_day, math.nan)
    return Results(
        main=mains, robustness=robustness(events, mkt), placebo=placebo,
        curve_main=event_time_curve(list(sample["_day0_index"]), mkt, "unplanned outages (main sample)", n_boot),
        curve_placebo=event_time_curve(list(placebo_sample["_day0_index"]), mkt, "planned, announced >= 7 days ahead",
                                       n_boot),
        permutation=permutation_test(sample, mains[0], d_main, mkt, n_perm),
        power=power(mains[0], d_main, mkt, sample), today_gap=float(today_gap), today_gap_day=last_day,
        counts=ev.funnel(events, threads_in(events)),
        post_hoc=[fit(design(sample[~sample["event_id"].isin(NOT_NEWS_EVENTS)], mkt, MAIN_H),
                      "post hoc: main without the event that is not news (2020-16)", MAIN_H,
                      note="docs/analysis.md, Deviations, note 1")],
        last_close_day=mkt.days[-1],
        first_day0=min(sample["day0"]),
        last_day0=max(sample["day0"]),
        n_main_events=len(sample),
        median_lost_mcmd=float(d_main.frame["lost"].median() * LOST_UNIT_MCMD),
        events=study_events(sample, mkt, d_main),
    )


def threads_in(events: pd.DataFrame) -> int:
    """The number of UMM threads behind the events (events.csv lists each event's threads, ";"-separated)."""
    return len({t for ids in events["thread_ids"] for t in ids.split(";") if t})


def fit_row(f: Fit) -> dict[str, object]:
    """A Fit as one table row (the notebook's and the report's tables)."""
    b_lo, b_hi = f.ci["lost"]
    g_lo, g_hi = f.ci["lost_x_gap"]
    return {"run": f.label, "h": f.h, "n": f.n, "beta": round(f.beta, 3), "beta 95%": f"[{b_lo:.3f}, {b_hi:.3f}]",
            "p(beta)": round(f.pvalues["lost"], 3), "gamma": round(f.gamma, 4),
            "gamma 95%": f"[{g_lo:.4f}, {g_hi:.4f}]", "p(gamma)": round(f.pvalues["lost_x_gap"], 3),
            "R2": round(f.r2, 3), "SE": f.cov_type, "dropped (roll/controls/other)":
            f"{f.dropped_roll}/{f.dropped_controls}/{f.dropped_other}", "max leverage": round(f.max_leverage, 3)}


def table(fits: Sequence[Fit]) -> pd.DataFrame:
    return pd.DataFrame([fit_row(f) for f in fits])


# ---------------------------------------------------------------------------------------------------
# event_study.json
# ---------------------------------------------------------------------------------------------------


def _r(value: float, digits: int = 6) -> float:
    """Round for the JSON: 6 decimals is far below any reported precision and keeps the file stable."""
    return round(float(value), digits)


def slug(label: str) -> str:
    """An estimate's id from its label ("threshold 5 mcm/d" -> "threshold-5-mcm-d")."""
    out = "".join(c if c.isalnum() else "-" for c in label.lower())
    return "-".join(part for part in out.split("-") if part)


def coefficient(f: Fit, name: str) -> Coefficient:
    lo, hi = f.ci[name]
    return Coefficient(estimate=_r(f.params[name]), se=_r(f.se[name]), ci_low=_r(lo), ci_high=_r(hi),
                       p=min(1.0, _r(f.pvalues[name])))


def estimate(f: Fit, id_: str | None = None) -> Estimate:
    """A Fit as the contract's Estimate."""
    cluster = f.cov_type.startswith("cluster")
    beta = coefficient(f, "lost")
    return Estimate(
        id=id_ or slug(f.label), label=f.label, h=f.h, n=f.n, beta=beta, gamma=coefficient(f, "lost_x_gap"),
        r2=max(0.0, _r(f.r2)), se_type="cluster" if cluster else "HC3",
        n_clusters=int(f.cov_type.split("(")[1].split()[0]) if cluster else None,
        dropped=DroppedEvents(roll=f.dropped_roll, controls=f.dropped_controls, other=f.dropped_other),
        max_leverage=min(1.0, _r(f.max_leverage)),
        units="pct_per_10_mcm" if "duration" in f.label else "pct_per_10_mcmd", note=f.note or None,
        significant=beta.ci_low > 0 or beta.ci_high < 0,
    )


def curve_model(c: Curve, id_: str) -> EventTimeCurve:
    points = [CurvePoint(day=d, mean=_r(m, 4), lower=_r(lo, 4), upper=_r(hi, 4), n=n)
              for d, m, lo, hi, n in zip(c.days, c.mean, c.lower, c.upper, c.n_per_day, strict=True)]
    return EventTimeCurve(id=id_, label=c.label, n_events=c.n_events, points=points)


def spec_lines() -> list[str]:
    """The frozen main specification in six plain lines, for event_study.json (docs/analysis.md has the full text).
    Built from the constants the code uses, so the lines cannot drift from what was estimated."""
    from pipeline.sources import controls  # as in load_market: imported where used

    brent, eua = controls.TICKERS["brent"], controls.TICKERS["eua"]
    return [
        f"Events: unplanned Gassco UMM outages, not withdrawn (Dismissed), first version present, first-message "
        f"volume at least {ev.MAIN_THRESHOLD_MCMD:g} mcm/d, capacity increases excluded; of events within "
        f"{ev.OVERLAP_WINDOW_DAYS} trading days of each other only the first.",
        f"Day 0: the first trading day whose close comes after the first message; a message at or after "
        f"{market.SETTLEMENT_WINDOW_START:%H:%M} {market.SETTLEMENT_TZ.key} (ICE Endex's settlement window) counts "
        f"from the next trading day.",
        "Outcome: the TTF front-month log return in %, from the close before day 0 to the close of day 0 (h = 1; "
        "also over 3 and 5 trading days); a window that crosses a contract roll is dropped.",
        f"Model: r = α + β·Lost + γ·(Lost × StorageGap) + δ'X + ε, with Lost in units of {LOST_UNIT_MCMD:g} mcm/d and "
        f"StorageGap = EU storage % full minus its 5-year average on the gas day before day 0, in percentage points.",
        f"Controls X: Brent ({brent}) and EUA ({eua}) returns over the same window, month and weekday dummies; "
        f"events without them are left out.",
        f"Ordinary least squares, HC3 standard errors, {100 * (1 - ALPHA):.0f}% t intervals. The robustness grid and "
        f"the placebos were listed before any estimate.",
    ]


def _pm(value: float, digits: int) -> str:
    """'+0.37' / '−0.92': always a sign, and a true minus sign as on the site."""
    return f"{value:+.{digits}f}".replace("-", "−")


def weakness_lines(file: EventStudyFile) -> list[str]:
    """The three main weaknesses (Phase 4a, decided by Conrad/Claude; docs/analysis.md "Weaknesses"), in the order
    they could matter: the instrument, the timing, then power and data quality. Numbers only from the file itself."""
    m, pw = file.main, file.power
    lines = [
        "Main weakness 1, the instrument: the front-month contract is next month's delivery, and most unplanned "
        "outages last hours to days, so any effect is more likely in day-ahead or within-day prices, for which no free "
        "daily history was found.",
        "Main weakness 2, the timing: Gassco's real-time nominations can show a drop before the outage message, so "
        "day 0 may be late.",
    ]
    data_quality = "one event in the sample is not news (Hammerfest LNG's 2020 fire, first published in the data in 2021)"
    not_news = next((e for e in file.post_hoc if "not news" in e.label), None)
    if not_news is not None:
        data_quality += (f"; without it β = {_pm(not_news.beta.estimate, 2)}% (95% band {_pm(not_news.beta.ci_low, 2)}% "
                         f"to {_pm(not_news.beta.ci_high, 2)}%)")
    lines.append(
        f"Main weakness 3, power and data quality: {m.n} events leave wide bands (effects below about "
        f"{pw.mde_pct_per_10_mcmd:.1f}% per 10 mcm/d usually go unseen), and {data_quality}."
    )
    return lines


def finding_lines(file: EventStudyFile) -> list[str]:
    """What the result does and does not show (result_lines), then the three main weaknesses (weakness_lines): eight
    lines for the methods page. Historical averages only: no line says what the price "will" do."""
    return [*result_lines(file), *weakness_lines(file)]


def result_lines(file: EventStudyFile) -> list[str]:
    """What the result does and does not show, in five plain lines with their numbers (from the file itself, so the
    words and the numbers agree)."""
    m, pw, perm, pl, c = file.main, file.power, file.permutation, file.placebo, file.calculator
    b, g = m.beta, m.gamma
    verdict = "a clear effect" if m.significant else "no clear effect"
    return [
        f"Shows: over {m.n} unplanned outages ({file.sample.first_day0.year}–{file.sample.last_day0.year}), the TTF "
        f"front-month moved on average {_pm(b.estimate, 2)}% per 10 mcm/d lost by the first close after the news "
        f"(95% band {_pm(b.ci_low, 2)}% to {_pm(b.ci_high, 2)}%): {verdict}.",
        f"Does not show that outages have no effect: this sample finds an effect only if it is about "
        f"{pw.mde_pct_per_10_mcmd:.1f}% per 10 mcm/d or more (80% of the time).",
        f"Cannot say whether tight storage changes the reaction: γ = {_pm(g.estimate, 3)} per percentage point of "
        f"storage gap (95% band {_pm(g.ci_low, 3)} to {_pm(g.ci_high, 3)}).",
        f"Checks: random dates give a β at least this far from 0 in {perm.p_two_sided * 100:.0f}% of "
        f"{perm.n_draws:,} draws; planned maintenance announced a week ahead gives β = {_pm(pl.beta.estimate, 2)}% "
        f"(95% band {_pm(pl.beta.ci_low, 2)}% to {_pm(pl.beta.ci_high, 2)}%).",
        f"Not a forecast: a historical average. Outages outside {c.lost_range_mcmd[0]:g}–{c.lost_range_mcmd[1]:g} "
        f"mcm/d or storage gaps outside {_pm(c.gap_range_pp[0], 1)} to {_pm(c.gap_range_pp[1], 1)} pp are "
        f"extrapolations.",
    ]


def build_file(res: Results, generated_at: datetime) -> EventStudyFile:
    """Results -> event_study.json's contract (validated by pydantic on construction)."""
    main = res.main[0]
    lo_mcmd = main.lost_range[0] * LOST_UNIT_MCMD
    hi_mcmd = main.lost_range[1] * LOST_UNIT_MCMD
    horizons = [estimate(f, f"main-h{f.h}") for f in res.main]
    draws = np.array(res.permutation.betas)
    # Built in two steps: the findings are written from the validated numbers, so they are added afterwards.
    placeholder = ["(set below)"] * 3
    file = EventStudyFile(
        generated_at=generated_at,
        as_of=datetime.combine(res.last_close_day, datetime.min.time(), tzinfo=UTC),
        frozen_on=FROZEN_ON,
        frozen_commit=FROZEN_COMMIT,
        spec=spec_lines(),
        findings=placeholder,
        sample=EventStudySample(
            first_day0=res.first_day0, last_day0=res.last_day0, n_events=res.n_main_events,
            threshold_mcmd=ev.MAIN_THRESHOLD_MCMD, overlap_window_days=ev.OVERLAP_WINDOW_DAYS,
            cutoff=f"{market.SETTLEMENT_WINDOW_START:%H:%M} {market.SETTLEMENT_TZ.key}",
            counts=[CountStep(step=step.strip(), n=n) for step, n in res.counts if not step.startswith("  left")],
        ),
        main=horizons[0],
        horizons=horizons,
        calculator=Calculator(
            alpha=_r(main.params["const"]), beta=horizons[0].beta.estimate, gamma=horizons[0].gamma.estimate,
            cov=[[_r(v, 10) for v in row] for row in main.cov], df_resid=main.df_resid,
            t_critical=_r(stats.t.ppf(1 - ALPHA / 2, main.df_resid)), lost_unit_mcmd=LOST_UNIT_MCMD,
            lost_range_mcmd=(_r(lo_mcmd, 3), _r(hi_mcmd, 3)), gap_range_pp=(_r(main.gap_range[0], 3), _r(main.gap_range[1], 3)),
            median_lost_mcmd=_r(res.median_lost_mcmd, 3), today_gap_pp=_r(res.today_gap, 3),
            today_gap_day=res.today_gap_day,
        ),
        event_time=[curve_model(res.curve_main, "main"), curve_model(res.curve_placebo, "placebo")],
        robustness=[estimate(f) for f in res.robustness],
        placebo=estimate(res.placebo, "placebo-planned"),
        permutation=PermutationResult(
            n_draws=res.permutation.n_draws, beta_real=_r(res.permutation.beta_real),
            p_two_sided=_r(res.permutation.p_two_sided), percentile=_r(res.permutation.percentile, 2),
            draws_low=_r(np.percentile(draws, 2.5)), draws_high=_r(np.percentile(draws, 97.5)),
            n_days_pool=res.permutation.n_days_pool, mean_n=_r(res.permutation.mean_n, 2),
        ),
        power=PowerResult(
            mde_pct_per_10_mcmd=_r(res.power.mde_from_se), mde_analytic=_r(res.power.mde_analytic),
            sigma_daily_pct=_r(res.power.sigma_daily_pct), sd_lost=_r(res.power.sd_lost), n=res.power.n,
        ),
        post_hoc=[estimate(f, f"post-hoc-{i + 1}") for i, f in enumerate(res.post_hoc)],
        events=res.events,
    )
    return EventStudyFile.model_validate({**file.model_dump(), "findings": finding_lines(file)})
