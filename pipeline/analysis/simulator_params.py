"""The shock simulator's inputs (Phase 4b) -> data/public/simulator_params.json.

Five parts, each from committed files only (no network request, so the daily job can rebuild it every day):

1. The routing graph. Nodes are topology nodes (pipeline/config/topology_nodes.csv) plus the junctions where lines meet
   (pipeline/config/sim_junctions.csv) and SEGAL, the St Fergus terminal FLAGS and FUKA land at (Gassco nominates it
   as its own exit). Edges are the pipeline sections of pipeline/config/capacities.csv, "inlet" edges (a field's
   tie-in to a junction, a group member, a processing row without a pipeline) and the Draupner S -> Draupner E link.
   Every flow row of topology.csv must walk through these edges from its field to its landing point (`route`), and
   every edge must be used by a row: the graph is the union of the hand-checked routes, nothing more.
2. Reachability: which exits each asset can reach, and which exits it alone supplies (every route passes it). Only
   those exits' nominations are known to flow through an asset; upstream flows are not asserted.
3. The baseline EU storage path: today's level (storage.json) plus the average daily net injection or withdrawal on
   each calendar day over the last 5 complete gas years (data/history/gie_eu_daily.csv), and a variant without 2022
   (the complete gas years with no day in 2022, for its profile, spread and 5-year band alike).
4. The price block: event_study.json's calculator, its events (the real outages shown beside the range) and the range
   of expected durations in its main sample.
5. The assumptions list, shown in the simulator and on the methods page.

Units: mcm/d (= MSm3/d), TWh, % full. 1 mcm = 11.111 GWh at 40 MJ/Sm3 (points.yaml, norskpetroleum.no).
"""

from __future__ import annotations

import csv
import json
import logging
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from pipeline.analysis import event_study, storage_gap
from pipeline.analysis import events as ev
from pipeline.models import (
    Assumption,
    BaselineDay,
    BaselineVariant,
    CapacityRecord,
    EventStudyFile,
    KeyDate,
    NominationsFile,
    SimAsset,
    SimConversion,
    SimEdge,
    SimExit,
    SimNode,
    SimNominations,
    SimPrice,
    SimRangeEvents,
    StudyEvent,
    SimulatorParamsFile,
    StorageBaseline,
    StorageFile,
)
from pipeline.transform import flows, publish, storage, topology

logger = logging.getLogger(__name__)

CONFIG_DIR = topology.CONFIG_DIR
CAPACITIES_PATH = CONFIG_DIR / "capacities.csv"
JUNCTIONS_PATH = CONFIG_DIR / "sim_junctions.csv"
CAPACITY_COLUMNS = ["topology_id", "kind", "segment_from", "segment_to", "capacity_mcmd", "basis", "source",
                    "source_url", "page_line", "as_of", "note"]
JUNCTION_COLUMNS = ["id", "name", "inlets", "source", "note"]
REPO_URL = "https://github.com/Conrad288/north-sea-gas-monitor/blob/main"

# SEGAL: the St Fergus terminal FLAGS and FUKA land at. topology.csv ends those rows at st-fergus (the map has one
# St Fergus), but Gassco's St Fergus exit is Vesterled only and SEGAL is its own exit in nominations.json.
SEGAL = "segal"
SEGAL_NAME = "SEGAL (St Fergus)"
SEGAL_LINES = ("flags", "fuka")  # a row whose last pipeline is one of these lands at SEGAL

# Not in the graph: Snøhvit's gas leaves Melkøya as LNG by ship; Gassled Area D is a group of pipelines (each has
# its own row); the Gina Krog gas import line carries Area D gas to the field, not towards a landing point.
LNG_ONLY = frozenset({"snoehvit", "snoehvit-gassror", "hammerfest-lng"})
GROUPS_OF_PIPELINES = frozenset({"gassled-area-d"})
NOT_EXPORT = frozenset({"gina-krog-gassimport"})
REASON_LNG = "Exports LNG by ship from Melkøya, not through the pipelines: not modelled."
REASON_GROUP = "A group of pipelines (Gassled Area D): pick one of its pipelines instead."
REASON_IMPORT = "Carries Area D gas to Gina Krog (gas import), not towards a landing point: not modelled."
REASON_UNKNOWN = "No published capacity (pipeline/config/capacities.csv): not modelled."

# EU member states (ISO 3166-1 alpha-2), for the "EU landing points only" option. The UK left the EU in 2020.
EU_COUNTRIES = frozenset({"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE",
                          "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK"})
SEGAL_COUNTRY = "GB"

GAS_YEARS = 5  # the baseline profile: the last 5 complete gas years (1 Oct - 30 Sep)
# The robustness variant leaves out 2022 (docs/analysis.md), when Europe filled storage at any price: it uses only the
# complete gas years with no day in 2022, for its profile, its spread and its 5-year band (Phase 4.6). Leaving out
# calendar days instead changed which gas years the band averaged on 1 January, and the gap jumped 7.5 points.
EXCLUDED_YEAR = 2022


# ---------------------------------------------------------------------------------------------------
# Config files
# ---------------------------------------------------------------------------------------------------


def _rows(path: Path, columns: list[str]) -> list[dict[str, str]]:
    """The file's rows, cells stripped. A header that is not exactly `columns` raises (a renamed column would read as
    empty)."""
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != columns:
            raise ValueError(f"{path.name} has columns {reader.fieldnames}, expected {columns}")
        return [{k: (v or "").strip() for k, v in row.items()} for row in reader]


def load_capacities(path: Path | None = None) -> list[CapacityRecord]:
    """capacities.csv as records (validated: every number has its basis, source, place in the source and date)."""
    records = []
    for row in _rows(path or CAPACITIES_PATH, CAPACITY_COLUMNS):
        cells: dict[str, object] = {k: (v or None) for k, v in row.items()}
        segment = f":{row['segment_from']}>{row['segment_to']}" if row["segment_from"] else ""
        cells["id"] = f"{row['topology_id']}{segment}"
        cells["capacity_mcmd"] = float(row["capacity_mcmd"]) if row["capacity_mcmd"] else None
        records.append(CapacityRecord.model_validate(cells))
    return records


