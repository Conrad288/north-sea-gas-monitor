"""Write docs/topology-review.md: the hand-check sheet for pipeline/config/topology.csv and asset_aliases.csv.

One checklist line per topology row and per alias, with its confidence, source and link. Inferred lines come
first. The other rows are grouped by the landing points their gas reaches (via the paths of
topology.landing_paths); a row on paths to several landing points is listed once, under that set.

Ticks survive a rebuild: a line that is unchanged keeps its [x]. A line whose row changed comes back unticked,
because a changed row needs checking again.

--changed-since REV --label TEXT marks every row and alias that differs from the committed config at git
revision REV with "(TEXT)", so a round of fixes can be checked on its own. A row from before the `gassled`
column counts as gassled "true", so setting it to "false" marks the row.

Usage: python scripts/build_topology_review.py [--changed-since b38e01c --label 2.1b]
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from pipeline.transform import topology  # noqa: E402

REVIEW_PATH = REPO_ROOT / "docs" / "topology-review.md"

# Answers to the 2.1 open questions (Conrad, phase 2.1b), applied to the config.
RESOLVED = [
    "**Europipe II ends at Dornum.** Gassco: “Europipe II transports gas from Kårstø north of Stavanger to the "
    "Europipe Receiving Facilities (ERF) at Dornum in Germany.” [gassco.eu/en/transport-map](https://gassco.eu/en/transport-map/). "
    "Sodir's segment name “42\" Gas KÅRSTØ, EMDEN” disagrees; the operator wins (noted on the row).",
    "**Europipe I lands at Dornum but is metered at Emden.** Gassco: “A 42-inch pipeline connects Dornum with the "
    "metering station at Emden, a distance of 48 km.” [gassco.eu Europipe](https://gassco.eu/en/rorledningsnettverk/europipe/). "
    "Europipe I rows now end at emden through the new schematic pipeline europipe-dornum-emden.",
    "**Njord ties into Åsgard Transport.** Equinor 2007: gas “is exported through a new 40-kilometre pipeline tied in "
    "to the Åsgard Transport line”. [equinor.com](https://www.equinor.com/news/archive/2007/12/10/FirstGasFromNjord). "
    "Sodir's TUF NJORD GASSTRANSPORT (start NJORD, end ÅSGARD TRANSPORT) agrees; draugen-gasseksport is removed.",
    "**Kårstø gas reaches Dunkerque through Draupner.** Norsk Oljemuseum: gas from Kårstø “is sent on from Draupner "
    "through Europipe I to Dornum, Statpipe to Emden and Franpipe to Dunkerque.” "
    "[norskolje.museum.no](https://norskolje.museum.no/statpipe-1). New row kaarstoe → dunkerque via Draupner S and E "
    "(new hub nodes); small: Statpipe Kårstø–Draupner S 12.0 mcm/d (Gassco 2024 overview).",
    "**FLAGS/FUKA/SEGAL routes are not Gassled.** Gassco lists “Gjøa gas pipe From Gjøa To FLAGS” and “Tampen link "
    "From Statfjord To FLAGS”. [gassco.eu where we are](https://gassco.eu/en/about-us/where-we-are/). They still end "
    "at st-fergus; the new column `gassled` is false for them and goes into network.geojson.",
    "**Heimdal is kept** for the 2021–22 UMMs; field features now carry Sodir's `status` (Heimdal: “Shut down”).",
]

# Points the sources do not settle; each is also in the note of the row it concerns where there is one.
OPEN_QUESTIONS = [
    "Emden counting: the brief says Europipe I matches ENTSOG's “Emden EMS” series, but points.yaml's Emden series "
    "are all labelled “Emden (EPT1)” (OGE, Thyssengas, GUD, GTS) and Dornum's are “Dornum / NETRA” and “Dornum "
    "GASPOOL”. Which ENTSOG series carries Europipe I gas? (points.yaml was not changed.)",
    "Draupner hubs are named only in the rows changed in 2.1b. Other rows pass Draupner S/E without naming them "
    "(e.g. kollsnes → dunkerque via zeepipe-iib → franpipe, kollsnes → emden via … zeepipe-i → statpipe-dry-gas). "
    "Name them in every row, or leave them implicit?",
    "snoehvit → hammerfest-lng is set gassled false: Sodir lists SNØHVIT GASSRØR under SNØHVIT, not GASSLED, and the "
    "gas leaves as LNG. Not one of the 2.1b answers; confirm.",
    "`gassled` is per route, not per owner: Polarled, the Troll and Ormen Lange lines belong to other owners in Sodir, "
    "but their gas is exported through Gassled, so they are true. Is that the meaning you want on the map?",
    "Statfjord as a member of “Fields Delivering into SEGAL” stays inferred: Gassco confirms the Tampen Link route to "
    "FLAGS, not which fields the UMM group covers.",
]


def _line(confidence: str, text: str, url: str, mark: str) -> str:
    link = f" · [source]({url})" if url else " · no source (unmapped)"
    return f"- [ ] **{confidence}**{mark} · {text}{link}"


def row_text(link: topology.Link) -> str:
    via = f" via {' → '.join(link.via)}" if link.via else ""
    note = f" · note: {link.note}" if link.note else ""
    outside = " · gassled: false" if link.gassled == "false" else ""
    return (f"{link.from_id} ({link.from_type}) → {link.to_id} ({link.to_type}){via}, {link.relation}{outside} · "
            f"source: {link.source}{note}")


def alias_text(alias: topology.Alias) -> str:
    return f"alias “{alias.umm_asset_name}” → {alias.topology_id} · {alias.note}"


def reach(model: topology.Topology) -> tuple[dict[int, set[str]], dict[str, set[str]]]:
    """Landing points per row (by line number) and per node id, from the paths fields -> landing points."""
    rows: dict[int, set[str]] = defaultdict(set)
    nodes: dict[str, set[str]] = defaultdict(set)
    for point, paths in topology.landing_paths(model).items():
        for path in paths:
            for link in path:
                rows[link.line].add(point)
                for node_id in link.chain:
                    nodes[node_id].add(point)
    for node in model.nodes.values():
        if node.type == "landing_point":
            nodes[node.id].add(node.id)
    return rows, nodes


def _git_csv(revision: str, path: str) -> list[dict[str, str]]:
    text = subprocess.run(["git", "show", f"{revision}:{path}"], cwd=REPO_ROOT, capture_output=True, check=True,
                          text=True, encoding="utf-8").stdout
    return list(csv.DictReader(io.StringIO(text)))


def changed_since(revision: str) -> tuple[set[int], set[int]]:
    """Line numbers of the topology rows and aliases that differ from the config at `revision`."""
    old_rows = {tuple(r.get(c, "true" if c == "gassled" else "") for c in topology.TOPOLOGY_COLUMNS)
                for r in _git_csv(revision, "pipeline/config/topology.csv")}
    old_aliases = {tuple(r[c] for c in topology.ALIAS_COLUMNS) for r in _git_csv(revision, "pipeline/config/asset_aliases.csv")}
    new_rows = {line: tuple(r[c] for c in topology.TOPOLOGY_COLUMNS)
                for line, r in topology._read_csv(topology.TOPOLOGY_PATH, topology.TOPOLOGY_COLUMNS)}
    new_aliases = {line: tuple(r[c] for c in topology.ALIAS_COLUMNS)
                   for line, r in topology._read_csv(topology.ALIASES_PATH, topology.ALIAS_COLUMNS)}
    return ({line for line, row in new_rows.items() if row not in old_rows},
            {line for line, row in new_aliases.items() if row not in old_aliases})


def build(model: topology.Topology, changed_rows: set[int] = frozenset(), changed_aliases: set[int] = frozenset(),
          label: str = "") -> str:
    order = [n.id for n in model.nodes.values() if n.type == "landing_point"]
    row_reach, node_reach = reach(model)
    groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
    inferred: list[str] = []

    def key(points: set[str]) -> tuple[str, ...]:
        return tuple(p for p in order if p in points)

    for link in model.links:
        mark = f" ({label})" if link.line in changed_rows else ""
        line = _line(link.confidence, row_text(link), link.source_url, mark)
        (inferred if link.confidence == "inferred" else groups[key(row_reach[link.line])]).append(line)
    for alias in model.aliases:
        mark = f" ({label})" if alias.line in changed_aliases else ""
        line = _line(alias.confidence, alias_text(alias), alias.source_url, mark)
        target = alias.topology_id
        (inferred if alias.confidence == "inferred" or target == topology.UNMAPPED
         else groups[key(node_reach.get(target, set()))]).append(line)

    counts = {c: sum(lk.confidence == c for lk in model.links) for c in topology.CONFIDENCES}
    marked = (f" Lines marked ({label}) changed in that round ({len(changed_rows)} rows, {len(changed_aliases)} "
              "aliases): check those first." if label else "")
    out = [
        "# Topology review (draft for hand-check)",
        "",
        "Generated by `scripts/build_topology_review.py` from `pipeline/config/topology.csv` "
        f"({len(model.links)} rows: {counts['data']} data, {counts['documented']} documented, "
        f"{counts['inferred']} inferred) and `pipeline/config/asset_aliases.csv` ({len(model.aliases)} aliases). "
        "Tick a box once the line is checked against its source. Rebuilding keeps the ticks of unchanged lines."
        + marked,
        "",
        "Confidence: **data** = Sodir's from/to facility attributes (or Sodir names); **documented** = an official "
        "text (Gassco, Equinor, Norsk Oljemuseum, Sodir fact page texts, the Gassled tariff regulation on Lovdata, "
        "Gassco's own UMM text); **inferred** = reasoning, explained in the note. `gassled: false` marks routes "
        "outside Gassled (shown dimmer on the map).",
        "",
        "## Resolved questions (2.1b)",
        "",
        *[f"{i}. {text}" for i, text in enumerate(RESOLVED, 1)],
        "",
        "## Open questions",
        "",
        *[f"- {q}" for q in OPEN_QUESTIONS],
        "",
        "## Inferred (check these first)",
        "",
        *inferred,
    ]
    ordered = sorted(groups, key=lambda k: (len(k) == 0, len(k) > 1, [order.index(p) for p in k]))
    for group in ordered:
        title = (f"Towards {group[0]}" if len(group) == 1 else
                 f"Towards several landing points: {', '.join(group)}" if group else
                 "Not on a path to a pipeline landing point (LNG, gas import, tariff areas)")
        out += ["", f"## {title}", "", *groups[group]]
    out += ["", "## Paths per landing point (context, nothing to tick)", ""]
    paths = topology.landing_paths(model)
    for point in order:
        out.append(f"- **{point}**")
        out += [f"  - {topology.format_path(p)}" for p in paths.get(point, [])]
    return "\n".join(out) + "\n"


def keep_ticks(text: str, previous: str) -> str:
    """Re-tick every line that was ticked in `previous` and is unchanged."""
    ticked = {line[len("- [x] "):] for line in previous.splitlines() if re.match(r"- \[[xX]\] ", line)}
    return "\n".join(
        "- [x] " + line[len("- [ ] "):] if line.startswith("- [ ] ") and line[len("- [ ] "):] in ticked else line
        for line in text.split("\n")
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--changed-since", help="git revision to compare the config with")
    parser.add_argument("--label", default="", help="marker for changed lines, e.g. 2.1b")
    args = parser.parse_args(argv)
    if bool(args.changed_since) != bool(args.label):
        parser.error("--changed-since and --label go together")
    rows, aliases = changed_since(args.changed_since) if args.changed_since else (set(), set())
    text = build(topology.load_topology(), rows, aliases, args.label)
    if REVIEW_PATH.exists():
        text = keep_ticks(text, REVIEW_PATH.read_text(encoding="utf-8"))
    REVIEW_PATH.write_text(text, encoding="utf-8")
    boxes = text.count("- [ ] ") + text.count("- [x] ")
    print(f"Wrote {REVIEW_PATH.relative_to(REPO_ROOT)}: {boxes} checklist lines, {text.count('- [x] ')} ticked, "
          f"{len(rows)} rows and {len(aliases)} aliases marked ({args.label or 'none'})")


if __name__ == "__main__":
    main()
