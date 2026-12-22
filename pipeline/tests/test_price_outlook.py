"""Tests for the price outlook (pipeline/analysis/price_outlook.py, price_outlook.json; docs/analysis.md, frozen spec).

Synthetic prices and storage only, except two stated read-only checks of committed data: the trading calendar against
the weekdays with no row in data/public/prices.json, and the committed price_outlook.json against its model.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

import pipeline.run as run
from pipeline.analysis import price_outlook as po
from pipeline.models import (
    ChallengerRow,
    MetaFile,
    OutlookChallenger,
    PriceOutlookFile,
    PricePoint,
    PricesFile,
    StorageCoefficients,
    StorageFile,
    StoragePoint,
    challenger_passes,
)
from pipeline.sources import prices as price_source
from pipeline.tests.conftest import DAILY_STEP_NAMES
from pipeline.transform import publish

REPO_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------------------------------
# Synthetic inputs
# ---------------------------------------------------------------------------------------------------


def trading_days(start: date, end: date) -> list[date]:
    return [start] + po.trading_days_after(start, end) if po.is_trading_day(start) else po.trading_days_after(start, end)


def synthetic_prices(start: date = date(2021, 1, 4), end: date = date(2026, 12, 18), vol: float = 0.03,
                     seed: int = 7, roll_step: float = 0.08) -> PricesFile:
    """A Gaussian random walk on Yahoo's calendar with roll days by the pipeline's own rule and a step at each roll.

    The step stands in for the next contract's different seasonal level: a return across a roll would see it.
    """
    days = trading_days(start, end)
    rolls = price_source.roll_days(days)
    rng = np.random.default_rng(seed)
    log_p, closes = math.log(40.0), []
    for i, d in enumerate(days):
        if i > 0:
            log_p += rng.normal(0, vol) + (roll_step * (1 if d.month in (10, 11, 12) else -1) if d in rolls else 0.0)
        closes.append(round(math.exp(log_p), 3))
    return PricesFile(
        generated_at=NOW, as_of=datetime.combine(days[-1], datetime.min.time(), tzinfo=UTC),
        source="Yahoo Finance TTF=F", label=price_source.LABEL, unit="EUR/MWh",
        series=[PricePoint(date=d, close=c, is_roll_day=d in rolls) for d, c in zip(days, closes, strict=True)],
    )


def synthetic_storage(last: date = date(2026, 12, 19), seed: int = 3) -> tuple[pd.DataFrame, StorageFile]:
    """A seasonal EU % full from 2016 with noise: the history CSV to 2026-12-08, storage.json from 2025."""
    rng = np.random.default_rng(seed)
    days = pd.date_range("2016-01-01", last, freq="D").date
    pct = [55 + 30 * math.sin(2 * math.pi * (d.timetuple().tm_yday - 120) / 365) + rng.normal(0, 3) for d in days]
    history = pd.DataFrame({"gas_day": days, "status": "C", "full_pct": np.round(pct, 2),
                            "gas_in_storage_twh": 0.0, "working_gas_volume_twh": 1100.0})
    cut = date(2026, 12, 8)
    full = dict(zip(days, np.round(pct, 2), strict=True))
    from pipeline.transform import storage

    window = [d for d in days if d >= date(2025, 1, 1)]
    bands = storage.five_year_bands(full, window)
    points = [StoragePoint(date=d, eu_twh=1.0, eu_pct=max(0.0, full[d]), avg5y_pct=bands[d].avg, min5y_pct=bands[d].min,
                           max5y_pct=bands[d].max, status="C") for d in window]
    storage_file = StorageFile(generated_at=NOW, as_of=NOW, source="GIE AGSI+", series=points, by_country=[])
    return history[history["gas_day"] <= cut].reset_index(drop=True), storage_file


@pytest.fixture(scope="module")
def prices() -> PricesFile:
    return synthetic_prices()


@pytest.fixture(scope="module")
def built(prices: PricesFile) -> PriceOutlookFile:
    history, storage_file = synthetic_storage()
    return po.build_file(prices, history, storage_file, NOW)


# ---------------------------------------------------------------------------------------------------
# Contracts and returns
# ---------------------------------------------------------------------------------------------------


def test_no_return_crosses_a_roll_day(prices: PricesFile) -> None:
    frame = po.prepare(prices)
    assert frame.loc[frame["is_roll_day"], "ret"].isna().all()
    assert frame["ret"].iloc[1:][~frame["is_roll_day"].iloc[1:]].notna().all()
    outs = po.outcomes(frame)
    rolls = frame["is_roll_day"].to_numpy()
    for pos, end in zip(outs["pos"], outs["outcome_pos"], strict=True):
        assert not rolls[pos + 1:end + 1].any()
        assert frame["contract"].iloc[pos] == frame["contract"].iloc[end]


def test_horizons_stop_at_the_contracts_last_trading_day(prices: PricesFile) -> None:
    frame = po.prepare(prices)
    outs = po.outcomes(frame)
    expiry = outs[outs["horizon"] == "expiry"]
    ends = frame["last_pos"].to_numpy()[expiry["pos"]]
    capped = expiry["h"] == po.H_CAP
    assert (expiry["outcome_pos"][~capped] == ends[~capped]).all()
    assert (expiry["h"] <= po.H_CAP).all() and (expiry["h"] >= 1).all()
    live = frame["contract"].iloc[-1]
    assert not (frame["contract"].to_numpy()[expiry["pos"]] == live).any()  # its end is not observed yet
    week = outs[outs["horizon"] == "5d"]
    assert (week["outcome_pos"] - week["pos"] == 5).all()


def test_delivery_month_is_two_months_after_the_previous_contracts_last_day() -> None:
    # The 2024-04-02 roll: Good Friday and Easter Monday have no Yahoo row, so the roll falls in the delivery month.
    days = [d for d in trading_days(date(2024, 2, 1), date(2024, 5, 10)) if d != date(2024, 4, 1)]  # as Yahoo's rows
    rolls = price_source.roll_days(days)
    assert date(2024, 4, 2) in rolls
    file = PricesFile(generated_at=NOW, as_of=datetime.combine(days[-1], datetime.min.time(), tzinfo=UTC),
                      source="Yahoo Finance TTF=F", label="x", unit="EUR/MWh",
                      series=[PricePoint(date=d, close=50.0, is_roll_day=d in rolls) for d in days])
    frame = po.prepare(file).set_index("date")
    assert frame.loc[date(2024, 4, 2), "delivery_month"] == date(2024, 5, 1)
    assert frame.loc[date(2024, 3, 28), "delivery_month"] == date(2024, 4, 1)
    assert frame.loc[date(2024, 2, 1), "delivery_month"] == date(2024, 3, 1)  # the first contract: own end + 1


def test_ewma_recursion_and_start() -> None:
    r = pd.Series([0.01] * 19 + [0.03, np.nan, 0.02])
    var = po.ewma_variance(r)
    assert var.iloc[:19].isna().all()
    start = (19 * 0.01**2 + 0.03**2) / 20
    assert var.iloc[19] == pytest.approx(start)
    assert var.iloc[20] == pytest.approx(start)  # a roll day carries the variance over
    assert var.iloc[21] == pytest.approx(0.94 * start + 0.06 * 0.02**2)


def test_calendar_matches_the_weekdays_yahoo_has_no_row_for() -> None:
    """Read-only check of committed data: the holiday rule against prices.json's missing weekdays since 2021."""
    series = json.loads((REPO_ROOT / "data" / "public" / "prices.json").read_text(encoding="utf-8"))["series"]
    rows = {date.fromisoformat(p["date"]) for p in series}
    first, last = min(rows), max(rows)
    weekdays = {d.date() for d in pd.bdate_range(first, last)}
    missing = weekdays - rows
    rule = {d for d in po.holidays(first, last) if d.weekday() < 5}
    # Seen in Phase 4.7, not modelled: Yahoo skipped Easter Monday 2024, which no US exchange closes for, and has rows
    # on two US holidays (Thanksgiving 2023, 4 July 2025). Only target dates after the last close use the rule.
    assert missing - rule == {date(2024, 4, 1)}
    assert rule - missing == {date(2023, 11, 23), date(2025, 7, 4)}


