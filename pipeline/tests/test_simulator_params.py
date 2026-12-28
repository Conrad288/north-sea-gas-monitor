"""Tests for the shock simulator's inputs (pipeline/analysis/simulator_params.py, simulator_params.json).

Reads the committed config, history and public files read-only (conftest.py lists this exception); the job's output
goes to tmp_path.
"""

from __future__ import annotations

import dataclasses
import re
import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError

import pipeline.run as run
from pipeline.analysis import event_study
from pipeline.analysis import events as ev
from pipeline.analysis import simulator_params as sp
from pipeline.models import (
    Assumption,
    CapacityRecord,
    EventStudyFile,
    MetaFile,
    SimulatorParamsFile,
    StorageFile,
    StoragePoint,
)
from pipeline.tests.conftest import DAILY_STEP_NAMES
from pipeline.transform import flows, publish, topology

REPO = Path(__file__).resolve().parents[2]
GASSCO_PDF = "https://gassco.eu/wp-content/uploads/2024/12/Det-norske-gasstransportsystemet-2024.pdf"
# capacities.csv was built (scripts/build_capacities.py) from the UMM history published up to this day. The hourly job
# keeps adding messages; a higher capacity published later is taken in by re-running the script, not by this test.
CAPACITIES_BUILT_ON = "2026-12-10"


@pytest.fixture(scope="module")
def model() -> topology.Topology:
    return topology.load_topology()


@pytest.fixture(scope="module")
def capacities() -> list[CapacityRecord]:
    return sp.load_capacities()


@pytest.fixture(scope="module")
def graph(model: topology.Topology, capacities: list[CapacityRecord]) -> sp.Graph:
    built = sp.build_graph(model, capacities, sp.load_junctions())
    return sp.with_sole_supply(built, EXITS)


@pytest.fixture(scope="module")
def content() -> SimulatorParamsFile:
    return sp.build_file(datetime(2026, 12, 10, 12, tzinfo=UTC))


EXITS = ["dornum", "emden", "nybro", "dunkerque", "zeebrugge", "easington", "st-fergus", "segal"]


# --- capacities.csv --------------------------------------------------------------------------------------


def test_every_topology_node_and_landing_point_has_a_capacity_row(model, capacities) -> None:
    ids = {c.topology_id for c in capacities}
    missing = [n.id for n in model.nodes.values() if n.id not in ids]
    assert missing == []
    assert {p.id for p in flows.load_points().landing_points} | {"st-fergus", "segal"} <= ids
    kinds = {c.topology_id: c.kind for c in capacities}
    assert all(kinds[n.id] == n.type for n in model.nodes.values())


def test_every_pipeline_of_a_route_has_its_sections(model, capacities) -> None:
    sections = {c.topology_id for c in capacities if c.segment_from is not None}
    used = {v for link in sp.flow_rows(model) for v in link.via if model.nodes[v].type == "pipeline"}
    assert used <= sections


def test_every_number_has_a_source_and_every_unknown_says_so(capacities) -> None:
    for row in capacities:
        if row.capacity_mcmd is None:
            assert row.note and row.note.startswith("unknown"), row.id
        else:
            assert row.basis and row.source and row.source_url and row.page_line and row.as_of, row.id
    assert sum(c.capacity_mcmd is not None for c in capacities) == 59
    assert sum(c.capacity_mcmd is None for c in capacities) == 23


def test_gassco_table_rows_quote_the_number_they_give(capacities) -> None:
    rows = [c for c in capacities if c.basis and c.basis.startswith("Gassco 2024")]
    assert len(rows) == 30
    for row in rows:
        assert row.source_url == GASSCO_PDF and row.as_of == "2024-12"
        quoted = [float(x) for x in re.findall(r"([\d.]+) MSm3/d", row.page_line or "")]
        assert quoted, row.id
        expected = sum(quoted) if "summed" in (row.basis or "") else quoted[0]
        assert row.capacity_mcmd == pytest.approx(expected), row.id


