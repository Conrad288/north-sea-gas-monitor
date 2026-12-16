"""Phase 3c: the estimation recovers a known beta on synthetic data, and each building block does what the frozen
specification (docs/analysis.md) says."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from pipeline.analysis import event_study as es
from pipeline.analysis import events as ev
from pipeline.analysis import market, storage_gap
from pipeline.models import Coefficient, EventStudyFile, EventTimeCurve, MetaFile
from pipeline.sources import controls
from pipeline.transform import publish

TRUE_ALPHA, TRUE_BETA, TRUE_GAMMA = 0.3, 0.8, -0.02  # % ; % per 10 mcm/d ; % per (10 mcm/d x pp)


def synthetic_frame(n: int = 400, seed: int = 1) -> pd.DataFrame:
    """A design frame drawn from the model itself, with controls that matter and noise of 1%."""
    rng = np.random.default_rng(seed)
    lost = rng.uniform(1.0, 8.0, n)
    gap = rng.uniform(-20.0, 20.0, n)
    brent = rng.normal(0.0, 2.0, n)
    eua = rng.normal(0.0, 2.0, n)
    r = TRUE_ALPHA + TRUE_BETA * lost + TRUE_GAMMA * lost * gap + 0.3 * brent + 0.1 * eua + rng.normal(0.0, 1.0, n)
    return pd.DataFrame({"r": r, "lost": lost, "gap": gap, "brent": brent, "eua": eua,
                         "month": rng.integers(1, 13, n), "weekday": rng.integers(0, 5, n), "cluster": 0,
                         "event_id": [f"e{i}" for i in range(n)], "day0": date(2024, 1, 1)})


def synthetic_market(n_days: int = 900, n_events: int = 110, seed: int = 7) -> tuple[es.Market, pd.DataFrame]:
    """A price series whose day-0 returns follow the model: the whole path from events to beta is tested.

    Events are at least 7 trading days apart (no overlaps); every day 0 return is alpha + beta L + gamma L G plus
    0.2% noise; other days move by 1.5% noise; controls are independent random walks; no roll days.
    """
    rng = np.random.default_rng(seed)
    days = [d.date() for d in pd.bdate_range("2022-01-03", periods=n_days)]
    daily = rng.normal(0.0, 1.5, n_days)
    positions = np.arange(10, n_days - 10, 7)[:n_events]
    lost = rng.uniform(1.0, 6.0, len(positions))
    gap_by_gas_day = {storage_gap.event_gap_day(d): float(g) for d, g in zip(days, rng.uniform(-15, 15, n_days),
                                                                               strict=True)}
    gaps = np.array([gap_by_gas_day[storage_gap.event_gap_day(days[i])] for i in positions])
    daily[positions] = TRUE_ALPHA + TRUE_BETA * lost + TRUE_GAMMA * lost * gaps + rng.normal(0.0, 0.2, len(positions))
    closes = 40.0 * np.exp(np.cumsum(daily) / 100.0)
    index = pd.DatetimeIndex(pd.to_datetime(days))
    ctrl = {name: pd.Series(80.0 * np.exp(np.cumsum(rng.normal(0, 1.0, n_days)) / 100.0), index=index)
            for name in ("brent", "eua")}
    mkt = es.Market(days=days, closes=closes, rolls=np.zeros(n_days, bool), controls=ctrl, storage_gap=gap_by_gas_day)
    sample = pd.DataFrame({"event_id": [f"s{i}" for i in range(len(positions))], "_day0_index": positions,
                           "day0": [days[i] for i in positions], "first_volume_mcmd": lost * es.LOST_UNIT_MCMD,
                           "asset_name": "Troll", "topology_id": "troll",
                           "expected_duration_days": [1.5 if i % 3 else math.nan for i in range(len(positions))]})
    return mkt, sample


# ---------------------------------------------------------------------------------------------------
# beta recovery
# ---------------------------------------------------------------------------------------------------


def test_fit_recovers_known_beta_and_gamma() -> None:
    d = es.Design(frame=synthetic_frame(), n_events=400, dropped_roll=0, dropped_controls=0, dropped_other=0)
    f = es.fit(d, "synthetic", 1)
    assert f.ci["lost"][0] < TRUE_BETA < f.ci["lost"][1]
    assert f.ci["lost_x_gap"][0] < TRUE_GAMMA < f.ci["lost_x_gap"][1]
    assert abs(f.beta - TRUE_BETA) < 0.1 and abs(f.gamma - TRUE_GAMMA) < 0.01
    assert f.cov_type == "HC3" and f.n == 400 and f.beta_significant


def test_whole_path_from_prices_recovers_known_beta() -> None:
    mkt, sample = synthetic_market()
    d = es.design(sample, mkt, 1)
    assert d.dropped_roll == d.dropped_controls == d.dropped_other == 0
    np.testing.assert_allclose(d.frame["lost"], sample["first_volume_mcmd"] / 10.0)
    f = es.fit(d, "synthetic market", 1)
    assert f.ci["lost"][0] < TRUE_BETA < f.ci["lost"][1]
    assert f.ci["lost_x_gap"][0] < TRUE_GAMMA < f.ci["lost_x_gap"][1]
    assert abs(f.beta - TRUE_BETA) < 0.05


def test_null_effect_is_not_significant_most_of_the_time() -> None:
    # With beta = gamma = 0 the 95% interval should cover 0 in roughly 95% of samples (here: at least 85 of 100).
    covered = 0
    for seed in range(100):
        frame = synthetic_frame(n=120, seed=seed)
        frame["r"] = np.random.default_rng(seed + 1000).normal(0.0, 1.0, len(frame))
        f = es.fit(es.Design(frame, len(frame), 0, 0, 0), "null", 1)
        covered += not f.beta_significant
    assert covered >= 85


# ---------------------------------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------------------------------


def test_regressors_centre_controls_and_drop_constant_columns() -> None:
    frame = synthetic_frame(n=50)
    frame["weekday"] = 2  # one weekday only: no weekday dummy can vary
    X = es.regressors(frame)
    assert list(X.columns[:3]) == ["const", "lost", "lost_x_gap"]
    assert not any(c.startswith("wd_") for c in X.columns)
    controls_block = X.drop(columns=["const", "lost", "lost_x_gap"])
    np.testing.assert_allclose(controls_block.mean(), 0.0, atol=1e-12)
    assert "gap" in es.regressors(frame, gap_main_effect=True).columns
    assert list(es.regressors(frame, controls=False).columns) == ["const", "lost", "lost_x_gap"]


def test_fitted_move_and_its_band() -> None:
    f = es.fit(es.Design(synthetic_frame(), 400, 0, 0, 0), "synthetic", 1)
    mean, lo, hi = es.fitted_move(f, lost=3.0, gap=-10.0)
    assert mean == pytest.approx(f.params["const"] + 3.0 * f.beta - 30.0 * f.gamma)
    assert lo < mean < hi
    mean0, lo0, hi0 = es.fitted_move(f, lost=0.0, gap=5.0)
    assert mean0 == pytest.approx(f.params["const"])
    assert (hi0 - lo0) / 2 == pytest.approx(f.se["const"] * 1.966, rel=0.01)  # t(0.975, ~380 df)


def test_design_drops_roll_windows_and_missing_controls_and_counts_them() -> None:
    mkt, sample = synthetic_market(n_events=20)
    mkt.rolls[sample["_day0_index"].iloc[0]] = True  # a roll on day 0: the h=1 window compares two contracts
    i = int(sample["_day0_index"].iloc[1])
    mkt.controls["eua"] = mkt.controls["eua"].drop(pd.Timestamp(mkt.days[i]))  # no new EUA close on day 0
    d = es.design(sample, mkt, 1)
    assert (d.n_events, d.dropped_roll, d.dropped_controls, len(d.frame)) == (20, 1, 1, 18)


def test_cumulate_walks_back_from_day_minus_one() -> None:
    days = es.EVENT_TIME_DAYS
    path = es.cumulate(np.ones(len(days)))
    assert dict(zip(days, path, strict=True)) == {k: (k + 1.0 if k >= 0 else float(k + 1)) for k in days}
    m = np.zeros(len(days))
    m[days.index(0)] = 2.0
    m[days.index(-1)] = 0.5
    path = dict(zip(days, es.cumulate(m), strict=True))
    assert path[-1] == 0.0 and path[-2] == -0.5 and path[-5] == -0.5 and path[0] == 2.0 and path[10] == 2.0
    stacked = es.cumulate(np.vstack([np.ones(len(days)), m]))  # bootstrap draws are cumulated row by row
    assert stacked.shape == (2, len(days)) and stacked[1, days.index(0)] == 2.0


def test_event_time_curve_shows_the_day0_jump() -> None:
    mkt, sample = synthetic_market()
    curve = es.event_time_curve(list(sample["_day0_index"]), mkt, "synthetic", n_boot=300)
    at = dict(zip(curve.days, curve.mean, strict=True))
    assert at[-1] == 0.0
    assert at[0] > 2.0  # mean Lost 3.5 x 0.8 + 0.3 ~ 3%
    low = dict(zip(curve.days, curve.lower, strict=True))
    assert low[0] > 0.0
    assert curve.n_events == len(sample) and max(curve.n_per_day) == len(sample)


def test_same_day_aggregation_sums_volumes_then_applies_overlap() -> None:
    pool = pd.DataFrame({
        "event_id": ["a", "b", "c", "d"], "_day0_index": [10, 10, 12, 20], "first_volume_mcmd": [12.0, 30.0, 50.0, 11.0],
        "day0": [date(2024, 1, 10), date(2024, 1, 10), date(2024, 1, 12), date(2024, 1, 24)],
        "first_published_at": pd.to_datetime(["2024-01-10T08:00Z", "2024-01-10T09:00Z", "2024-01-12T08:00Z",
                                              "2024-01-24T08:00Z"]),
    })
    out = es.same_day_aggregate(pool)
    assert list(out["event_id"]) == ["a;b", "d"]  # day 12 is within 5 trading days of day 10
    assert list(out["first_volume_mcmd"]) == [42.0, 11.0]


def test_winsorised_clips_at_the_1st_and_99th_percentiles() -> None:
    frame = synthetic_frame(n=200)
    frame.loc[0, "r"] = 1e3
    d = es.winsorised(es.Design(frame, 200, 0, 0, 0))
    assert d.frame["r"].max() == pytest.approx(np.percentile(frame["r"], 99))
    assert frame.loc[0, "r"] == 1e3  # the input is not changed


def test_ols_beta_equals_the_fitted_beta() -> None:
    frame = synthetic_frame(n=150)
    f = es.fit(es.Design(frame, 150, 0, 0, 0), "x", 1)
    assert es.ols_beta(frame) == pytest.approx(f.beta)


def test_permutation_finds_a_real_effect_and_power_formula() -> None:
    mkt, sample = synthetic_market()
    d = es.design(sample, mkt, 1)
    f = es.fit(d, "synthetic", 1)
    perm = es.permutation_test(sample, f, d, mkt, n_draws=200)
    assert perm.beta_real == f.beta
    assert perm.p_two_sided < 0.01 and perm.percentile > 99.0
    assert len(perm.betas) == 200 and perm.n_days_pool > len(sample)
    pw = es.power(f, d, mkt, sample)
    assert pw.mde_from_se == pytest.approx(2.8016 * f.se["lost"], rel=1e-3)
    assert pw.n == len(d.frame) and pw.mde_analytic > 0


# ---------------------------------------------------------------------------------------------------
# Controls (parser) and the committed data
# ---------------------------------------------------------------------------------------------------


def test_controls_parser_drops_empty_rows_and_rejects_bad_ones() -> None:
    csv = "Date,Adj Close,Close,High,Low,Open,Volume\n2024-01-03,1,80.5,1,1,1,10\n2024-01-02,1,80.0,1,1,1,10\n" \
          "2024-01-04,1,,1,1,1,0\n"
    series = controls.parse(csv, "BZ=F")
    assert list(series.index.strftime("%Y-%m-%d")) == ["2024-01-02", "2024-01-03"]  # sorted, empty row dropped
    assert market.asof_window_return(series, date(2024, 1, 2), date(2024, 1, 5)) == pytest.approx(math.log(80.5 / 80.0))
    with pytest.raises(controls.ControlsCheckError):
        controls.parse(csv.replace("80.5", "-1"), "BZ=F")
    with pytest.raises(controls.ControlsCheckError):
        controls.parse(csv.replace("2024-01-03", "2024-01-02"), "BZ=F")


def test_controls_cache_names() -> None:
    from pathlib import Path

    assert controls.cache_prefix("BZ=F") == "control_BZ_F_" and controls.cache_prefix("CO2.L") == "control_CO2_L_"
    assert controls.fetched_on(Path("control_CO2_L_20261210T005835Z.csv")) == date(2026, 12, 10)


def test_committed_events_give_the_frozen_main_sample() -> None:
    ttf = market.load_ttf()
    mkt = es.Market.from_frames(ttf, {}, storage_gap.load_history())
    table = es.load_events(mkt)
    sample = es.main_sample(table)  # raises if the rules no longer give events.csv's main sample
    assert len(sample) == int((table["excluded_reason"] == "").sum())
    assert es.threads_in(table) >= 2647
    placebo = es.planned_placebo_sample(table)
    assert (placebo["type"] == "planned").all() and (placebo["lead_time_days"] >= ev.PLACEBO_MIN_LEAD_DAYS).all()
    assert not ev.mark_overlaps(placebo["_day0_index"]).any()


# ---------------------------------------------------------------------------------------------------
# event_study.json: the contract, the builder and the publish step (Phase 3d)
# ---------------------------------------------------------------------------------------------------

def synthetic_results() -> es.Results:
    """Results built from the synthetic market, small draws: enough to exercise build_file and the contract."""
    mkt, sample = synthetic_market()
    d = es.design(sample, mkt, 1)
    fits = [es.fit(es.design(sample, mkt, h), f"main specification, h = {h}", h) for h in (1, 3, 5)]
    curve = es.event_time_curve(list(sample["_day0_index"]), mkt, "synthetic", n_boot=100)
    duration = es.fit(d, "Lost x expected duration (10 mcm)", 1)
    return es.Results(
        main=fits, robustness=[fits[1], duration], placebo=es.fit(d, "placebo: planned", 1), curve_main=curve,
        curve_placebo=curve, permutation=es.permutation_test(sample, fits[0], d, mkt, n_draws=50),
        power=es.power(fits[0], d, mkt, sample), today_gap=-3.5, today_gap_day=date(2024, 6, 3),
        counts=[("UMM threads", 200), ("events (incident x type)", 150), ("excluded: planned", 40),
                ("  left after planned", 110), ("main sample", 110)],
        post_hoc=[es.fit(d, "post hoc: x", 1)], last_close_day=mkt.days[-1], first_day0=min(sample["day0"]),
        last_day0=max(sample["day0"]), n_main_events=len(sample), median_lost_mcmd=35.0,
        events=es.study_events(sample, mkt, d),
    )


def test_build_file_fills_the_contract() -> None:
    res = synthetic_results()
    out = es.build_file(res, datetime(2026, 12, 10, 2, 0, tzinfo=UTC))
    assert out.main == out.horizons[0] and [e.h for e in out.horizons] == [1, 3, 5]
    assert out.main.beta.estimate == pytest.approx(res.main[0].beta, abs=1e-6)
    assert out.calculator.beta == out.main.beta.estimate
    assert out.calculator.t_critical == pytest.approx(1.99, abs=0.03)
    assert out.as_of == datetime.combine(res.last_close_day, datetime.min.time(), tzinfo=UTC)
    assert [c.step for c in out.sample.counts] == ["UMM threads", "events (incident x type)", "excluded: planned",
                                                   "main sample"]  # the "left after" lines are for the log only
    assert out.robustness[1].units == "pct_per_10_mcm" and out.robustness[0].units == "pct_per_10_mcmd"
    assert out.post_hoc[0].id == "post-hoc-1" and out.placebo.id == "placebo-planned"
    assert out.frozen_commit == es.FROZEN_COMMIT
    # the fitted move the site computes from the calculator equals the module's
    c = out.calculator
    g = np.array([1.0, 3.0, 3.0 * -10.0])
    mean = c.alpha + c.beta * 3.0 + c.gamma * -30.0
    half = c.t_critical * math.sqrt(g @ np.array(c.cov) @ g)
    m, lo, hi = es.fitted_move(res.main[0], 3.0, -10.0)
    assert (mean, mean - half, mean + half) == pytest.approx((m, lo, hi), abs=1e-4)
    # the spec and findings lines: built from the constants and the file's own numbers, never "will"
    assert len(out.spec) == 6 and "17:05 Europe/Amsterdam" in out.spec[1] and "10 mcm/d" in out.spec[0]
    assert len(out.findings) == 8
    assert f"{out.main.beta.estimate:+.2f}% per 10 mcm/d".replace("-", "−") in out.findings[0]
    assert ("no clear effect" in out.findings[0]) == (not out.main.significant)
    assert f"{out.power.mde_pct_per_10_mcmd:.1f}%" in out.findings[1]
    # Phase 4a: the three main weaknesses follow the five result lines, in order, with the file's own numbers
    weaknesses = out.findings[5:]
    assert [line.split(",")[0] for line in weaknesses] == [f"Main weakness {i}" for i in (1, 2, 3)]
    assert "front-month" in weaknesses[0] and "day-ahead or within-day" in weaknesses[0]
    assert "nominations" in weaknesses[1] and "day 0 may be late" in weaknesses[1]
    assert f"{out.main.n} events" in weaknesses[2] and f"{out.power.mde_pct_per_10_mcmd:.1f}%" in weaknesses[2]


def test_contract_rejects_inconsistent_numbers() -> None:
    with pytest.raises(ValidationError):
        Coefficient(estimate=1.0, se=0.1, ci_low=1.2, ci_high=2.0, p=0.5)  # the interval misses the estimate
    good = es.build_file(synthetic_results(), datetime(2026, 12, 10, tzinfo=UTC))
    data = good.model_dump(mode="json")
    wrong = {**data, "main": {**data["main"], "significant": not data["main"]["significant"]}}
    with pytest.raises(ValidationError):
        EventStudyFile.model_validate(wrong)
    wrong = {**data, "calculator": {**data["calculator"], "beta": data["calculator"]["beta"] + 1}}
    with pytest.raises(ValidationError):
        EventStudyFile.model_validate(wrong)
    for key in ("findings", "spec"):
        forecast = {**data, key: [*data[key][:-1], "The price will rise."]}
        with pytest.raises(ValidationError, match="will"):
            EventStudyFile.model_validate(forecast)
    with pytest.raises(ValidationError):
        EventStudyFile.model_validate({**data, "findings": data["findings"][:2]})  # 3 to 8 lines
    with pytest.raises(ValidationError):
        EventStudyFile.model_validate({**data, "findings": [*data["findings"], "A ninth line."]})
    curve = data["event_time"][0]
    points = [dict(p) for p in curve["points"]]
    points[4] = {**points[4], "mean": 0.5}  # day -1 must be 0: it is the reference close
    with pytest.raises(ValidationError):
        EventTimeCurve.model_validate({**curve, "points": points})


def test_study_events_reuse_the_main_h1_return() -> None:
    """events (Phase 4.6): each move is the regression's own h = 1 return; a roll window has none and is not used."""
    mkt, sample = synthetic_market(n_events=20)
    rolled = int(sample["_day0_index"].iloc[3])
    mkt.rolls[rolled] = True
    d = es.design(sample, mkt, 1)
    events = es.study_events(sample.iloc[::-1], mkt, d)  # any input order: out by day 0
    assert [e.day0 for e in events] == sorted(sample["day0"])
    by_id = {e.event_id: e for e in events}
    for _, row in sample.iterrows():
        e, i = by_id[row["event_id"]], int(row["_day0_index"])
        r = market.window_return(mkt.closes, mkt.rolls, i, 1)
        if i == rolled:
            assert math.isnan(r) and e.move_pct is None and e.move_eur_mwh is None and not e.in_regression
            continue
        assert e.move_pct == pytest.approx(100 * r, abs=1e-4)
        assert e.move_eur_mwh == pytest.approx(mkt.closes[i] - mkt.closes[i - 1], abs=1e-4)
        assert e.in_regression and e.storage_gap_pp == pytest.approx(mkt.gap_before(row["day0"]), abs=1e-3)
    assert sum(e.in_regression for e in events) == len(d.frame)
    assert sum(e.expected_duration_days is None for e in events) == sum(sample["expected_duration_days"].isna())