def test_trading_days_after_skip_weekends_and_christmas() -> None:
    assert po.trading_days_after(date(2026, 12, 18), date(2026, 12, 30)) == [
        date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24),
        date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30)]
    assert po.last_trading_day_on_or_before(date(2027, 1, 1)) == date(2026, 12, 31)


# ---------------------------------------------------------------------------------------------------
# No lookahead
# ---------------------------------------------------------------------------------------------------


def test_perturbing_later_prices_changes_no_earlier_forecast(prices: PricesFile) -> None:
    history, storage_file = synthetic_storage()
    cut = 1100  # a row in 2025
    rng = np.random.default_rng(11)
    shaken = PricesFile(**{**prices.model_dump(), "series": [
        p if i <= cut else PricePoint(date=p.date, close=round(p.close * float(np.exp(rng.normal(0, 0.2))), 3),
                                      is_roll_day=p.is_roll_day)
        for i, p in enumerate(prices.series)]})
    gaps = po.storage_gaps(history, storage_file, first=date(2020, 11, 1))
    results = []
    for file in (prices, shaken):
        frame = po.prepare(file)
        ranges = po.origin_ranges(frame)
        forecasts = po.challenger_forecasts(frame, po.outcomes(frame), gaps)
        results.append((ranges, forecasts))
    (r0, f0), (r1, f1) = results
    pd.testing.assert_frame_equal(r0.iloc[:cut + 1], r1.iloc[:cut + 1])
    assert not r0.iloc[cut + 50:].equals(r1.iloc[cut + 50:])  # the perturbation did reach the later rows
    early0, early1 = f0[f0["pos"] <= cut], f1[f1["pos"] <= cut]
    assert len(early0) > 500
    np.testing.assert_allclose(early0["forecast"].to_numpy(), early1["forecast"].to_numpy(), rtol=0, atol=1e-12)


