// Where on the map an outage ring sits: one anchor point per network feature id (outages.json `topology_id`).
// Pure functions, tested in anchors.test.ts, including against the real outages.json and network.geojson.
//
// The rules, by geometry type:
// - Point (plants, hubs, landing points): the point itself.
// - Polygon / MultiPolygon (fields): the centroid of the largest part (by area). A field made of several
//   polygons gets its ring on the main one, not in the sea between them.
// - LineString / MultiLineString (pipelines): the vertex nearest the middle of the longest part. A vertex, so the
//   ring sits ON the drawn line; the middle, so it does not sit on a plant or landing point at either end.
// - Group (no geometry, e.g. "Sleipner"): the mean of its members' anchors.
import type {NetworkFeature, NetworkFile, Position} from '../types/contracts';
import {cumulativeKm, lineParts} from './geometry';

/** Twice the signed area of a ring in a flat projection (longitude scaled by cos of the ring's mean latitude). */
function ringArea(ring: Position[]): {area: number; centroid: Position} {
  const meanLat = ring.reduce((sum, p) => sum + p[1], 0) / ring.length;
  const scale = Math.cos((meanLat * Math.PI) / 180);
  let twiceArea = 0;
  let cx = 0;
  let cy = 0;
  // Shoelace formula over the closed ring (GeoJSON repeats the first point at the end).
  for (let i = 0; i < ring.length - 1; i++) {
    const [x0, y0] = [ring[i]![0] * scale, ring[i]![1]];
    const [x1, y1] = [ring[i + 1]![0] * scale, ring[i + 1]![1]];
    const cross = x0 * y1 - x1 * y0;
    twiceArea += cross;
    cx += (x0 + x1) * cross;
    cy += (y0 + y1) * cross;
  }
  if (Math.abs(twiceArea) < 1e-12) {
    // A degenerate ring (all points on a line): fall back to the mean of its points.
    const n = ring.length;
    return {area: 0, centroid: [ring.reduce((s, p) => s + p[0], 0) / n, meanLat]};
  }
  return {area: Math.abs(twiceArea) / 2, centroid: [cx / (3 * twiceArea) / scale, cy / (3 * twiceArea)]};
}

/** Centroid of the largest polygon (outer ring only: holes do not move a field's ring noticeably). */
function largestPolygonCentroid(polygons: Position[][][]): Position | null {
  let best: {area: number; centroid: Position} | null = null;
  for (const polygon of polygons) {
    const outer = polygon[0];
    if (!outer || outer.length < 3) continue;
    const candidate = ringArea(outer);
    if (!best || candidate.area > best.area) best = candidate;
  }
  return best?.centroid ?? null;
}

/** The vertex of the longest part whose distance along the part is closest to half its length. */
function lineMiddleVertex(parts: Position[][]): Position | null {
  let best: {length: number; vertex: Position} | null = null;
  for (const part of parts) {
    if (part.length === 0) continue;
    const distances = cumulativeKm(part);
    const length = distances.at(-1)!;
    if (best && length <= best.length) continue;
    let index = 0;
    for (let i = 1; i < distances.length; i++) {
      if (Math.abs(distances[i]! - length / 2) < Math.abs(distances[index]! - length / 2)) index = i;
    }
    best = {length, vertex: part[index]!};
  }
  return best?.vertex ?? null;
}

/**
 * The anchor of one feature, or null if it has none (an empty geometry, or a group none of whose members has one).
 * `byId` resolves group members; `visiting` stops a group that (by mistake) contains itself.
 */
export function featureAnchor(
  feature: NetworkFeature,
  byId: Map<string, NetworkFeature>,
  visiting: Set<string> = new Set(),
): Position | null {
  const {geometry, properties} = feature;
  if (geometry === null) {
    if (!properties.members || visiting.has(properties.id)) return null;
    visiting.add(properties.id);
    const anchors = properties.members
      .map((id) => byId.get(id))
      .filter((member): member is NetworkFeature => member !== undefined)
      .map((member) => featureAnchor(member, byId, visiting))
      .filter((anchor): anchor is Position => anchor !== null);
    visiting.delete(properties.id);
    if (anchors.length === 0) return null;
    return [anchors.reduce((s, a) => s + a[0], 0) / anchors.length, anchors.reduce((s, a) => s + a[1], 0) / anchors.length];
  }
  switch (geometry.type) {
    case 'Point':
      return geometry.coordinates;
    case 'Polygon':
      return largestPolygonCentroid([geometry.coordinates]);
    case 'MultiPolygon':
      return largestPolygonCentroid(geometry.coordinates);
    default:
      return lineMiddleVertex(lineParts(geometry));
  }
}

/** Anchors for every feature of the network that has one, keyed by feature id. Computed once per data load. */
export function anchorsById(network: NetworkFile): Map<string, Position> {
  const byId = new Map(network.features.map((f) => [f.properties.id, f]));
  const anchors = new Map<string, Position>();
  for (const feature of network.features) {
    const anchor = featureAnchor(feature, byId);
    if (anchor) anchors.set(feature.properties.id, anchor);
  }
  return anchors;
}
