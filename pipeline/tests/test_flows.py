"""Tests for ENTSOG flows: the source (pipeline/sources/entsog.py), the flows.json transform
(pipeline/transform/flows.py), pipeline/config/points.yaml, the writer and the daily job. No network.

Data:
- fixtures/entsog_dornum_oge_2026-12.json: real ENTSOG rows (Physical Flow, ITP-00126 Dornum / NETRA (OGE),
  gas days 2026-12-04 to 2026-12-07, both directions), cut from the response scripts/backfill_entsog_no.py
  cached on 2026-12-07 (gas day 2026-12-07 was in progress). Source: ENTSOG Transparency Platform,
  https://transparency.entsog.eu.
- pipeline/tests/synthetic_entsog.py and every config built in this file: SYNTHETIC, made up for tests.
"""

from __future__ import annotations

import json
import logging
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pandas as pd
import pytest

import pipeline.run as run
from pipeline.models import FlowsFile, MetaFile
from pipeline.sources import entsog
from pipeline.tests.conftest import FIXTURES, FLOWS_LATEST_GAS_DAY, FLOWS_NOW, RealEntsogClient
from pipeline.tests.synthetic_entsog import FakeEntsog, flow_row, local
from pipeline.transform import flows, publish

# --- SYNTHETIC config: one point of each kind ------------------------------------------------------
# "dup": one flow reported by two series (pick, fallback). "split": two components added (sum), the second
# reported twice. "solo": a single series. "mixed": a point outside the Norway total (like St. Fergus).
KWH_PER_M3 = 11.111
SYNTHETIC_CONFIG = {
    "conversion": {"kwh_per_m3": KWH_PER_M3, "reference": "SYNTHETIC reference", "source_url": "https://example.test",
                   "source_quote": "SYNTHETIC", "checked": "2026-12-08"},
    "landing_points": [
        {"id": "dup", "name": "Dup", "country": "DE", "in_norway_total": True, "rule": "pick",
         "capacity_mcmd": 100, "capacity_source": "SYNTHETIC",
         "components": [{"name": "dup flow", "series": [
             {"point_key": "ITP-90001", "operator_key": "DE-TSO-9001", "label": "dup preferred"},
             {"point_key": "ITP-90002", "operator_key": "DE-TSO-9002", "label": "dup fallback"}]}]},
        {"id": "split", "name": "Split", "country": "DE", "in_norway_total": True, "rule": "sum",
         "capacity_mcmd": 100, "capacity_source": "SYNTHETIC",
         "components": [
             {"name": "share A", "series": [{"point_key": "ITP-90003", "operator_key": "DE-TSO-9003", "label": "A"}]},
             {"name": "share B", "series": [{"point_key": "ITP-90004", "operator_key": "DE-TSO-9004", "label": "B"},
                                            {"point_key": "ITP-90005", "operator_key": "DE-TSO-9005", "label": "B twin"}]}]},
        {"id": "solo", "name": "Solo", "country": "BE", "in_norway_total": True, "rule": "pick",
         "capacity_mcmd": 100, "capacity_source": "SYNTHETIC",
         "components": [{"name": "solo", "series": [{"point_key": "ITP-90006", "operator_key": "BE-TSO-9006",
                                                     "label": "solo"}]}]},
        {"id": "mixed", "name": "Mixed", "country": "GB", "in_norway_total": False, "rule": "pick",
         "capacity_mcmd": 200, "capacity_source": "SYNTHETIC", "note": "SYNTHETIC: includes other gas",
         "components": [{"name": "mixed", "series": [{"point_key": "ITP-90007", "operator_key": "UK-TSO-9007",
                                                      "label": "mixed"}]}]},
    ],
}
NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
LATEST = date(2026, 12, 7)
MCM = KWH_PER_M3 * 1e6  # kWh/d of 1 mcm/d at the synthetic factor


