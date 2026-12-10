"""Network topology: three hand-kept config files plus Sodir geometry -> network.geojson.

Inputs (all in pipeline/config/):
- topology_nodes.csv: every id with its type, name and where its geometry comes from (a Sodir field, facility
  or pipeline npdid, or the end points of a schematic line). The node registry; ids follow Gassco's ASCII
  spelling of Norwegian letters (å -> aa, ø -> oe, æ -> ae), so they match the outage asset ids.
- topology.csv: the links, one row per field -> plant, plant -> landing point, member -> group or import,
  with the pipelines in between (`via_pipeline_id`, upstream first, ";"-separated), the source of each link
  and its confidence: "data" (Sodir from/to facility attributes), "documented" (an official text: a Sodir
  fact page text, the Gassled tariff regulation on Lovdata) or "inferred" (explained in the note).
  `gassled` ("true"/"false") says whether the route runs in Gassled, the system Gassco operates: "false" for the
  routes through UK systems (FLAGS, FUKA into SEGAL at St Fergus) and other routes outside Gassled. Every pipeline
  takes the value of the rows it is used in, which must agree, and carries it into network.geojson.
  A via chain may also name a hub (a platform where gas changes pipeline, e.g. Draupner S/E), where a source
  states that hop.
- asset_aliases.csv: every asset_name the Gassco UMMs use -> a topology id, or the explicit id "unmapped".

Relations, and which of them carry gas towards a landing point (the "flow" graph used for paths and cycles):
- processing: a field or group -> a plant (a processing plant, or a platform that processes the gas). Flow.
- gas_export: a plant, field or group -> a landing point. Flow.
- member_of: a field -> a group (flow: the field's gas goes where the group's does), or a pipeline -> a group
  (a classification such as a Gassled tariff area; not flow).
- gas_import: gas sent to a field for injection. Not flow: it runs against the export direction.

Why validation collects every violation before failing: the tables are checked by hand, and a run that stops
at the first problem would make that a loop of one fix per run. validate() and check_features() return
every violation; build() raises TopologyError listing all of them, and nothing is written.

Field features carry Sodir's activity status (fldCurrentActivitySatus, e.g. "Producing", "Shut down") as
`status`, read from the data, so a field such as Heimdal can stay in the map for old UMMs and be shown as shut down.

Geometry: Sodir's records, simplified with Douglas-Peucker at SIMPLIFY_TOLERANCE_DEG (about Sodir's own
+/-50 m detail level) and rounded to COORD_DECIMALS. Where a pipeline in Sodir ends more than LINK_GAP_KM from
the plant or landing point a row says it reaches, a straight "link" feature closes the gap, with id
"<pipeline>--<node>", geometry_quality "schematic" and part_of = the pipeline (Sodir leaves out tracks within
500 m of facilities, and some onshore ends are not in Sodir at all). A row's note says why each such gap exists.

Direction (Phase 2.3): Sodir's line geometry has no guaranteed direction, so after simplification each part of
each pipeline is turned to run the way the gas moves, read from the via chains (orient_pipelines), and the
feature says `direction: "downstream"`; where rows disagree or a part is not covered, it says "unknown" and the
coordinates stay as they were. Only the order of the coordinates changes, never their values.
"""

from __future__ import annotations

import csv
import logging
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipeline.models import NetworkFeature, NetworkFile
from pipeline.sources import acer, gassco
from pipeline.transform import flows

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "pipeline" / "config"
NODES_PATH = CONFIG_DIR / "topology_nodes.csv"
TOPOLOGY_PATH = CONFIG_DIR / "topology.csv"
ALIASES_PATH = CONFIG_DIR / "asset_aliases.csv"

NODE_COLUMNS = ["id", "type", "name", "geometry", "sodir_ids", "source_url", "note"]
TOPOLOGY_COLUMNS = ["from_id", "from_type", "to_id", "to_type", "via_pipeline_id", "relation", "source",
                    "source_url", "confidence", "note", "gassled"]
# The brief's three columns, plus confidence and source_url so an alias is checked like a topology row.
ALIAS_COLUMNS = ["umm_asset_name", "topology_id", "note", "confidence", "source_url"]

NODE_TYPES = ("field", "plant", "pipeline", "landing_point", "group", "hub")
VIA_TYPES = ("pipeline", "hub")  # what a via chain may name
GASSLED_VALUES = ("true", "false")
RELATIONS = ("processing", "gas_export", "member_of", "gas_import")
CONFIDENCES = ("data", "documented", "inferred")
UNMAPPED = "unmapped"  # alias target for a UMM name that cannot be mapped with a source

# Which geometry source each node type may use (topology_nodes.csv `geometry`).
GEOMETRY_BY_TYPE: dict[str, set[str]] = {
    "field": {"sodir_field"},
    "plant": {"sodir_facility"},
    "landing_point": {"sodir_facility"},
    "pipeline": {"sodir_pipeline", "schematic"},
    "group": {"none"},
    "hub": {"sodir_facility"},
}
# Which node types each relation joins: (allowed from types, allowed to types).
RELATION_TYPES: dict[str, tuple[set[str], set[str]]] = {
    "processing": ({"field", "group"}, {"plant"}),
    "gas_export": ({"plant", "field", "group"}, {"landing_point"}),
    "member_of": ({"field", "pipeline"}, {"group"}),
    "gas_import": ({"group", "plant", "pipeline"}, {"field"}),
}

# Sodir states a detail level of +/-50 m for its pipeline layer. 0.0005 degrees is 56 m north-south and about
# 28 m east-west at 60 N, so the simplified lines stay within Sodir's own accuracy.
SIMPLIFY_TOLERANCE_DEG = 0.0005
COORD_DECIMALS = 4  # 0.0001 degrees = 11 m north-south: well inside the simplification tolerance
LINK_GAP_KM = 1.0  # Sodir leaves out the last 500 m at facilities; a gap above 1 km is a missing segment
EARTH_RADIUS_KM = 6371.0088  # mean Earth radius (IUGG), for the haversine distance

_SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# Sodir FactPages URLs cited in the config, and the cached layer (and its id attribute) each one points into.
_CITATIONS = (
    (re.compile(r"factpages\.sodir\.no/field/pageview/all/(\d+)"), "fields", "fldNpdidField"),
    (re.compile(r"factpages\.sodir\.no/facility/pageview/fixed/all/(\d+)"), "facilities", "fclNpdidFacility"),
    (re.compile(r"factpages\.sodir\.no/tuf/pageview/tuf/(\d+)"), "tuf", "tufNpdidTuf"),
    (re.compile(r"factpages\.sodir\.no/tuf/pageview/pipeline/all/(\d+)"), "pipelines", "pplNpdidPipeline"),
)
_DATE_ATTRIBUTES = {"fields": "fldDateUpdated", "facilities": "fclDateUpdated", "pipelines": "pplDateUpdated"}

Point = tuple[float, float]  # (lon, lat)
SodirLayers = Mapping[str, Sequence[Mapping[str, Any]]]


class TopologyError(ValueError):
    """The topology config, or the network built from it, breaks one or more rules; all are listed."""

    def __init__(self, violations: Sequence[str]) -> None:
        self.violations = list(violations)
        lines = "\n".join(f"  - {v}" for v in self.violations)
        super().__init__(f"{len(self.violations)} topology violation(s):\n{lines}")


@dataclass(frozen=True)
class Node:
    id: str
    type: str
    name: str
    geometry: str
    sodir_ids: tuple[str, ...]
    source_url: str
    note: str