@dataclass(frozen=True)
class Junction:
    id: str
    name: str
    inlets: tuple[str, ...]  # nodes whose gas enters the line here
    source: str
    note: str


def load_junctions(path: Path | None = None) -> list[Junction]:
    return [Junction(r["id"], r["name"], tuple(p for p in r["inlets"].split(";") if p), r["source"], r["note"])
            for r in _rows(path or JUNCTIONS_PATH, JUNCTION_COLUMNS)]


# ---------------------------------------------------------------------------------------------------
# 1. The routing graph
# ---------------------------------------------------------------------------------------------------


@dataclass
class Graph:
    nodes: dict[str, SimNode]
    edges: dict[str, SimEdge]
    routes: dict[int, list[str]]  # topology.csv line -> the edges its route uses

    def out_edges(self, node: str, without: frozenset[str] = frozenset()) -> list[SimEdge]:
        return [e for e in self.edges.values() if e.from_node == node and e.id not in without]


class RouteError(ValueError):
    """A topology.csv row cannot be walked through the graph's edges."""


def _graph_node_ids(model: topology.Topology) -> list[str]:
    """Topology nodes that are graph nodes: everything but pipelines and the assets left out (LNG, Area D)."""
    return [n.id for n in model.nodes.values() if n.type != "pipeline" and n.id not in LNG_ONLY | GROUPS_OF_PIPELINES]


def flow_rows(model: topology.Topology) -> list[topology.Link]:
    """The topology.csv rows that carry gas towards a landing point (Link.is_flow), without Snøhvit's (LNG)."""
    return [link for link in model.links if link.is_flow and link.from_id not in LNG_ONLY]


def landing_node(link: topology.Link) -> str:
    """Where a row's gas leaves the system: SEGAL for FLAGS and FUKA rows, else the row's to_id."""
    pipelines = [v for v in link.via if v in SEGAL_LINES]
    return SEGAL if pipelines and link.to_id == "st-fergus" else link.to_id


def build_graph(model: topology.Topology, capacities: list[CapacityRecord], junctions: list[Junction]) -> Graph:
    """Nodes and edges, then every flow row of topology.csv walked through them (RouteError if one cannot be)."""
    by_id = {c.id: c for c in capacities}
    node_rows = {c.topology_id: c for c in capacities if c.segment_from is None}

    nodes: dict[str, SimNode] = {}
    for node_id in _graph_node_ids(model):
        node = model.nodes[node_id]
        row = node_rows.get(node_id)
        if row is None:
            raise RouteError(f"{node_id}: no row in capacities.csv")
        nodes[node_id] = SimNode(id=node_id, name=node.name, kind=node.type, capacity_mcmd=row.capacity_mcmd,
                                 capacity_id=row.id, on_map=True, sole_supply_of=[])
    segal = node_rows.get(SEGAL)
    if segal is None:
        raise RouteError("segal: no row in capacities.csv")
    nodes[SEGAL] = SimNode(id=SEGAL, name=SEGAL_NAME, kind="landing_point", capacity_mcmd=segal.capacity_mcmd,
                           capacity_id=segal.id, on_map=False, sole_supply_of=[],
                           note="The terminal at St Fergus where FLAGS and FUKA land; Gassco nominates it as its own "
                                "exit. Drawn at St Fergus on the map.")
    for junction in junctions:
        if junction.id in nodes:
            raise RouteError(f"junction {junction.id} repeats a node id")
        nodes[junction.id] = SimNode(id=junction.id, name=junction.name, kind="junction", capacity_mcmd=None,
                                     capacity_id=None, on_map=False, sole_supply_of=[], note=junction.note or None)

    edges: dict[str, SimEdge] = {}
    for row in capacities:
        if row.segment_from is None or row.topology_id in LNG_ONLY | NOT_EXPORT:
            continue
        for end in (row.segment_from, row.segment_to):
            if end not in nodes:
                raise RouteError(f"{row.id}: {end} is not a graph node")
        edges[row.id] = SimEdge(id=row.id, kind="pipeline", from_node=row.segment_from, to_node=row.segment_to,
                                asset_id=row.topology_id, capacity_mcmd=row.capacity_mcmd, capacity_id=row.id,
                                sole_supply_of=[])
    for junction in junctions:
        for inlet in junction.inlets:
            if inlet not in nodes:
                raise RouteError(f"junction {junction.id}: inlet {inlet} is not a graph node")
            edge_id = f"inlet:{inlet}>{junction.id}"
            edges[edge_id] = SimEdge(id=edge_id, kind="inlet", from_node=inlet, to_node=junction.id, asset_id=None,
                                     capacity_mcmd=None, capacity_id=None, sole_supply_of=[])

    graph = Graph(nodes, edges, {})
    for link in flow_rows(model):
        graph.routes[link.line] = route(graph, model, link, by_id)
    used = {e for path in graph.routes.values() for e in path}
    unused = sorted(set(graph.edges) - used)
    if unused:
        raise RouteError(f"edges no topology.csv row uses: {unused}")
    return graph


def _add_direct(graph: Graph, model: topology.Topology, a: str, b: str) -> str:
    """The edge for a step from node a straight to node b: a link between two hubs, otherwise an inlet."""
    kind = "link" if model.nodes[a].type == "hub" and model.nodes[b].type == "hub" else "inlet"
    edge_id = f"{kind}:{a}>{b}"
    graph.edges.setdefault(edge_id, SimEdge(id=edge_id, kind=kind, from_node=a, to_node=b, asset_id=None,
                                            capacity_mcmd=None, capacity_id=None, sole_supply_of=[]))
    return edge_id


def _sections(graph: Graph, pipeline: str) -> list[SimEdge]:
    return [e for e in graph.edges.values() if e.asset_id == pipeline]


def _path_within(sections: list[SimEdge], start: str, targets: set[str]) -> list[str] | None:
    """The shortest chain of sections from start to any target (breadth first), or None."""
    queue: deque[tuple[str, list[str]]] = deque([(start, [])])
    seen = {start}
    while queue:
        node, path = queue.popleft()
        if node in targets:
            return path
        for edge in sections:
            if edge.from_node == node and edge.to_node not in seen:
                seen.add(edge.to_node)
                queue.append((edge.to_node, [*path, edge.id]))
    return None