def test_umm_rows_cite_a_message_with_that_capacity_and_it_is_the_highest(model, capacities) -> None:
    stores = [pd.read_csv(REPO / "data/history" / n) for n in ("acer_gassco_umm_messages.csv", "gassco_umm_messages.csv")]
    messages = pd.concat(stores, ignore_index=True)
    alias = {a.umm_asset_name: a.topology_id for a in model.aliases}
    messages["topology_id"] = messages["asset_name"].map(alias)
    plausible = messages[(messages["technical_capacity"] > 0) & (messages["technical_capacity"] <= 1000)
                         & (messages["published_at_utc"].str[:10] <= CAPACITIES_BUILT_ON)]
    rows = [c for c in capacities if c.basis and c.basis.startswith("UMM")]
    assert len(rows) == 29
    for row in rows:
        raw_id = (row.page_line or "").removeprefix("UMM ").split(" (", 1)[0]
        # A message can name several assets (one row per asset and interval): the cited one is among them.
        cited = messages[(messages["message_id"] == raw_id) & (messages["topology_id"] == row.topology_id)]
        assert len(cited) >= 1, row.id
        assert row.capacity_mcmd in set(cited["technical_capacity"]), row.id
        assert row.as_of == cited["published_at_utc"].iloc[0][:10], row.id
        assert row.capacity_mcmd == plausible.loc[plausible["topology_id"] == row.topology_id, "technical_capacity"].max()


def test_a_capacity_without_its_source_is_refused() -> None:
    base = dict(id="x", topology_id="x", kind="field", segment_from=None, segment_to=None, capacity_mcmd=5.0,
                basis="b", source="s", source_url="u", page_line="p", as_of="2024-12", note=None)
    CapacityRecord.model_validate(base)
    with pytest.raises(ValidationError, match="needs its basis"):
        CapacityRecord.model_validate({**base, "source_url": None})
    with pytest.raises(ValidationError, match="unknown"):
        CapacityRecord.model_validate({**base, "capacity_mcmd": None, "basis": None, "source": None,
                                       "source_url": None, "page_line": None, "as_of": None, "note": "no idea"})
    with pytest.raises(ValidationError, match="the id of this row"):
        CapacityRecord.model_validate({**base, "kind": "pipeline", "segment_from": "a", "segment_to": "b"})


# --- the graph -------------------------------------------------------------------------------------------


def test_every_flow_row_walks_from_its_field_to_its_landing_point(model, graph) -> None:
    rows = sp.flow_rows(model)
    assert len(graph.routes) == len(rows) == 54  # topology.csv's gas rows, without gas_import and Snøhvit's
    for link in rows:
        path = [graph.edges[e] for e in graph.routes[link.line]]
        assert path[0].from_node == link.from_id
        assert path[-1].to_node == sp.landing_node(link)
        assert all(a.to_node == b.from_node for a, b in zip(path, path[1:], strict=False)), link.label()


def test_flags_and_fuka_rows_land_at_segal(model) -> None:
    landing = {link.from_id: sp.landing_node(link) for link in sp.flow_rows(model) if link.to_id == "st-fergus"}
    assert landing == {"oseberg": "st-fergus", "heimdal": "st-fergus", "fields-delivering-into-segal": "segal",
                       "martin-linge": "segal"}


def test_every_exit_is_reached_and_every_source_reaches_an_exit(graph) -> None:
    sources = sp.sources(graph)
    assert set(sp.reaches(graph, EXITS, nodes=sources)) == set(EXITS)
    assert all(sp.reaches(graph, EXITS, nodes=[s]) for s in sources)
    assert "kollsnes" not in sources and "troll" in sources