def config(**changes) -> flows.PointsConfig:
    data = json.loads(json.dumps(SYNTHETIC_CONFIG))
    for point_id, update in changes.items():
        next(p for p in data["landing_points"] if p["id"] == point_id).update(update)
    return flows.PointsConfig.model_validate(data)


# mcm/d per series per day for the synthetic config; duplicates differ slightly, like the real ones.
BASE_MCMD = {
    ("ITP-90001", "DE-TSO-9001"): 60.0, ("ITP-90002", "DE-TSO-9002"): 60.01,
    ("ITP-90003", "DE-TSO-9003"): 30.0, ("ITP-90004", "DE-TSO-9004"): 25.0, ("ITP-90005", "DE-TSO-9005"): 25.02,
    ("ITP-90006", "BE-TSO-9006"): 40.0, ("ITP-90007", "UK-TSO-9007"): 70.0,
}


def rows(first: date = LATEST - timedelta(days=119), last: date = LATEST,
         overrides: dict[tuple[tuple[str, str], date], dict | None] | None = None) -> list[dict]:
    """Synthetic raw rows for every series and day; overrides: {(key, day): row or None to drop}."""
    overrides = overrides or {}
    out = []
    day = first
    while day <= last:
        for key, mcmd in BASE_MCMD.items():
            row = overrides.get((key, day), flow_row(*key, day, round(mcmd * MCM)))
            if row is not None:
                out.append(row)
        day += timedelta(days=1)
    return out


def build(raw: list[dict], cfg: flows.PointsConfig | None = None, now: datetime = NOW) -> FlowsFile:
    return flows.build_flows_file(entsog.parse_flows(raw), cfg or config(), now)


# --- parsing ----------------------------------------------------------------------------------------


def real_rows() -> list[dict]:
    return json.loads((FIXTURES / "entsog_dornum_oge_2026-12.json").read_text(encoding="utf-8"))["operationaldata"]


def test_parse_real_entsog_rows() -> None:
    parsed = entsog.parse_flows(real_rows())
    entry = parsed[parsed["direction"] == "entry"].set_index("gas_day")
    assert entry.loc[date(2026, 12, 6), "value_kwh_d"] == 743297878.9  # kWh/d as published
    assert entry.loc[date(2026, 12, 6), "flow_status"] == "Provisional"
    assert entry.loc[date(2026, 12, 6), "period_from_utc"] == datetime(2026, 12, 6, 5, tzinfo=UTC)
    # The gas day in progress at caching time was last updated before it ended: a partial value.
    newest = entry.index.max()
    assert entry.loc[newest, "last_update_utc"] < entry.loc[newest, "period_to_utc"]
    assert set(parsed["direction"]) == {"entry", "exit"}


def test_parse_missing_values_and_string_numbers() -> None:
    day = date(2026, 12, 6)
    parsed = entsog.parse_flows([
        flow_row("ITP-90001", "DE-TSO-9001", day, None, status=""),  # GUD's exit rows: no value, no status
        flow_row("ITP-90002", "DE-TSO-9002", day, ""),
        flow_row("ITP-90003", "DE-TSO-9003", day, "123.5"),
    ]).set_index("point_key")
    assert math.isnan(parsed.loc["ITP-90001", "value_kwh_d"]) and math.isnan(parsed.loc["ITP-90002", "value_kwh_d"])
    assert parsed.loc["ITP-90003", "value_kwh_d"] == 123.5


def test_summer_gas_day_starts_at_four_utc() -> None:
    parsed = entsog.parse_flows([flow_row("ITP-90001", "DE-TSO-9001", date(2026, 7, 1), 1)])
    assert parsed.loc[0, "gas_day"] == date(2026, 7, 1)
    assert parsed.loc[0, "period_from_utc"] == datetime(2026, 7, 1, 4, tzinfo=UTC)  # 06:00 CEST


