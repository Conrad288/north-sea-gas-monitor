"""One-off (Phase 4b): write pipeline/config/capacities.csv, one row per asset (per segment for pipelines Gassco lists
in several segments), every number with its source.

Run from the repo root:  python scripts/build_capacities.py

Three kinds of number, in this order of preference (the Phase 4 brief, Part B1):
1. Pipelines: Gassco, "Det norske gasstransportsystemet 2024" (the poster "Gassco-operated systems at 2024"), its
   table of pipelines with Capacity (MSm3/d). Transcribed below, row by row, from the PDF downloaded on 2026-12-10
   (data/raw/gassco_capacity/gassco-2024.pdf, 249,222 bytes). The poster has no processing-plant capacities.
2. Fields, plants, groups, landing points without a Gassco pipeline capacity, and the UMM assets that are routes
   (Troll to Area G, Gina Krog Import): the highest technical capacity Gassco reported for the asset in the UMM
   history (data/history/acer_gassco_umm_messages.csv and gassco_umm_messages.csv), with the message and the day
   it was published. "Max reported", not "nameplate". Volumes over 1,000 (m3/d under an mcm/d label: events.py's
   rule 1) are left out.
3. Landing points: the sum of the Gassco 2024 capacities of the pipelines that end there, where they exist. The
   highest daily nomination (data/history/gassco_nominations_daily.csv) and the highest measured flow
   (data/public/flows.json, 90 gas days) are recorded in the note with their days, and so is the exit's max reported
   UMM technical capacity.
Anything else: capacity empty and note "unknown"; the simulator treats it as "not modelled" and says so.

Segment endpoints (segment_from, segment_to) use topology ids and the junctions of pipeline/config/sim_junctions.csv.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "pipeline" / "config" / "capacities.csv"

GASSCO_URL = "https://gassco.eu/wp-content/uploads/2024/12/Det-norske-gasstransportsystemet-2024.pdf"
GASSCO_SOURCE = 'Gassco, "Det norske gasstransportsystemet 2024", table "Gassco-operated systems at 2024"'
GASSCO_AS_OF = "2024-12"
UMM_URL = "https://umm.gassco.no"
UMM_SOURCE = "Gassco UMM history (ACER REMIT export + live Atom feed), technical capacity"

# The poster's table, in its order: (row, pipeline, from, to, length km, diameter in, capacity MSm3/d).
GASSCO_TABLE = [
    (1, "Haltenpipe", "Heidrun", "Tjeldbergodden", 250, "16", 4.7),
    (2, "Norne Gas Transport", "Norne", "Åsgard Transport", 128, "16", 11.0),
    (3, "Åsgard Transport", "Åsgard", "Kårstø", 707, "28/42", 71.7),
    (4, "Kvitebjørn Gas Pipeline", "Kvitebjørn", "Kollsnes", 147, "30", 33.5),
    (5, "Statpipe Rich Gas", "Statfjord", "Kårstø", 306, "30", 29.0),
    (6, "Statpipe", "Kårstø", "Draupner S", 228, "28", 12.0),
    (7, "Statpipe", "Heimdal Bypass", "Draupner S", 155, "36", 35.0),
    (8, "Statpipe", "Draupner S", "Ekofisk", 203, "36", 32.4),
    (9, "Zeepipe", "Sleipner", "Zeebrugge", 813, "40", 42.2),
    (10, "Zeepipe", "Sleipner", "Draupner S", 39, "30", 55.0),
    (11, "Zeepipe IIA", "Kollsnes", "Sleipner", 299, "40", 77.0),
    (12, "Zeepipe IIB", "Kollsnes", "Draupner E", 300, "40", 80.0),
    (13, "Europipe", "Draupner E", "Dornum/Emden", 667, "40/42", 48.0),
    (14, "Europipe II", "Kårstø", "Dornum", 660, "42/40", 73.5),
    (15, "Franpipe", "Draupner E", "Dunkerque", 840, "42", 54.2),
    (16, "Norpipe", "Ekofisk", "Emden", 431, "36", 34.0),
    (17, "Vesterled", "Heimdal Bypass", "St Fergus", 361, "32", 35.0),
    (18, "Oseberg Gas Transport (OGT)", "Oseberg", "Heimdal Bypass", 109, "36", 35.0),
    (19, "Langeled North (LLN)", "Nyhamna", "Sleipner", 627, "42", 74.7),
    (20, "Langeled South (LLS)", "Sleipner", "Easington", 543, "44", 73.8),
    (21, "Tampen Link", "Statfjord", "FLAGS Pipeline", 23, "32", 25.0),
    (22, "Gjøa Gas Pipe", "Gjøa", "FLAGS Pipeline", 131, "28", 18.2),
    (23, "UHGP", "Edvard Grieg", "SAGE Pipeline", 94, "16", 5.0),
    (24, "Polarled", "Aasta Hansteen", "Nyhamna", 482, "36", 57.6),
    (25, "Vestprosess", "Kollsnes/Sture", "Mongstad", 55, "12", 26.0),
]
# Rows not in topology.csv: Haltenpipe (to Tjeldbergodden, no export), UHGP (into the UK's SAGE), Vestprosess (NGL).
NOT_IN_TOPOLOGY = {1, 23, 25}

# Pipeline segments: (topology id, segment_from, segment_to, Gassco table row or None, note).
SEGMENTS: list[tuple[str, str, str, int | None, str]] = [
    ("troll-gassror", "troll", "kollsnes", None, "Troll A's three multiphase lines to Kollsnes (Equinor); not in Gassco's table."),
    ("troll-to-area-g", "troll", "x-kvitebjoern-line", None, "UMM asset; capacity: the UMM row of this asset."),
    ("kvitebjoern-gassror", "x-kvitebjoern-line", "kollsnes", 4, "Visund and Troll B join this line (sim_junctions.csv); the line's capacity is shared."),
    ("visund-gas", "visund", "x-kvitebjoern-line", None, "Visund to Visund T on the Kvitebjørn line; not in Gassco's table."),
    ("statpipe-rich-gas", "x-statpipe-rich", "kaarstoe", 5, "Gullfaks and Johan Sverdrup join this line."),
    ("johan-sverdrup-gassror", "johan-sverdrup", "x-statpipe-rich", None, "Not in Gassco's table."),
    ("aasgard-transport", "x-aasgard-transport", "kaarstoe", 3, "Åsgard, Kristin, Njord, Skarv, Norne and Heidrun gas share this line."),
    ("skarv-gassror", "skarv", "x-aasgard-transport", None, "Not in Gassco's table."),
    ("norne-gasstransport", "norne", "x-aasgard-transport", 2, ""),
    ("heidrun-gasstransport", "heidrun", "x-aasgard-transport", None, "Heidrun's line into Åsgard Transport; Gassco's table lists only Haltenpipe (Heidrun to Tjeldbergodden, 4.7), a different line."),
    ("polarled", "x-polarled", "nyhamna", 24, "Aasta Hansteen and Dvalin gas share this line."),
    ("ormen-lange-pipelines", "ormen-lange", "nyhamna", None, "Field lines (Shell); not in Gassco's table."),
    ("gina-krog-gasseksport", "gina-krog", "sleipner-a", None, "Not in Gassco's table."),
    ("snoehvit-gassror", "snoehvit", "hammerfest-lng", None, "Outside the export pipeline network: Melkøya ships LNG. Not in Gassco's table."),
    ("zeepipe-iia", "kollsnes", "x-sleipner-riser", 11, ""),
    ("zeepipe-iib", "kollsnes", "draupner-e", 12, ""),
    ("zeepipe-i", "x-sleipner-riser", "zeebrugge", 9, "Zeepipe (I), Sleipner to Zeebrugge."),
    ("zeepipe-i", "x-sleipner-riser", "draupner-s", 10, "Zeepipe (I), Sleipner to Draupner S."),
    ("langeled-north", "nyhamna", "x-sleipner-riser", 19, ""),
    ("langeled-south", "x-sleipner-riser", "easington", 20, ""),
    ("europipe-i", "draupner-e", "x-europipe-i-landfall", 13, "Gassco lists Europipe (I) Draupner E to Dornum/Emden as one line."),
    ("europipe-dornum-emden", "x-europipe-i-landfall", "emden", 13, "The onshore end of Europipe (I): Gassco's Draupner E to Dornum/Emden row covers it."),
    ("europipe-ii", "kaarstoe", "x-nybro-tee", 14, "Kårstø to the Nybro tee, where the Baltic Pipe branch leaves."),
    ("europipe-ii", "x-nybro-tee", "dornum", 14, "The Nybro tee to Dornum."),
    ("baltic-pipe", "x-nybro-tee", "nybro", None, "The Europipe II branch to Nybro (drawn on Gassco's poster, not in its table)."),
    ("franpipe", "draupner-e", "dunkerque", 15, ""),
    ("statpipe-dry-gas", "kaarstoe", "draupner-s", 6, "Statpipe, Kårstø to Draupner S."),
    ("statpipe-dry-gas", "x-heimdal-bypass", "draupner-s", 7, "Statpipe, Heimdal bypass to Draupner S."),
    ("statpipe-dry-gas", "draupner-s", "x-norpipe-y", 8, "Statpipe, Draupner S to Ekofisk (Norpipe Y)."),
    ("norpipe-gas", "x-norpipe-y", "emden", 16, ""),
    ("oseberg-gasstransport", "oseberg", "x-heimdal-bypass", 18, ""),
    ("vesterled", "x-heimdal-bypass", "st-fergus", 17, ""),
    ("tampen-link", "statfjord", "fields-delivering-into-segal", 21, "Into FLAGS (UK); the group node stands for FLAGS gas bound for SEGAL."),
    ("gjoea-gassror", "x-gjoea-gas-pipe", "fields-delivering-into-segal", 22, "Gjøa and Vega gas; into FLAGS (UK)."),
    ("flags", "fields-delivering-into-segal", "segal", None, "UK pipeline (not Gassco's); lands at the SEGAL terminal at St Fergus."),
    ("martin-linge-gassror", "martin-linge", "x-frigg-tp1", None, "Not in Gassco's table."),
    ("fuka", "x-frigg-tp1", "segal", None, "UK pipeline (not Gassco's); lands at the SEGAL terminal at St Fergus."),
]
# UMM assets that are routes, not nodes: their UMM capacity is the edge's.
UMM_PIPELINES = {"troll-to-area-g", "gina-krog-gassimport"}
NOT_GAS_EXPORT = {"gina-krog-gassimport": "Gas from Area D to Gina Krog (an import for injection), not an export route: not in the simulator's graph."}

COLUMNS = ["topology_id", "kind", "segment_from", "segment_to", "capacity_mcmd", "basis", "source", "source_url",
           "page_line", "as_of", "note"]


def umm_max() -> dict[str, dict]:
    """The highest technical capacity per topology id in the UMM history, with its message and publication day."""
    aliases = pd.read_csv(REPO / "pipeline/config/asset_aliases.csv")
    alias = dict(zip(aliases["umm_asset_name"], aliases["topology_id"], strict=True))
    frames = [pd.read_csv(REPO / "data/history" / name) for name in ("acer_gassco_umm_messages.csv", "gassco_umm_messages.csv")]
    m = pd.concat(frames, ignore_index=True)
    assert set(m["unit"]) == {"mcm/d"}, "every UMM is in mcm/d"
    m["topology_id"] = m["asset_name"].map(alias)
    m = m[(m["technical_capacity"] > 0) & (m["technical_capacity"] <= 1000)]  # rule 1 of events.py
    # Highest capacity first; ties: the earliest publication (when it was first seen).
    m = m.sort_values(["technical_capacity", "published_at_utc"], ascending=[False, True])
    best = m.groupby("topology_id").head(1)
    return {r.topology_id: {"cap": float(r.technical_capacity), "message_id": r.message_id.rstrip("_").replace("___", "_"),
                            "raw_id": r.message_id, "day": r.published_at_utc[:10], "name": r.asset_name}
            for r in best.itertuples()}


def landing_maxima() -> dict[str, str]:
    """Each landing point's highest daily nomination and highest measured flow, as a note."""
    noms = pd.read_csv(REPO / "data/history/gassco_nominations_daily.csv")
    flows = json.loads((REPO / "data/public/flows.json").read_text(encoding="utf-8"))
    notes = {}
    for exit_id in ["dornum", "emden", "zeebrugge", "dunkerque", "easington", "nybro", "st-fergus", "segal"]:
        parts = []
        n = noms[noms["exit_id"] == exit_id]
        if len(n):
            top = n.sort_values(["nomination_mcmd", "gas_day"], ascending=[False, True]).iloc[0]
            days = n["gas_day"].nunique()
            parts.append(f"highest daily nomination {top.nomination_mcmd:g} (gas day {top.gas_day}; "
                         f"gassco_nominations_daily.csv, {days} gas days so far)")
        best = None
        for day in flows["history"]:
            v = day["points"].get(exit_id)
            if v is not None and (best is None or v > best[0]):
                best = (v, day["gas_day"])
        if best:
            parts.append(f"highest measured flow {best[0]:g} (gas day {best[1]}; flows.json, "
                         f"{flows['history'][0]['gas_day']} to {flows['history'][-1]['gas_day']})")
        notes[exit_id] = "; ".join(parts)
    return notes