def test_contract_rejects_inconsistent_events() -> None:
    data = es.build_file(synthetic_results(), datetime(2026, 12, 10, tzinfo=UTC)).model_dump(mode="json")
    events = data["events"]
    with pytest.raises(ValidationError, match="every main-sample event"):
        EventStudyFile.model_validate({**data, "events": events[1:]})
    with pytest.raises(ValidationError, match="sorted by day 0"):
        EventStudyFile.model_validate({**data, "events": [events[1], events[0], *events[2:]]})
    flipped = {**events[0], "move_eur_mwh": -events[0]["move_eur_mwh"]}
    with pytest.raises(ValidationError, match="opposite signs"):
        EventStudyFile.model_validate({**data, "events": [flipped, *events[1:]]})
    no_move = {**events[0], "move_pct": None, "move_eur_mwh": None}
    with pytest.raises(ValidationError, match="in the regression has a move"):
        EventStudyFile.model_validate({**data, "events": [no_move, *events[1:]]})


def test_publish_event_study_writes_file_and_credited_meta_entry(tmp_path) -> None:
    content = es.build_file(synthetic_results(), datetime(2026, 12, 10, tzinfo=UTC))
    first = publish.publish_event_study(content, tmp_path)
    assert first.data_written and first.meta_written
    meta = MetaFile.model_validate_json((tmp_path / "meta.json").read_bytes())
    entry = meta.datasets["event_study"]
    assert "Data: GIE (Gas Infrastructure Europe) AGSI+" in (entry.credit or "")
    assert entry.as_of == content.as_of and entry.source_url.endswith("docs/analysis.md")
    again = publish.publish_event_study(content.model_copy(update={"generated_at": datetime(2026, 12, 11, tzinfo=UTC)}),
                                        tmp_path)
    assert not again.data_written and not again.meta_written  # same numbers: nothing rewritten