def route(graph: Graph, model: topology.Topology, link: topology.Link, capacities: Mapping[str, CapacityRecord]) -> list[str]:
    """The edges one topology.csv row's gas takes, from its from_id to its landing node.

    Each pipeline of `via` is entered at the current node, or at a junction that lists the current node as an inlet
    (the inlet edge is part of the route), and left where the next step starts: the next node of the chain, or a node
    where the next pipeline has a section. A node followed by a node is a direct step (a link or an inlet).
    """
    del capacities  # the sections are already graph edges
    chain = [*link.via, landing_node(link)]
    current = link.from_id
    path: list[str] = []
    for i, step in enumerate(chain):
        if step in graph.nodes:
            if step != current:
                path.append(_add_direct(graph, model, current, step))
                current = step
            continue
        sections = _sections(graph, step)
        if not sections:
            raise RouteError(f"{link.label()}: {step} has no section in capacities.csv")
        nxt = chain[i + 1]
        targets = {nxt} if nxt in graph.nodes else {e.from_node for e in _sections(graph, nxt)}
        entry = current
        if not any(e.from_node == current for e in sections):
            junctions = [j for j in graph.nodes.values() if j.kind == "junction"
                         and f"inlet:{current}>{j.id}" in graph.edges and any(e.from_node == j.id for e in sections)]
            if len(junctions) != 1:
                raise RouteError(f"{link.label()}: {step} has no section starting at {current} or at one of its junctions")
            entry = junctions[0].id
            path.append(f"inlet:{current}>{entry}")
        within = _path_within(sections, entry, targets)
        if within is None:
            raise RouteError(f"{link.label()}: {step} does not lead from {entry} to {sorted(targets)}")
        path.extend(within)
        current = graph.edges[within[-1]].to_node if within else entry
    return path


# ---------------------------------------------------------------------------------------------------
# 2. Reachability
# ---------------------------------------------------------------------------------------------------


def _reachable(graph: Graph, starts: Iterable[str], without_nodes: frozenset[str] = frozenset(),
               without_edges: frozenset[str] = frozenset()) -> set[str]:
    seen = {s for s in starts if s not in without_nodes}
    queue = deque(seen)
    while queue:
        node = queue.popleft()
        for edge in graph.out_edges(node, without_edges):
            if edge.to_node not in seen and edge.to_node not in without_nodes:
                seen.add(edge.to_node)
                queue.append(edge.to_node)
    return seen


def sources(graph: Graph) -> list[str]:
    """Where gas starts: nodes no edge leads into (fields, and groups without member rows)."""
    targets = {e.to_node for e in graph.edges.values()}
    return [n for n in graph.nodes if n not in targets]


def sole_supply(graph: Graph, exits: list[str], nodes: Iterable[str] = (), edges: Iterable[str] = ()) -> list[str]:
    """Exits that no source reaches once these nodes and edges are gone (exits in `nodes` included)."""
    gone_nodes, gone_edges = frozenset(nodes), frozenset(edges)
    before = _reachable(graph, sources(graph))
    after = _reachable(graph, sources(graph), gone_nodes, gone_edges)
    return [x for x in exits if x in before and x not in after]


def reaches(graph: Graph, exits: list[str], nodes: Iterable[str] = (), edges: Iterable[str] = ()) -> list[str]:
    """Exits gas from these nodes, or from the ends of these edges, can reach."""
    starts = [*nodes, *(graph.edges[e].to_node for e in edges)]
    found = _reachable(graph, starts)
    return [x for x in exits if x in found]


def with_sole_supply(graph: Graph, exits: list[str]) -> Graph:
    """The graph with every node's and edge's sole_supply_of filled in."""
    nodes = {k: n.model_copy(update={"sole_supply_of": sole_supply(graph, exits, nodes=[k])})
             for k, n in graph.nodes.items()}
    edges = {k: e.model_copy(update={"sole_supply_of": sole_supply(graph, exits, edges=[k])})
             for k, e in graph.edges.items()}
    return Graph(nodes, edges, graph.routes)


# ---------------------------------------------------------------------------------------------------
# Exits and assets
# ---------------------------------------------------------------------------------------------------


def build_exits(points: flows.PointsConfig, nominations: NominationsFile, graph: Graph) -> list[SimExit]:
    """points.yaml's landing points, then SEGAL, with today's nomination (all must be graph nodes and in the feed)."""
    by_id = {e.id: e for e in nominations.exits}
    named = [(p.id, p.name, p.country) for p in points.landing_points]
    st_fergus = by_id.get("st-fergus")
    if st_fergus is not None and "st-fergus" not in {p for p, _, _ in named}:
        named.append(("st-fergus", st_fergus.name, st_fergus.country or "GB"))
    named.append((SEGAL, SEGAL_NAME, SEGAL_COUNTRY))
    out = []
    for exit_id, name, country in named:
        if exit_id not in graph.nodes:
            raise RouteError(f"exit {exit_id} is not a graph node")
        if exit_id not in by_id:
            raise ValueError(f"nominations.json has no exit {exit_id}")
        out.append(SimExit(id=exit_id, name=name, country=country, eu=country in EU_COUNTRIES,
                           nomination_mcmd=by_id[exit_id].nomination_mcmd))
    return out


def _table_row(record: CapacityRecord) -> str:
    """'row 14' from 'p. 1, table row 14: ...' (Gassco's table), or the UMM message id."""
    text = record.page_line or ""
    if text.startswith("p. 1, table row "):
        return "row " + text.removeprefix("p. 1, table row ").split(":", 1)[0]
    return text.split(" (", 1)[0]


def _number(value: float) -> str:
    return f"{value:g}"