# ---------------------------------------------------------------------------------------------------
# Coverage and tests
# ---------------------------------------------------------------------------------------------------


def test_coverage_on_a_random_walk_is_near_nominal() -> None:
    """A Gaussian random walk over 19 years (about 230 contracts): coverage close to the nominal level.

    EWMA estimation noise makes a random walk's ranges a little too narrow (about 1 point at 80 and 95% over 8 seeds of
    the 6-year series). To-expiry windows in one contract all end on the same day, so the contracts, not the days,
    carry its coverage: hence the long series and the wider tolerance there.
    """
    prices = synthetic_prices(start=date(2008, 1, 2), seed=21)
    frame = po.prepare(prices)
    records = po.backtest_records(frame, po.origin_ranges(frame), po.outcomes(frame), start=date(2009, 1, 2))
    table = {(r.horizon, r.level): r for r in po.backtest_table(records)}
    for (horizon, level), row in table.items():
        assert row.n > 3000
        tolerance = 0.03 if horizon == "5d" else 0.05
        assert abs(row.coverage - level / 100) < tolerance, (horizon, level, row.coverage)
    week = table[("5d", 80)]
    # Non-overlapping: about every fifth trading day (a little more often, since the last 5 days of a contract have
    # no 5-day window and the walk jumps to the next contract's first day).
    assert week.n / 5 < week.n_test < week.n / 4
    assert table[("expiry", 80)].n_test == pytest.approx(len(set(frame["contract"])) - 13, abs=3)  # one per contract


def test_non_overlapping_takes_an_origin_only_after_the_last_outcome() -> None:
    records = pd.DataFrame({"pos": [0, 1, 4, 5, 6, 9, 10], "outcome_pos": [5, 6, 9, 10, 11, 14, 15]})
    assert po.non_overlapping(records)["pos"].tolist() == [0, 5, 10]


def test_kupiec_known_values() -> None:
    lr, p = po.kupiec(100, 20, 80)  # exactly nominal
    assert lr == pytest.approx(0.0) and p == pytest.approx(1.0)
    lr, p = po.kupiec(250, 75, 80)  # 30% misses against 20%
    expected = -2 * (175 * math.log(0.8) + 75 * math.log(0.2) - 175 * math.log(0.7) - 75 * math.log(0.3))
    assert lr == pytest.approx(expected) and p < 0.001
    assert po.kupiec(50, 0, 95)[0] == pytest.approx(-2 * 50 * math.log(0.95))  # no miss: 0 log 0 = 0


