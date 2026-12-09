"""Probe Gassco's same-day exit nominations feed before a pipeline module relies on it (Phase 2.5, A1).

Fetches https://umm.gassco.no/realTimeAtom.xml once (no redirects, the same User-Agent as the outage feed), saves
the body to data/raw/gassco_nominations/probe_<UTC>.xml and prints:
1. the HTTP status, content type and size;
2. the raw structure: every element path with its attributes and the number of times it occurs, and the text of
   the feed-level elements;
3. every <entry>: title, id, updated and content exactly as published, then the landing-point id it maps to;
4. the gas day the values refer to, from the feed's <updated> (Gassco: "daily aggregated nomination for current
   gasday, updated every 5 minutes", "Principles for publication on umm.gassco.no", section 2, 2022-11-01);
5. the sums: Gassco's published "Sum Exit Nominations NCS", the sum of every other entry, and the six landing
   points of flows.json's norway_total_mcmd;
6. today's nominations next to ENTSOG's latest measured gas day per landing point (data/public/flows.json).

Run from the repo root: python scripts/probe_gassco_nominations.py [--file SAVED.xml]
Not a pipeline module; nothing here is imported by the jobs.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from defusedxml.ElementTree import fromstring

REPO_ROOT = Path(__file__).resolve().parent.parent
URL = "https://umm.gassco.no/realTimeAtom.xml"
USER_AGENT = "north-sea-gas-monitor/0.1 (student portfolio project; Gassco realTimeAtom probe)"
RAW_DIR = REPO_ROOT / "data" / "raw" / "gassco_nominations"
ATOM = "{http://www.w3.org/2005/Atom}"
GAS_DAY_TZ = ZoneInfo("Europe/Brussels")  # CET/CEST: a gas day runs 06:00-06:00 (CLAUDE.md)
OSLO = ZoneInfo("Europe/Oslo")

# Entry title -> what it is. Landing-point ids are pipeline/config/points.yaml's. Everything not listed is reported.
TITLE_MAP = {
    "Exit Nomination Dornum (MSm3)": "dornum",
    "Exit Nomination Emden (MSm3)": "emden",
    "Exit Nomination Nybro (MSm3)": "nybro",
    "Exit Nomination Dunkerque (MSm3)": "dunkerque",
    "Exit Nomination Zeebrugge (MSm3)": "zeebrugge",
    "Exit Nomination Easington (MSm3)": "easington",
    "Exit Nomination St.Fergus (MSm3)": "st-fergus",
    "Exit Nomination Fields Delivering into SEGAL (MSm3)": "(segal: own row)",
    "Exit Nomination Other Exit Nominations (MSm3)": "(other: own row)",
    "Exit Nomination Sum Exit Nominations NCS (MSm3)": "(NCS sum as published)",
}
NORWAY_TOTAL_POINTS = ("dornum", "emden", "zeebrugge", "dunkerque", "easington", "nybro")  # flows.json


def walk(element, path: str, counts: Counter, attrs: dict[str, set[str]]) -> None:
    here = f"{path}/{element.tag.replace(ATOM, 'atom:')}"
    counts[here] += 1
    attrs.setdefault(here, set()).update(element.attrib)
    for child in element:
        walk(child, here, counts, attrs)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--file", type=Path, help="parse a saved response instead of fetching")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if args.file:
        body = args.file.read_bytes()
        print(f"1. saved response {args.file} ({len(body)} bytes)")
    else:
        fetched_at = datetime.now(UTC)
        resp = httpx.get(URL, headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=False)
        body = resp.content
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        saved = RAW_DIR / f"probe_{fetched_at:%Y%m%dT%H%M%SZ}.xml"
        saved.write_bytes(body)
        print(f"1. GET {URL} at {fetched_at:%Y-%m-%d %H:%M:%S} UTC -> HTTP {resp.status_code}, "
              f"{resp.headers.get('content-type')}, {len(body)} bytes; saved to {saved.relative_to(REPO_ROOT)}")
        resp.raise_for_status()

    root = fromstring(body)
    counts: Counter = Counter()
    attrs: dict[str, set[str]] = {}
    walk(root, "", counts, attrs)
    print("\n2. raw structure (element path: count [attributes])")
    print(f"   root tag: {root.tag}")
    for path, n in counts.items():
        print(f"   {path}: {n}" + (f" {sorted(attrs[path])}" if attrs[path] else ""))
    for tag in ("title", "id", "updated"):
        print(f"   feed <{tag}>: {root.findtext(ATOM + tag)!r}")

    print("\n3. entries as published, and what each maps to")
    values: dict[str, float] = {}
    entry_updated = set()
    for entry in root.findall(ATOM + "entry"):
        title = entry.findtext(ATOM + "title")
        updated = entry.findtext(ATOM + "updated")
        content = entry.findtext(ATOM + "content")
        entry_updated.add(updated)
        print(f"   title={title!r} id={entry.findtext(ATOM + 'id')!r} updated={updated!r} content={content!r} "
              f"author={entry.findtext(ATOM + 'author/' + ATOM + 'name')!r}")
        print(f"      -> {TITLE_MAP.get(title, 'UNKNOWN TITLE: not mapped')}")
        values[title] = float(content)
    unknown = sorted(set(values) - set(TITLE_MAP))
    missing = sorted(set(TITLE_MAP) - set(values))
    print(f"   titles not in the map: {unknown or 'none'}; expected titles missing: {missing or 'none'}")
    print(f"   distinct entry <updated> values: {sorted(entry_updated)}; equal to the feed's: "
          f"{entry_updated == {root.findtext(ATOM + 'updated')}}")

    updated = datetime.fromisoformat(root.findtext(ATOM + "updated").replace("Z", "+00:00"))
    gas_day = (updated.astimezone(GAS_DAY_TZ) - timedelta(hours=6)).date()
    print("\n4. gas day")
    print(f"   feed updated {updated:%Y-%m-%d %H:%M:%S} UTC = {updated.astimezone(OSLO):%Y-%m-%d %H:%M} Oslo "
          f"-> current gas day {gas_day} (the gas day in progress at that time, 06:00-06:00 CET)")
    print("   unit: the titles say MSm3; the values are daily totals for the gas day (Gassco: 'daily aggregated "
          "nomination'), i.e. MSm3/d = million Sm3 (15 °C, 1.01325 bar) per day = mcm/d as used on this site")

    by_id = {TITLE_MAP[t]: v for t, v in values.items() if t in TITLE_MAP}
    ncs = by_id["(NCS sum as published)"]
    parts = sum(v for k, v in by_id.items() if k != "(NCS sum as published)")
    six = sum(by_id[p] for p in NORWAY_TOTAL_POINTS)
    print("\n5. sums")
    print(f"   Gassco 'Sum Exit Nominations NCS' as published: {ncs}")
    print(f"   sum of the nine other entries: {parts:.2f} (difference {ncs - parts:+.2f}: rounding of the parts)")
    print(f"   six landing points of flows.json's norway_total_mcmd ({', '.join(NORWAY_TOTAL_POINTS)}): {six:.2f}")
    print(f"   NCS sum - six points = {ncs - six:.2f} = St.Fergus {by_id['st-fergus']} + SEGAL "
          f"{by_id['(segal: own row)']} + other {by_id['(other: own row)']}")

    flows = json.loads((REPO_ROOT / "data" / "public" / "flows.json").read_text(encoding="utf-8"))
    print(f"\n6. nominations for gas day {gas_day} next to ENTSOG measured flow on {flows['latest_gas_day']} "
          f"(flows.json, mcm/d)")
    print(f"   {'point':22} {'nominated':>10} {'measured':>10} {'diff':>8}")
    for point in flows["points"]:
        nom = by_id.get(point["landing_point_id"])
        meas = point["flow_mcmd"]
        diff = f"{nom - meas:+8.2f}" if nom is not None and meas is not None else ""
        note = "" if point["in_norway_total"] else "  (ENTSOG includes UK-sector gas; Gassco: Vesterled only)"
        print(f"   {point['name']:22} {nom:10.2f} {meas if meas is not None else float('nan'):10.2f} {diff}{note}")
    print(f"   {'six-point total':22} {six:10.2f} {flows['norway_total_mcmd']:10.2f} "
          f"{six - flows['norway_total_mcmd']:+8.2f}")


if __name__ == "__main__":
    main()