@dataclass(frozen=True)
class Link:
    """One row of topology.csv; `line` is its line in the file, for messages."""

    from_id: str
    from_type: str
    to_id: str
    to_type: str
    via: tuple[str, ...]
    relation: str
    source: str
    source_url: str
    confidence: str
    note: str
    gassled: str  # "true" / "false" as written; validate() rejects anything else
    line: int

    @property
    def chain(self) -> tuple[str, ...]:
        """from, the via pipelines in order, to."""
        return (self.from_id, *self.via, self.to_id)

    @property
    def is_flow(self) -> bool:
        """Does gas flow from `from_id` towards `to_id` along this row (see the module docstring)?"""
        if self.relation in ("processing", "gas_export"):
            return True
        return self.relation == "member_of" and self.from_type == "field"

    def label(self) -> str:
        via = f" via {';'.join(self.via)}" if self.via else ""
        return f"topology.csv line {self.line}: {self.from_id} -> {self.to_id}{via} ({self.relation})"


@dataclass(frozen=True)
class Alias:
    umm_asset_name: str
    topology_id: str
    note: str
    confidence: str
    source_url: str
    line: int


@dataclass(frozen=True)
class Topology:
    nodes: dict[str, Node]  # in file order
    links: list[Link]
    aliases: list[Alias]
    # Problems found while reading (repeated ids), reported by validate() with everything else.
    load_violations: tuple[str, ...] = ()


@dataclass(frozen=True)
class LandingPointRef:
    """The parts of a points.yaml landing point the topology checks against."""

    id: str
    name: str
    country: str


# ---------------------------------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------------------------------


def _read_csv(path: Path, columns: list[str]) -> list[tuple[int, dict[str, str]]]:
    """Rows with their line numbers. A header that is not exactly `columns` raises: reading by name from a file
    with a renamed or missing column would silently give empty values."""
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != columns:
            raise TopologyError([f"{path.name} has columns {reader.fieldnames}, expected {columns}"])
        rows = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise TopologyError([f"{path.name} line {reader.line_num}: wrong number of columns"])
            rows.append((reader.line_num, {k: v.strip() for k, v in row.items()}))
        return rows


def _split(value: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in value.split(";") if part.strip())


def load_topology(
    nodes_path: Path | None = None, topology_path: Path | None = None, aliases_path: Path | None = None
) -> Topology:
    """Read the three config files (the module-level paths by default, so tests can point elsewhere)."""
    nodes: dict[str, Node] = {}
    repeated: list[str] = []
    for line, row in _read_csv(nodes_path or NODES_PATH, NODE_COLUMNS):
        node = Node(row["id"], row["type"], row["name"], row["geometry"], _split(row["sodir_ids"]),
                    row["source_url"], row["note"])
        if node.id in nodes:
            repeated.append(f"topology_nodes.csv line {line}: id {node.id!r} is listed twice")
        nodes.setdefault(node.id, node)
    links = [
        Link(row["from_id"], row["from_type"], row["to_id"], row["to_type"], _split(row["via_pipeline_id"]),
             row["relation"], row["source"], row["source_url"], row["confidence"], row["note"], row["gassled"], line)
        for line, row in _read_csv(topology_path or TOPOLOGY_PATH, TOPOLOGY_COLUMNS)
    ]
    return Topology(nodes, links, load_aliases(aliases_path), tuple(repeated))


def load_aliases(path: Path | None = None) -> list[Alias]:
    """asset_aliases.csv (ALIASES_PATH by default): every UMM asset_name -> a topology id or UNMAPPED.

    Also read by the hourly job (pipeline/transform/outages.py), which gives each outage its topology_id from it.
    """
    return [
        Alias(row["umm_asset_name"], row["topology_id"], row["note"], row["confidence"], row["source_url"], line)
        for line, row in _read_csv(path or ALIASES_PATH, ALIAS_COLUMNS)
    ]


def load_landing_points(path: Path | None = None) -> list[LandingPointRef]:
    """The landing points of pipeline/config/points.yaml, read and validated by flows.load_points."""
    return [LandingPointRef(p.id, p.name, p.country) for p in flows.load_points(path).landing_points]


def load_umm_asset_names(paths: Iterable[Path] | None = None) -> set[str]:
    """Every asset_name in the committed UMM stores (the ACER history and the Atom store).

    Read straight from the CSV column rather than through outages.load_store: only the names are needed, and
    the stores' full validation is the hourly job's work.
    """
    names: set[str] = set()
    for path in paths if paths is not None else (acer.HISTORY_PATH, gassco.STORE_PATH):
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if "asset_name" not in (reader.fieldnames or []):
                raise ValueError(f"{path} has no asset_name column: {reader.fieldnames}")
            names.update(row["asset_name"] for row in reader)
    return names


def utc_now() -> datetime:
    """The clock for generated_at; tests replace it."""
    return datetime.now(UTC)


# ---------------------------------------------------------------------------------------------------
# Validation of the config
# ---------------------------------------------------------------------------------------------------


def validate(
    topology: Topology,
    landing_points: Sequence[LandingPointRef],
    umm_names: set[str] | None,
    layers: SodirLayers | None = None,
) -> list[str]:
    """Every rule the config breaks, as messages; an empty list means it is consistent.

    `umm_names` None skips the "every UMM name has an alias" rule (for checks without the stores); `layers`
    None skips the rules that need Sodir's records (cited npdids exist).
    """
    violations = list(topology.load_violations)
    violations += _check_nodes(topology)
    violations += _check_links(topology)
    violations += _check_landing_points(topology, landing_points)
    violations += _check_aliases(topology, umm_names)
    violations += _check_orphans(topology)
    violations += _check_gassled(topology)
    violations += _check_flow_graph(topology)
    if layers is not None:
        violations += _check_citations(topology, layers)
    return violations


def _check_nodes(topology: Topology) -> list[str]:
    violations = []
    for node in topology.nodes.values():
        where = f"topology_nodes.csv {node.id!r}"
        if not _SLUG_RE.match(node.id):
            violations.append(f"{where}: id is not a lowercase ASCII slug")
        if node.id == UNMAPPED:
            violations.append(f"{where}: {UNMAPPED!r} is reserved for aliases without a mapping")
        if node.type not in NODE_TYPES:
            violations.append(f"{where}: type {node.type!r} is not one of {NODE_TYPES}")
            continue
        if node.geometry not in GEOMETRY_BY_TYPE[node.type]:
            violations.append(f"{where}: a {node.type} cannot have geometry {node.geometry!r} "
                              f"(allowed: {sorted(GEOMETRY_BY_TYPE[node.type])})")
        if not node.name:
            violations.append(f"{where}: no name")
        if not node.source_url:
            violations.append(f"{where}: no source_url")
        if node.geometry in ("sodir_field", "sodir_facility") and len(node.sodir_ids) != 1:
            violations.append(f"{where}: {node.geometry} needs exactly one Sodir npdid, got {list(node.sodir_ids)}")
        if node.geometry == "sodir_pipeline" and not node.sodir_ids:
            violations.append(f"{where}: sodir_pipeline needs at least one Sodir npdid")
        if node.geometry.startswith("sodir_") and not all(i.isdigit() for i in node.sodir_ids):
            violations.append(f"{where}: Sodir npdids must be numbers, got {list(node.sodir_ids)}")
        if node.geometry == "schematic":
            violations += _check_schematic_refs(topology, node)
        if node.geometry == "none" and node.sodir_ids:
            violations.append(f"{where}: geometry 'none' takes no sodir_ids")
    return violations