def test_reachability_facts(graph) -> None:
    nodes, edges = graph.nodes, graph.edges
    assert nodes["kaarstoe"].sole_supply_of == ["dornum", "nybro"]
    assert edges["europipe-ii:kaarstoe>x-nybro-tee"].sole_supply_of == ["dornum", "nybro"]
    assert edges["zeepipe-i:x-sleipner-riser>zeebrugge"].sole_supply_of == ["zeebrugge"]
    assert edges["franpipe:draupner-e>dunkerque"].sole_supply_of == ["dunkerque"]
    assert nodes["kollsnes"].sole_supply_of == [] and nodes["dornum"].sole_supply_of == ["dornum"]
    assert sp.reaches(graph, EXITS, nodes=["troll"]) == ["emden", "dunkerque", "zeebrugge", "easington"]
    assert sp.reaches(graph, EXITS, nodes=["martin-linge"]) == ["segal"]
    assert sp.reaches(graph, EXITS, nodes=["oseberg"]) == ["emden", "dunkerque", "st-fergus"]
    assert edges["link:draupner-s>draupner-e"].kind == "link"


def test_a_row_that_cannot_be_walked_is_refused(model, capacities) -> None:
    first = sp.flow_rows(model)[0]
    broken = dataclasses.replace(first, via=("franpipe",))
    changed = dataclasses.replace(model, links=[broken if link is first else link for link in model.links])
    with pytest.raises(sp.RouteError, match="franpipe"):
        sp.build_graph(changed, capacities, sp.load_junctions())


def test_an_edge_no_row_uses_is_refused(model, capacities) -> None:
    junctions = [*sp.load_junctions(), sp.Junction("x-spare", "Spare", ("troll",), "test", "")]
    with pytest.raises(sp.RouteError, match="inlet:troll>x-spare"):
        sp.build_graph(model, capacities, junctions)


def test_pipeline_capacity_adds_the_sections_where_gas_enters(content) -> None:
    assets = {a.id: a for a in content.assets}
    assert assets["statpipe-dry-gas"].capacity_mcmd == 47.0  # 12 (Kårstø) + 35 (Heimdal bypass)
    assert assets["zeepipe-i"].capacity_mcmd == 97.2  # 42.2 (to Zeebrugge) + 55 (to Draupner S)
    assert assets["europipe-ii"].capacity_mcmd == 73.5
    assert "12 (row 6, Kårstø to Draupner S) + 35 (row 7" in (assets["statpipe-dry-gas"].capacity_text or "")


def test_assets_not_modelled_say_why(content) -> None:
    assets = {a.id: a for a in content.assets}
    assert not assets["snoehvit"].modelled and "LNG" in (assets["snoehvit"].reason or "")
    assert not assets["gassled-area-d"].modelled
    assert not assets["troll-gassror"].modelled and "No published capacity" in (assets["troll-gassror"].reason or "")
    assert not assets["draupner-e"].modelled
    assert assets["segal"].modelled and assets["segal"].capacity_mcmd is None  # cut = today's nomination
    assert assets["troll"].can_uprate and not assets["europipe-ii"].can_uprate
    assert sum(a.modelled for a in content.assets) == 54


# --- baseline storage path -------------------------------------------------------------------------------

RATES = {2021: 1.0, 2022: 2.0, 2023: 3.0, 2024: 4.0, 2025: 5.0}  # net injection per day in each gas year, TWh/d
START = date(2026, 12, 8)


def synthetic_history() -> pd.DataFrame:
    rows, level, day = [], 300.0, date(2020, 10, 1)
    while day <= START:
        level += RATES.get(sp.gas_year_start(day), 0.0)
        rows.append({"gas_day": day, "status": "C", "full_pct": round(level / 100, 4), "gas_in_storage_twh": level,
                     "working_gas_volume_twh": 10000.0})
        day += timedelta(days=1)
    return pd.DataFrame(rows)


def synthetic_storage(level: float) -> StorageFile:
    at = datetime(2026, 12, 9, 5, tzinfo=UTC)
    point = StoragePoint(date=START, eu_twh=level, eu_pct=round(level / 100, 2), avg5y_pct=None, min5y_pct=None,
                         max5y_pct=None, status="E")
    return StorageFile(generated_at=at, as_of=at, source="GIE AGSI+", series=[point], by_country=[])