def gassco_row_text(row: int) -> str:
    r = GASSCO_TABLE[row - 1]
    return f"p. 1, table row {r[0]}: {r[1]}, {r[2]} -> {r[3]}, {r[4]} km, {r[5]} in, {r[6]} MSm3/d"


def main() -> None:
    nodes = pd.read_csv(REPO / "pipeline/config/topology_nodes.csv")
    kinds = dict(zip(nodes["id"], nodes["type"], strict=True))
    names = dict(zip(nodes["id"], nodes["name"], strict=True))
    umm = umm_max()
    maxima = landing_maxima()
    rows: list[dict] = []

    def umm_row(tid: str, kind: str, seg: tuple[str, str] = ("", ""), extra: str = "") -> dict:
        u = umm.get(tid)
        base = {"topology_id": tid, "kind": kind, "segment_from": seg[0], "segment_to": seg[1]}
        if u is None:
            return {**base, "capacity_mcmd": "", "basis": "", "source": "", "source_url": "", "page_line": "", "as_of": "",
                    "note": ("unknown: no Gassco capacity and no UMM for this asset. " + extra).strip()}
        return {**base, "capacity_mcmd": f"{u['cap']:g}", "basis": "UMM technical capacity, max reported",
                "source": UMM_SOURCE, "source_url": UMM_URL,
                "page_line": f"UMM {u['raw_id']} ({u['name']})", "as_of": u["day"],
                "note": ("Highest technical capacity Gassco reported for the asset (max reported, not nameplate). " + extra).strip()}

    # Pipelines, segment by segment.
    for tid, frm, to, row, note in SEGMENTS:
        if row is None:
            if tid in UMM_PIPELINES:
                rows.append(umm_row(tid, "pipeline", (frm, to), note))
            else:
                rows.append({"topology_id": tid, "kind": "pipeline", "segment_from": frm, "segment_to": to, "capacity_mcmd": "",
                             "basis": "", "source": "", "source_url": "", "page_line": "", "as_of": "",
                             "note": f"unknown. {note}".strip()})
            continue
        assert row not in NOT_IN_TOPOLOGY
        cap = GASSCO_TABLE[row - 1][6]
        rows.append({"topology_id": tid, "kind": "pipeline", "segment_from": frm, "segment_to": to, "capacity_mcmd": f"{cap:g}",
                     "basis": "Gassco 2024 capacity table", "source": GASSCO_SOURCE, "source_url": GASSCO_URL,
                     "page_line": gassco_row_text(row), "as_of": GASSCO_AS_OF, "note": note})
    for tid, why in NOT_GAS_EXPORT.items():
        rows.append(umm_row(tid, "pipeline", ("", ""), why))

    # Fields, plants, groups, hubs.
    for tid, kind in kinds.items():
        if kind in ("field", "plant", "group"):
            if tid == "gassled-area-d":
                rows.append({"topology_id": tid, "kind": "group", "segment_from": "", "segment_to": "", "capacity_mcmd": "",
                             "basis": "", "source": "", "source_url": "", "page_line": "", "as_of": "",
                             "note": "unknown: a group of pipelines (Gassled Area D), each with its own row; not a simulator asset."})
                continue
            extra = ""
            if tid == "sleipner-a":
                extra = "Gassco's UMMs name the Sleipner fields (group 'Sleipner'), not the Sleipner A plant."
            if tid == "hammerfest-lng":
                extra = "Outside the export pipeline network: LNG leaves Melkøya by ship."
            rows.append(umm_row(tid, kind, extra=extra))
        elif kind == "hub":
            rows.append({"topology_id": tid, "kind": "hub", "segment_from": "", "segment_to": "", "capacity_mcmd": "",
                         "basis": "", "source": "", "source_url": "", "page_line": "", "as_of": "",
                         "note": f"unknown: Gassco's table gives the pipelines into and out of {names[tid]}, not the platform's own capacity."})

    # Landing points: the Gassco capacities of the lines ending there, else the exit's UMM max reported.
    ending: dict[str, list[int]] = {}
    for tid, frm, to, row, _ in SEGMENTS:
        if row is not None and kinds.get(to) == "landing_point":
            ending.setdefault(to, []).append(row)
    for tid, kind in kinds.items():
        if kind != "landing_point":
            continue
        u = umm.get(tid)
        umm_note = (f"Max reported UMM exit capacity {u['cap']:g} (UMM {u['raw_id']}, {u['day']})" if u else "No UMM for this exit")
        recorded = maxima.get(tid, "")
        if tid in ending:
            lines = ending[tid]
            cap = sum(GASSCO_TABLE[r - 1][6] for r in lines)
            rows.append({"topology_id": tid, "kind": "landing_point", "segment_from": "", "segment_to": "",
                         "capacity_mcmd": f"{cap:g}", "basis": "Gassco 2024 capacity table (lines ending here, summed)",
                         "source": GASSCO_SOURCE, "source_url": GASSCO_URL,
                         "page_line": "; ".join(gassco_row_text(r) for r in lines), "as_of": GASSCO_AS_OF,
                         "note": f"{umm_note}; {recorded}."})
        else:
            row = umm_row(tid, "landing_point", extra=f"No Gassco pipeline capacity ends here. {recorded}.")
            rows.append(row)
    # SEGAL: the St Fergus terminal for FLAGS and FUKA gas (Gassco nominations' "segal" exit).
    rows.append({"topology_id": "segal", "kind": "landing_point", "segment_from": "", "segment_to": "", "capacity_mcmd": "",
                 "basis": "", "source": "", "source_url": "", "page_line": "", "as_of": "",
                 "note": f"unknown: the UK lines into SEGAL (FLAGS, FUKA) are not in Gassco's table. {maxima.get('segal', '')}."})

    with OUT.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    known = sum(1 for r in rows if r["capacity_mcmd"])
    print(f"Wrote {OUT.relative_to(REPO)}: {len(rows)} rows, {known} with a capacity, {len(rows) - known} unknown")


if __name__ == "__main__":
    main()