@pytest.mark.parametrize(
    "change, match",
    [
        ({"unit": "MWh/d"}, "indicator/unit"),
        ({"indicator": "GCV"}, "indicator/unit"),
        ({"directionKey": "both"}, "directionKey"),
        ({"flowStatus": "Estimated"}, "flowStatus"),
        ({"value": "n/a"}, "not a number"),
        ({"value": True}, "not a number"),
        ({"periodFrom": "2026-12-06T01:00:00+01:00"}, "not one gas day"),  # St. Fergus 2021-22 style
        ({"periodTo": "2026-12-08T06:00:00+01:00"}, "not one gas day"),
        ({"lastUpdateDateTime": "2026-12-07T09:00:00"}, "no UTC offset"),
    ],
)
def test_parse_refuses_rows_it_was_not_written_for(change: dict, match: str) -> None:
    with pytest.raises(entsog.EntsogError, match=match):
        entsog.parse_flows([{**flow_row("ITP-90001", "DE-TSO-9001", date(2026, 12, 6), 5), **change}])


def test_parse_refuses_two_rows_for_one_series_and_day() -> None:
    row = flow_row("ITP-90001", "DE-TSO-9001", date(2026, 12, 6), 5)
    with pytest.raises(entsog.EntsogError, match="share a series and gas day"):
        entsog.parse_flows([row, {**row, "value": 6}])


# --- client -----------------------------------------------------------------------------------------


def client(handler, tmp_path: Path, sleeps: list[float] | None = None, **kwargs) -> entsog.EntsogClient:
    return RealEntsogClient(
        http=httpx.Client(transport=httpx.MockTransport(handler)), raw_dir=tmp_path / "raw",
        sleep=(sleeps.append if sleeps is not None else (lambda s: None)), **kwargs,
    )


def ok(rows_: list[dict]) -> httpx.Response:
    return httpx.Response(200, json={"meta": {"count": len(rows_)}, "operationaldata": rows_})


def test_fetch_sends_the_documented_parameters_and_caches_bodies(tmp_path: Path) -> None:
    fake = FakeEntsog({("ITP-90001", "DE-TSO-9001"): {LATEST: flow_row("ITP-90001", "DE-TSO-9001", LATEST, 5)}})
    api = client(fake, tmp_path)
    got = entsog.fetch_physical_flows(api, ["ITP-90001"], LATEST - timedelta(days=3), LATEST)
    assert len(got) == 1
    assert fake.requests == [{"pointKey": "ITP-90001", "indicator": "Physical Flow", "periodType": "day",
                              "timezone": "CET", "from": "2026-12-04", "to": "2026-12-07", "limit": "1000"}]
    assert [p.name.startswith("operationaldata_ITP-90001_2026-12-04_2026-12-07_") for p in (tmp_path / "raw").iterdir()] == [True]


def test_fetch_window_is_the_last_120_days() -> None:
    assert entsog.fetch_window(date(2026, 12, 8)) == (date(2026, 8, 10), date(2026, 12, 8))


def test_empty_404_is_an_empty_result_and_other_404s_raise(tmp_path: Path) -> None:
    api = client(lambda r: httpx.Response(404, json={"message": "No result found"}), tmp_path)
    assert api.get({"pointKey": "ITP-90001"}, "x") == []
    api = client(lambda r: httpx.Response(404, text="Not Found"), tmp_path)
    with pytest.raises(httpx.HTTPStatusError):
        api.get({"pointKey": "ITP-90001"}, "x")


def test_503_and_timeouts_are_retried_with_backoff(tmp_path: Path) -> None:
    answers = iter([httpx.Response(503, text="busy"), "timeout", ok([])])

    def handler(request: httpx.Request) -> httpx.Response:
        answer = next(answers)
        if answer == "timeout":
            raise httpx.ReadTimeout("SYNTHETIC timeout", request=request)
        return answer

    sleeps: list[float] = []
    api = client(handler, tmp_path, sleeps, interval_s=0)
    assert api.get({"pointKey": "ITP-90001"}, "x") == []
    assert sleeps == [2.0, 4.0] and api.requests == 3
    assert len(list((tmp_path / "raw").iterdir())) == 2  # the 503 body and the answer; a timeout has no body


