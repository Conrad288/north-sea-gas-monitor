// "Europe in the light" (docs/design.md, "Spotlight"): how bright the base map is at each place. Full brightness
// where the network is, easing smoothly to almost black for the rest of the world. Pure numbers, no imports, so the
// build script for the borders (web/scripts/build-borders.mjs) uses the same rule as the map. spotlightExtension.ts
// runs the same formula in the fragment shader, once per pixel.
//
// The light is centred on a short arc, not on one point. The network is long and thin: Dunkerque to Melkøya is 2,300 km.
// One circle round 58° N, 4° E that reaches Melkøya (1,745 km away) would also put the Baltic states (Riga: 1,204 km)
// in full light. Measured from an arc up the Norwegian coast, the furthest point of the network is 672 km away
// (Dunkerque) and Riga 1,054 km.

type LonLat = readonly [number, number];

export const SPOTLIGHT = {
  /** The arc's ends: the southern North Sea and the coast at Vesterålen. */
  from: [4, 57] as LonLat,
  to: [17, 68.5] as LonLat,
  /** Full brightness up to this distance from the arc, km. */
  fullKm: 750,
  /** From this distance on, only `floor` of the brightness is left, km. */
  darkKm: 2300,
  /** The rest of the world: 8% of the normal brightness. */
  floor: 0.08,
};

/** Mean Earth radius, km (IUGG R1 = 6,371.0088 km, as geometry.ts). */
export const RADIUS_KM = 6371.0088;

export type Vector = [number, number, number];

/** A place as a unit vector from the Earth's centre, in deck.gl's globe axes (its shader's project_globe_). */
export function toVector([lon, lat]: LonLat): Vector {
  const [lambda, phi] = [(lon * Math.PI) / 180, (lat * Math.PI) / 180];
  return [Math.sin(lambda) * Math.cos(phi), -Math.cos(lambda) * Math.cos(phi), Math.sin(phi)];
}

const dot = (a: Vector, b: Vector) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: Vector, b: Vector): Vector => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const normalize = (a: Vector): Vector => {
  const length = Math.hypot(...a);
  return [a[0] / length, a[1] / length, a[2] / length];
};

/** The arc as the shader needs it: its two ends and the normal of the great circle through them. */
export const ARC = (() => {
  const [a, b] = [toVector(SPOTLIGHT.from), toVector(SPOTLIGHT.to)];
  return {a, b, normal: normalize(cross(a, b))};
})();

/** Great-circle distance from a place to the arc, km: to the circle if the nearest point is on the arc, else to an end. */
export function arcDistanceKm(place: LonLat): number {
  const p = toVector(place);
  const {a, b, normal} = ARC;
  const beside = dot(cross(normal, a), p) > 0 && dot(cross(b, normal), p) > 0;
  const angle = beside ? Math.asin(Math.min(1, Math.abs(dot(p, normal)))) : Math.acos(Math.min(1, Math.max(dot(p, a), dot(p, b))));
  return angle * RADIUS_KM;
}

/** Share of the normal brightness at a distance from the arc: 1 in the light, `floor` in the dark, a smoothstep between. */
export function brightness(distanceKm: number): number {
  const t = Math.min(1, Math.max(0, (distanceKm - SPOTLIGHT.fullKm) / (SPOTLIGHT.darkKm - SPOTLIGHT.fullKm)));
  return 1 - (1 - SPOTLIGHT.floor) * t * t * (3 - 2 * t);
}