def capacity_text(record: CapacityRecord) -> str:
    """One capacity with where it comes from, in a line."""
    assert record.capacity_mcmd is not None
    if record.basis and record.basis.startswith("UMM"):
        message = _table_row(record).removeprefix("UMM ").rstrip("_").split("_")[0]
        return (f"{_number(record.capacity_mcmd)} mcm/d: the highest technical capacity Gassco reported "
                f"(UMM {message}, published {record.as_of})")
    if record.basis and "summed" in record.basis:
        rows = [part.split(":", 1)[0].removeprefix("p. 1, table ") for part in (record.page_line or "").split("; ")]
        return (f"{_number(record.capacity_mcmd)} mcm/d: the lines ending here, Gassco 2024 capacity table "
                f"({', '.join(rows)})")
    return f"{_number(record.capacity_mcmd)} mcm/d: Gassco 2024 capacity table, {_table_row(record)}"


def pipeline_capacity(sections: list[SimEdge], capacities: Mapping[str, CapacityRecord],
                      names: Mapping[str, str]) -> tuple[float | None, str | None, list[str]]:
    """A pipeline's default cut: its capacity where gas enters it, the entry sections added.

    An entry section starts at a node no other section of the same pipeline ends at (Statpipe: Kårstø and the Heimdal
    bypass; Zeepipe: both branches leave Sleipner). Unknown if one of them is.
    """
    ends = {e.to_node for e in sections}
    entries = [e for e in sections if e.from_node not in ends]
    ids = [e.id for e in entries]
    if any(e.capacity_mcmd is None for e in entries):
        return None, None, ids
    if len(entries) == 1 and len({e.capacity_mcmd for e in sections}) == 1:
        return entries[0].capacity_mcmd, capacity_text(capacities[entries[0].id]), ids
    total = round(sum(e.capacity_mcmd for e in entries), 3)  # type: ignore[misc]
    parts = [f"{_number(e.capacity_mcmd)} ({_table_row(capacities[e.id])}, {names[e.from_node]} to "  # type: ignore[arg-type]
             f"{names[e.to_node]})" for e in entries]
    text = (f"{_number(total)} mcm/d = {' + '.join(parts)}: Gassco 2024 capacity table, the sections where gas "
            f"enters the line" if len(entries) > 1 else
            f"{_number(total)} mcm/d: Gassco 2024 capacity table, {_table_row(capacities[entries[0].id])}, the "
            f"section where gas enters the line")
    return total, text, ids


def build_assets(model: topology.Topology, graph: Graph, capacities: list[CapacityRecord],
                 exits: list[str]) -> list[SimAsset]:
    """Every topology node and pipeline, plus SEGAL, in topology_nodes.csv order: what the simulator can pick."""
    by_id = {c.id: c for c in capacities}
    node_rows = {c.topology_id: c for c in capacities if c.segment_from is None}
    out: list[SimAsset] = []
    ids = [n.id for n in model.nodes.values()]
    for asset_id in [*ids, SEGAL]:
        node = model.nodes.get(asset_id)
        kind = node.type if node else "landing_point"
        name = node.name if node else SEGAL_NAME
        reason: str | None = None
        nodes: list[str] = []
        edges: list[str] = []
        capacity: float | None = None
        text: str | None = None
        cap_ids: list[str] = []
        if asset_id in LNG_ONLY:
            reason = REASON_LNG
        elif asset_id in GROUPS_OF_PIPELINES:
            reason = REASON_GROUP
        elif asset_id in NOT_EXPORT:
            reason = REASON_IMPORT
        elif kind == "pipeline":
            sections = _sections(graph, asset_id)
            if not sections:
                raise RouteError(f"pipeline {asset_id} has no section in the graph")
            edges = [e.id for e in sections]
            capacity, text, cap_ids = pipeline_capacity(sections, by_id, {k: n.name for k, n in graph.nodes.items()})
            if capacity is None:
                reason = REASON_UNKNOWN
        else:
            nodes = [asset_id]
            row = node_rows[asset_id]
            cap_ids = [row.id]
            capacity = row.capacity_mcmd
            text = capacity_text(row) if capacity is not None else None
            if capacity is None and kind != "landing_point":
                reason = REASON_UNKNOWN
        row_for_lookup = node_rows.get(asset_id)
        if not cap_ids and row_for_lookup is not None:
            cap_ids = [row_for_lookup.id]
            if capacity is None and row_for_lookup.capacity_mcmd is not None:
                capacity, text = row_for_lookup.capacity_mcmd, capacity_text(row_for_lookup)
        in_graph = bool(nodes or edges)
        out.append(SimAsset(
            id=asset_id, name=name, kind=kind, modelled=reason is None, reason=reason, nodes=nodes, edges=edges,
            capacity_mcmd=capacity, capacity_text=text, capacity_ids=cap_ids,
            reaches=reaches(graph, exits, nodes, edges) if in_graph else [],
            sole_supply_of=sole_supply(graph, exits, nodes, edges) if in_graph else [],
            can_uprate=reason is None and kind in ("field", "plant", "group"),
        ))
    return out


# ---------------------------------------------------------------------------------------------------
# 3. The baseline storage path
# ---------------------------------------------------------------------------------------------------


def gas_year_start(day: date) -> int:
    """The gas year a day belongs to, by its starting year: 1 Oct 2021 - 30 Sep 2022 is 2021."""
    return day.year if day.month >= 10 else day.year - 1


def gas_year_label(start: int) -> str:
    return f"{start}/{(start + 1) % 100:02d}"


def complete_gas_years(start_day: date, n: int = GAS_YEARS) -> list[int]:
    """The last n gas years before the one start_day is in (a gas year runs 1 Oct - 30 Sep)."""
    last = gas_year_start(start_day) - 1
    return list(range(last - n + 1, last + 1))


def key_dates(start_day: date) -> list[KeyDate]:
    """The next 1 Feb and 1 Apr after start_day, and the 1 Nov after that 1 Apr (start of next winter)."""
    def next_on(month: int, after: date) -> date:
        candidate = date(after.year, month, 1)
        return candidate if candidate > after else date(after.year + 1, month, 1)

    feb, apr = next_on(2, start_day), next_on(4, start_day)
    nov = next_on(11, apr)
    return [KeyDate(date=feb, label="1 Feb"), KeyDate(date=apr, label="1 Apr (end of winter)"),
            KeyDate(date=nov, label="1 Nov (start of next winter)")]