def test_baseline_adds_the_mean_daily_change_and_spreads_over_each_year() -> None:
    history = synthetic_history()
    level = float(history["gas_in_storage_twh"].iloc[-1])
    baseline = sp.build_baseline(history, synthetic_storage(level))
    assert baseline.capacity_twh == 10000.0 and baseline.start_twh == level
    assert [k.date for k in baseline.key_dates] == [date(2027, 2, 1), date(2027, 4, 1), date(2027, 11, 1)]
    full, ex2022 = baseline.variants
    assert full.gas_years == ["2021/22", "2022/23", "2023/24", "2024/25", "2025/26"]
    assert ex2022.gas_years == ex2022.spread_years == ["2023/24", "2024/25", "2025/26"]
    by_day = {d.date: d for d in full.days}
    k = (date(2027, 4, 1) - START).days
    day = by_day[date(2027, 4, 1)]
    assert day.twh == pytest.approx(level + 3.0 * k)  # mean of 1, 2, 3, 4, 5
    assert day.low_pct == pytest.approx((level + 1.0 * k) / 100, abs=0.01)
    assert day.high_pct == pytest.approx((level + 5.0 * k) / 100, abs=0.01)
    # Without 2022: the gas years with no day in 2022 (2023/24-2025/26: mean of 3, 4, 5) on every day of the path.
    ex = {d.date: d for d in ex2022.days}
    assert ex[START + timedelta(days=1)].twh == pytest.approx(level + 4.0)
    assert ex[date(2027, 1, 2)].twh - ex[date(2027, 1, 1)].twh == pytest.approx(4.0, abs=0.011)


def test_baseline_bands_are_the_same_day_in_the_years_before() -> None:
    history = synthetic_history()
    level = float(history["gas_in_storage_twh"].iloc[-1])
    baseline = sp.build_baseline(history, synthetic_storage(level))
    pct = dict(zip(history["gas_day"], history["full_pct"], strict=True))
    day = next(d for d in baseline.variants[0].days if d.date == date(2027, 4, 1))
    values = [pct[date(y, 4, 1)] for y in range(2022, 2027)]
    assert (day.min5y_pct, day.avg5y_pct, day.max5y_pct) == (min(values), round(sum(values) / 5, 2), max(values))
    # ex2022: the same day in its own gas years (2023/24-2025/26), so 1 Apr 2027 averages 1 Apr 2024, 2025 and 2026 ...
    ex = {d.date: d for d in baseline.variants[1].days}
    three = [pct[date(y, 4, 1)] for y in (2024, 2025, 2026)]
    assert ex[date(2027, 4, 1)].avg5y_pct == round(sum(three) / 3, 2)
    # ... and 31 Dec 2026 averages 31 Dec 2023, 2024 and 2025: the same gas years on both sides of 1 January.
    dec = [pct[date(y, 12, 31)] for y in (2023, 2024, 2025)]
    assert ex[date(2026, 12, 31)].avg5y_pct == round(sum(dec) / 3, 2)


def test_the_first_day_has_the_band_storage_json_published() -> None:
    """GIE revises past days by 0.01, so the band recomputed from the committed history can differ from storage.json's
    (26 Dec 2026: 72.64 against 72.63). The first day takes the published one; later days and ex2022 are unchanged."""
    history = synthetic_history()
    level = float(history["gas_in_storage_twh"].iloc[-1])
    storage = synthetic_storage(level)
    before = sp.build_baseline(history, storage)
    first = before.variants[0].days[0]
    band = {"min5y_pct": first.min5y_pct, "avg5y_pct": round(first.avg5y_pct - 0.01, 2), "max5y_pct": first.max5y_pct}
    revised = storage.model_copy(update={"series": [storage.series[-1].model_copy(update=band)]})
    after = sp.build_baseline(history, revised)
    assert after.variants[0].days[0] == first.model_copy(update=band)
    assert after.variants[0].days[1:] == before.variants[0].days[1:]
    assert after.variants[1] == before.variants[1]