def _check_schematic_refs(topology: Topology, node: Node) -> list[str]:
    where = f"topology_nodes.csv {node.id!r}"
    if len(node.sodir_ids) < 2:
        return [f"{where}: a schematic line needs two or more points (facility:<npdid> or nearest:<pipeline id>)"]
    violations = []
    for position, ref in enumerate(node.sodir_ids):
        kind, _, value = ref.partition(":")
        if kind == "facility" and value.isdigit():
            continue
        first_of_two = position == 0 and node.sodir_ids[1].startswith("facility:")
        if kind == "nearest" and (position > 0 or first_of_two):
            target = topology.nodes.get(value)
            if target is None or target.geometry != "sodir_pipeline":
                violations.append(f"{where}: {ref!r} must name a pipeline with Sodir geometry")
            continue
        violations.append(f"{where}: {ref!r} is not facility:<npdid> or nearest:<pipeline id> (first only if a facility follows)")
    return violations


def _check_links(topology: Topology) -> list[str]:
    violations = []
    nodes = topology.nodes
    for link in topology.links:
        where = link.label()
        if not link.from_id or not link.to_id:
            violations.append(f"{where}: a row needs both ends (from_id and to_id)")
        for end, node_id, declared in (("from", link.from_id, link.from_type), ("to", link.to_id, link.to_type)):
            node = nodes.get(node_id)
            if node_id and node is None:
                violations.append(f"{where}: {end}_id {node_id!r} is not in topology_nodes.csv")
            elif node is not None and node.type != declared:
                violations.append(f"{where}: {end}_type {declared!r} but {node_id!r} is a {node.type}")
        for pipeline_id in link.via:
            node = nodes.get(pipeline_id)
            if node is None:
                violations.append(f"{where}: via {pipeline_id!r} is not in topology_nodes.csv")
            elif node.type not in VIA_TYPES:
                violations.append(f"{where}: via {pipeline_id!r} is a {node.type}, not a pipeline or hub")
        if link.gassled not in GASSLED_VALUES:
            violations.append(f"{where}: gassled {link.gassled!r} is not one of {GASSLED_VALUES}")
        if len(set(link.chain)) != len(link.chain):
            violations.append(f"{where}: an id appears twice in the chain {list(link.chain)}")
        if link.relation not in RELATIONS:
            violations.append(f"{where}: relation {link.relation!r} is not one of {RELATIONS}")
        else:
            from_types, to_types = RELATION_TYPES[link.relation]
            if link.from_type not in from_types or link.to_type not in to_types:
                violations.append(f"{where}: {link.relation} joins {sorted(from_types)} -> {sorted(to_types)}, "
                                  f"not {link.from_type} -> {link.to_type}")
            if link.relation == "member_of" and link.from_type == "pipeline" and link.via:
                violations.append(f"{where}: a pipeline's membership of a group takes no via pipelines")
        if link.confidence not in CONFIDENCES:
            violations.append(f"{where}: confidence {link.confidence!r} is not one of {CONFIDENCES}")
        if link.confidence == "inferred" and not link.note:
            violations.append(f"{where}: an inferred row must explain itself in the note")
        if not link.source or not link.source_url:
            violations.append(f"{where}: every row cites a source (source and source_url)")
    seen: Counter[tuple[str, ...]] = Counter((lk.from_id, lk.to_id, lk.relation, *lk.via) for lk in topology.links)
    for key, count in seen.items():
        if count > 1:
            violations.append(f"topology.csv: the row {key[0]} -> {key[1]} ({key[2]}) via {list(key[3:])} "
                              f"is listed {count} times")
    for group in (n for n in nodes.values() if n.type == "group"):
        if not any(lk.relation == "member_of" and lk.to_id == group.id for lk in topology.links) and not any(
            lk.from_id == group.id for lk in topology.links
        ):
            violations.append(f"group {group.id!r} has no members and no links")
    return violations


def _check_landing_points(topology: Topology, landing_points: Sequence[LandingPointRef]) -> list[str]:
    violations = []
    for point in landing_points:
        node = topology.nodes.get(point.id)
        if node is None:
            violations.append(f"points.yaml landing point {point.id!r} is not in topology_nodes.csv")
        elif node.type != "landing_point":
            violations.append(f"points.yaml landing point {point.id!r} is a {node.type} in topology_nodes.csv")
        elif node.name != point.name:
            violations.append(f"landing point {point.id!r}: name {node.name!r} differs from points.yaml {point.name!r}")
    configured = {p.id for p in landing_points}
    for node in topology.nodes.values():
        if node.type == "landing_point" and node.id not in configured:
            violations.append(f"landing point {node.id!r} is not in points.yaml (its country would be unknown)")
    return violations


def _check_aliases(topology: Topology, umm_names: set[str] | None) -> list[str]:
    violations = []
    counts = Counter(a.umm_asset_name for a in topology.aliases)
    for name, count in counts.items():
        if count > 1:
            violations.append(f"asset_aliases.csv: {name!r} is listed {count} times")
    for alias in topology.aliases:
        where = f"asset_aliases.csv line {alias.line} ({alias.umm_asset_name!r})"
        if alias.topology_id != UNMAPPED and alias.topology_id not in topology.nodes:
            violations.append(f"{where}: target {alias.topology_id!r} is not in topology_nodes.csv")
        if alias.confidence not in CONFIDENCES:
            violations.append(f"{where}: confidence {alias.confidence!r} is not one of {CONFIDENCES}")
        if alias.confidence == "inferred" and not alias.note:
            violations.append(f"{where}: an inferred alias must explain itself in the note")
        if alias.topology_id != UNMAPPED and not alias.source_url:
            violations.append(f"{where}: a mapped alias cites a source_url")
        if umm_names is not None and alias.umm_asset_name not in umm_names:
            violations.append(f"{where}: no UMM in the committed stores uses this name")
    if umm_names is not None:
        for name in sorted(umm_names - set(counts)):
            violations.append(f"UMM asset name {name!r} has no row in asset_aliases.csv (map it, or to {UNMAPPED!r})")
    return violations


def _check_orphans(topology: Topology) -> list[str]:
    """Every pipeline and hub sits inside some row's via chain, so it has an upstream and a downstream end."""
    used = {pipeline_id for link in topology.links for pipeline_id in link.via}
    return [
        f"{node.type} {node.id!r} is in no row's via_pipeline_id, so nothing says what it connects (orphan)"
        for node in topology.nodes.values()
        if node.type in VIA_TYPES and node.id not in used
    ]


def pipeline_rows(topology: Topology) -> dict[str, list[Link]]:
    """The rows each pipeline is used in: in a via chain, or as the member of a group (Gassled area rows)."""
    rows: dict[str, list[Link]] = defaultdict(list)
    for link in topology.links:
        for node_id in (*link.via, link.from_id):
            node = topology.nodes.get(node_id)
            if node is not None and node.type == "pipeline":
                rows[node_id].append(link)
    return rows


def pipeline_gassled(topology: Topology) -> dict[str, bool]:
    """Each pipeline's `gassled`, from the rows it is used in (validate() checks that they agree)."""
    return {pid: links[0].gassled == "true" for pid, links in pipeline_rows(topology).items()}


# The map's hierarchy (Phase 2.5): which pipelines are drawn as trunks. The group and the named lines are
# topology ids; the rule itself is in pipeline_tiers.
TRUNK_GROUP = "gassled-area-d"
# Named trunks: the big lines that are not last in a landing row. Polarled and Langeled North carry gas from the
# Norwegian Sea and Nyhamna south. Åsgard Transport and Statpipe rich gas are the big rich-gas lines into Kårstø, the
# Kårstø counterpart of Polarled into Nyhamna (Conrad's decision, Phase 3a): a rich-gas line ends at a plant, so the
# landing-row rule alone leaves them feeders.
TRUNK_NAMED = ("polarled", "langeled-north", "aasgard-transport", "statpipe-rich-gas")


