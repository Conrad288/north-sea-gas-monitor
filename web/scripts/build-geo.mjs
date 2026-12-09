// Builds the committed base layer in web/public/geo/ from Natural Earth files you downloaded yourself.
// Not part of `npm run build`: the output is committed, and this script documents (and repeats) how it was made.
// Source URLs, scales, version and checksums: web/public/geo/SOURCE.md.
//
// Usage (from web/):
//   node scripts/build-geo.mjs <ne_50m_land.geojson> <ne_10m_land.geojson>
//
// Output, two land files that fit together without overlapping:
//   land-50m.geojson             the world at 1:50m, with the North Sea box (BOX) cut out;
//   land-10m-north-sea.geojson   the North Sea box at 1:10m, where the network is and where the map zooms in.
// 1:50m alone is too coarse close up (zoomed in near Bergen, the Kollsnes plant sat in open sea: the islands west of
// Bergen are missing). 1:10m for the whole world is 10 MB, too big for a web page.
//
// Coastlines are not stored separately: the map draws the outline of these polygons (src/map/layers.ts
// coastlinePaths), skipping the straight edges where this script, or Natural Earth at the antimeridian and the
// South Pole, cut the land. Each file lists those cut lines in a `cuts` member so the map knows which edges to skip.
import {readFileSync, writeFileSync, mkdirSync} from 'node:fs';

/**
 * The North Sea box: west, south, east, north in degrees. Covers every node of the network (lon -1.9..23.7,
 * lat 51.0..71.7) with a margin. The edges are on deck.gl GlobeView's 10-degree tessellation grid where they cross
 * land (lat 50, lon -10 and 30), so the seam between the two files falls where the globe already cuts polygons.
 */
const BOX = {west: -10, south: 50, east: 30, north: 72};
/** The world outside BOX as four rectangles (west, east, south and north of it). */
const OUTSIDE = [
  {west: -180, south: -90, east: BOX.west, north: 90},
  {west: BOX.east, south: -90, east: 180, north: 90},
  {west: BOX.west, south: -90, east: BOX.east, north: BOX.south},
  {west: BOX.west, south: BOX.north, east: BOX.east, north: 90},
];

// 3 decimals = 0.001 degree, about 110 m of latitude: finer than either scale's accuracy, and it halves the size.
const DECIMALS = 3;
// 1:10m keeps thousands of skerries; drop islands smaller than this (square degrees; 0.0003 is about 2 km2 at
// 60 N, where a degree of longitude is 56 km). None of them carries a network node.
const MIN_ISLAND_SQ_DEG_10M = 0.0003;
const OUT_DIR = new URL('../public/geo/', import.meta.url);

const round = (value) => Math.round(value * 10 ** DECIMALS) / 10 ** DECIMALS;

/** Signed area of a ring in square degrees (shoelace formula); only its size matters here. */
function ringArea(ring) {
  let sum = 0;
  for (let i = 0; i < ring.length - 1; i++) sum += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1];
  return Math.abs(sum) / 2;
}

/**
 * Sutherland-Hodgman clipping of one closed ring to a rectangle: clip against each of the four sides in turn.
 * Correct for any ring against a convex window such as a rectangle. Returns null if nothing is left.
 */
function clipRing(ring, r) {
  const atX = (a, b, x) => [x, a[1] + ((b[1] - a[1]) * (x - a[0])) / (b[0] - a[0])];
  const atY = (a, b, y) => [a[0] + ((b[0] - a[0]) * (y - a[1])) / (b[1] - a[1]), y];
  const sides = [
    [(p) => p[0] >= r.west, (a, b) => atX(a, b, r.west)],
    [(p) => p[0] <= r.east, (a, b) => atX(a, b, r.east)],
    [(p) => p[1] >= r.south, (a, b) => atY(a, b, r.south)],
    [(p) => p[1] <= r.north, (a, b) => atY(a, b, r.north)],
  ];
  let points = ring.slice(0, -1); // the last point repeats the first
  for (const [inside, crossing] of sides) {
    const out = [];
    for (let i = 0; i < points.length; i++) {
      const current = points[i];
      const previous = points[(i + points.length - 1) % points.length];
      if (inside(current)) {
        if (!inside(previous)) out.push(crossing(previous, current));
        out.push(current);
      } else if (inside(previous)) {
        out.push(crossing(previous, current));
      }
    }
    points = out;
    if (points.length < 3) return null;
  }
  return [...points, points[0]];
}