def test_committed_event_study_json_matches_the_contract() -> None:
    path = publish.PUBLIC_DIR / "event_study.json"
    if not path.exists():
        pytest.skip("event_study.json not published yet")
    content = EventStudyFile.model_validate_json(path.read_bytes())
    assert content.frozen_on == es.FROZEN_ON
    assert content.sample.n_events >= content.main.n


def test_committed_events_come_from_events_csv_and_prices_json() -> None:
    """No invented numbers: every event shown on the site is a main-sample row of events.csv, and its move is the
    h = 1 return of the committed prices.json, recomputed here with market.window_return."""
    content = EventStudyFile.model_validate_json((publish.PUBLIC_DIR / "event_study.json").read_bytes())
    ttf = market.load_ttf()
    mkt = es.Market.from_frames(ttf, {}, storage_gap.load_history())
    table = es.load_events(mkt).set_index("event_id")
    main = table[table["excluded_reason"] == ""]
    assert {e.event_id for e in content.events} == set(main.index)
    for e in content.events:
        row = main.loc[e.event_id]
        assert (e.asset_name, e.day0, e.first_volume_mcmd) == (row["asset_name"], row["day0"], row["first_volume_mcmd"])
        if pd.isna(row["expected_duration_days"]):
            assert e.expected_duration_days is None
        else:
            assert e.expected_duration_days == pytest.approx(row["expected_duration_days"], abs=1e-3)
        i = int(row["_day0_index"])
        r = market.window_return(mkt.closes, mkt.rolls, i, 1)
        if math.isnan(r):
            assert e.move_pct is None and bool(row["crosses_roll_h1"])
        else:
            assert e.move_pct == pytest.approx(100 * r, abs=1e-4)
            assert e.move_eur_mwh == pytest.approx(mkt.closes[i] - mkt.closes[i - 1], abs=1e-4)
        assert e.storage_gap_pp == pytest.approx(row["storage_gap_pp"], abs=0.01)