def pipeline_tiers(
    topology: Topology, group: str = TRUNK_GROUP, named: Sequence[str] = TRUNK_NAMED
) -> dict[str, str]:
    """"trunk" or "feeder" for every pipeline node: what the map draws bright and wide, or thin and faint.

    Trunk = a member of `group` (Gassled area D, the dry-gas export system), the last pipeline of a row that ends
    at a landing point (the line that lands the gas), or one of `named` (Polarled and Langeled North: the main
    lines from the Norwegian Sea, which are not last in a landing row; Åsgard Transport and Statpipe rich gas: the
    big rich-gas lines into Kårstø). Feeder = every other pipeline: the lines from fields to plants, hubs and
    trunks. A rule on the rows, not a list, so a new row places its line itself.
    """
    trunks = set(named)
    for link in topology.links:
        if link.relation == "member_of" and link.to_id == group and link.from_type == "pipeline":
            trunks.add(link.from_id)
        if link.to_type == "landing_point" and link.via:
            last = topology.nodes.get(link.via[-1])
            if last is not None and last.type == "pipeline":
                trunks.add(last.id)
    return {node.id: "trunk" if node.id in trunks else "feeder"
            for node in topology.nodes.values() if node.type == "pipeline"}


def _check_gassled(topology: Topology) -> list[str]:
    """A pipeline is either in Gassled or not: all rows that use it give the same `gassled`."""
    violations = []
    for pipeline_id, links in pipeline_rows(topology).items():
        values = {link.gassled for link in links}
        if len(values) > 1:
            lines = ", ".join(f"line {link.line} {link.gassled}" for link in links)
            violations.append(f"pipeline {pipeline_id!r} has gassled true in some rows and false in others ({lines})")
    return violations


def flow_edges(topology: Topology) -> dict[str, set[str]]:
    """The flow graph at pipeline level: each flow row's chain, from -> via... -> to, as directed edges."""
    edges: dict[str, set[str]] = defaultdict(set)
    for link in topology.links:
        if link.is_flow:
            for a, b in zip(link.chain, link.chain[1:], strict=False):
                edges[a].add(b)
    return edges


def _check_flow_graph(topology: Topology) -> list[str]:
    """The flow graph runs one way, fields -> landing points: no cycles, nothing leaves a landing point."""
    violations = []
    edges = flow_edges(topology)
    for node_id in sorted(edges):
        node = topology.nodes.get(node_id)
        if node is not None and node.type == "landing_point" and edges[node_id]:
            violations.append(f"landing point {node_id!r} has outgoing flow to {sorted(edges[node_id])}")
    for cycle in find_cycles(edges):
        violations.append(f"the flow graph has a cycle: {' -> '.join(cycle)}")
    return violations