def test_http_error_raised_after_the_last_retry(tmp_path: Path) -> None:
    api = client(lambda r: httpx.Response(503, text="busy"), tmp_path, retries=2)
    with pytest.raises(httpx.HTTPStatusError):
        api.get({"pointKey": "ITP-90001"}, "x")
    assert api.requests == 3


def test_requests_are_spaced_at_least_one_second(tmp_path: Path) -> None:
    sleeps: list[float] = []
    api = client(lambda r: ok([]), tmp_path, sleeps, clock=lambda: 0.0)
    api.get({}, "a")
    api.get({}, "b")
    assert sleeps == [entsog.REQUEST_INTERVAL_S] and entsog.REQUEST_INTERVAL_S >= 1.0


@pytest.mark.parametrize(
    "response, match",
    [
        (httpx.Response(200, text="<html>maintenance</html>"), "not JSON"),
        (httpx.Response(200, json={"meta": {}}), "no 'operationaldata'"),
    ],
)
def test_responses_that_are_not_data_raise(tmp_path: Path, response: httpx.Response, match: str) -> None:
    with pytest.raises(entsog.EntsogError, match=match):
        client(lambda r: response, tmp_path).get({}, "x")


def test_rows_of_another_point_mean_an_ignored_filter(tmp_path: Path) -> None:
    other = flow_row("ITP-99999", "DE-TSO-9001", LATEST, 5)
    with pytest.raises(entsog.EntsogError, match="ignored"):
        entsog.fetch_physical_flows(client(lambda r: ok([other]), tmp_path), ["ITP-90001"], LATEST, LATEST)


def test_a_full_page_is_treated_as_truncated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(entsog, "LIMIT", 2)
    two = [flow_row("ITP-90001", "DE-TSO-9001", LATEST - timedelta(days=i), 5) for i in range(2)]
    with pytest.raises(entsog.EntsogError, match="truncated"):
        entsog.fetch_physical_flows(client(lambda r: ok(two), tmp_path), ["ITP-90001"], LATEST, LATEST)


# --- transform: rules -------------------------------------------------------------------------------


def test_unit_conversion_hand_checked() -> None:
    # 111,110,000 kWh/d / 11.111 kWh per m3 = 10,000,000 m3/d = 10 mcm/d
    assert flows.to_mcmd(111_110_000, 11.111) == pytest.approx(10.0)


def test_flows_file_from_synthetic_rows() -> None:
    result = build(rows())
    assert result.latest_gas_day == LATEST
    assert result.as_of == datetime(2026, 12, 8, 5, tzinfo=UTC)  # end of the gas day, 06:00 CET
    assert (result.source, result.unit) == ("ENTSOG Transparency Platform", "mcm/d")
    assert result.conversion.kwh_per_m3 == KWH_PER_M3
    by_id = {p.landing_point_id: p for p in result.points}
    assert by_id["dup"].flow_mcmd == 60.0  # the preferred series, not 60 + 60.01
    assert by_id["split"].flow_mcmd == 55.0  # 30 + 25 (B's twin 25.02 not added)
    assert by_id["mixed"].flow_mcmd == 70.0 and by_id["mixed"].note == "SYNTHETIC: includes other gas"
    # Norway total excludes the point outside the total: 60 + 55 + 40, not + 70.
    assert result.norway_total_mcmd == 155.0
    assert len(result.history) == 90 and result.history[0].gas_day == LATEST - timedelta(days=89)
    assert result.history[-1].points == {"dup": 60.0, "split": 55.0, "solo": 40.0, "mixed": 70.0}
    assert all(p.status == "Confirmed" for p in result.points)