def storage_series(history: pd.DataFrame, storage_file: StorageFile) -> tuple[dict[date, float], dict[date, float]]:
    """TWh and % full per gas day: gie_eu_daily.csv, extended by storage.json's newer days.

    gie_eu_daily.csv is rewritten only by the manual event_data job; storage.json moves every day. Days the CSV has
    keep its values (the same numbers the event study used); later days come from storage.json.
    """
    twh = {d: float(v) for d, v in zip(history["gas_day"], history["gas_in_storage_twh"], strict=True) if pd.notna(v)}
    pct = {d: float(v) for d, v in zip(history["gas_day"], history["full_pct"], strict=True) if pd.notna(v)}
    last = max(twh)
    for point in storage_file.series:
        if point.date > last:
            twh[point.date], pct[point.date] = point.eu_twh, point.eu_pct
    return twh, pct


def net_by_day(twh: Mapping[date, float], years: list[int]) -> dict[date, float]:
    """Net injection (+) or withdrawal (-) per gas day of these gas years: the change from the day before, TWh/d."""
    out: dict[date, float] = {}
    for year in years:
        day = date(year, 10, 1)
        while day <= date(year + 1, 9, 30):
            before = day - timedelta(days=1)
            if day not in twh or before not in twh:
                raise ValueError(f"gas year {gas_year_label(year)}: no storage level on {before} or {day}")
            out[day] = twh[day] - twh[before]
            day += timedelta(days=1)
    return out


def _same_day(year: int, month: int, day: int) -> date:
    """The day (month, day) in gas year `year`; 29 Feb in a year without one is 28 Feb (storage.band_source_day)."""
    calendar_year = year if month >= 10 else year + 1
    return storage.band_source_day(date(2024, month, day), calendar_year)


def profile_net(net: Mapping[date, float], years: list[int], month: int, day: int) -> list[float]:
    """The net change on (month, day) in each of these gas years."""
    return [net[_same_day(year, month, day)] for year in years]


def bands(pct: Mapping[date, float], days: list[date]) -> dict[date, tuple[float, float, float] | None]:
    """(min, avg, max) of % full on the same calendar day in the 5 calendar years before each day (storage.json's
    band, storage.five_year_bands). None if one of those years has no value."""
    out: dict[date, tuple[float, float, float] | None] = {}
    for day in days:
        years = list(range(day.year - storage.BAND_YEARS, day.year))
        out[day] = _min_avg_max([pct.get(storage.band_source_day(day, y)) for y in years])
    return out


def gas_year_bands(pct: Mapping[date, float], days: list[date], years: list[int]) -> dict[date, tuple[float, float, float] | None]:
    """(min, avg, max) of % full on the same day in these gas years: the same years on every day of the path, so the
    band cannot jump when the calendar year changes (the ex2022 variant)."""
    return {day: _min_avg_max([pct.get(_same_day(y, day.month, day.day)) for y in years]) for day in days}


def _min_avg_max(values: list[float | None]) -> tuple[float, float, float] | None:
    if not values or any(v is None for v in values):
        return None
    numbers = [float(v) for v in values]  # type: ignore[arg-type]
    return (min(numbers), round(sum(numbers) / len(numbers), 2), max(numbers))


def gas_years_without(years: list[int], calendar_year: int) -> list[int]:
    """The gas years with no day in calendar_year (gas year y runs 1 Oct y - 30 Sep y+1)."""
    return [y for y in years if calendar_year not in (y, y + 1)]


def baseline_variant(variant: str, twh: Mapping[date, float], pct: Mapping[date, float], start_day: date,
                     end_day: date, capacity_twh: float,
                     start_band: tuple[float, float, float] | None = None) -> BaselineVariant:
    """One variant: today's level plus the mean net change per calendar day; the spread from each year's own path.

    "all": the last 5 complete gas years; its band is storage.json's (the 5 calendar years before each day), which on
    every day of the path covers the same 5 gas years as the profile. "ex2022": the complete gas years with no day in
    2022, for the profile, the spread and the band alike.

    start_band: storage.json's published (min, avg, max) for start_day, used by "all" on that day. Recomputing it from
    gie_eu_daily.csv can miss by 0.01: GIE revises past days slightly, and that file is a snapshot (storage_series)
    while storage.json is fetched daily. The site shows both, so the same day must carry the same number.
    """
    complete = complete_gas_years(start_day)
    years = complete if variant == "all" else gas_years_without(complete, EXCLUDED_YEAR)
    net = net_by_day(twh, years)
    days = [start_day + timedelta(days=i) for i in range((end_day - start_day).days + 1)]
    level = twh[start_day]
    central, per_year = [level], {y: [level] for y in years}
    for day in days[1:]:
        values = profile_net(net, years, day.month, day.day)
        central.append(central[-1] + sum(values) / len(values))
        for year in years:
            per_year[year].append(per_year[year][-1] + net[_same_day(year, day.month, day.day)])
    band = bands(pct, days) if variant == "all" else gas_year_bands(pct, days, years)
    if variant == "all" and start_band is not None:
        band[start_day] = start_band
    out_days = []
    for i, day in enumerate(days):
        to_pct = lambda value: round(value / capacity_twh * 100, 2)  # noqa: E731
        paths = [central[i], *(per_year[y][i] for y in years)]
        b = band[day]
        out_days.append(BaselineDay(
            date=day, twh=round(central[i], 2), pct=to_pct(central[i]), low_pct=to_pct(min(paths)),
            high_pct=to_pct(max(paths)), avg5y_pct=b[1] if b else None, min5y_pct=b[0] if b else None,
            max5y_pct=b[2] if b else None,
        ))
    labels = [gas_year_label(y) for y in years]
    if variant == "all":
        label = "Average of the last 5 complete gas years"
        band_note = "EU % full on the same day in the 5 calendar years before"
    else:
        label = f"Without 2022: gas years {labels[0]} to {labels[-1]}"
        band_note = (f"EU % full on the same day in gas years {labels[0]} to {labels[-1]} (the complete gas years with "
                     f"no day in 2022)")
    return BaselineVariant(id=variant, label=label, gas_years=labels, spread_years=labels, band_note=band_note,
                           days=out_days)


