"""Tests for the network topology: the Sodir source (pipeline/sources/sodir.py), the topology transform
(pipeline/transform/topology.py), network.geojson's writer and the manual `--job topology`. No network.

Data:
- pipeline/tests/synthetic_topology.py: SYNTHETIC config and Sodir layers, made up for tests.
- The real pipeline/config files, points.yaml and the committed UMM stores in data/history/ are read (read-only)
  to check that the committed config is consistent and that the Hammerfest spellings map to one id.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pydantic import ValidationError

import pipeline.run as run
from pipeline.models import DatasetMeta, MetaFile, NetworkFeatureProperties, NetworkFile
from pipeline.sources import sodir
from pipeline.tests import synthetic_topology as syn
from pipeline.transform import outages, publish, topology

NOW = datetime(2026, 12, 8, 18, 30, tzinfo=UTC)


def load(tmp_path: Path, **text: str) -> topology.Topology:
    paths = syn.write_config(tmp_path / "config", **text)
    return topology.load_topology(paths.nodes, paths.topology, paths.aliases)


def violations(tmp_path: Path, layers: dict[str, Any] | None = None, **text: str) -> list[str]:
    return topology.validate(load(tmp_path, **text), syn.LANDING_POINTS, syn.UMM_NAMES, layers or syn.layers())


def build(tmp_path: Path, layers: dict[str, Any] | None = None, **text: str) -> NetworkFile:
    return topology.build(layers or syn.layers(), NOW, topology=load(tmp_path, **text),
                          landing_points=syn.LANDING_POINTS, umm_names=syn.UMM_NAMES)[1]


def assert_violation(found: list[str], *fragments: str) -> None:
    assert any(all(f in v for f in fragments) for v in found), f"no violation with {fragments}: {found}"


# ---------------------------------------------------------------------------------------------------
# The synthetic network
# ---------------------------------------------------------------------------------------------------


def test_synthetic_config_is_valid(tmp_path: Path) -> None:
    assert violations(tmp_path) == []


def test_build_has_one_feature_per_id_plus_the_schematic_link(tmp_path: Path) -> None:
    network = build(tmp_path)
    by_id = {f.properties.id: f for f in network.features}
    nodes = load(tmp_path).nodes
    assert set(by_id) == set(nodes) | {"line-b--alpha-point"}
    link = by_id["line-b--alpha-point"]
    assert (link.properties.type, link.properties.part_of, link.properties.geometry_quality) == (
        "pipeline", "line-b", "schematic")
    # In flow direction: from line-b's Sodir end to the landing point, 5.6 km.
    assert link.geometry.coordinates == [(5.0, 55.05), (5.0, 55.0)]
    assert "5.6 km apart" in link.properties.source


def test_build_properties_by_type(tmp_path: Path) -> None:
    by_id = {f.properties.id: f for f in build(tmp_path).features}
    assert by_id["alpha-point"].properties.country == "DE"
    assert by_id["beta-point"].properties.country == "GB"
    assert by_id["gamma-plant"].properties.country is None
    assert by_id["eta-group"].geometry is None
    assert by_id["eta-group"].properties.geometry_quality == "none"
    assert by_id["eta-group"].properties.members == ["epsilon-field", "zeta-field"]
    assert by_id["line-c"].properties.geometry_quality == "schematic"
    assert by_id["line-c"].geometry.coordinates == [(5.0, 60.0), (3.0, 54.0)]  # GAMMA -> BETA facilities
    assert by_id["line-a"].properties.geometry_quality == "sodir"
    assert by_id["epsilon-field"].geometry.type == "MultiPolygon"
    assert by_id["delta-field"].properties.source.startswith("Sodir FactMaps, Field by status (layer 502): DELTA")


def test_build_simplifies_and_takes_as_of_from_sodir_dates(tmp_path: Path) -> None:
    network = build(tmp_path)
    line_a = next(f for f in network.features if f.properties.id == "line-a")
    assert line_a.geometry.coordinates == [[(4.0, 60.5), (5.0, 60.0)]]  # 11 collinear points -> the 2 ends
    assert network.as_of == datetime(2026, 3, 1, tzinfo=UTC)  # line-b's pplDateUpdated, the newest
    assert network.generated_at == NOW


def test_gassled_and_status_reach_the_features(tmp_path: Path) -> None:
    by_id = {f.properties.id: f.properties for f in build(tmp_path).features}
    assert by_id["line-d"].gassled is False  # its only row says gassled false
    assert (by_id["line-b"].gassled, by_id["line-b--alpha-point"].gassled, by_id["line-e"].gassled) == (True, True, True)
    assert by_id["theta-hub"].gassled is None and by_id["gamma-plant"].gassled is None
    assert (by_id["delta-field"].status, by_id["zeta-field"].status) == ("Producing", "Shut down")  # from Sodir
    assert by_id["alpha-point"].status is None and by_id["line-a"].status is None


def test_a_hub_is_a_point_in_a_via_chain(tmp_path: Path) -> None:
    by_id = {f.properties.id: f for f in build(tmp_path).features}
    hub = by_id["theta-hub"]
    assert (hub.properties.type, hub.geometry.type, hub.geometry.coordinates) == ("hub", "Point", (5.0, 57.5))
    assert by_id["line-e"].geometry.coordinates == [(5.0, 57.5), (3.0, 54.0)]


def test_a_schematic_line_can_start_on_a_pipeline(tmp_path: Path) -> None:
    """nearest:<pipeline> first: the point of that pipeline nearest to the facility that follows."""
    nodes = syn.NODES_CSV + "line-f,pipeline,Line F,schematic,nearest:line-b;facility:9002,https://example.invalid/f,x\n"
    model = load(tmp_path, nodes=nodes)
    features, _, problems = topology.build_features(model, syn.layers(), syn.LANDING_POINTS)
    assert problems == []
    line_f = next(f for f in features if f["properties"]["id"] == "line-f")
    assert line_f["geometry"]["coordinates"] == [(5.0, 55.05), (3.0, 54.0)]  # line-b's southern end, then BETA
    assert line_f["properties"]["source"].startswith("Schematic: straight line from the nearest point of line-b to BETA")


# ---------------------------------------------------------------------------------------------------
# Flow direction (Phase 2.3): each part turned to run with the gas, from the via chains
# ---------------------------------------------------------------------------------------------------


def directions(network: NetworkFile) -> dict[str, str | None]:
    return {f.properties.id: f.properties.direction for f in network.features}


def test_every_pipeline_and_link_has_a_direction_and_nothing_else_does(tmp_path: Path) -> None:
    by_id = directions(build(tmp_path))
    assert {k: v for k, v in by_id.items() if v is not None} == {
        "line-a": "downstream", "line-b": "downstream", "line-c": "downstream", "line-e": "downstream",
        "line-b--alpha-point": "downstream",
        "line-d": "unknown",  # used only in a member_of row (zeta-field -> eta-group), which orients nothing
    }
    assert by_id["gamma-plant"] is None and by_id["eta-group"] is None and by_id["delta-field"] is None


def test_a_line_stored_against_the_gas_is_reversed(tmp_path: Path) -> None:
    data = syn.layers()
    line_a = data["pipelines"][0]["geometry"]["coordinates"]
    data["pipelines"][0]["geometry"]["coordinates"] = line_a[::-1]  # Sodir order: Gamma -> Delta
    feature = next(f for f in build(tmp_path, data).features if f.properties.id == "line-a")
    assert feature.geometry.coordinates == [[(4.0, 60.5), (5.0, 60.0)]]  # Delta (the field) first
    assert feature.properties.direction == "downstream"


def test_turning_changes_the_order_of_the_points_never_their_values(tmp_path: Path) -> None:
    data = syn.layers()
    for record in data["pipelines"]:
        if record["geometry"] and record["geometry"]["type"] == "LineString":
            record["geometry"]["coordinates"].reverse()
    model = load(tmp_path)
    built, _ = topology._raw_geometry(model, data)
    by_id = {f.properties.id: f for f in topology.build_network(model, data, syn.LANDING_POINTS, NOW).features}
    for pipeline_id in ("line-a", "line-b", "line-d"):
        geometry = by_id[pipeline_id].geometry
        parts = geometry.coordinates if geometry.type == "MultiLineString" else [geometry.coordinates]
        assert [sorted(part) for part in parts] == [sorted(part) for part in topology.simplified_parts(built, pipeline_id)]


# ---------------------------------------------------------------------------------------------------
# Map hierarchy (Phase 2.5): trunk or feeder, from the rows
# ---------------------------------------------------------------------------------------------------


def test_lines_ending_at_a_landing_point_are_trunks_and_links_take_their_pipelines_tier(tmp_path: Path) -> None:
    by_id = {f.properties.id: f.properties.tier for f in build(tmp_path).features}
    # line-b, line-c and line-e are last in a row to a landing point; line-a feeds a plant, line-d a group.
    assert {pid: by_id[pid] for pid in ("line-a", "line-b", "line-c", "line-d", "line-e")} == {
        "line-a": "feeder", "line-b": "trunk", "line-c": "trunk", "line-d": "feeder", "line-e": "trunk"}
    assert by_id["line-b--alpha-point"] == "trunk"  # the schematic link of line-b
    assert all(by_id[i] is None for i in ("delta-field", "gamma-plant", "theta-hub", "alpha-point", "eta-group"))


def test_group_members_and_named_lines_are_trunks(tmp_path: Path) -> None:
    rows = syn.TOPOLOGY_CSV + ("line-a,pipeline,eta-group,group,,member_of,SYNTHETIC: a text,"
                               "https://example.invalid/synthetic/8,documented,,true\n")
    model = load(tmp_path, topology=rows)
    assert topology.pipeline_tiers(model, group="eta-group", named=())["line-a"] == "trunk"
    assert topology.pipeline_tiers(model, group="other-group", named=())["line-a"] == "feeder"
    assert topology.pipeline_tiers(load(tmp_path), named=("line-d",))["line-d"] == "trunk"


def test_committed_config_tiers() -> None:
    """The real tier list (docs/design.md, "Hierarchy"): area D, the lines that land gas, the named lines."""
    tiers = topology.pipeline_tiers(topology.load_topology())
    trunks = sorted(pid for pid, tier in tiers.items() if tier == "trunk")
    assert trunks == [
        "aasgard-transport", "baltic-pipe", "europipe-dornum-emden", "europipe-i", "europipe-ii", "flags",
        "franpipe", "fuka", "langeled-north", "langeled-south", "norpipe-gas", "oseberg-gasstransport", "polarled",
        "statpipe-dry-gas", "statpipe-rich-gas", "vesterled", "zeepipe-i", "zeepipe-iia", "zeepipe-iib",
    ]
    assert sorted(pid for pid, tier in tiers.items() if tier == "feeder") == [
        "gina-krog-gasseksport", "gina-krog-gassimport", "gjoea-gassror",
        "heidrun-gasstransport", "johan-sverdrup-gassror", "kvitebjoern-gassror", "martin-linge-gassror",
        "norne-gasstransport", "ormen-lange-pipelines", "skarv-gassror", "snoehvit-gassror",
        "tampen-link", "troll-gassror", "troll-to-area-g", "visund-gas",
    ]


def test_member_of_rows_orient_nothing_and_say_why(tmp_path: Path) -> None:
    model = load(tmp_path)
    built, _ = topology._raw_geometry(model, syn.layers())
    line_d = topology.orient_pipelines(model, built)["line-d"]
    assert line_d.direction == "unknown"
    assert line_d.reverse == (False, False)  # left as Sodir has it
    assert line_d.reason == ("no row orients part 1 of 2 (used in: member_of); "
                             "no row orients part 2 of 2 (used in: member_of)")


def test_rows_that_disagree_leave_the_line_unknown(tmp_path: Path) -> None:
    # A gas_import row sending gas from gamma-plant back along line-a to delta-field: last -> first, against the
    # processing row's first -> last.
    rows = syn.TOPOLOGY_CSV + ("gamma-plant,plant,delta-field,field,line-a,gas_import,SYNTHETIC: a text,"
                               "https://example.invalid/synthetic/8,documented,,true\n")
    model = load(tmp_path, topology=rows)
    assert topology.validate(model, syn.LANDING_POINTS, syn.UMM_NAMES, syn.layers()) == []
    built, _ = topology._raw_geometry(model, syn.layers())
    line_a = topology.orient_pipelines(model, built)["line-a"]
    assert line_a.direction == "unknown"
    assert line_a.reason == "rows disagree on part 1: topology.csv lines [2] read it first -> last, lines [9] last -> first"
    assert directions(build(tmp_path, topology=rows))["line-a"] == "unknown"


def test_a_gas_import_row_orients_its_line_towards_the_field(tmp_path: Path) -> None:
    """Like gina-krog-gassimport: gas sent from a group (no geometry) to a field. Only the field side can vote."""
    nodes = syn.NODES_CSV + "line-g,pipeline,Line G,schematic,facility:9003;facility:9004,https://example.invalid/g,x\n"
    rows = syn.TOPOLOGY_CSV + ("eta-group,group,delta-field,field,line-g,gas_import,SYNTHETIC: a text,"
                               "https://example.invalid/synthetic/8,documented,,true\n")
    feature = next(f for f in build(tmp_path, nodes=nodes, topology=rows).features if f.properties.id == "line-g")
    # Stored GAMMA (5.0, 60.0) -> THETA (5.0, 57.5); GAMMA is the end nearer Delta (4.0, 60.5), so it is downstream.
    assert feature.geometry.coordinates == [(5.0, 57.5), (5.0, 60.0)]
    assert feature.properties.direction == "downstream"


def test_a_part_whose_ends_meet_has_no_direction_and_does_not_block_the_rest(tmp_path: Path) -> None:
    data = syn.layers()
    line_b = data["pipelines"][1]
    stub = [[5.0, 57.5], [5.003, 57.503], [5.0, 57.5]]  # out and back about 0.4 km, as Sodir has on Åsgard
    line_b["geometry"] = {"type": "MultiLineString", "coordinates": [line_b["geometry"]["coordinates"], stub]}
    model = load(tmp_path)
    built, _ = topology._raw_geometry(model, data)
    turn = topology.orient_pipelines(model, built)["line-b"]
    assert (turn.direction, turn.directionless, turn.reverse) == ("downstream", (2,), (False, False))
    assert directions(build(tmp_path, data))["line-b"] == "downstream"


def test_a_row_that_contradicts_itself_about_a_part_does_not_vote() -> None:
    """The end nearer the previous node is also nearer the next one: the part is not between them in this row."""
    built = topology._Built(points={"p": (0.0, 0.0), "n": (0.0, 0.1)}, lines={}, polygons={}, source={}, dates=[],
                            nation={}, status={})
    part = [(0.0, 0.05), (0.0, 5.0)]  # first end between p and n, last end far away from both
    assert topology.part_vote(part, "p", "n", built) == 0
    assert topology.part_vote(part, "p", "far", built) == 1  # "far" has no geometry: only p's side votes
    assert topology.part_vote(part[::-1], "p", "far", built) == -1


def test_distance_to_a_field_is_zero_inside_it() -> None:
    square = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (0.0, 0.0)]
    built = topology._Built(points={}, lines={}, polygons={"f": [[square]]}, source={}, dates=[], nation={}, status={})
    assert topology.km_to_node((0.5, 0.5), "f", built) == 0.0
    assert topology.km_to_node((2.0, 0.5), "f", built) == pytest.approx(111.2, abs=0.1)  # 1 degree east of the edge
    assert topology.km_to_node((2.0, 0.5), "group-without-geometry", built) is None


def test_paths_per_landing_point(tmp_path: Path) -> None:
    paths = topology.landing_paths(load(tmp_path))
    assert sorted(topology.format_path(p) for p in paths["alpha-point"]) == [
        "delta-field -> line-a -> gamma-plant -> line-b -> alpha-point  [data, data]",
        "epsilon-field -> eta-group -> gamma-plant -> line-b -> alpha-point  [inferred, documented, data]",
        "zeta-field -> line-d -> eta-group -> gamma-plant -> line-b -> alpha-point  [documented, documented, data]",
    ]
    assert len(paths["beta-point"]) == 6  # three routes to gamma-plant, two rows from it (line-c; line-b, hub, line-e)
    assert ("delta-field -> line-a -> gamma-plant -> line-b -> theta-hub -> line-e -> beta-point  [data, documented]"
            in [topology.format_path(p) for p in paths["beta-point"]])


def test_describe_lists_inferred_rows_aliases_and_unmapped(tmp_path: Path) -> None:
    model = load(tmp_path)
    network = build(tmp_path)
    text = topology.describe(model, network, 1234, syn.layers())
    assert "data 2, documented 4, inferred 1 (total 7)" in text
    assert "Rows outside Gassled (gassled false): topology.csv line 5: zeta-field -> eta-group via line-d" in text
    assert "epsilon-field -> eta-group (member_of)" in text
    assert "'Mystery Asset' -> unmapped (inferred)" in text
    assert "Unmapped: Mystery Asset" in text
    assert "line-b--alpha-point 5.6 km" in text
    assert "Pipeline direction (pipelines and links): {'downstream': 5, 'unknown': 1}" in text
    assert "unknown: line-d: no row orients part 1 of 2 (used in: member_of)" in text


# ---------------------------------------------------------------------------------------------------
# Validation rules: each one broken on its own; every violation is reported
# ---------------------------------------------------------------------------------------------------


def test_rule_every_topology_id_has_exactly_one_feature(tmp_path: Path) -> None:
    data = syn.layers()
    data["facilities"] = [f for f in data["facilities"] if f["properties"]["fclNpdidFacility"] != 9003]
    with pytest.raises(topology.TopologyError) as error:
        topology.build_network(load(tmp_path), data, syn.LANDING_POINTS, NOW)
    assert_violation(error.value.violations, "'gamma-plant' has 0 features, expected exactly 1")
    model = load(tmp_path)
    features, _, _ = topology.build_features(model, syn.layers(), syn.LANDING_POINTS)
    doubled = features + [features[0]]
    assert_violation(topology.check_features(model, doubled), f"'{features[0]['properties']['id']}' has 2 features")


def test_rule_a_track_without_geometry_fails(tmp_path: Path) -> None:
    with pytest.raises(topology.TopologyError) as error:
        build(tmp_path, nodes=syn.NODES_CSV.replace("sodir_pipeline,7001,", "sodir_pipeline,7005,"))
    assert_violation(error.value.violations, "line-a: Sodir pipeline npdid 7005 has no geometry")


def test_rule_every_points_yaml_landing_point_exists(tmp_path: Path) -> None:
    model = load(tmp_path)
    points = [*syn.LANDING_POINTS, topology.LandingPointRef("omega-point", "Omega", "NL")]
    assert_violation(topology.validate(model, points, syn.UMM_NAMES), "points.yaml landing point 'omega-point'")
    renamed = [replace(syn.LANDING_POINTS[0], name="Alpha"), syn.LANDING_POINTS[1]]
    assert_violation(topology.validate(model, renamed, syn.UMM_NAMES), "name 'Alpha Point' differs")
    only_alpha = syn.LANDING_POINTS[:1]
    assert_violation(topology.validate(model, only_alpha, syn.UMM_NAMES), "'beta-point' is not in points.yaml")


def test_rule_landing_point_country_matches_sodir(tmp_path: Path) -> None:
    points = [replace(syn.LANDING_POINTS[0], country="NL"), syn.LANDING_POINTS[1]]
    with pytest.raises(topology.TopologyError) as error:
        topology.build_network(load(tmp_path), syn.layers(), points, NOW)
    assert_violation(error.value.violations, "alpha-point: points.yaml country NL differs", "DE")


def test_rule_every_alias_target_exists(tmp_path: Path) -> None:
    found = violations(tmp_path, aliases=syn.ALIASES_CSV.replace("Delta,delta-field", "Delta,delta-feld"))
    assert_violation(found, "('Delta')", "target 'delta-feld' is not in topology_nodes.csv")


def test_rule_every_umm_name_has_an_alias(tmp_path: Path) -> None:
    model = load(tmp_path)
    found = topology.validate(model, syn.LANDING_POINTS, syn.UMM_NAMES | {"New Field"})
    assert_violation(found, "UMM asset name 'New Field' has no row in asset_aliases.csv")
    found = topology.validate(model, syn.LANDING_POINTS, syn.UMM_NAMES - {"Delta"})
    assert_violation(found, "('Delta')", "no UMM in the committed stores uses this name")


def test_rule_no_orphan_pipeline(tmp_path: Path) -> None:
    nodes = syn.NODES_CSV + "line-x,pipeline,Line X,sodir_pipeline,7003,https://example.invalid/x,SYNTHETIC\n"
    assert_violation(violations(tmp_path, nodes=nodes), "pipeline 'line-x' is in no row's via_pipeline_id")


def test_rule_every_row_has_both_ends(tmp_path: Path) -> None:
    rows = syn.TOPOLOGY_CSV.replace("gamma-plant,plant,beta-point,landing_point,line-c",
                                    "gamma-plant,plant,,landing_point,line-c")
    assert_violation(violations(tmp_path, topology=rows), "a row needs both ends")


def test_rule_flow_graph_is_acyclic(tmp_path: Path) -> None:
    # line-a reused in the export direction: gamma-plant -> line-a -> gamma-plant closes a loop.
    rows = syn.TOPOLOGY_CSV + ("gamma-plant,plant,alpha-point,landing_point,line-a,gas_export,SYNTHETIC: typo,"
                               "https://example.invalid/synthetic/8,data,,true\n")
    assert_violation(violations(tmp_path, topology=rows), "the flow graph has a cycle", "line-a -> gamma-plant -> line-a")


def test_rule_nothing_flows_out_of_a_landing_point(tmp_path: Path) -> None:
    rows = syn.TOPOLOGY_CSV + ("alpha-point,landing_point,beta-point,landing_point,line-c,gas_export,SYNTHETIC,"
                               "https://example.invalid/synthetic/9,data,,true\n")
    assert_violation(violations(tmp_path, topology=rows), "landing point 'alpha-point' has outgoing flow")


def test_rule_ids_types_and_vocabulary(tmp_path: Path) -> None:
    rows = syn.TOPOLOGY_CSV.replace("delta-field,field,gamma-plant,plant,line-a,processing",
                                    "delta-field,plant,gamma-plant,plant,line-a,processing")
    assert_violation(violations(tmp_path, topology=rows), "from_type 'plant' but 'delta-field' is a field")
    rows = syn.TOPOLOGY_CSV.replace(",line-c,gas_export,", ",gamma-plant,gas_export,")
    assert_violation(violations(tmp_path, topology=rows), "via 'gamma-plant' is a plant, not a pipeline")
    rows = syn.TOPOLOGY_CSV.replace("line-d,member_of", "line-d,feeds")
    assert_violation(violations(tmp_path, topology=rows), "relation 'feeds' is not one of")
    rows = syn.TOPOLOGY_CSV.replace("/synthetic/6,documented", "/synthetic/6,likely")
    assert_violation(violations(tmp_path, topology=rows), "confidence 'likely' is not one of")
    nodes = syn.NODES_CSV.replace("gamma-plant,plant,Gamma Plant,sodir_facility", "Gamma_Plant,plant,Gamma Plant,sodir_facility")
    assert_violation(violations(tmp_path, nodes=nodes), "'Gamma_Plant': id is not a lowercase ASCII slug")
    nodes = syn.NODES_CSV + "alpha-point,landing_point,Alpha Point,sodir_facility,9001,https://example.invalid/x,again\n"
    assert_violation(violations(tmp_path, nodes=nodes), "id 'alpha-point' is listed twice")


def test_rule_gassled_is_true_or_false_and_agrees_per_pipeline(tmp_path: Path) -> None:
    rows = syn.TOPOLOGY_CSV.replace("/synthetic/6,documented,,true", "/synthetic/6,documented,,yes")
    assert_violation(violations(tmp_path, topology=rows), "gassled 'yes' is not one of")
    rows = syn.TOPOLOGY_CSV.replace("/synthetic/5,data,,true", "/synthetic/5,data,,false")  # line-b: false and true
    assert_violation(violations(tmp_path, topology=rows), "pipeline 'line-b' has gassled true in some rows and false")


def test_rule_no_orphan_hub(tmp_path: Path) -> None:
    nodes = syn.NODES_CSV + "iota-hub,hub,Iota,sodir_facility,9003,https://example.invalid/iota,SYNTHETIC\n"
    assert_violation(violations(tmp_path, nodes=nodes), "hub 'iota-hub' is in no row's via_pipeline_id")


def test_rule_schematic_starting_on_a_pipeline_needs_a_facility_next(tmp_path: Path) -> None:
    nodes = syn.NODES_CSV.replace("facility:9004;facility:9002", "nearest:line-b;nearest:line-a")
    assert_violation(violations(tmp_path, nodes=nodes), "'line-e'", "'nearest:line-b' is not facility:<npdid>")


def test_rule_inferred_rows_explain_themselves(tmp_path: Path) -> None:
    rows = syn.TOPOLOGY_CSV.replace("inferred,SYNTHETIC: assumed", "inferred,")
    assert_violation(violations(tmp_path, topology=rows), "an inferred row must explain itself")


def test_rule_cited_sodir_npdids_exist(tmp_path: Path) -> None:
    nodes = syn.NODES_CSV.replace("field/pageview/all/8001", "field/pageview/all/8999")
    assert_violation(violations(tmp_path, nodes=nodes), "cites Sodir fields npdid 8999")


def test_all_violations_are_reported_at_once(tmp_path: Path) -> None:
    aliases = syn.ALIASES_CSV.replace("Delta,delta-field", "Delta,nowhere")
    rows = syn.TOPOLOGY_CSV.replace("inferred,SYNTHETIC: assumed", "inferred,")
    with pytest.raises(topology.TopologyError) as error:
        build(tmp_path, aliases=aliases, topology=rows)
    message = str(error.value)
    assert message.startswith("2 topology violation(s):")
    assert "target 'nowhere'" in message and "an inferred row must explain itself" in message


def test_a_changed_header_fails(tmp_path: Path) -> None:
    rows = syn.TOPOLOGY_CSV.replace("via_pipeline_id", "via")
    with pytest.raises(topology.TopologyError, match="topology.csv has columns"):
        load(tmp_path, topology=rows)


# ---------------------------------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------------------------------


def test_simplify_keeps_ends_and_corners() -> None:
    corner = [(0.0, 0.0), (0.5, 0.00001), (1.0, 0.0), (1.0, 0.5), (1.0, 1.0)]
    assert topology.simplify(corner, tolerance=0.001) == [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]
    assert topology.simplify(corner[:2]) == corner[:2]


def test_a_sliver_ring_is_dropped_not_kept_as_an_invalid_ring() -> None:
    sliver = [(5.0, 60.0), (5.00001, 60.0), (5.00001, 60.00001), (5.0, 60.0)]
    outer = [(4.0, 59.0), (6.0, 59.0), (6.0, 61.0), (4.0, 61.0), (4.0, 59.0)]
    assert topology._simplify_polygons([[outer, sliver], [sliver]]) == [[outer]]


def test_nearest_on_line_measures_to_segments_not_vertices() -> None:
    point, km = topology.nearest_on_line((5.0, 60.0), [[(4.0, 60.0), (6.0, 60.0)]])  # vertices 55 km away
    assert point == pytest.approx((5.0, 60.0))
    assert km == pytest.approx(0.0, abs=1e-6)


# ---------------------------------------------------------------------------------------------------
# The committed config
# ---------------------------------------------------------------------------------------------------


def test_committed_config_is_consistent() -> None:
    """The real config against points.yaml and the committed UMM stores (Sodir layers are not in the repo)."""
    model = topology.load_topology()
    assert topology.validate(model, topology.load_landing_points(), topology.load_umm_asset_names()) == []


def test_hammerfest_spellings_map_to_one_id() -> None:
    aliases = {a.umm_asset_name: a for a in topology.load_topology().aliases}
    variants = ["Hammerfest LNG - Melkoeya", "Hammerfest LNG-Melkoeya", "Hammerfest LNG - Melkeoeya", "Hammerfest"]
    assert {aliases[name].topology_id for name in variants} == {"hammerfest-lng"}
    # The outage ids stay as published (two different slugs); the alias table is what joins them.
    assert {outages.asset_slug(name) for name in variants} == {
        "hammerfest-lng-melkoeya", "hammerfest-lng-melkeoeya", "hammerfest"}
    assert aliases["Hammerfest"].confidence == "inferred" and aliases["Hammerfest"].note


def test_committed_config_applies_the_2_1b_answers() -> None:
    model = topology.load_topology()
    rows = {(lk.from_id, lk.to_id, lk.via): lk for lk in model.links}
    njord = [lk for lk in model.links if lk.from_id == "njord"]
    assert [lk.via for lk in njord] == [("aasgard-transport",)]  # answer 3: on Åsgard Transport, not Draugen
    assert "draugen-gasseksport" not in model.nodes
    dunkerque = rows[("kaarstoe", "dunkerque", ("statpipe-dry-gas", "draupner-s", "draupner-e", "franpipe"))]
    assert dunkerque.confidence == "documented" and "12.0" in dunkerque.note  # answer 4
    europipe_ii = rows[("kaarstoe", "dornum", ("europipe-ii",))]
    assert europipe_ii.source_url == "https://gassco.eu/en/transport-map/"  # answer 1
    assert all(lk.via[-2:] == ("europipe-i", "europipe-dornum-emden") and lk.to_id == "emden"
               for lk in model.links if "europipe-i" in lk.via)  # answer 2
    outside = {(lk.from_id, lk.to_id) for lk in model.links if lk.gassled == "false"}  # answer 5
    assert outside == {("statfjord", "fields-delivering-into-segal"), ("gjoea", "fields-delivering-into-segal"),
                       ("vega", "fields-delivering-into-segal"), ("fields-delivering-into-segal", "st-fergus"),
                       ("martin-linge", "st-fergus"), ("snoehvit", "hammerfest-lng")}
    assert {"heimdal"} <= set(model.nodes)  # answer 6: kept; its status comes from Sodir at build time


GASSCO_2024 = "https://gassco.eu/wp-content/uploads/2024/12/Det-norske-gasstransportsystemet-2024.pdf"


def test_committed_config_applies_the_2_1c_answers() -> None:
    """Every stream that reaches Draupner S can go on through Draupner E (Gassco 2024 capacities), so each such
    source has a row to Franpipe/Dunkerque and to Europipe I/Emden; and the hub is named where Kollsnes passes it."""
    model = topology.load_topology()
    rows = {(lk.from_id, lk.to_id, lk.via): lk for lk in model.links}
    hub_e = ("draupner-s", "draupner-e")
    expected = {
        ("nyhamna", "dunkerque"): ("langeled-north", "zeepipe-i", *hub_e, "franpipe"),
        ("nyhamna", "emden"): ("langeled-north", "zeepipe-i", *hub_e, "europipe-i", "europipe-dornum-emden"),
        ("sleipner-a", "dunkerque"): ("zeepipe-i", *hub_e, "franpipe"),
        ("sleipner-a", "emden"): ("zeepipe-i", *hub_e, "europipe-i", "europipe-dornum-emden"),
        ("oseberg", "dunkerque"): ("oseberg-gasstransport", "statpipe-dry-gas", *hub_e, "franpipe"),
        ("oseberg", "emden"): ("oseberg-gasstransport", "statpipe-dry-gas", *hub_e, "europipe-i", "europipe-dornum-emden"),
        ("heimdal", "dunkerque"): ("statpipe-dry-gas", *hub_e, "franpipe"),
        ("heimdal", "emden"): ("statpipe-dry-gas", *hub_e, "europipe-i", "europipe-dornum-emden"),
    }
    for (source, point), via in expected.items():
        row = rows[(source, point, via)]
        assert (row.relation, row.confidence, row.gassled, row.source_url) == (
            "gas_export", "documented", "true", GASSCO_2024), row.label()
        assert "32.4" in row.note and "Gassco 2024" in row.note, row.label()

    paths = topology.landing_paths(model)
    for source in ("nyhamna", "sleipner-a", "oseberg", "heimdal"):
        assert any(lk.from_id == source and "europipe-i" in lk.via for p in paths["emden"] for lk in p), source
        assert any(lk.from_id == source for p in paths["dunkerque"] for lk in p), source
    dunkerque_fields = {p[0].from_id for p in paths["dunkerque"]}
    assert {"ormen-lange", "aasta-hansteen", "dvalin", "sleipner-oest", "sleipner-vest", "gina-krog", "oseberg",
            "heimdal"} <= dunkerque_fields  # e.g. an Ormen Lange outage now reaches Dunkerque

    kollsnes = rows[("kollsnes", "dunkerque", ("zeepipe-iib", "draupner-e", "franpipe"))]
    assert kollsnes.confidence == "data" and "(hub named in 2.1c)" in kollsnes.note
    # Kollsnes already reaches both through Zeepipe IIB -> Draupner E: no row via Zeepipe IIA -> Draupner S.
    assert not [lk for lk in model.links if lk.from_id == "kollsnes" and {"zeepipe-iia", "draupner-s"} <= set(lk.via)]
    assert "55.0" in model.nodes["draupner-s"].note and "54.2" in model.nodes["draupner-e"].note


def test_committed_paths_come_from_whole_rows() -> None:
    """zeepipe-i -> statpipe-dry-gas (the Norpipe rows) and statpipe-dry-gas -> draupner-s (the Kårstø rows) are
    both in rows, but no row sends Zeepipe gas along Statpipe into the Draupner hub, so no path may join them."""
    paths = topology.landing_paths(topology.load_topology())
    printed = [topology.format_path(p) for point_paths in paths.values() for p in point_paths]
    assert not [p for p in printed if "zeepipe-i -> statpipe-dry-gas -> draupner-s" in p]
    assert not [p for p in printed if "zeepipe-i -> statpipe-dry-gas -> europipe-i" in p]
    assert "ekofisk -> norpipe-gas -> emden  [data]" in printed


# ---------------------------------------------------------------------------------------------------
# Writing network.geojson: size check, compact JSON, meta.json merge
# ---------------------------------------------------------------------------------------------------


def test_size_check_refuses_a_file_over_the_limit_and_writes_nothing(tmp_path: Path) -> None:
    network = build(tmp_path)
    public = tmp_path / "public"
    with pytest.raises(publish.NetworkTooLargeError, match="over the limit of 100"):
        publish.publish_network(network, public, max_bytes=100)
    assert not public.exists()
    size = len(publish.network_bytes(network))
    assert publish.publish_network(network, public, max_bytes=size).data_written
    written = (public / "network.geojson").read_bytes()
    assert len(written) == size <= publish.NETWORK_MAX_BYTES
    assert b"\n " not in written  # compact, not indented
    assert NetworkFile.model_validate_json(written) == network
    assert json.loads(written)["type"] == "FeatureCollection"


def test_meta_merge_keeps_the_other_datasets(tmp_path: Path) -> None:
    public = tmp_path / "public"
    public.mkdir()
    others = {
        "outages": DatasetMeta(name="SYNTHETIC outages", as_of=datetime(2026, 12, 8, tzinfo=UTC),
                               source_url="https://umm.gassco.no", history_source_url="https://example.invalid"),
        "storage": DatasetMeta(name="SYNTHETIC storage", as_of=datetime(2026, 12, 7, 5, tzinfo=UTC),
                               source_url="https://agsi.gie.eu", credit="Data: GIE (Gas Infrastructure Europe) AGSI+"),
    }
    checked = datetime(2026, 12, 8, 6, tzinfo=UTC)
    before = MetaFile(generated_at=datetime(2026, 12, 8, tzinfo=UTC), checked_at=checked, datasets=others)
    (public / "meta.json").write_text(before.model_dump_json(indent=2, exclude_none=True), encoding="utf-8")

    network = build(tmp_path)
    assert publish.publish_network(network, public) == publish.PublishResult(True, True)
    meta = MetaFile.model_validate_json((public / "meta.json").read_bytes())
    assert {k: meta.datasets[k] for k in others} == others
    assert meta.checked_at == checked
    entry = meta.datasets["network"]
    assert (entry.name, entry.source_url, entry.as_of) == (
        "Norwegian gas transport network", "https://factmaps.sodir.no", datetime(2026, 3, 1, tzinfo=UTC))
    assert entry.credit is not None and "NLOD" in entry.credit and "data.norge.no/nlod/en/2.0" in entry.credit
    # Same content again: nothing is rewritten.
    assert publish.publish_network(build(tmp_path), public) == publish.PublishResult(False, False)


def test_network_models_reject_inconsistent_properties() -> None:
    base = dict(id="x", type="plant", name="X", country=None, geometry_quality="sodir", source="s", source_url="u",
                members=None, part_of=None, gassled=None, status=None, direction=None, tier=None)
    NetworkFeatureProperties.model_validate(base)
    NetworkFeatureProperties.model_validate({**base, "type": "hub"})
    pipe = {**base, "type": "pipeline", "gassled": False, "direction": "unknown", "tier": "feeder"}
    NetworkFeatureProperties.model_validate(pipe)
    with pytest.raises(ValidationError, match="tier is set for pipelines"):
        NetworkFeatureProperties.model_validate({**pipe, "tier": None})
    with pytest.raises(ValidationError, match="tier is set for pipelines"):
        NetworkFeatureProperties.model_validate({**base, "tier": "trunk"})
    with pytest.raises(ValidationError):
        NetworkFeatureProperties.model_validate({**pipe, "tier": "main"})
    NetworkFeatureProperties.model_validate({**base, "type": "field", "status": "Shut down"})
    with pytest.raises(ValidationError, match="gassled is set for pipelines"):
        NetworkFeatureProperties.model_validate({**base, "type": "pipeline", "direction": "downstream", "tier": "trunk"})
    with pytest.raises(ValidationError, match="direction is set for pipelines"):
        NetworkFeatureProperties.model_validate({**base, "type": "pipeline", "gassled": True, "tier": "trunk"})
    with pytest.raises(ValidationError, match="direction is set for pipelines"):
        NetworkFeatureProperties.model_validate({**base, "direction": "downstream"})
    with pytest.raises(ValidationError):
        NetworkFeatureProperties.model_validate({**base, "type": "pipeline", "gassled": True, "direction": "upstream",
                                                 "tier": "trunk"})
    with pytest.raises(ValidationError, match="status is set for fields"):
        NetworkFeatureProperties.model_validate({**base, "type": "field"})
    for change in ({"country": "DE"}, {"members": []}, {"geometry_quality": "none"}, {"part_of": "y"},
                   {"gassled": True}, {"status": "Producing"}):
        with pytest.raises(ValidationError):
            NetworkFeatureProperties.model_validate({**base, **change})
    feature = {"type": "Feature", "geometry": {"type": "Point", "coordinates": [5.0, 60.0]}, "properties": base}
    with pytest.raises(ValidationError, match="feature ids repeat"):
        NetworkFile.model_validate({"type": "FeatureCollection", "generated_at": NOW, "as_of": NOW,
                                    "features": [feature, feature]})
    with pytest.raises(ValidationError, match="cannot have geometry LineString"):
        NetworkFile.model_validate({"type": "FeatureCollection", "generated_at": NOW, "as_of": NOW, "features": [
            {**feature, "geometry": {"type": "LineString", "coordinates": [[5.0, 60.0], [6.0, 60.0]]}}]})


# ---------------------------------------------------------------------------------------------------
# The Sodir source (httpx.MockTransport, SYNTHETIC records)
# ---------------------------------------------------------------------------------------------------


def fake_arcgis(records: dict[int, list[dict[str, Any]]], *, count_offset: int = 0,
                error: bool = False) -> Callable[[httpx.Request], httpx.Response]:
    """Answer ArcGIS query requests from `records` per layer id, as the FactMaps services do."""

    def handler(request: httpx.Request) -> httpx.Response:
        layer_id = int(urlparse(str(request.url)).path.split("/")[-2])
        params = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        if error:  # ArcGIS reports a bad query with HTTP 200
            return httpx.Response(200, json={"error": {"code": 400, "message": "SYNTHETIC: Invalid query"}})
        rows = records[layer_id]
        if params.get("returnCountOnly") == "true":
            return httpx.Response(200, json={"count": len(rows) + count_offset})
        start, size = int(params["resultOffset"]), int(params["resultRecordCount"])
        page = rows[start:start + size]
        if params["f"] == "geojson":
            return httpx.Response(200, json={"type": "FeatureCollection", "features": [
                {"type": "Feature", "properties": r["properties"], "geometry": r["geometry"]} for r in page]})
        return httpx.Response(200, json={"features": [{"attributes": r["properties"]} for r in page]})

    return handler


def arcgis_records() -> dict[int, list[dict[str, Any]]]:
    data = syn.layers()
    return {sodir.SODIR_LAYERS[key].layer_id: rows for key, rows in data.items()}


def test_sodir_fetch_pages_and_caches_every_layer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sodir, "PAGE_SIZE", 2)  # 3 facilities and 4 pipelines: several pages each
    http = httpx.Client(transport=httpx.MockTransport(fake_arcgis(arcgis_records())))
    paths = sodir.fetch_all(http, tmp_path / "raw")
    assert set(paths) == {"pipelines", "facilities", "fields", "tuf"}
    cached = sodir.load_cached(tmp_path / "raw")
    expected = syn.layers()
    for key in paths:
        assert [r["properties"] for r in cached[key]] == [r["properties"] for r in expected[key]]
    assert cached["tuf"][0]["geometry"] is None


def test_sodir_fetch_fails_on_a_count_mismatch_and_leaves_the_cache(tmp_path: Path) -> None:
    syn.write_layers(tmp_path / "raw")
    before = (tmp_path / "raw" / "pipelines.json").read_text(encoding="utf-8")
    http = httpx.Client(transport=httpx.MockTransport(fake_arcgis(arcgis_records(), count_offset=1)))
    with pytest.raises(sodir.SodirError, match="the server counts"):
        sodir.fetch_all(http, tmp_path / "raw")
    assert (tmp_path / "raw" / "pipelines.json").read_text(encoding="utf-8") == before


def test_sodir_error_with_http_200_raises(tmp_path: Path) -> None:
    http = httpx.Client(transport=httpx.MockTransport(fake_arcgis(arcgis_records(), error=True)))
    with pytest.raises(sodir.SodirError, match="Invalid query"):
        sodir.fetch_all(http, tmp_path / "raw")
    assert not (tmp_path / "raw").exists()


def test_tests_cannot_reach_live_sodir() -> None:
    with pytest.raises(RuntimeError, match="live Sodir"):
        sodir.fetch_all()


# ---------------------------------------------------------------------------------------------------
# The manual job
# ---------------------------------------------------------------------------------------------------


@pytest.fixture
def offline_topology(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> syn.ConfigPaths:
    """`--job topology` offline: SYNTHETIC config and layers, data/public/ in tmp_path, a fixed clock."""
    raw = tmp_path / "raw_sodir"
    paths = syn.write_config(tmp_path / "config")
    monkeypatch.setattr(sodir, "RAW_DIR", raw)
    monkeypatch.setattr(sodir, "fetch_all", lambda: syn.write_layers(raw))
    monkeypatch.setattr(topology, "NODES_PATH", paths.nodes)
    monkeypatch.setattr(topology, "TOPOLOGY_PATH", paths.topology)
    monkeypatch.setattr(topology, "ALIASES_PATH", paths.aliases)
    monkeypatch.setattr(topology, "load_landing_points", lambda: syn.LANDING_POINTS)
    monkeypatch.setattr(topology, "load_umm_asset_names", lambda: set(syn.UMM_NAMES))
    monkeypatch.setattr(topology, "utc_now", lambda: NOW)
    monkeypatch.setattr(publish, "PUBLIC_DIR", tmp_path / "public")
    return paths


def test_job_topology_writes_network_and_meta(offline_topology: syn.ConfigPaths, tmp_path: Path,
                                               caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    assert run.main(["--job", "topology"]) == 0
    network = NetworkFile.model_validate_json((tmp_path / "public" / "network.geojson").read_bytes())
    assert len(network.features) == 14  # 13 ids + the link line-b--alpha-point
    meta = MetaFile.model_validate_json((tmp_path / "public" / "meta.json").read_bytes())
    assert set(meta.datasets) == {"network"}
    assert "Unmapped: Mystery Asset" in caplog.text


def test_job_topology_fails_on_a_violation_and_writes_nothing(offline_topology: syn.ConfigPaths, tmp_path: Path,
                                                              caplog: pytest.LogCaptureFixture) -> None:
    offline_topology.aliases.write_text(syn.ALIASES_CSV.replace("Delta,delta-field", "Delta,nowhere"), encoding="utf-8")
    assert run.main(["--job", "topology"]) == 1
    assert "target 'nowhere' is not in topology_nodes.csv" in caplog.text
    assert not (tmp_path / "public").exists()