/** Round a ring and drop points that became duplicates; null if fewer than 4 points (3 + closing) are left. */
function roundRing(ring) {
  const out = [];
  for (const [lon, lat] of ring) {
    const p = [round(lon), round(lat)];
    const last = out[out.length - 1];
    if (!last || last[0] !== p[0] || last[1] !== p[1]) out.push(p);
  }
  return out.length >= 4 ? out : null;
}

const bboxOf = (ring) => {
  const lons = ring.map((p) => p[0]);
  const lats = ring.map((p) => p[1]);
  return {west: Math.min(...lons), east: Math.max(...lons), south: Math.min(...lats), north: Math.max(...lats)};
};
const within = (b, r) => b.west >= r.west && b.east <= r.east && b.south >= r.south && b.north <= r.north;
const apart = (b, r) => b.east < r.west || b.west > r.east || b.north < r.south || b.south > r.north;

/** Clip one polygon (outer ring + holes) to a rectangle, then round it. Returns null if nothing is left. */
function clipPolygon(polygon, rect, minArea) {
  const box = bboxOf(polygon[0]);
  if (apart(box, rect)) return null;
  const clip = within(box, rect) ? (ring) => ring : (ring) => clipRing(ring, rect);
  const rings = [];
  for (const [i, ring] of polygon.entries()) {
    const clipped = clip(ring);
    const rounded = clipped && roundRing(clipped);
    if (!rounded || ringArea(rounded) < minArea) {
      if (i === 0) return null; // the outer ring is gone or too small: so is the polygon
      continue;
    }
    rings.push(rounded);
  }
  return rings;
}

/** Every polygon of a Natural Earth land file, as a list of rings. */
function polygonsOf(path) {
  const source = JSON.parse(readFileSync(path, 'utf8'));
  if (source.type !== 'FeatureCollection') throw new Error(`${path} is not a FeatureCollection`);
  return source.features.flatMap(({geometry}) =>
    geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.type === 'MultiPolygon' ? geometry.coordinates : [],
  );
}

function write(name, polygons, cuts) {
  const collection = {
    type: 'FeatureCollection',
    // Lines along which this file's polygons were cut. Their straight edges there are not coast (layers.ts).
    cuts,
    features: [{type: 'Feature', properties: {}, geometry: {type: 'MultiPolygon', coordinates: polygons}}],
  };
  const text = JSON.stringify(collection);
  writeFileSync(new URL(name, OUT_DIR), text);
  console.log(`${name}: ${polygons.length} polygons, ${text.length} bytes`);
}

const [land50Path, land10Path] = process.argv.slice(2);
if (!land50Path || !land10Path) {
  console.error('usage: node scripts/build-geo.mjs <ne_50m_land.geojson> <ne_10m_land.geojson>');
  process.exit(1);
}
mkdirSync(OUT_DIR, {recursive: true});

// Natural Earth itself cuts land at the antimeridian (lon +-180) and closes Antarctica along lat -90.
const naturalEarthCuts = {lon: [-180, 180], lat: [-90]};
const boxCuts = {lon: [BOX.west, BOX.east], lat: [BOX.south, BOX.north]};

const world = polygonsOf(land50Path).flatMap((polygon) =>
  OUTSIDE.map((rect) => clipPolygon(polygon, rect, 0)).filter(Boolean),
);
write('land-50m.geojson', world, {
  lon: [...naturalEarthCuts.lon, ...boxCuts.lon],
  lat: [...naturalEarthCuts.lat, ...boxCuts.lat],
});

const northSea = polygonsOf(land10Path)
  .map((polygon) => clipPolygon(polygon, BOX, MIN_ISLAND_SQ_DEG_10M))
  .filter(Boolean);
write('land-10m-north-sea.geojson', northSea, boxCuts);