def test_duplicate_pick_falls_back_only_when_the_preferred_series_is_missing(caplog) -> None:
    gap = LATEST - timedelta(days=10)
    raw = rows(overrides={(("ITP-90001", "DE-TSO-9001"), gap): None})
    with caplog.at_level(logging.INFO):
        result = build(raw)
    day = next(d for d in result.history if d.gas_day == gap)
    assert day.points["dup"] == 60.01  # the fallback series, used for that day only
    assert result.history[-1].points["dup"] == 60.0
    assert f"dup {gap}: dup flow: dup fallback (no value from dup preferred)" in caplog.text


def test_sum_rule_needs_every_component() -> None:
    gap = LATEST - timedelta(days=5)
    # Share A missing (no fallback): the point has no value and the Norway total that day is null.
    result = build(rows(overrides={(("ITP-90003", "DE-TSO-9003"), gap): None}))
    day = next(d for d in result.history if d.gas_day == gap)
    assert day.points["split"] is None and day.norway_total_mcmd is None
    assert day.points["dup"] == 60.0  # the others keep their values


def test_status_is_provisional_if_any_value_behind_it_is() -> None:
    key = ("ITP-90004", "DE-TSO-9004")
    raw = rows(overrides={(key, LATEST): flow_row(*key, LATEST, round(25.0 * MCM), status="Provisional")})
    by_id = {p.landing_point_id: p for p in build(raw).points}
    assert by_id["split"].status == "Provisional" and by_id["solo"].status == "Confirmed"


def test_latest_gas_day_is_the_newest_complete_one(caplog) -> None:
    newer = LATEST + timedelta(days=1)  # 2026-12-08: ended at 05:00 UTC on 12-09 in this test's clock
    now = NOW + timedelta(days=1)
    raw = rows(last=newer, overrides={(("ITP-90006", "BE-TSO-9006"), newer): None})  # solo has not published yet
    with caplog.at_level(logging.INFO):
        result = build(raw, now=now)
    assert result.latest_gas_day == LATEST
    assert result.history[-1].gas_day == LATEST
    assert f"Gas day {newer} not complete yet: no value for solo" in caplog.text


def test_a_point_outside_the_total_may_miss_the_latest_day() -> None:
    result = build(rows(overrides={(("ITP-90007", "UK-TSO-9007"), LATEST): None}))
    mixed = next(p for p in result.points if p.landing_point_id == "mixed")
    assert result.latest_gas_day == LATEST and (mixed.flow_mcmd, mixed.status) == (None, None)


def test_rows_of_the_gas_day_in_progress_are_left_out() -> None:
    today = LATEST + timedelta(days=1)  # 2026-12-08 has not ended at NOW
    partial = {(key, today): flow_row(*key, today, round(20 * MCM), last_update=local(today, 13),
                                      status="Provisional") for key in BASE_MCMD}
    result = build(rows(last=today, overrides=partial))
    assert result.latest_gas_day == LATEST and result.history[-1].points["dup"] == 60.0


def test_a_partial_row_is_left_out_even_after_its_day_ended() -> None:
    # Written at 13:00 during the gas day and never updated: not a full-day value. dup falls back.
    key = ("ITP-90001", "DE-TSO-9001")
    raw = rows(overrides={(key, LATEST): flow_row(*key, LATEST, round(20 * MCM), last_update=local(LATEST, 13))})
    assert build(raw).history[-1].points["dup"] == 60.01


def test_exit_rows_and_unconfigured_series_are_ignored(caplog) -> None:
    extra = [flow_row("ITP-90001", "DE-TSO-9001", LATEST, 0, direction="exit"),
             flow_row("ITP-90001", "DE-TSO-8888", LATEST, round(5 * MCM))]
    with caplog.at_level(logging.WARNING):
        result = build(rows() + extra)
    assert result.history[-1].points["dup"] == 60.0
    assert "not in points.yaml" in caplog.text and "DE-TSO-8888" in caplog.text