def test_diebold_mariano_sign_and_lag() -> None:
    rng = np.random.default_rng(5)
    d = rng.normal(-1.0, 1.0, 400)
    stat, p = po.diebold_mariano(d, 0)
    assert stat < 0 and p < 1e-6
    assert stat == pytest.approx(d.mean() / (d.std(ddof=0) / math.sqrt(400)))
    noise = rng.normal(0, 1, 400)
    assert po.diebold_mariano(noise, 4)[1] > 0.01


def _row(horizon: str, lower: bool, p: float) -> ChallengerRow:
    mse_rw = 10.0
    mse_ch = 9.0 if lower else 11.0
    return ChallengerRow(horizon=horizon, n=100, first_origin=date(2023, 1, 3), last_origin=date(2026, 11, 1),
                         mse_challenger=mse_ch, mse_random_walk=mse_rw, ratio=mse_ch / mse_rw,
                         dm_stat=-2.0 if lower else 2.0, dm_p=p, nw_lag=4, lower_loss=lower, dm_rejects=p < 0.05,
                         last_fit=StorageCoefficients(gap=0.0, gap_change_20d=0.0, n=100))


@pytest.mark.parametrize(("lower", "p", "shown"), [
    ((True, True), (0.03, 0.40), True),  # lower at both, DM rejects at one
    ((True, True), (0.20, 0.40), False),  # lower at both, no rejection
    ((True, False), (0.01, 0.01), False),  # rejects, but worse at one horizon
    ((False, False), (0.50, 0.50), False),
])
def test_the_rules_verdict_follows_the_numbers(lower: tuple[bool, bool], p: tuple[float, float], shown: bool) -> None:
    rows = [_row("5d", lower[0], p[0]), _row("expiry", lower[1], p[1])]
    assert challenger_passes(rows) is shown
    forecasts = [{"horizon": "5d", "log_return_pct": 0.5, "price": 70.0}] if shown else None
    OutlookChallenger(rule="r", rows=rows, shown=shown, verdict="v", forecasts=forecasts)
    with pytest.raises(ValidationError):
        OutlookChallenger(rule="r", rows=rows, shown=not shown, verdict="v",
                          forecasts=None if shown else [{"horizon": "5d", "log_return_pct": 0.5, "price": 70.0}])


# ---------------------------------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------------------------------


def test_the_file_matches_its_model(built: PriceOutlookFile) -> None:
    again = PriceOutlookFile.model_validate_json(built.model_dump_json())
    assert again == built
    assert built.title == "Price outlook: a range, not a prediction or advice"
    assert built.forward_curve is None and built.forward_curve_reason
    assert built.frozen_spec_commit == po.FROZEN_SPEC_COMMIT
    assert built.close_date == date(2026, 12, 18)
    # The synthetic series ends on the real calendar: the January 2027 contract, 7 trading days left on 18 December.
    assert built.contract.delivery_month == "2027-01" and built.contract.label == "January 2027"
    assert built.contract.expected_last_trading_day == date(2026, 12, 30)
    assert built.contract.trading_days_left == 7
    week, expiry = built.horizons
    assert (week.h, week.target_date) == (5, date(2026, 12, 28))
    assert (expiry.h, expiry.target_date) == (7, date(2026, 12, 30))
    assert [p.h for p in built.fan] == list(range(1, 8))
    for band in expiry.bands:
        assert band.low < built.close < band.high
    assert built.challenger.shown == challenger_passes(built.challenger.rows)


def test_few_days_left_give_no_5_day_range_and_none_on_the_last_day() -> None:
    history, storage_file = synthetic_storage()
    for last, left in ((date(2026, 12, 24), 3), (date(2026, 12, 30), 0)):
        content = po.build_file(synthetic_prices(end=last), history, storage_file, NOW)
        week, expiry = content.horizons
        assert content.contract.trading_days_left == left
        assert week.h is None and "fewer than 5" in week.unavailable_reason
        if left == 0:
            assert expiry.h is None and content.fan == []
        else:
            assert expiry.h == left and len(content.fan) == left


def test_a_contract_past_its_expected_end_fails_loudly(prices: PricesFile) -> None:
    history, storage_file = synthetic_storage()
    series = [PricePoint(date=p.date, close=p.close, is_roll_day=False if p.date >= date(2026, 11, 1) else p.is_roll_day)
              for p in prices.series]  # the 2026-11-30 roll removed: the December contract would still trade
    broken = PricesFile(**{**prices.model_dump(), "series": series})
    with pytest.raises(po.PriceOutlookError, match="should have stopped trading"):
        po.build_file(broken, history, storage_file, NOW)