def build_baseline(history: pd.DataFrame, storage_file: StorageFile) -> StorageBaseline:
    twh, pct = storage_series(history, storage_file)
    latest = storage_file.series[-1]
    capacity_rows = history.dropna(subset=["working_gas_volume_twh"])
    capacity_twh = float(capacity_rows["working_gas_volume_twh"].iloc[-1])
    capacity_day = capacity_rows["gas_day"].iloc[-1]
    dates = key_dates(latest.date)
    end_day = max(k.date for k in dates)
    start_band = None
    if latest.min5y_pct is not None and latest.avg5y_pct is not None and latest.max5y_pct is not None:
        start_band = (latest.min5y_pct, latest.avg5y_pct, latest.max5y_pct)
    variants = [baseline_variant(v, twh, pct, latest.date, end_day, capacity_twh, start_band) for v in ("all", "ex2022")]
    return StorageBaseline(start_day=latest.date, start_twh=round(twh[latest.date], 2), start_pct=latest.eu_pct,
                           capacity_twh=capacity_twh, capacity_day=capacity_day, key_dates=dates, variants=variants,
                           source_url=publish.STORAGE_SOURCE_URL, credit=publish.STORAGE_CREDIT)


# ---------------------------------------------------------------------------------------------------
# 4. Price block
# ---------------------------------------------------------------------------------------------------


def duration_range(table: pd.DataFrame) -> tuple[float, float]:
    """Expected durations (days) in the main sample (events.csv rows with no exclusion), without the events that are
    not news (event_study.NOT_NEWS_EVENTS: the Hammerfest LNG fire, 549 days, first published 14 months late)."""
    main = table[table["excluded_reason"].isna() | (table["excluded_reason"] == "")]
    main = main[~main["event_id"].isin(event_study.NOT_NEWS_EVENTS)]
    values = main["expected_duration_days"].dropna()
    if values.empty:
        raise ValueError("no expected durations in the main sample")
    return float(values.min()), float(values.max())


def _end_event(events: list[StudyEvent], value, highest: bool) -> str:
    """The event at one end of a range: the lowest or highest value, ties broken by the latest day 0."""
    candidates = [e for e in events if value(e) is not None]
    best = (max if highest else min)(value(e) for e in candidates)
    return max((e for e in candidates if value(e) == best), key=lambda e: e.day0).event_id


def range_events(events: list[StudyEvent]) -> SimRangeEvents:
    """Which outage sits at each end of the observed ranges: volumes over the regression's events (lost_range_mcmd),
    durations over the main sample without the events that are not news (duration_range)."""
    in_regression = [e for e in events if e.in_regression]
    news = [e for e in events if e.event_id not in event_study.NOT_NEWS_EVENTS]
    volume = lambda e: e.first_volume_mcmd  # noqa: E731
    duration = lambda e: e.expected_duration_days  # noqa: E731
    return SimRangeEvents(volume_low=_end_event(in_regression, volume, False),
                          volume_high=_end_event(in_regression, volume, True),
                          duration_low=_end_event(news, duration, False), duration_high=_end_event(news, duration, True))


def build_price(study: EventStudyFile, table: pd.DataFrame) -> SimPrice:
    c = study.calculator
    return SimPrice(as_of=study.as_of, alpha=c.alpha, beta=c.beta, gamma=c.gamma, cov=c.cov, t_critical=c.t_critical,
                    lost_unit_mcmd=c.lost_unit_mcmd, lost_range_mcmd=c.lost_range_mcmd, gap_range_pp=c.gap_range_pp,
                    duration_range_days=duration_range(table), first_day0=study.sample.first_day0,
                    last_day0=study.sample.last_day0, n_events=study.main.n, events=study.events,
                    range_events=range_events(study.events))


# ---------------------------------------------------------------------------------------------------
# 5. Assumptions
# ---------------------------------------------------------------------------------------------------


def _pm(value: float, digits: int = 2) -> str:
    return f"{value:+.{digits}f}".replace("-", "−")


