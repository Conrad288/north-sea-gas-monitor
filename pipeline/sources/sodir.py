"""Sodir (Norwegian Offshore Directorate) open data for the network map: pipelines, facilities, fields, TUF.

Source: the ArcGIS REST services behind Sodir's FactMaps, https://factmaps.sodir.no/api/rest/services (probed
2026-12-08 with scripts/probe_sodir.py, which prints the layers, the pipeline attributes and the licence).
Licence: the Norwegian Licence for Open Government Data (NLOD) 2.0, as stated on https://factpages.sodir.no
("The content on the FactPages may be used in accordance with ... NLOD"); attribution in publish.NETWORK_CREDIT.

Layers (SODIR_LAYERS), every record of each:
- Factmaps/FactMapsWGS84 311 "Pipelines": polylines with from/to facility (fclNameFrom, fclNpdidFacilityFrom,
  fclNameTo, fclNpdidFacilityTo), medium, dimension, phase and map label (the pipeline system, e.g.
  "Europipe II"). Sodir's description: detail level +/-50 m; tracks nearer than 500 m from facilities are left
  out; only pipelines of transport systems on the Norwegian sector.
- Factmaps/FactMapsWGS84 307 "All facilities": points (platforms, subsea structures, onshore terminals,
  including the receiving terminals abroad: Dornum, Emden, Zeebrugge, Dunkerque, Easington, St. Fergus, Nybro).
- Factmaps/FactMapsWGS84 502 "Field by status": field outlines.
- DataService/Data 6200 "tuf": Transportation and Utilization Facilities, a table without geometry, with each
  pipeline system's start and end point (tufStartPoint, tufEndPoint).
Why FactMapsWGS84: it is served in EPSG:4326 (the GeoJSON datum) and states its datum transformation
(ED_1950_To_WGS_1984_18); the DataService serves ED50 (EPSG:4230).

Each layer is fetched in pages of PAGE_SIZE ordered by OBJECTID, then checked against the server's own record
count, so a page lost in transit fails the run instead of silently dropping pipelines. ArcGIS reports errors
as HTTP 200 with an "error" object; that raises too. The cache (data/raw/sodir/<key>.json, gitignored) holds
the records as GeoJSON-like features ({"properties", "geometry"}; geometry null for the table) plus the URL
and fetch time, and is what pipeline/transform/topology.py reads.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "sodir"
REST_ROOT = "https://factmaps.sodir.no/api/rest/services"
PAGE_SIZE = 1000  # the FactMapsWGS84 layers' maxRecordCount (DataService allows 2000)
TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class SodirLayer:
    key: str  # cache file name and the key the transform uses
    service: str  # path below REST_ROOT
    layer_id: int
    has_geometry: bool

    @property
    def url(self) -> str:
        return f"{REST_ROOT}/{self.service}/{self.layer_id}"


SODIR_LAYERS: dict[str, SodirLayer] = {
    layer.key: layer
    for layer in (
        SodirLayer("pipelines", "Factmaps/FactMapsWGS84/FeatureServer", 311, True),
        SodirLayer("facilities", "Factmaps/FactMapsWGS84/FeatureServer", 307, True),
        SodirLayer("fields", "Factmaps/FactMapsWGS84/FeatureServer", 502, True),
        SodirLayer("tuf", "DataService/Data/FeatureServer", 6200, False),
    )
}


class SodirError(RuntimeError):
    """Sodir answered with an error, or not with the records it said it has."""


def fetch_layer(http: httpx.Client, layer: SodirLayer) -> list[dict[str, Any]]:
    """Every record of `layer`, as {"properties": {...}, "geometry": {...} | None}, in OBJECTID order."""
    expected = _get(http, f"{layer.url}/query", {"where": "1=1", "returnCountOnly": "true", "f": "json"})["count"]
    features: list[dict[str, Any]] = []
    while True:
        params: dict[str, Any] = {
            "where": "1=1",
            "outFields": "*",
            "orderByFields": "OBJECTID",
            "resultOffset": len(features),
            "resultRecordCount": PAGE_SIZE,
            "returnGeometry": "true" if layer.has_geometry else "false",
            "f": "geojson" if layer.has_geometry else "json",
        }
        if layer.has_geometry:
            params["outSR"] = 4326
        page = _get(http, f"{layer.url}/query", params)
        rows = page.get("features")
        if rows is None:
            raise SodirError(f"{layer.url}: a query answer without 'features': {sorted(page)}")
        if layer.has_geometry:
            features += [{"properties": row["properties"], "geometry": row.get("geometry")} for row in rows]
        else:
            features += [{"properties": row["attributes"], "geometry": None} for row in rows]
        if len(rows) < PAGE_SIZE:
            break
    if len(features) != expected:
        raise SodirError(f"{layer.url}: fetched {len(features)} records, the server counts {expected}")
    ids = [f["properties"]["OBJECTID"] for f in features]
    if len(set(ids)) != len(ids):
        raise SodirError(f"{layer.url}: OBJECTIDs repeat across pages; paging is not stable")
    return features


def fetch_all(http: httpx.Client | None = None, raw_dir: Path | None = None) -> dict[str, Path]:
    """Fetch every layer of SODIR_LAYERS and cache it; returns {key: cache path}.

    All layers are fetched before any cache file is written, so a failed run leaves the old cache whole.
    """
    raw_dir = raw_dir or RAW_DIR
    own = http is None
    http = http or httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=True)
    try:
        fetched = {}
        for key, layer in SODIR_LAYERS.items():
            fetched_at = datetime.now(UTC).replace(microsecond=0)
            fetched[key] = (layer, fetched_at, fetch_layer(http, layer))
            logger.info("Sodir %s (%s): %d records", key, layer.url, len(fetched[key][2]))
    finally:
        if own:
            http.close()
    raw_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for key, (layer, fetched_at, features) in fetched.items():
        paths[key] = raw_dir / f"{key}.json"
        payload = {"url": layer.url, "fetched_at": fetched_at.isoformat().replace("+00:00", "Z"),
                   "features": features}
        paths[key].write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return paths


def load_cached(raw_dir: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    """The cached layers, {key: features}. A missing layer raises: the topology needs all of them."""
    raw_dir = raw_dir or RAW_DIR
    layers = {}
    for key in SODIR_LAYERS:
        path = raw_dir / f"{key}.json"
        if not path.exists():
            raise FileNotFoundError(f"{path} is missing: run `python -m pipeline.run --job topology` to fetch it")
        layers[key] = json.loads(path.read_text(encoding="utf-8"))["features"]
    return layers


def _get(http: httpx.Client, url: str, params: dict[str, Any]) -> dict[str, Any]:
    response = http.get(url, params=params)
    response.raise_for_status()
    body = response.json()
    if "error" in body:  # ArcGIS reports query errors with HTTP 200
        raise SodirError(f"{url}: {body['error']}")
    return body