def find_cycles(edges: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """One cycle per back edge found by depth-first search, each as [a, b, ..., a]. Empty: the graph is acyclic."""
    state: dict[str, int] = {}  # 1 = on the current path, 2 = done
    stack: list[str] = []
    cycles: list[list[str]] = []

    def visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            if state.get(nxt) == 1:
                cycles.append(stack[stack.index(nxt):] + [nxt])
            elif nxt not in state:
                visit(nxt)
        stack.pop()
        state[node] = 2

    for start in sorted(edges):
        if start not in state:
            visit(start)
    return cycles


def _check_citations(topology: Topology, layers: SodirLayers) -> list[str]:
    """Every Sodir FactPages URL cited in the config points at a record in the cached layers."""
    known = {
        key: {record["properties"].get(attribute) for record in layers[key]}
        for _, key, attribute in _CITATIONS
    }
    cited: list[tuple[str, str]] = [(f"topology_nodes.csv {n.id!r}", n.source_url) for n in topology.nodes.values()]
    cited += [(lk.label(), lk.source_url) for lk in topology.links]
    cited += [(f"asset_aliases.csv line {a.line}", a.source_url) for a in topology.aliases]
    violations = []
    for where, url in cited:
        for pattern, key, _ in _CITATIONS:
            match = pattern.search(url)
            if match and int(match[1]) not in known[key]:
                violations.append(f"{where}: cites Sodir {key} npdid {match[1]}, which is not in the {key} layer")
    return violations


# ---------------------------------------------------------------------------------------------------
# Building the features
# ---------------------------------------------------------------------------------------------------


def _index(layer: Sequence[Mapping[str, Any]], attribute: str) -> dict[int, list[Mapping[str, Any]]]:
    index: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for record in layer:
        index[record["properties"].get(attribute)].append(record)
    return index


def _lines(geometry: Mapping[str, Any] | None) -> list[list[Point]]:
    if geometry is None:
        return []
    if geometry["type"] == "LineString":
        return [[tuple(p[:2]) for p in geometry["coordinates"]]]
    if geometry["type"] == "MultiLineString":
        return [[tuple(p[:2]) for p in part] for part in geometry["coordinates"]]
    raise ValueError(f"expected a line, got {geometry['type']}")


def _polygons(geometry: Mapping[str, Any] | None) -> list[list[list[Point]]]:
    if geometry is None:
        return []
    if geometry["type"] == "Polygon":
        return [[[tuple(p[:2]) for p in ring] for ring in geometry["coordinates"]]]
    if geometry["type"] == "MultiPolygon":
        return [[[tuple(p[:2]) for p in ring] for ring in polygon] for polygon in geometry["coordinates"]]
    raise ValueError(f"expected a polygon, got {geometry['type']}")


def _segment_distance(p: Point, a: Point, b: Point) -> float:
    """Planar distance in degrees from p to the segment a-b (enough for a tolerance in degrees)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 0 and dy == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def simplify(points: Sequence[Point], tolerance: float = SIMPLIFY_TOLERANCE_DEG) -> list[Point]:
    """Douglas-Peucker: keep the fewest points such that no dropped point is further than `tolerance` from the
    line. Iterative, so a long pipeline cannot hit the recursion limit. The end points are always kept."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    pending = [(0, len(points) - 1)]
    while pending:
        start, end = pending.pop()
        worst, worst_index = -1.0, -1
        for i in range(start + 1, end):
            d = _segment_distance(points[i], points[start], points[end])
            if d > worst:
                worst, worst_index = d, i
        if worst > tolerance:
            keep[worst_index] = True
            pending += [(start, worst_index), (worst_index, end)]
    return [p for p, kept in zip(points, keep, strict=True) if kept]


def _round(points: Sequence[Point]) -> list[Point]:
    """Round to COORD_DECIMALS and drop points that rounding made equal to the one before."""
    out: list[Point] = []
    for lon, lat in points:
        p = (round(lon, COORD_DECIMALS), round(lat, COORD_DECIMALS))
        if not out or p != out[-1]:
            out.append(p)
    return out


def _simplify_line(points: Sequence[Point]) -> list[Point] | None:
    """The simplified, rounded line, or None for a part shorter than the rounding step (Sodir has a few
    stubs of a few metres): it would be a single point, which is not a line."""
    line = _round(simplify(points))
    return line if len(line) >= 2 else None


def _simplify_ring(ring: Sequence[Point]) -> list[Point] | None:
    """A closed ring of 4+ points, or None for a ring that is a sliver even unsimplified at COORD_DECIMALS."""
    for candidate in (simplify(ring), ring):  # a small ring that simplification collapses is kept as it is
        rounded = _round(candidate)
        if rounded[0] != rounded[-1]:
            rounded.append(rounded[0])
        if len(rounded) >= 4:
            return rounded
    return None


def _simplify_polygons(polygons: Sequence[Sequence[Sequence[Point]]]) -> list[list[list[Point]]]:
    """Simplified polygons; a sliver hole is dropped, and so is a polygon whose outer ring is a sliver."""
    out = []
    for polygon in polygons:
        rings = [_simplify_ring(ring) for ring in polygon]
        if rings and rings[0] is not None:
            out.append([ring for ring in rings if ring is not None])
    return out


def km_between(a: Point, b: Point) -> float:
    """Great-circle (haversine) distance in km between two (lon, lat) points."""
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


@dataclass
class _Built:
    """Raw (unsimplified) geometry of every node with one, plus the Sodir records used (for as_of)."""

    points: dict[str, Point]  # plants and landing points
    lines: dict[str, list[list[Point]]]  # pipelines, Sodir or schematic
    polygons: dict[str, list[list[list[Point]]]]  # fields
    source: dict[str, str]
    dates: list[int]  # Sodir "date updated" values (ms since epoch) of the records used
    nation: dict[str, str]  # facility nodes: Sodir's fclNationCode2 (ISO 3166-1 alpha-2)
    status: dict[str, str | None]  # field nodes: Sodir's fldCurrentActivitySatus (sic), e.g. "Producing"


def _raw_geometry(topology: Topology, layers: SodirLayers) -> tuple[_Built, list[str]]:
    facilities = _index(layers["facilities"], "fclNpdidFacility")
    fields = _index(layers["fields"], "fldNpdidField")
    pipelines = _index(layers["pipelines"], "pplNpdidPipeline")
    built = _Built({}, {}, {}, {}, [], {}, {})
    violations: list[str] = []

    def one(index: dict[int, list[Mapping[str, Any]]], npdid: str, what: str, node_id: str) -> Mapping[str, Any] | None:
        records = index.get(int(npdid), [])
        if len(records) != 1:
            violations.append(f"{node_id}: Sodir {what} npdid {npdid} has {len(records)} records, expected 1")
            return None
        if records[0].get("geometry") is None:
            violations.append(f"{node_id}: Sodir {what} npdid {npdid} has no geometry")
            return None
        return records[0]

    def date(record: Mapping[str, Any], key: str) -> None:
        value = record["properties"].get(_DATE_ATTRIBUTES[key])
        if value is not None:
            built.dates.append(int(value))

    # Sodir geometry first: schematic lines can refer to a pipeline's ("nearest:<id>").
    for node in topology.nodes.values():
        if node.geometry == "sodir_facility":
            record = one(facilities, node.sodir_ids[0], "facility", node.id)
            if record:
                built.points[node.id] = tuple(record["geometry"]["coordinates"][:2])  # type: ignore[assignment]
                built.nation[node.id] = record["properties"].get("fclNationCode2")
                built.source[node.id] = (f"Sodir FactMaps, All facilities (layer 307): {record['properties']['fclName']},"
                                         f" npdid {node.sodir_ids[0]}")
                date(record, "facilities")
        elif node.geometry == "sodir_field":
            record = one(fields, node.sodir_ids[0], "field", node.id)
            if record:
                built.polygons[node.id] = _polygons(record["geometry"])
                built.status[node.id] = record["properties"].get("fldCurrentActivitySatus")
                built.source[node.id] = (f"Sodir FactMaps, Field by status (layer 502): {record['properties']['fldName']}"
                                         f", npdid {node.sodir_ids[0]}; simplified")
                date(record, "fields")
        elif node.geometry == "sodir_pipeline":
            parts: list[list[Point]] = []
            for npdid in node.sodir_ids:
                record = one(pipelines, npdid, "pipeline", node.id)
                if record:
                    parts += _lines(record["geometry"])
                    date(record, "pipelines")
            if parts:
                built.lines[node.id] = parts
                built.source[node.id] = (f"Sodir FactMaps, Pipelines (layer 311): npdid {', '.join(node.sodir_ids)};"
                                         " simplified")
    for node in topology.nodes.values():
        if node.geometry != "schematic":
            continue
        line: list[Point] = []
        described: list[str] = []
        starts_on: str | None = None  # "nearest:<pipeline>" first: resolved from the point that follows
        for ref in node.sodir_ids:
            kind, _, value = ref.partition(":")
            if kind == "facility" and value.isdigit():
                record = one(facilities, value, "facility", node.id)
                if record:
                    line.append(tuple(record["geometry"]["coordinates"][:2]))  # type: ignore[arg-type]
                    described.append(f"{record['properties']['fclName']} (Sodir facility {value})")
                    date(record, "facilities")
                    if starts_on is not None and len(line) == 1:
                        line.insert(0, nearest_on_line(line[0], built.lines[starts_on])[0])
                        described.insert(0, f"the nearest point of {starts_on}")
            elif kind == "nearest" and not line and value in built.lines:
                starts_on = value
            elif kind == "nearest" and line and value in built.lines:
                line.append(nearest_on_line(line[-1], built.lines[value])[0])
                described.append(f"the nearest point of {value}")
        if len(line) == len(node.sodir_ids) and len(line) >= 2:
            built.lines[node.id] = [line]
            built.source[node.id] = f"Schematic: straight line from {' to '.join(described)}; Sodir has no track for it"
        else:
            violations.append(f"{node.id}: schematic line {list(node.sodir_ids)} could not be resolved")
    return built, violations


@dataclass(frozen=True)
class LinkGap:
    """A schematic link that closes the gap between a pipeline's Sodir end and a node a row says it reaches."""

    id: str
    pipeline_id: str
    node_id: str
    km: float
    line: tuple[Point, Point]  # in flow direction (from the node if it is upstream, to it if downstream)
    # "downstream" if every row that needs this link reads it the same way and orients lines
    # (ORIENTING_RELATIONS); "unknown" if two rows read it in opposite directions or none of them orients.
    direction: str = "downstream"


def link_gaps(topology: Topology, built: _Built) -> list[LinkGap]:
    """Gaps over LINK_GAP_KM between a row's point nodes (plants, landing points) and its first/last pipeline."""
    gaps: dict[str, LinkGap] = {}
    for link in topology.links:
        if not link.via or link.relation == "member_of" and link.from_type == "pipeline":
            continue
        for node_id, pipeline_id, upstream in ((link.from_id, link.via[0], True), (link.to_id, link.via[-1], False)):
            point = built.points.get(node_id)
            parts = built.lines.get(pipeline_id)
            if point is None or not parts:
                continue  # fields and groups: no point to join
            ends = [p for part in parts for p in (part[0], part[-1])]
            nearest = min(ends, key=lambda p: km_between(point, p))
            km = km_between(point, nearest)
            if km > LINK_GAP_KM:
                gap_id = f"{pipeline_id}--{node_id}"
                line = (point, nearest) if upstream else (nearest, point)
                direction = "downstream" if link.relation in ORIENTING_RELATIONS else "unknown"
                earlier = gaps.get(gap_id)
                if earlier is not None and (earlier.line != line or earlier.direction == "unknown"):
                    direction = "unknown"  # rows disagree on which way the link runs: keep the first, say so
                    line = earlier.line
                gaps[gap_id] = LinkGap(gap_id, pipeline_id, node_id, km, line, direction)
    return list(gaps.values())


def pipeline_joint_gaps(topology: Topology, built: _Built) -> list[tuple[str, str, float]]:
    """Consecutive pipelines of a row that do not meet in Sodir (not drawn; reported for the hand check).

    Two pipelines meet where an end of one is near any point of the other: end to end, or a T-connection,
    where a line joins another part-way along it (Åsgard T, Nybro Tee). Gaps over LINK_GAP_KM are returned.
    """
    gaps = {}
    for link in topology.links:
        for a, b in zip(link.via, link.via[1:], strict=False):
            km = _joint_km(built, a, b)
            if km is not None and km > LINK_GAP_KM:
                gaps[(a, b)] = km
    return [(a, b, km) for (a, b), km in gaps.items()]


def _joint_km(built: _Built, a: str, b: str) -> float | None:
    """How far apart two consecutive members of a via chain are: pipelines (lines) or hubs (points)."""
    if a in built.lines and b in built.lines:
        return min(_end_to_line_km(built.lines[a], built.lines[b]), _end_to_line_km(built.lines[b], built.lines[a]))
    if a in built.points and b in built.points:
        return km_between(built.points[a], built.points[b])
    for hub, pipeline in ((a, b), (b, a)):
        if hub in built.points and pipeline in built.lines:
            return nearest_on_line(built.points[hub], built.lines[pipeline])[1]
    return None


def _end_to_line_km(ends_of: list[list[Point]], line: list[list[Point]]) -> float:
    """Shortest distance from an end of `ends_of` to any point of `line`."""
    ends = [p for part in ends_of for p in (part[0], part[-1])]
    return min(nearest_on_line(p, line)[1] for p in ends)


def nearest_on_line(p: Point, parts: Sequence[Sequence[Point]]) -> tuple[Point, float]:
    """The point of a (multi)line nearest to p, and its distance in km.

    Segments, not just vertices: offshore tracks can have vertices tens of km apart. Each segment is measured in
    a flat projection centred on p (x = east, y = north, km), which is exact enough over the distances checked
    here; the returned distance is then the haversine distance to the point found.
    """
    lat0 = math.radians(p[1])
    kx, ky = math.radians(1) * EARTH_RADIUS_KM * math.cos(lat0), math.radians(1) * EARTH_RADIUS_KM  # km per degree
    best: Point = parts[0][0]
    best_d2 = math.inf
    for part in parts:
        for a, b in zip(part, part[1:] or part, strict=False):
            ax, ay = (a[0] - p[0]) * kx, (a[1] - p[1]) * ky
            bx, by = (b[0] - p[0]) * kx, (b[1] - p[1]) * ky
            dx, dy = bx - ax, by - ay
            t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
            d2 = (ax + t * dx) ** 2 + (ay + t * dy) ** 2
            if d2 < best_d2:
                best_d2, best = d2, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    return best, km_between(p, best)


# ---------------------------------------------------------------------------------------------------
# Flow direction of the pipelines (Phase 2.3: the map's particles need to know which way gas moves)
# ---------------------------------------------------------------------------------------------------

# Rows whose via chain is read as the way gas moves, from from_id to to_id. processing and gas_export are the
# export flow. gas_import is the one exception the 2.3 brief asks for: its only row (gassled-area-d ->
# gina-krog-gassimport -> gina-krog) sends gas TO the field for injection, so it also reads from -> to, and
# "downstream" on that line means "towards Gina Krog". member_of rows orient nothing (brief): a field -> group
# row says which group a field belongs to, and a pipeline -> group row is a classification (Gassled area D).
ORIENTING_RELATIONS = ("processing", "gas_export", "gas_import")
# A row orients a part only if one of its ends is clearly nearer the previous (or next) node than the other: by
# more than this. Less than that is within the gap Sodir leaves at facilities, so it says nothing.
ORIENT_MARGIN_KM = LINK_GAP_KM


@dataclass(frozen=True)
class Orientation:
    """How the parts of one pipeline are turned to run with the gas, or why they cannot be.

    `reverse[k]` says whether simplified part k (as in network.geojson) is reversed. When direction is
    "unknown" nothing is reversed: the coordinates stay as Sodir (or the schematic definition) has them.
    """

    direction: str  # "downstream" | "unknown"
    reverse: tuple[bool, ...]
    reason: str = ""  # why "unknown"
    # Parts (1-based) whose two ends are within ORIENT_MARGIN_KM of each other: a stub of a few metres or a small
    # closed loop in Sodir's track. The end rule cannot give them a direction, so they are left as they are and do
    # not make the pipeline "unknown".
    directionless: tuple[int, ...] = ()


def _inside_ring(p: Point, ring: Sequence[Point]) -> bool:
    """Ray casting in lon/lat: is p inside the closed ring? (Fields are small, so plane geometry is enough.)"""
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def km_to_node(p: Point, node_id: str, built: _Built) -> float | None:
    """Distance in km from p to a node's raw geometry: a point, a (multi)line, or a field (0 inside it).

    None for a node without geometry (a group): a row can then orient only from the node on the other side.
    """
    if node_id in built.points:
        return km_between(p, built.points[node_id])
    if node_id in built.lines:
        return nearest_on_line(p, built.lines[node_id])[1]
    if node_id in built.polygons:
        polygons = built.polygons[node_id]
        if any(polygon and _inside_ring(p, polygon[0]) for polygon in polygons):
            return 0.0
        return min(nearest_on_line(p, polygon)[1] for polygon in polygons if polygon)
    return None


def part_vote(part: Sequence[Point], previous: str, following: str, built: _Built) -> int:
    """What one row says about one part of a pipeline: +1 = runs first -> last, -1 = last -> first, 0 = nothing.

    The rule (2.3 brief): in a row from -> p1 -> p2 -> ... -> to, each pipeline runs from the end nearer the
    previous node to the end nearer the next node. Each side that has a geometry and a clear answer (ends more
    than ORIENT_MARGIN_KM apart in distance) gives a vote. Two votes that disagree mean the part does not lie
    between the two nodes in this row (e.g. the Heimdal bypass of Statpipe in a row from Kårstø), so the row
    says nothing about it: 0. Other rows that do pass along the part orient it.
    """
    first, last = part[0], part[-1]
    votes = set()
    to_previous = (km_to_node(first, previous, built), km_to_node(last, previous, built))
    if None not in to_previous and abs(to_previous[0] - to_previous[1]) > ORIENT_MARGIN_KM:  # type: ignore[operator]
        votes.add(1 if to_previous[0] < to_previous[1] else -1)  # type: ignore[operator]
    to_next = (km_to_node(first, following, built), km_to_node(last, following, built))
    if None not in to_next and abs(to_next[0] - to_next[1]) > ORIENT_MARGIN_KM:  # type: ignore[operator]
        votes.add(1 if to_next[1] < to_next[0] else -1)  # type: ignore[operator]
    return votes.pop() if len(votes) == 1 else 0


def simplified_parts(built: _Built, pipeline_id: str) -> list[list[Point]]:
    """A pipeline's parts as network.geojson has them: simplified, rounded, parts shorter than a step dropped."""
    return [line for line in map(_simplify_line, built.lines[pipeline_id]) if line is not None]


def orient_pipelines(topology: Topology, built: _Built) -> dict[str, Orientation]:
    """Which way each pipeline's parts run, from the via chains of the rows in ORIENTING_RELATIONS.

    Every part of every pipeline gets one vote per row that passes along it (part_vote). A pipeline is
    "downstream" when every part has at least one vote and no part has votes both ways; its parts that run
    against the gas are then reversed. Otherwise it is "unknown" and left as it is, with the reason:
    - "rows disagree": two rows read a part in opposite directions (lines given);
    - "no row orients part k": no orienting row passes along that part (e.g. a pipeline used only in member_of
      rows). The map draws no particles on an unknown line.
    A part whose ends are within ORIENT_MARGIN_KM of each other has no direction to find (Sodir has a 1.7 km
    out-and-back loop on Åsgard Transport and two stubs of 16 and 32 m on the Martin Linge line): it is listed in
    `directionless`, left as it is, and does not count against the pipeline.
    Hubs in a chain are points like any other node. Reversing changes only the order of the coordinates, never
    their values, so network.geojson keeps the same points per part.
    """
    pipelines = [n.id for n in topology.nodes.values() if n.type == "pipeline" and n.id in built.lines]
    parts = {pid: simplified_parts(built, pid) for pid in pipelines}
    votes: dict[str, list[list[tuple[int, int]]]] = {pid: [[] for _ in parts[pid]] for pid in pipelines}
    directionless = {
        pid: tuple(k + 1 for k, part in enumerate(parts[pid]) if km_between(part[0], part[-1]) <= ORIENT_MARGIN_KM)
        for pid in pipelines
    }
    for link in topology.links:
        if link.relation not in ORIENTING_RELATIONS:
            continue
        chain = link.chain
        for i in range(1, len(chain) - 1):
            pipeline_id = chain[i]
            if pipeline_id not in parts:
                continue  # a hub
            for k, part in enumerate(parts[pipeline_id]):
                vote = part_vote(part, chain[i - 1], chain[i + 1], built)
                if vote:
                    votes[pipeline_id][k].append((vote, link.line))
    result: dict[str, Orientation] = {}
    for pid in pipelines:
        unchanged = tuple(False for _ in parts[pid])
        problems = []
        for k, part_votes in enumerate(votes[pid]):
            ways = {vote for vote, _ in part_votes}
            if k + 1 in directionless[pid]:
                continue
            if not ways:
                used = sorted({lk.relation for lk in topology.links if pid in lk.via}) or ["no row"]
                problems.append(f"no row orients part {k + 1} of {len(parts[pid])} (used in: {', '.join(used)})")
            elif len(ways) > 1:
                forward = [line for vote, line in part_votes if vote > 0]
                backward = [line for vote, line in part_votes if vote < 0]
                problems.append(f"rows disagree on part {k + 1}: topology.csv lines {forward} read it first -> last, "
                                f"lines {backward} last -> first")
        if problems:
            result[pid] = Orientation("unknown", unchanged, "; ".join(problems), directionless[pid])
        else:
            reverse = tuple(bool(part_votes) and part_votes[0][0] < 0 for part_votes in votes[pid])
            result[pid] = Orientation("downstream", reverse, "", directionless[pid])
    return result


def _feature(node: Node, geometry: dict[str, Any] | None, *, source: str, country: str | None = None,
             members: list[str] | None = None, part_of: str | None = None, quality: str | None = None,
             feature_id: str | None = None, name: str | None = None, gassled: bool | None = None,
             status: str | None = None, direction: str | None = None, tier: str | None = None) -> dict[str, Any]:
    if quality is None:
        quality = "none" if node.geometry == "none" else "schematic" if node.geometry == "schematic" else "sodir"
    return {
        "type": "Feature",
        "geometry": geometry,
        "properties": {
            "id": feature_id or node.id,
            "type": node.type,
            "name": name or node.name,
            "country": country,
            "geometry_quality": quality,
            "source": source,
            "source_url": node.source_url,
            "members": members,
            "part_of": part_of,
            "gassled": gassled,
            "status": status,
            "direction": direction,
            "tier": tier,
        },
    }


def build_features(
    topology: Topology, layers: SodirLayers, landing_points: Sequence[LandingPointRef]
) -> tuple[list[dict[str, Any]], list[int], list[str]]:
    """GeoJSON features (dicts) for every node plus the schematic link features; the Sodir dates used; violations."""
    built, violations = _raw_geometry(topology, layers)
    countries = {p.id: p.country for p in landing_points}
    for node_id, country in countries.items():
        if node_id in built.nation and built.nation[node_id] != country:
            violations.append(f"{node_id}: points.yaml country {country} differs from Sodir's facility nation code "
                              f"{built.nation[node_id]}")
    gassled = pipeline_gassled(topology)
    tiers = pipeline_tiers(topology)
    orientation = orient_pipelines(topology, built)
    members: dict[str, list[str]] = defaultdict(list)
    for link in topology.links:
        if link.relation == "member_of":
            members[link.to_id].append(link.from_id)
    features: list[dict[str, Any]] = []
    for node in topology.nodes.values():
        if node.type == "group":
            features.append(_feature(node, None, members=members[node.id],
                                     source=f"Group, no geometry: {node.note or node.name}"))
        elif node.id in built.points:
            features.append(_feature(node, {"type": "Point", "coordinates": _round([built.points[node.id]])[0]},
                                     source=built.source[node.id], country=countries.get(node.id)))
        elif node.id in built.polygons:
            polygons = _simplify_polygons(built.polygons[node.id])
            if not polygons:
                violations.append(f"{node.id}: every polygon of the Sodir field is a sliver at {COORD_DECIMALS} decimals")
                continue
            geometry = ({"type": "Polygon", "coordinates": polygons[0]} if len(polygons) == 1
                        else {"type": "MultiPolygon", "coordinates": polygons})
            features.append(_feature(node, geometry, source=built.source[node.id], status=built.status.get(node.id)))
        elif node.id in built.lines:
            parts = simplified_parts(built, node.id)
            if not parts:
                violations.append(f"{node.id}: every part of the line is shorter than the rounding step")
                continue
            # Turn each part to run with the gas (orient_pipelines); an "unknown" pipeline keeps its order.
            turn = orientation[node.id]
            parts = [part[::-1] if reverse else part for part, reverse in zip(parts, turn.reverse, strict=True)]
            geometry = ({"type": "LineString", "coordinates": parts[0]} if node.geometry == "schematic"
                        else {"type": "MultiLineString", "coordinates": parts})
            features.append(_feature(node, geometry, source=built.source[node.id], gassled=gassled.get(node.id),
                                     direction=turn.direction, tier=tiers[node.id]))
        # A node without geometry here already has a violation from _raw_geometry.
    for gap in link_gaps(topology, built):
        pipeline, node = topology.nodes[gap.pipeline_id], topology.nodes[gap.node_id]
        features.append(_feature(
            pipeline, {"type": "LineString", "coordinates": _round(gap.line)}, feature_id=gap.id,
            name=f"{pipeline.name} to {node.name} (schematic link)", quality="schematic", part_of=pipeline.id,
            gassled=gassled.get(pipeline.id), direction=gap.direction, tier=tiers[pipeline.id],
            source=(f"Schematic: straight line between the Sodir end of {pipeline.id} and {node.id}, "
                    f"{gap.km:.1f} km apart; the segment between them is not in Sodir"),
        ))
    return features, built.dates, violations


def check_features(topology: Topology, features: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every topology id has exactly one feature; every other feature is a link of a pipeline in the topology."""
    counts = Counter(f["properties"]["id"] for f in features)
    violations = [
        f"{node_id!r} has {counts[node_id]} features, expected exactly 1"
        for node_id in topology.nodes
        if counts[node_id] != 1
    ]
    for feature in features:
        props = feature["properties"]
        if props["id"] not in topology.nodes:
            if props.get("part_of") not in topology.nodes:
                violations.append(f"feature {props['id']!r} is neither a topology id nor a link of one")
            elif counts[props["id"]] != 1:
                violations.append(f"link feature {props['id']!r} appears {counts[props['id']]} times")
    return violations


def build_network(
    topology: Topology, layers: SodirLayers, landing_points: Sequence[LandingPointRef], now: datetime
) -> NetworkFile:
    """The NetworkFile for a topology that passed validate(); raises TopologyError if the geometry does not fit."""
    features, dates, violations = build_features(topology, layers, landing_points)
    violations += check_features(topology, features)
    if not dates:
        violations.append("no Sodir record used has a date updated, so the data's as_of is unknown")
    if violations:
        raise TopologyError(violations)
    as_of = datetime.fromtimestamp(max(dates) / 1000, tz=UTC)
    return NetworkFile(
        type="FeatureCollection",
        generated_at=now.replace(microsecond=0),
        as_of=as_of,
        features=[NetworkFeature.model_validate(f) for f in features],
    )


def build(
    layers: SodirLayers,
    now: datetime | None = None,
    *,
    topology: Topology | None = None,
    landing_points: Sequence[LandingPointRef] | None = None,
    umm_names: set[str] | None = None,
) -> tuple[Topology, NetworkFile]:
    """Load (unless given) and validate the config, then build network.geojson's content.

    Defaults: the config files at the module paths, points.yaml's landing points and the committed UMM stores'
    asset names. Any violation, of the config or of the built features, raises TopologyError listing all of them.
    """
    topology = topology or load_topology()
    landing_points = landing_points if landing_points is not None else load_landing_points()
    umm_names = umm_names if umm_names is not None else load_umm_asset_names()
    violations = validate(topology, landing_points, umm_names, layers)
    if violations:
        raise TopologyError(violations)
    return topology, build_network(topology, layers, landing_points, now or utc_now())


# ---------------------------------------------------------------------------------------------------
# Paths and the summary printed by the job
# ---------------------------------------------------------------------------------------------------


def landing_paths(topology: Topology) -> dict[str, list[list[Link]]]:
    """Every chain of flow rows from a field to a landing point, per landing point.

    Paths are built from whole rows, never from pipeline edges of different rows joined together: two rows that
    share a pipeline do not make a route that no source states.
    """
    outgoing: dict[str, list[Link]] = defaultdict(list)
    for link in topology.links:
        if link.is_flow:
            outgoing[link.from_id].append(link)
    paths: dict[str, list[list[Link]]] = defaultdict(list)

    def walk(node_id: str, path: list[Link]) -> None:
        node = topology.nodes.get(node_id)
        if node is not None and node.type == "landing_point":
            paths[node_id].append(list(path))
            return
        for link in outgoing.get(node_id, []):
            if link.to_id not in {lk.from_id for lk in path}:  # validate() rejects cycles; this only guards
                walk(link.to_id, [*path, link])

    for node in topology.nodes.values():
        if node.type == "field":
            walk(node.id, [])
    return paths


def format_path(path: Sequence[Link]) -> str:
    """'troll -> troll-gassror -> kollsnes -> zeepipe-iia -> zeepipe-i -> zeebrugge  [data, data]'."""
    ids = [path[0].from_id]
    for link in path:
        ids += [*link.via, link.to_id]
    return f"{' -> '.join(ids)}  [{', '.join(link.confidence for link in path)}]"


def describe(topology: Topology, network: NetworkFile, size_bytes: int, layers: SodirLayers | None = None) -> str:
    """The job's summary: row counts by confidence, inferred rows, paths per landing point, aliases, features.

    With `layers`, it also lists consecutive pipelines of a row whose Sodir ends are far apart: those joints
    are not drawn, so each one is something to check by hand.
    """
    lines = ["topology.csv rows by confidence: " + ", ".join(
        f"{c} {sum(lk.confidence == c for lk in topology.links)}" for c in CONFIDENCES
    ) + f" (total {len(topology.links)})"]
    lines.append("Inferred rows:")
    for link in topology.links:
        if link.confidence == "inferred":
            lines.append(f"  {link.label()}\n    source: {link.source}\n    note: {link.note}")
    paths = landing_paths(topology)
    for node in topology.nodes.values():
        if node.type != "landing_point":
            continue
        point_paths = paths.get(node.id, [])
        fields = sorted({path[0].from_id for path in point_paths})
        lines.append(f"{node.id}: {len(fields)} field(s) reach it: {', '.join(fields) or '-'}")
        lines += [f"    {format_path(path)}" for path in point_paths]
    reached = {path[0].from_id for point_paths in paths.values() for path in point_paths}
    stranded = [n.id for n in topology.nodes.values() if n.type == "field" and n.id not in reached]
    lines.append(f"Fields that reach no landing point: {', '.join(stranded) or '-'}")
    lines.append("Rows outside Gassled (gassled false): " + (
        "; ".join(lk.label() for lk in topology.links if lk.gassled == "false") or "none"))
    lines.append("Aliases (UMM asset name -> topology id, confidence):")
    lines += [f"  {a.umm_asset_name!r} -> {a.topology_id} ({a.confidence})" for a in topology.aliases]
    unmapped = [a.umm_asset_name for a in topology.aliases if a.topology_id == UNMAPPED]
    lines.append(f"Unmapped: {', '.join(unmapped) or 'none'}")
    by_type = Counter(f.properties.type for f in network.features)
    by_quality = Counter(f.properties.geometry_quality for f in network.features)
    lines.append(f"network.geojson: {size_bytes:,} bytes, {len(network.features)} features; by type "
                 f"{dict(sorted(by_type.items()))}; by geometry_quality {dict(sorted(by_quality.items()))}; "
                 f"as_of {network.as_of.isoformat()}")
    by_direction = Counter(f.properties.direction for f in network.features if f.properties.type == "pipeline")
    lines.append(f"Pipeline direction (pipelines and links): {dict(sorted(by_direction.items()))}")
    tiers = pipeline_tiers(topology)
    for tier in ("trunk", "feeder"):
        lines.append(f"Pipeline tier {tier}: " + ", ".join(sorted(pid for pid, t in tiers.items() if t == tier)))
    unknown = [f.properties.id for f in network.features if f.properties.direction == "unknown"]
    if layers is not None:
        orientation = orient_pipelines(topology, _raw_geometry(topology, layers)[0])
        lines += [f"  unknown: {pid}: {orientation[pid].reason if pid in orientation else 'a link that rows read in opposite directions'}"
                  for pid in unknown]
        lines += [f"  directionless parts (ends within {ORIENT_MARGIN_KM:g} km, left as they are): {pid} part(s) "
                  f"{', '.join(map(str, o.directionless))}" for pid, o in orientation.items() if o.directionless]
    else:
        lines.append(f"  unknown: {', '.join(unknown) or 'none'}")
    if layers is None:
        links = [f.properties.id for f in network.features if f.properties.part_of]
        lines.append(f"Schematic link features: {', '.join(links) or 'none'}")
    else:
        built, _ = _raw_geometry(topology, layers)
        lines.append("Schematic link features (pipeline end in Sodir -> node): " + (
            ", ".join(f"{gap.id} {gap.km:.1f} km" for gap in link_gaps(topology, built)) or "none"))
        joints = pipeline_joint_gaps(topology, built)
        lines.append(f"Pipeline joints over {LINK_GAP_KM} km apart in Sodir (not drawn): " + (
            ", ".join(f"{a} -> {b} {km:.1f} km" for a, b, km in joints) or "none"))
    return "\n".join(lines)