def build_assumptions(capacities: list[CapacityRecord], conversion: SimConversion, baseline: StorageBaseline,
                      price: SimPrice, nominations: SimNominations, exits: list[SimExit],
                      conflicts: list[str]) -> list[Assumption]:
    """The simulator's assumptions, each with its value and source. Shown in the Assumptions panel and on the methods
    page; the model's tests refer to these ids."""
    known = sum(c.capacity_mcmd is not None for c in capacities)
    uk = [x.name for x in exits if not x.eu]
    low, high = price.duration_range_days
    cap_url = f"{REPO_URL}/pipeline/config/capacities.csv"
    topo_url = f"{REPO_URL}/pipeline/config/topology.csv"
    study_url = f"{REPO_URL}/docs/analysis.md"
    out = [
        Assumption(id="A-conversion", label="Volume to energy",
                   value=f"1 Sm³ = {conversion.kwh_per_sm3:g} kWh (40 MJ), so 1 mcm = {conversion.twh_per_mcm:g} TWh",
                   detail="Lost gas in mcm/d times days, converted to TWh at this standard energy content. Real gas "
                          "varies a few percent around it.",
                   source="Norwegian Petroleum Directorate's energy calculator (norskpetroleum.no)",
                   source_url=conversion.source_url),
        Assumption(id="A-capacity", label="Capacities",
                   value=f"{known} of {len(capacities)} rows have a published number; the rest are not modelled",
                   detail="Pipelines: Gassco's 2024 capacity table. Fields and plants: the highest technical capacity "
                          "Gassco ever reported in a UMM (max reported, not nameplate). Where nothing is published, "
                          "the asset cannot be cut and its pipe or node is not treated as a limit.",
                   source="pipeline/config/capacities.csv (Gassco 2024 table, Gassco UMM history)", source_url=cap_url),
        Assumption(id="A-cut", label="Size of a cut",
                   value="Default: the asset's full capacity; a landing point: today's nomination there",
                   detail="Fields rarely run at their highest reported capacity, so the default is a large cut. "
                          "You can change the size.",
                   source="pipeline/config/capacities.csv", source_url=cap_url),
        Assumption(id="A-nominations", label="Today's flows",
                   value=f"Gassco's exit nominations for gas day {nominations.gas_day} (or newer, when the site has it)",
                   detail="Only the flow at each landing point is known. Flows inside the network are not published, "
                          f"so none is assumed. Gassco's 'other' exit ({nominations.other_mcmd:g} mcm/d) is not modelled.",
                   source="Gassco, aggregated exit nominations (umm.gassco.no)", source_url=nominations.source_url),
        Assumption(id="A-routing", label="Routes",
                   value="Every route in the hand-checked topology, in either of its branches",
                   detail="Gas can take any route topology.csv lists, not only the one it takes today. Draupner and "
                          "Sleipner, where Area D lines meet, are treated as one connected system.",
                   source="pipeline/config/topology.csv, sim_junctions.csv", source_url=topo_url),
        Assumption(id="A-split", label="Who loses gas",
                   value="Landing points only this asset supplies lose first; the rest of the cut is shared in "
                         "proportion to today's nominations",
                   detail="No landing point loses more than it receives today. A cut bigger than what the asset's "
                          "landing points receive is flagged: that gas is not flowing today.",
                   source="Model rule (web/src/sim/)", source_url=None),
        Assumption(id="A-spare", label="Spare capacity",
                   value="Capacity minus the nominations known to flow through; elsewhere all capacity is free",
                   detail="Known only where every route to a landing point passes a pipe or plant. Elsewhere the "
                          "simulator cannot tell how full a line is, so rerouted gas is an upper bound ('up to').",
                   source="Model rule (web/src/sim/)", source_url=None),
        Assumption(id="A-conflict", label="Data that disagree",
                   value="Where today's nominations exceed a published capacity, the nomination is used as the "
                         "capacity",
                   detail=("Today: " + "; ".join(conflicts) + ".") if conflicts else "No conflict today.",
                   source="nominations.json against capacities.csv", source_url=cap_url),
        Assumption(id="A-reroute", label="Rerouting",
                   value="Gas from a cut pipeline, hub or landing point can go round it, up to the spare capacity",
                   detail="A field or plant cut loses its gas: nothing upstream can go round it, and no other field "
                          "produces more (no supply response).",
                   source="Model rule (web/src/sim/)", source_url=None),
        Assumption(id="A-lag", label="Transport lag",
                   value="0 days by default (slider: 0 to 3)",
                   detail="Gassco nominates exits per gas day, and a UMM gives the reduced capacity from the hour the "
                          "outage starts, so deliveries change within the day. The 3-7 days in docs/analysis.md is how "
                          "long the gas itself travels (unverified); the slider moves the storage effect later and "
                          "changes no total.",
                   source="docs/domain.md, docs/analysis.md", source_url=study_url),
        Assumption(id="A-lng", label="LNG cover",
                   value="0% by default (slider: 0-100%)",
                   detail="The share of the lost gas that extra LNG cargoes replace. At 0%, all of it comes out of "
                          "storage.",
                   source="docs/analysis.md, 'Storage balance and simulator'", source_url=study_url),
        Assumption(id="A-demand", label="No demand or supply response",
                   value="Lost gas comes out of EU storage one for one",
                   detail="Demand does not fall and no one else sends more gas, unless you set LNG cover. Real markets "
                          "respond, so the storage effect is a 'before anyone reacts' figure.",
                   source="docs/analysis.md, 'Storage balance and simulator'", source_url=study_url),
        Assumption(id="A-eu", label="Which landing points count",
                   value="All by default, counting gas meant for the UK against EU storage; option: EU landing "
                         "points only",
                   detail=f"{', '.join(uk)} are in the UK. By default a loss there counts against EU storage, assuming "
                          "the UK replaces it from the continent through its interconnectors to Belgium and the "
                          "Netherlands, and the storage sentence says so. With 'EU landing points only' it is left "
                          "out, and the sentence says 'EU storage'.",
                   source="Model rule (web/src/sim/)", source_url=None),
        Assumption(id="A-baseline", label="Storage without the shock",
                   value=(f"Today's EU storage ({baseline.start_twh:g} TWh, {baseline.start_pct:g}% on "
                          f"{baseline.start_day}) plus the average net injection or withdrawal on each calendar day in "
                          f"gas years {baseline.variants[0].gas_years[0]} to {baseline.variants[0].gas_years[-1]}"),
                   detail="The band is the lowest and highest path from each gas year's own pattern. A variant leaves "
                          "out 2022, when Europe filled storage at any price.",
                   source="GIE AGSI+ (data/history/gie_eu_daily.csv, storage.json)", source_url=baseline.source_url),
        Assumption(id="A-capacity-eu", label="EU storage capacity",
                   value=f"{baseline.capacity_twh:g} TWh working gas volume ({baseline.capacity_day})",
                   detail="Converts TWh to % full.", source="GIE AGSI+", source_url=baseline.source_url),
        Assumption(id="A-price", label="Price range",
                   value=(f"β·L + γ·L·G: β = {_pm(price.beta, 3)}% per 10 mcm/d, γ = {_pm(price.gamma, 4)}% per 10 "
                          f"mcm/d per point of storage gap, with the 95% band"),
                   detail="L is the cut in units of 10 mcm/d, G the EU storage gap to its 5-year average on the start "
                          f"date. From {price.n_events} unplanned outages, {price.first_day0.year}-"
                          f"{price.last_day0.year}: the next-day move of the front-month price. The price panel also "
                          f"adds α ({_pm(price.alpha, 2)}%), the average move on outage days of any size.",
                   source="Event study (event_study.json, docs/analysis.md)", source_url=study_url),
        Assumption(id="A-gap", label="Storage gap outside the data",
                   value=(f"Observed gaps: {_pm(price.gap_range_pp[0], 1)} to {_pm(price.gap_range_pp[1], 1)} "
                          f"points; outside, the closest observed gap is used"),
                   detail="The same rule as the price panel: no estimate is taken outside the data, and a note says so.",
                   source="event_study.json", source_url=study_url),
        Assumption(id="A-sample", label="What the data covers",
                   value=(f"Cuts of {price.lost_range_mcmd[0]:g}-{price.lost_range_mcmd[1]:g} mcm/d lasting "
                          f"{low:.1f}-{high:.1f} days"),
                   detail="Outside these ranges the event study has no outage to learn from, so no price range is "
                          "shown: the panel names the largest (or smallest, longest, shortest) outage in the sample and "
                          "lists the closest real outages by size, with what the front-month did. Durations leave out "
                          "the Hammerfest LNG fire (549 days), which reached the data 14 months late.",
                   source="events.csv, event_study.json", source_url=study_url),
        Assumption(id="A-planned", label="Planned outages",
                   value="No preset simulates planned maintenance; one simulates an overrun of it",
                   detail="Planned work is already in the baseline: the average net injection of past gas years "
                          "includes each year's normal maintenance season, so simulating a planned outage would count "
                          "it twice. The event study also covers unplanned outages only. What is not planned is work "
                          "that runs late, hence the preset 'Troll's September maintenance overruns by a week'.",
                   source="docs/design.md 'Simulate an outage'; event_study.json", source_url=study_url),
        Assumption(id="A-uprate", label="Running an asset harder",
                   value="Extra gas goes out up to the spare capacity on its routes; the rest cannot be exported",
                   detail="No price range for an uprate: the event study looked at outages only.",
                   source="Model rule (web/src/sim/)", source_url=None),
    ]
    return out