def _gap_steps(variant) -> dict[date, float]:
    """Day-on-day change of the gap (baseline % minus its 5-year average), points."""
    days = [d for d in variant.days if d.avg5y_pct is not None]
    return {b.date: (b.pct - b.avg5y_pct) - (a.pct - a.avg5y_pct) for a, b in zip(days, days[1:], strict=False)}


def test_no_variant_jumps_on_1_january(content) -> None:
    """Phase 4 report, "Baseline check": ex2022's gap jumped 7.5 points on 1 January when its band used calendar years.
    On the real data, 1 January's step in the gap is no bigger than the largest step on any other day."""
    for variant in content.baseline.variants:
        steps = _gap_steps(variant)
        new_year = next(d for d in steps if (d.month, d.day) == (1, 1))
        others = max(abs(v) for d, v in steps.items() if d != new_year)
        assert abs(steps[new_year]) <= others, (variant.id, steps[new_year], others)
        assert abs(steps[new_year]) < 1.0, variant.id


def test_gas_year_and_key_date_rules() -> None:
    assert sp.gas_year_start(date(2021, 10, 1)) == 2021 and sp.gas_year_start(date(2022, 9, 30)) == 2021
    assert sp.complete_gas_years(date(2026, 12, 8)) == [2021, 2022, 2023, 2024, 2025]
    assert sp.complete_gas_years(date(2026, 9, 30)) == [2020, 2021, 2022, 2023, 2024]
    assert sp._same_day(2023, 2, 29) == date(2024, 2, 29)
    assert sp._same_day(2022, 2, 29) == date(2023, 2, 28)  # no 29 Feb in 2023: 28 Feb stands in
    assert [k.date for k in sp.key_dates(date(2027, 3, 1))] == [date(2028, 2, 1), date(2027, 4, 1), date(2027, 11, 1)]


def test_a_gas_year_with_a_missing_day_is_refused() -> None:
    history = synthetic_history()
    history = history[history["gas_day"] != date(2023, 1, 15)]
    level = float(history["gas_in_storage_twh"].iloc[-1])
    with pytest.raises(ValueError, match="2022/23: no storage level"):
        sp.build_baseline(history, synthetic_storage(level))


def test_the_real_baseline_starts_at_storage_json(content) -> None:
    storage = StorageFile.model_validate_json((REPO / "data/public/storage.json").read_bytes())
    latest = storage.series[-1]
    baseline = content.baseline
    assert (baseline.start_day, baseline.start_pct) == (latest.date, latest.eu_pct)
    assert baseline.variants[0].days[0].pct == pytest.approx(latest.eu_pct, abs=0.01)
    assert baseline.variants[0].days[0].avg5y_pct == latest.avg5y_pct  # the same band as the storage panel


# --- price, conversion, assumptions ---------------------------------------------------------------------


def test_duration_range_leaves_out_the_event_that_is_not_news() -> None:
    table = ev.read_csv()
    assert sp.duration_range(table) == (0.349, 14.998)
    assert event_study.NOT_NEWS_EVENTS == ("2020-16-unplanned",)
    with_it = table.copy()
    with_it["event_id"] = with_it["event_id"].replace("2020-16-unplanned", "kept")
    assert sp.duration_range(with_it)[1] == 548.601


def test_price_block_is_the_event_study_calculator(content) -> None:
    study = EventStudyFile.model_validate_json((REPO / "data/public/event_study.json").read_bytes())
    c, p = study.calculator, content.price
    assert (p.alpha, p.beta, p.gamma, p.cov, p.t_critical) == (c.alpha, c.beta, c.gamma, c.cov, c.t_critical)
    assert (p.lost_range_mcmd, p.gap_range_pp) == (c.lost_range_mcmd, c.gap_range_pp)
    assert p.n_events == study.main.n
    assert p.events == study.events  # copied unchanged: every outage the simulator shows is one of the study's


