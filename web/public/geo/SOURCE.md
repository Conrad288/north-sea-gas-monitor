# Base layer: Natural Earth land and borders

The globe's land and country borders come from **Natural Earth**, which is in the public domain
(https://www.naturalearthdata.com/about/terms-of-use/). The site credits it as "Land: Natural Earth".

## Source files

Release **v5.1.2** of the official Natural Earth vector repository (GitHub release tag `v5.1.2`, published
2022-05-13; it is the latest release, the repository's master branch says `5.2.0-pre`). Both URLs were checked to
answer HTTP 200 before use (2026-12-09), and a second download of the 1:10m file was byte-identical.

| Scale | URL | SHA-256 of the downloaded file |
|-------|-----|--------------------------------|
| 1:50m land | https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_50m_land.geojson | `e874b27a51d146452be360cafb3cc50c86001074a67d534113e6534682f9826b` |
| 1:10m land | https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_10m_land.geojson | `1ac90796408bc6ad6911d69448485d3c4dbf2190370080368a09976e1c9f7416` |

The downloads themselves are not committed (they are 1.6 MB and 10 MB).

## The committed files

| File | What | Size |
|------|------|------|
| `land-50m.geojson` | The world at 1:50m, with the North Sea box cut out | 963,809 bytes |
| `land-10m-north-sea.geojson` | The North Sea box at 1:10m: lon -10 to 30, lat 50 to 72 | 629,517 bytes |

Together 1.59 MB, under the 3 MB budget for this folder.

**Why two scales.** 1:50m alone is too coarse where the map zooms in: west of Bergen it has no Øygarden islands, so
the Kollsnes plant (network.geojson) is 12.8 km from the 1:50m coast and was drawn in open sea; at 1:10m it is 0.4 km
from the coast. Other shore plants: Nyhamna 4.2 km (1:50m) vs 0.7 km (1:10m), Easington 3.8 vs 1.3 km. The whole world
at 1:10m would be 10 MB, so 1:10m is used only inside the box, which holds every node of the network (lon -1.9 to
23.7, lat 51.0 to 71.7).

**What `web/scripts/build-geo.mjs` changed**, and nothing else:
- clipped 1:50m to the four rectangles around the box, and 1:10m to the box (Sutherland-Hodgman clipping), so the two
  files meet along the box edges without overlapping;
- rounded coordinates to 3 decimals (0.001°, about 110 m: finer than either scale's accuracy);
- in the 1:10m file, dropped islands under 0.0003 square degrees (about 2 km² at 60° N); no network node is on one;
- kept only the geometry (Natural Earth's `scalerank`, `featurecla`, `min_zoom` and `bbox` members are not used);
- added a `cuts` member: the lines along which the land was cut (the box edges; for 1:50m also the antimeridian and
  lat -90, where Natural Earth itself cuts). The box edges that cross land (lat 50, lon -10 and 30) lie on deck.gl
  GlobeView's 10° tessellation grid, where the globe already splits polygons.

**Coastlines** are not a separate file: the map draws the outline of these polygons and skips edges along a cut line
(`coastlinePaths` in `src/map/layers.ts`), so no straight line is drawn where the data was cut.

## Country borders (Phase 4.8)

Same release, **v5.1.2**, downloaded 2026-12-28 (two downloads byte-identical, 760,189 bytes, not committed):

| Scale | URL | SHA-256 of the downloaded file |
|-------|-----|--------------------------------|
| 1:50m admin-0 land boundary lines | https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_50m_admin_0_boundary_lines_land.geojson | `2faac4f6b34386f3d21b6e018cf151f241f00e5c936d44dd17d7d9bfb147fa48` |

`borders-50m-europe.geojson` (56,035 bytes, 92 lines) is made by `web/scripts/build-borders.mjs`, which:
- keeps only features whose `FEATURECLA` is "International boundary (verify)" (Natural Earth's ordinary class; disputed
  and other special lines are left out, so the map takes no position on them);
- keeps only the stretches inside the map's spotlight (`SPOTLIGHT.darkKm` in `src/map/spotlight.ts`), because beyond it
  the base map is almost black;
- rounds coordinates to 3 decimals, like the land, and drops all properties.

## Rebuild

From `web/`, after downloading the files above (any folder):

```
node scripts/build-geo.mjs <path>/ne_50m_land.geojson <path>/ne_10m_land.geojson
node scripts/build-borders.mjs <path>/ne_50m_admin_0_boundary_lines_land.geojson
```