def test_values_are_rounded_to_two_decimals_and_the_total_from_unrounded_values() -> None:
    key = ("ITP-90006", "BE-TSO-9006")
    raw = rows(overrides={(key, LATEST): flow_row(*key, LATEST, round(40.004 * MCM))})
    result = build(raw)
    assert result.history[-1].points["solo"] == 40.0
    assert result.norway_total_mcmd == round(60.0 + 55.0 + 40.004, 2)


# --- transform: checks that stop the build ----------------------------------------------------------


def test_stale_data_stops_the_build() -> None:
    with pytest.raises(flows.FlowsCheckError, match="ENTSOG has not updated"):
        build(rows(last=LATEST - timedelta(days=4)))


def test_negative_value_stops_the_build() -> None:
    key = ("ITP-90005", "DE-TSO-9005")  # even a fallback series that is not used that day
    day = LATEST - timedelta(days=100)
    with pytest.raises(flows.FlowsCheckError, match="negative"):
        build(rows(overrides={(key, day): flow_row(*key, day, -1)}))


def test_flow_above_capacity_plus_ten_percent_stops_the_build() -> None:
    key = ("ITP-90006", "BE-TSO-9006")
    day = LATEST - timedelta(days=20)
    build(rows(overrides={(key, day): flow_row(*key, day, round(110.0 * MCM))}), config(solo={"capacity_mcmd": 100}))
    with pytest.raises(flows.FlowsCheckError, match=r"solo: 1 gas day\(s\) above capacity"):
        build(rows(overrides={(key, day): flow_row(*key, day, round(110.02 * MCM))}), config(solo={"capacity_mcmd": 100}))


def test_summing_duplicates_would_trip_the_capacity_check() -> None:
    # If both reports of dup's one flow were summed, 120 mcm/d would exceed its capacity of 100 by 20%.
    summed = config(dup={"rule": "sum", "components": [
        {"name": "a", "series": [SYNTHETIC_CONFIG["landing_points"][0]["components"][0]["series"][0]]},
        {"name": "b", "series": [SYNTHETIC_CONFIG["landing_points"][0]["components"][0]["series"][1]]}]})
    with pytest.raises(flows.FlowsCheckError, match="dup: 90 gas day"):
        build(rows(), summed)


@pytest.mark.parametrize("missing_days, fails", [(3, False), (4, True)])
def test_gap_of_more_than_three_days_stops_the_build(missing_days: int, fails: bool) -> None:
    key = ("ITP-90007", "UK-TSO-9007")  # a gap in any published point counts, in the total or not
    gap = {(key, LATEST - timedelta(days=30 + i)): None for i in range(missing_days)}
    if fails:
        with pytest.raises(flows.FlowsCheckError, match="mixed has no value on 4 consecutive gas days"):
            build(rows(overrides=gap))
    else:
        assert build(rows(overrides=gap)).latest_gas_day == LATEST


def test_no_usable_rows_stops_the_build() -> None:
    with pytest.raises(flows.FlowsCheckError, match="No usable"):
        build([])


# --- points.yaml ------------------------------------------------------------------------------------


def test_real_points_config_is_valid_and_states_its_factor() -> None:
    real = flows.load_points()
    assert real.conversion.kwh_per_m3 == 11.111
    assert real.conversion.source_url == "https://www.norskpetroleum.no/en/calculator/about-energy-calculator"
    ids = [p.id for p in real.landing_points]
    assert ids == ["dornum", "emden", "zeebrugge", "dunkerque", "easington", "nybro", "st-fergus"]
    assert [p.id for p in real.landing_points if not p.in_norway_total] == ["st-fergus"]
    assert len(real.point_keys()) == 12  # every series with data, each fetched once