def test_range_events_name_the_outage_at_each_end(content) -> None:
    p = content.price
    by_id = {e.event_id: e for e in p.events}
    largest = by_id[p.range_events.volume_high]
    assert largest.in_regression and largest.first_volume_mcmd == p.lost_range_mcmd[1]
    assert (largest.asset_name, str(largest.day0)) == ("Kaarstoe", "2024-09-23")  # 86 mcm/d, the sample's largest
    assert by_id[p.range_events.volume_low].first_volume_mcmd == p.lost_range_mcmd[0]
    assert by_id[p.range_events.duration_high].expected_duration_days == pytest.approx(p.duration_range_days[1], abs=1e-3)
    assert p.range_events.duration_high not in event_study.NOT_NEWS_EVENTS


def test_conversion_is_points_yaml_factor(content) -> None:
    assert content.conversion.kwh_per_sm3 == 11.111
    assert content.conversion.twh_per_mcm == pytest.approx(0.011111)
    assert "norskpetroleum.no" in content.conversion.source_url


def test_exits_and_the_eu_option(content) -> None:
    points = [p.id for p in flows.load_points().landing_points]
    assert [x.id for x in content.exits] == [*points, "segal"]
    assert set(points) == {"dornum", "emden", "nybro", "dunkerque", "zeebrugge", "easington", "st-fergus"}
    assert {x.id for x in content.exits if not x.eu} == {"easington", "st-fergus", "segal"}


def test_assumptions_cover_the_model_rules(content) -> None:
    ids = [a.id for a in content.assumptions]
    assert ids == ["A-conversion", "A-capacity", "A-cut", "A-nominations", "A-routing", "A-split", "A-spare",
                   "A-conflict", "A-reroute", "A-lag", "A-lng", "A-demand", "A-eu", "A-baseline", "A-capacity-eu",
                   "A-price", "A-gap", "A-sample", "A-planned", "A-uprate"]
    eu = next(a for a in content.assumptions if a.id == "A-eu")
    assert "counting gas meant for the UK" in eu.value and "replaces it from the continent" in eu.detail
    lag = next(a for a in content.assumptions if a.id == "A-lag")
    assert "3-7 days" in lag.detail


def test_assumptions_never_forecast() -> None:
    with pytest.raises(ValidationError, match="will"):
        Assumption(id="A-x", label="x", value="Storage will fall", detail="d", source="s", source_url=None)


# --- the job ---------------------------------------------------------------------------------------------


@pytest.fixture
def public(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "public"
    folder.mkdir()
    for name in (publish.STORAGE_FILENAME, publish.NOMINATIONS_FILENAME, publish.EVENT_STUDY_FILENAME):
        shutil.copy(REPO / "data/public" / name, folder / name)
    monkeypatch.setattr(publish, "PUBLIC_DIR", folder)
    return folder


def test_job_writes_the_file_and_its_meta_entry(public: Path) -> None:
    assert run.main(["--job", "simulator_params"]) == 0
    written = SimulatorParamsFile.model_validate_json((public / "simulator_params.json").read_bytes())
    storage = StorageFile.model_validate_json((public / "storage.json").read_bytes())
    assert written.as_of == storage.as_of
    entry = MetaFile.model_validate_json((public / "meta.json").read_bytes()).datasets["simulator_params"]
    assert entry.as_of == storage.as_of and "GIE" in (entry.credit or "") and "Gassco" in (entry.credit or "")
    before = (public / "simulator_params.json").read_bytes()
    assert run.main(["--job", "simulator_params"]) == 0
    assert (public / "simulator_params.json").read_bytes() == before


def test_job_fails_without_nominations(public: Path) -> None:
    (public / publish.NOMINATIONS_FILENAME).unlink()
    assert run.main(["--job", "simulator_params"]) == 1
    assert not (public / "simulator_params.json").exists()


def test_the_daily_job_runs_it_after_storage() -> None:
    assert DAILY_STEP_NAMES == ("storage", "flows", "prices", "simulator_params", "price_outlook")
    assert "simulator_params" in run.JOBS
