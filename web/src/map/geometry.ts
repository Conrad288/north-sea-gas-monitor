// Small geometry helpers on [longitude, latitude] positions, shared by anchors.ts and particles.ts.
// Distances are great-circle kilometres on a sphere: good to about 0.5 % against the WGS 84 ellipsoid, far finer
// than anything the map draws.
import type {NetworkGeometry, Position} from '../types/contracts';

/** Mean Earth radius, km (IUGG mean radius R1 = 6,371.0088 km). */
export const EARTH_RADIUS_KM = 6371.0088;
/** Kilometres per degree of latitude on that sphere (2 * pi * R / 360). */
export const KM_PER_DEGREE = (2 * Math.PI * EARTH_RADIUS_KM) / 360;

const radians = (degrees: number) => (degrees * Math.PI) / 180;

/** Great-circle distance in km (haversine formula). */
export function haversineKm(a: Position, b: Position): number {
  const dLat = radians(b[1] - a[1]);
  const dLon = radians(b[0] - a[0]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(radians(a[1])) * Math.cos(radians(b[1])) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Distance from the start of the path to each vertex, km: [0, d1, d1 + d2, ...]. */
export function cumulativeKm(path: Position[]): number[] {
  const distances = [0];
  for (let i = 1; i < path.length; i++) distances.push(distances[i - 1]! + haversineKm(path[i - 1]!, path[i]!));
  return distances;
}

export const pathLengthKm = (path: Position[]): number => cumulativeKm(path).at(-1) ?? 0;

/** The parts of a line geometry: one for a LineString, each line of a MultiLineString, none for anything else. */
export function lineParts(geometry: NetworkGeometry | null): Position[][] {
  if (geometry?.type === 'LineString') return [geometry.coordinates];
  if (geometry?.type === 'MultiLineString') return geometry.coordinates;
  return [];
}

/**
 * Distance from point p to the segment a-b, km, and where along the segment the nearest point is (t = 0 at a,
 * 1 at b). Uses a flat projection around p (longitude scaled by cos(latitude)), which is accurate for the short
 * distances it is used for: "is this point within 1 km of the line".
 */
export function pointToSegmentKm(p: Position, a: Position, b: Position): {km: number; t: number} {
  const scale = Math.cos(radians(p[1]));
  const ax = (a[0] - p[0]) * scale * KM_PER_DEGREE;
  const ay = (a[1] - p[1]) * KM_PER_DEGREE;
  const dx = (b[0] - a[0]) * scale * KM_PER_DEGREE;
  const dy = (b[1] - a[1]) * KM_PER_DEGREE;
  const lengthSquared = dx * dx + dy * dy;
  const t = lengthSquared === 0 ? 0 : Math.max(0, Math.min(1, -(ax * dx + ay * dy) / lengthSquared));
  return {km: Math.hypot(ax + t * dx, ay + t * dy), t};
}

/** The point a fraction t of the way from a to b (straight in longitude and latitude: fine for short segments). */
export const interpolate = (a: Position, b: Position, t: number): Position => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