def test_forecast_language_is_rejected(built: PriceOutlookFile) -> None:
    data = json.loads(built.model_dump_json())
    data["not_claimed"][0] = "The price will stay in this range."
    with pytest.raises(ValidationError, match="will"):
        PriceOutlookFile.model_validate(data)


def test_committed_file_matches_the_model() -> None:
    """Read-only: the committed price_outlook.json (if the job has written one) still parses."""
    path = REPO_ROOT / "data" / "public" / "price_outlook.json"
    if not path.exists():
        pytest.skip("no committed price_outlook.json yet")
    content = PriceOutlookFile.model_validate_json(path.read_text(encoding="utf-8"))
    assert content.frozen_spec_commit == po.FROZEN_SPEC_COMMIT


def test_publish_writes_the_file_and_its_meta_entry(built: PriceOutlookFile, tmp_path: Path) -> None:
    result = publish.publish_price_outlook(built, tmp_path)
    assert result.data_written and result.meta_written
    meta = MetaFile.model_validate_json((tmp_path / "meta.json").read_text(encoding="utf-8"))
    entry = meta.datasets["price_outlook"]
    assert entry.as_of == built.as_of and "GIE" in (entry.credit or "") and "unofficial" in (entry.credit or "")
    assert not publish.publish_price_outlook(built, tmp_path).data_written  # unchanged: not rewritten


def test_failing_build_leaves_the_old_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                           built: PriceOutlookFile) -> None:
    publish.publish_price_outlook(built, tmp_path)
    before = (tmp_path / "price_outlook.json").read_bytes()
    monkeypatch.setattr(publish, "PUBLIC_DIR", tmp_path)

    def broken(*args: object, **kwargs: object) -> None:
        raise po.PriceOutlookError("broken input")

    monkeypatch.setattr(po, "build_file", broken)
    with pytest.raises(po.PriceOutlookError):
        run.run_price_outlook()
    assert (tmp_path / "price_outlook.json").read_bytes() == before


def test_price_outlook_is_the_daily_jobs_last_step() -> None:
    assert DAILY_STEP_NAMES[-1] == "price_outlook"  # as run.py defines them (conftest removes it for other tests)
    assert DAILY_STEP_NAMES.index("prices") < DAILY_STEP_NAMES.index("price_outlook")
    assert "price_outlook" in run.JOBS


def test_hit_rule_matches_bounds_in_price_space(prices: PricesFile) -> None:
    """A hit in log space is a hit in EUR/MWh: close x exp(bounds) brackets the outcome's close."""
    frame = po.prepare(prices)
    records = po.backtest_records(frame, po.origin_ranges(frame), po.outcomes(frame))
    closes = frame["close"].to_numpy()
    sample = records.iloc[::97]
    for _, r in sample.iterrows():
        inside = closes[r["pos"]] * math.exp(r["lo80"]) <= closes[r["outcome_pos"]] <= closes[r["pos"]] * math.exp(r["hi80"])
        assert inside == bool(r["hit80"])


def test_storage_gaps_join_history_and_storage_json() -> None:
    history, storage_file = synthetic_storage()
    gaps = po.storage_gaps(history, storage_file, first=date(2026, 11, 1))
    assert date(2026, 12, 8) in gaps and date(2026, 12, 15) in gaps  # CSV day, then a storage.json day
    point = next(p for p in storage_file.series if p.date == date(2026, 12, 15))
    assert gaps[date(2026, 12, 15)] == round(point.eu_pct - point.avg5y_pct, 2)
    x = po.regressors(date(2026, 12, 17), date(2027, 1, 1), gaps)
    assert x is not None and x[1] == gaps[date(2026, 12, 15)]  # the gap known at the close: t - 2
    assert x[2] == pytest.approx(gaps[date(2026, 12, 15)] - gaps[date(2026, 11, 25)])
    assert x[3:].sum() == 0  # January: the base month
    assert po.regressors(date(2026, 12, 17) + timedelta(days=30), date(2027, 1, 1), gaps) is None
