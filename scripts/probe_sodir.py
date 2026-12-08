"""Probe Sodir's open data for the network map (Phase 2.1, step 1): services, layers, pipeline attributes, licence.

Usage:  python scripts/probe_sodir.py

Prints, from the live sources (nothing is written):
1. The folders of Sodir's ArcGIS REST root and the layers of the two feature services the topology uses:
   Factmaps/FactMapsWGS84 (EPSG:4326) and DataService/Data (EPSG:4230, all tables).
2. The attribute names of the pipeline layer (FactMapsWGS84 311) and its record count, with the medium, phase
   and the "from facility" / "to facility" attributes the topology is derived from.
3. The licence statement on Sodir's FactPages front page and the attribution clause (section 5) of the licence
   it links to, NLOD 2.0.

Why a script: CLAUDE.md asks for a probe whose output can be shown before anything is built on a source.
pipeline/sources/sodir.py fetches the same layers for the topology job.
"""

from __future__ import annotations

import html
import re
import sys

import httpx

REST_ROOT = "https://factmaps.sodir.no/api/rest/services"
SERVICES = ("Factmaps/FactMapsWGS84/FeatureServer", "DataService/Data/FeatureServer")
PIPELINE_LAYER = f"{REST_ROOT}/Factmaps/FactMapsWGS84/FeatureServer/311"
FACTPAGES_URL = "https://factpages.sodir.no/"
NLOD_URL = "https://data.norge.no/nlod/en/2.0"


def text_of(page: str) -> str:
    """Visible text of an HTML page, whitespace collapsed (enough to quote a paragraph)."""
    page = re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def main() -> int:
    with httpx.Client(timeout=60, follow_redirects=True) as http:
        root = http.get(REST_ROOT, params={"f": "json"}).raise_for_status().json()
        print(f"== {REST_ROOT}\nfolders: {', '.join(root['folders'])}")
        for service in SERVICES:
            info = http.get(f"{REST_ROOT}/{service}", params={"f": "json"}).raise_for_status().json()
            print(f"\n== {service}  (spatial reference wkid {info['spatialReference']['wkid']}, "
                  f"copyright: {info.get('copyrightText')!r})")
            for layer in info.get("layers", []):
                print(f"  layer {layer['id']:>5}  {layer['name']}  [{layer.get('geometryType')}]")
            for table in info.get("tables", []):
                print(f"  table {table['id']:>5}  {table['name']}")

        layer = http.get(PIPELINE_LAYER, params={"f": "json"}).raise_for_status().json()
        count = http.get(f"{PIPELINE_LAYER}/query",
                         params={"where": "1=1", "returnCountOnly": "true", "f": "json"}).raise_for_status().json()
        print(f"\n== {PIPELINE_LAYER}: {layer['name']}, {count['count']} records")
        print(f"description: {layer.get('description')}")
        for field in layer["fields"]:
            print(f"  {field['name']:<26} {field['type'].removeprefix('esriFieldType'):<8} {field.get('alias')}")

        front = text_of(http.get(FACTPAGES_URL).raise_for_status().text)
        start = front.find("Use of content")
        print(f"\n== Licence statement, {FACTPAGES_URL}\n{front[start:front.find('Other websites', start)].strip()}")
        nlod = text_of(http.get(NLOD_URL).raise_for_status().text)
        start = nlod.find("5. Attribution The licensee")
        print(f"\n== {NLOD_URL}, section 5\n{nlod[start:nlod.find('Comments:', start)].strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
