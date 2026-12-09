"""SYNTHETIC topology config and Sodir layers for tests: made-up ids, names, coordinates and npdids.

The config is a tiny network with every kind of row the real one has:

    delta-field --line-a--> gamma-plant --line-b--> alpha-point   (line-b ends 5.6 km short: a schematic link)
    epsilon-field --member_of--> eta-group --processing--> gamma-plant --line-c (schematic)--> beta-point
    zeta-field --line-d, member_of--> eta-group                     (gassled false: line-d is outside Gassled)
    gamma-plant --line-b--> theta-hub --line-e (schematic)--> beta-point   (a hub in a via chain)

The layers copy the layout of the real cache (data/raw/sodir/<key>.json, pipeline/sources/sodir.py): the
attribute names are Sodir's, the values are not. write_config() writes the three CSV files with optional text
replacements, so a test breaks one rule at a time.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipeline.transform.topology import LandingPointRef

NODES_CSV = """\
id,type,name,geometry,sodir_ids,source_url,note
alpha-point,landing_point,Alpha Point,sodir_facility,9001,https://factpages.sodir.no/facility/pageview/fixed/all/9001,SYNTHETIC
beta-point,landing_point,Beta Point,sodir_facility,9002,https://example.invalid/synthetic/beta,SYNTHETIC
gamma-plant,plant,Gamma Plant,sodir_facility,9003,https://example.invalid/synthetic/gamma,SYNTHETIC
delta-field,field,Delta,sodir_field,8001,https://factpages.sodir.no/field/pageview/all/8001,SYNTHETIC
epsilon-field,field,Epsilon,sodir_field,8002,https://example.invalid/synthetic/epsilon,SYNTHETIC
zeta-field,field,Zeta,sodir_field,8003,https://example.invalid/synthetic/zeta,SYNTHETIC
eta-group,group,Eta Group,none,,https://example.invalid/synthetic/eta,SYNTHETIC group of Epsilon and Zeta
line-a,pipeline,Line A,sodir_pipeline,7001,https://factpages.sodir.no/tuf/pageview/pipeline/all/7001,SYNTHETIC
line-b,pipeline,Line B,sodir_pipeline,7002,https://factpages.sodir.no/tuf/pageview/tuf/6001,SYNTHETIC
line-c,pipeline,Line C,schematic,facility:9003;facility:9002,https://example.invalid/synthetic/line-c,SYNTHETIC
line-d,pipeline,Line D,sodir_pipeline,7003,https://example.invalid/synthetic/line-d,SYNTHETIC
theta-hub,hub,Theta Hub,sodir_facility,9004,https://example.invalid/synthetic/theta,SYNTHETIC platform on line-b
line-e,pipeline,Line E,schematic,facility:9004;facility:9002,https://example.invalid/synthetic/line-e,SYNTHETIC
"""

TOPOLOGY_CSV = """\
from_id,from_type,to_id,to_type,via_pipeline_id,relation,source,source_url,confidence,note,gassled
delta-field,field,gamma-plant,plant,line-a,processing,SYNTHETIC: Sodir from/to,https://example.invalid/synthetic/1,data,,true
eta-group,group,gamma-plant,plant,,processing,SYNTHETIC: a text,https://example.invalid/synthetic/2,documented,,true
epsilon-field,field,eta-group,group,,member_of,SYNTHETIC: a guess,https://example.invalid/synthetic/3,inferred,SYNTHETIC: assumed,true
zeta-field,field,eta-group,group,line-d,member_of,SYNTHETIC: a text,https://example.invalid/synthetic/4,documented,,false
gamma-plant,plant,alpha-point,landing_point,line-b,gas_export,SYNTHETIC: Sodir from/to,https://example.invalid/synthetic/5,data,,true
gamma-plant,plant,beta-point,landing_point,line-c,gas_export,SYNTHETIC: a text,https://example.invalid/synthetic/6,documented,,true
gamma-plant,plant,beta-point,landing_point,line-b;theta-hub;line-e,gas_export,SYNTHETIC: a text,https://example.invalid/synthetic/7,documented,,true
"""

ALIASES_CSV = """\
umm_asset_name,topology_id,note,confidence,source_url
Delta,delta-field,SYNTHETIC: name match,data,https://example.invalid/synthetic/a
Gamma Plant,gamma-plant,SYNTHETIC: name match,data,https://example.invalid/synthetic/b
Eta Group,eta-group,SYNTHETIC: a group,documented,https://example.invalid/synthetic/c
Mystery Asset,unmapped,SYNTHETIC: no source names it,inferred,
"""

UMM_NAMES = {"Delta", "Gamma Plant", "Eta Group", "Mystery Asset"}
LANDING_POINTS = [LandingPointRef("alpha-point", "Alpha Point", "DE"), LandingPointRef("beta-point", "Beta Point", "GB")]

# "date updated" values, ms since epoch: the newest (a pipeline's) is the network's as_of.
JAN_1_2026_MS = 1_767_225_600_000  # 2026-01-01T00:00:00Z
MAR_1_2026_MS = 1_772_323_200_000  # 2026-03-01T00:00:00Z


def _square(lon: float, lat: float, half: float) -> list[list[float]]:
    return [[lon - half, lat - half], [lon + half, lat - half], [lon + half, lat + half], [lon - half, lat + half],
            [lon - half, lat - half]]


def _facility(npdid: int, name: str, lon: float, lat: float, nation: str) -> dict[str, Any]:
    return {"properties": {"OBJECTID": npdid, "fclNpdidFacility": npdid, "fclName": name, "fclNationCode2": nation,
                           "fclDateUpdated": JAN_1_2026_MS},
            "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def _field(npdid: int, name: str, geometry: dict[str, Any], status: str = "Producing") -> dict[str, Any]:
    # fldCurrentActivitySatus: Sodir's attribute name, misspelt as published.
    return {"properties": {"OBJECTID": npdid, "fldNpdidField": npdid, "fldName": name, "fldDateUpdated": JAN_1_2026_MS,
                           "fldCurrentActivitySatus": status},
            "geometry": geometry}


def _pipeline(npdid: int, geometry: dict[str, Any] | None, updated: int = JAN_1_2026_MS) -> dict[str, Any]:
    return {"properties": {"OBJECTID": npdid, "pplNpdidPipeline": npdid, "pplName": f"SYNTHETIC {npdid}",
                           "pplDateUpdated": updated},
            "geometry": geometry}


def layers() -> dict[str, list[dict[str, Any]]]:
    """The four cached layers, {key: features}, as sodir.load_cached returns them."""
    # line-a: Delta (4.0, 60.5) -> Gamma (5.0, 60.0), with 9 collinear points between that simplify away.
    line_a = [[4.0 + i / 10, 60.5 - i / 20] for i in range(11)]
    return {
        "facilities": [
            _facility(9001, "ALPHA", 5.0, 55.0, "DE"),
            _facility(9002, "BETA", 3.0, 54.0, "GB"),
            _facility(9003, "GAMMA", 5.0, 60.0, "NO"),
            _facility(9004, "THETA", 5.0, 57.5, "NO"),  # on line-b
        ],
        "fields": [
            _field(8001, "DELTA", {"type": "Polygon", "coordinates": [_square(4.0, 60.5, 0.1)]}),
            _field(8002, "EPSILON", {"type": "MultiPolygon",
                                     "coordinates": [[_square(6.0, 60.0, 0.1)], [_square(6.3, 60.0, 0.05)]]}),
            _field(8003, "ZETA", {"type": "Polygon", "coordinates": [_square(6.5, 61.5, 0.1)]}, status="Shut down"),
        ],
        "pipelines": [
            _pipeline(7001, {"type": "LineString", "coordinates": line_a}),
            # line-b ends at latitude 55.05, 5.6 km north of Alpha: the build adds the link line-b--alpha-point.
            _pipeline(7002, {"type": "LineString", "coordinates": [[5.0, 60.0], [5.0, 57.5], [5.0, 55.05]]},
                      updated=MAR_1_2026_MS),
            _pipeline(7003, {"type": "MultiLineString",
                             "coordinates": [[[6.5, 61.5], [6.0, 61.0]], [[6.0, 61.0], [5.5, 60.6]]]}),
            _pipeline(7005, None),  # a record without a track, as Sodir has a few
        ],
        "tuf": [{"properties": {"OBJECTID": 1, "tufNpdidTuf": 6001, "tufName": "SYNTHETIC TUF"}, "geometry": None}],
    }


@dataclass(frozen=True)
class ConfigPaths:
    nodes: Path
    topology: Path
    aliases: Path


def write_config(directory: Path, *, nodes: str = NODES_CSV, topology: str = TOPOLOGY_CSV,
                 aliases: str = ALIASES_CSV) -> ConfigPaths:
    """Write the three synthetic config files to `directory` (pass edited text to break a rule)."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = ConfigPaths(directory / "topology_nodes.csv", directory / "topology.csv", directory / "asset_aliases.csv")
    for path, text in ((paths.nodes, nodes), (paths.topology, topology), (paths.aliases, aliases)):
        path.write_text(text, encoding="utf-8")
    return paths


def write_layers(raw_dir: Path, data: dict[str, list[dict[str, Any]]] | None = None) -> None:
    """Write the layers as the Sodir cache files, so sodir.load_cached reads them."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    for key, features in (data or layers()).items():
        payload = {"url": "SYNTHETIC test fixture, not Sodir data", "fetched_at": "2026-12-08T12:00:00Z",
                   "features": features}
        (raw_dir / f"{key}.json").write_text(json.dumps(payload), encoding="utf-8")