def edge_label(graph: Graph, edge: SimEdge, model: topology.Topology) -> str:
    """'Europipe II (Kårstø to Nybro tee on Europipe II)': the pipeline's name and the section's ends."""
    names = graph.nodes
    owner = model.nodes[edge.asset_id].name if edge.asset_id in model.nodes else edge.kind
    return f"{owner} ({names[edge.from_node].name} to {names[edge.to_node].name})"


def capacity_conflicts(graph: Graph, exits: list[SimExit], model: topology.Topology) -> list[str]:
    """Where today's nominations known to flow through a node or edge exceed its published capacity."""
    nominated = {x.id: x.nomination_mcmd for x in exits}
    out = []
    items: list[tuple[str, float | None, list[str]]] = [
        *((n.name, n.capacity_mcmd, n.sole_supply_of) for n in graph.nodes.values()),
        *((edge_label(graph, e, model), e.capacity_mcmd, e.sole_supply_of) for e in graph.edges.values()),
    ]
    for name, capacity, supplied in items:
        used = round(sum(nominated[x] for x in supplied), 2)
        if capacity is not None and used > capacity + 1e-9:
            out.append(f"{name}: {used:g} mcm/d nominated, published capacity {capacity:g}")
    return out


# ---------------------------------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------------------------------


def _read(path: Path, model: type):
    return model.model_validate_json(path.read_bytes())


def build_file(generated_at: datetime, public_dir: Path | None = None) -> SimulatorParamsFile:
    """simulator_params.json from the committed config, history and public files."""
    public_dir = public_dir or publish.PUBLIC_DIR
    model = topology.load_topology()
    capacities = load_capacities()
    graph = build_graph(model, capacities, load_junctions())
    nominations = _read(public_dir / publish.NOMINATIONS_FILENAME, NominationsFile)
    points = flows.load_points()
    exits = build_exits(points, nominations, graph)
    exit_ids = [x.id for x in exits]
    graph = with_sole_supply(graph, exit_ids)
    assets = build_assets(model, graph, capacities, exit_ids)

    storage_file = _read(public_dir / publish.STORAGE_FILENAME, StorageFile)
    baseline = build_baseline(storage_gap.load_history(), storage_file)
    study = _read(public_dir / publish.EVENT_STUDY_FILENAME, EventStudyFile)
    price = build_price(study, ev.read_csv())
    factor = points.conversion
    conversion = SimConversion(kwh_per_sm3=factor.kwh_per_m3, twh_per_mcm=factor.kwh_per_m3 * 1e6 / 1e9,
                               source_url=factor.source_url, source_quote=factor.source_quote)
    other = next((e.nomination_mcmd for e in nominations.exits if e.id == "other"), 0.0)
    sim_nominations = SimNominations(gas_day=nominations.gas_day, as_of=nominations.as_of,
                                     source_url=publish.NOMINATIONS_SOURCE_URL, other_mcmd=other,
                                     ncs_total_mcmd=nominations.ncs_total_mcmd)
    conflicts = capacity_conflicts(graph, exits, model)
    assumptions = build_assumptions(capacities, conversion, baseline, price, sim_nominations, exits, conflicts)
    return SimulatorParamsFile(
        generated_at=generated_at, as_of=storage_file.as_of, nodes=list(graph.nodes.values()),
        edges=list(graph.edges.values()), exits=exits, assets=assets, capacities=capacities,
        nominations=sim_nominations, baseline=baseline, conversion=conversion, price=price, assumptions=assumptions,
    )


def describe(content: SimulatorParamsFile) -> str:
    """A summary for the log: the graph, the baseline on its key dates, the conflicts."""
    lines = [f"{len(content.nodes)} nodes, {len(content.edges)} edges, {len(content.exits)} exits, "
             f"{sum(a.modelled for a in content.assets)} of {len(content.assets)} assets modelled"]
    for variant in content.baseline.variants:
        by_day = {d.date: d for d in variant.days}
        parts = []
        for key in content.baseline.key_dates:
            d = by_day[key.date]
            gap = f", 5-year avg {d.avg5y_pct:g}%" if d.avg5y_pct is not None else ""
            parts.append(f"{key.date}: {d.pct:g}% [{d.low_pct:g}-{d.high_pct:g}]{gap}")
        lines.append(f"baseline {variant.id}: " + "; ".join(parts))
    conflict = next(a for a in content.assumptions if a.id == "A-conflict")
    lines.append(f"conflicts: {conflict.detail}")
    return "\n".join(lines)


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def dump(content: SimulatorParamsFile) -> str:
    return json.dumps(content.model_dump(mode="json"), ensure_ascii=False, indent=2)