@pytest.mark.parametrize(
    "change, match",
    [
        ({"dup": {"rule": "sum"}}, "two or more components"),
        ({"split": {"rule": "pick"}}, "exactly one component"),
        ({"solo": {"components": [{"name": "x", "series": [
            {"point_key": "ITP-90001", "operator_key": "DE-TSO-9001", "label": "dup preferred"}]}]}}, "used twice"),
        ({"solo": {"surprise": 1}}, "Extra inputs"),
    ],
)
def test_bad_configs_are_refused(change: dict, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        config(**change)


# --- daily job end to end -----------------------------------------------------------------------------


def public_files(tmp_path: Path) -> dict[str, bytes]:
    folder = tmp_path / "public"
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())} if folder.exists() else {}


def test_daily_job_writes_flows_and_its_meta_entry(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    written = FlowsFile.model_validate_json((tmp_path / "public" / "flows.json").read_bytes())
    assert written.latest_gas_day == FLOWS_LATEST_GAS_DAY and len(written.history) == 90
    meta = json.loads((tmp_path / "public" / "meta.json").read_text(encoding="utf-8"))
    assert meta["datasets"]["flows"] == {"name": "Norwegian pipeline exports", "as_of": "2026-12-08T05:00:00Z",
                                         "source_url": "https://transparency.entsog.eu"}
    assert len(offline_entsog.requests) == 12
    assert {r["from"] for r in offline_entsog.requests} == {str(FLOWS_NOW.date() - timedelta(days=120))}
    assert len(list((tmp_path / "raw_entsog").iterdir())) == 12  # one cached body per request


def test_daily_writes_storage_when_flows_fail(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    offline_entsog.status_override = 500
    assert run.main(["--job", "daily"]) == 1
    assert set(public_files(tmp_path)) == {"meta.json", "prices.json", "storage.json"}
    assert sorted(MetaFile.model_validate_json(public_files(tmp_path)["meta.json"]).datasets) == ["prices", "storage"]


def test_daily_writes_flows_when_storage_fails(offline_gie, offline_entsog, offline_prices, tmp_path: Path, monkeypatch) -> None:
    offline_gie.override = {"error": "access denied", "message": "Invalid or missing API key"}
    assert run.main(["--job", "daily"]) == 1
    assert set(public_files(tmp_path)) == {"flows.json", "meta.json", "prices.json"}


def test_a_failed_flows_check_leaves_flows_json_as_it_was(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    before = public_files(tmp_path)
    key = next(iter(offline_entsog.rows))
    offline_entsog.rows[key][FLOWS_LATEST_GAS_DAY - timedelta(days=2)]["value"] = -5
    assert run.main(["--job", "daily"]) == 1
    assert public_files(tmp_path) == before


def test_daily_second_run_reports_no_change_for_flows(offline_gie, offline_entsog, offline_prices, tmp_path: Path, caplog) -> None:
    assert run.main(["--job", "daily"]) == 0
    before = public_files(tmp_path)
    with caplog.at_level(logging.INFO):
        assert run.main(["--job", "daily"]) == 0
    assert "flows.json unchanged" in caplog.text
    assert public_files(tmp_path) == before


def test_flows_json_writes_nulls_and_dates(tmp_path: Path) -> None:
    result = build(rows(overrides={(("ITP-90007", "UK-TSO-9007"), LATEST): None}))
    publish.publish_flows(result, tmp_path)
    raw = json.loads((tmp_path / "flows.json").read_text(encoding="utf-8"))
    assert raw["latest_gas_day"] == "2026-12-07" and raw["generated_at"] == "2026-12-08T12:00:00Z"
    mixed = next(p for p in raw["points"] if p["landing_point_id"] == "mixed")
    assert mixed["flow_mcmd"] is None and mixed["status"] is None
    assert raw["history"][-1]["points"]["mixed"] is None
    assert list(raw) == ["generated_at", "as_of", "source", "unit", "conversion", "latest_gas_day",
                         "norway_total_mcmd", "points", "history"]
    assert pd.Timestamp(raw["as_of"]) == pd.Timestamp("2026-12-08T05:00:00Z")
