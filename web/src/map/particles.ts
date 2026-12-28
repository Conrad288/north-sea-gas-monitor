// Flow particles: which lines get them, how dense, and the timestamps deck.gl's TripsLayer animates.
// Pure functions, tested in particles.test.ts (on fixtures and on the real network.geojson).
//
// What the particles may claim (docs/design.md, "What the flow data can and cannot say"): the values are per
// LANDING POINT (today's Gassco nominations, the same numbers as the dots), not per pipeline. So:
// - Particles run only on lines whose direction is known (network.geojson `direction: "downstream"`: every part's
//   coordinates run the way the gas moves). Lines with "unknown" direction get none.
// - Everywhere, particles move at one speed and, by default, one density: they show direction only. Feeders (tier
//   "feeder") get fewer, thinner, dimmer particles than trunks, like the lines under them.
// - The exception is the FINAL TRUNK into a landing point where exactly one line ends (Dornum, Zeebrugge,
//   Dunkerque, Easington, Nybro; not Emden, where two end, nor St Fergus, where three do). That point's gas must
//   come down that trunk, so there the density is proportional to its value. "Final" means downstream of
//   the last place where gas can join or leave the trunk: Europipe II carries Dornum's flow only below the tee
//   where the Baltic Pipe branches off to Nybro; above it, it also carries Nybro's.
import type {NetworkFeatureProperties, NetworkFile, Position} from '../types/contracts';
import {KM_PER_DEGREE, cumulativeKm, haversineKm, interpolate, lineParts, pathLengthKm, pointToSegmentKm} from './geometry';
import {CHEVRONS, PARTICLES} from './style';

/**
 * Two line ends closer than this are taken to meet; a line end this close to a landing point ends there. The same
 * 1 km the pipeline uses to orient lines (pipeline/transform/topology.py, ORIENT_MARGIN_KM).
 */
export const END_TOLERANCE_KM = 1;
/** Paths shorter than this get no particles: the near-zero stubs Sodir's geometry has at some risers. */
const MIN_PATH_KM = 1;

/** A line feature's id for "which pipeline is this": a schematic link (`part_of`) counts as its pipeline. */
export const parentId = (p: NetworkFeatureProperties): string => p.part_of ?? p.id;

/** Particles only on pipelines (and links) whose direction is known. */
export const isParticleLine = (p: NetworkFeatureProperties): boolean => p.type === 'pipeline' && p.direction === 'downstream';

/** One part of one line feature, as drawn. */
interface LinePart {
  featureId: string;
  parent: string;
  points: Position[];
  downstream: boolean;
  /** Tier "feeder" (a field line): fewer, dimmer particles. */
  feeder: boolean;
}

/** Feeder unless the network says trunk: a line without a tier is drawn quiet, never promoted. */
export const isFeeder = (p: NetworkFeatureProperties): boolean => p.tier !== 'trunk';

function lineFeatureParts(network: NetworkFile): LinePart[] {
  return network.features
    .filter((f) => f.properties.type === 'pipeline')
    .flatMap((f) =>
      lineParts(f.geometry)
        .filter((points) => points.length >= 2)
        .map((points) => ({
          featureId: f.properties.id,
          parent: parentId(f.properties),
          points,
          downstream: isParticleLine(f.properties),
          feeder: isFeeder(f.properties),
        })),
    );
}

/**
 * The lines (by parent id) that end at a position: the last vertex of one of their parts within 1 km. For a line
 * whose direction is unknown either end counts, since we cannot tell which end is downstream.
 */
export function parentsEndingAt(parts: LinePart[], position: Position): string[] {
  const near = (p: Position) => haversineKm(p, position) <= END_TOLERANCE_KM;
  const ending = parts.filter((part) => near(part.points.at(-1)!) || (!part.downstream && near(part.points[0]!)));
  return [...new Set(ending.map((part) => part.parent))].sort();
}

/** A line end close to the trunk: where gas could join (an `end`) or leave (a `start`) it. */
interface Junction {
  kind: 'start' | 'end';
  point: Position;
  /** Distance along the trunk from its upstream end, km. */
  alongKm: number;
}

/** Where `point` lies along `path` (km from its start), if it is within 1 km of the path. */
function alongPath(path: Position[], distances: number[], point: Position): number | null {
  let best: {km: number; along: number} | null = null;
  for (let i = 1; i < path.length; i++) {
    const {km, t} = pointToSegmentKm(point, path[i - 1]!, path[i]!);
    if (!best || km < best.km) best = {km, along: distances[i - 1]! + t * (distances[i]! - distances[i - 1]!)};
  }
  return best && best.km <= END_TOLERANCE_KM ? best.along : null;
}

/**
 * The junctions that can change the trunk's flow, between its head and the landing point. Two kinds of meeting are
 * left out, because no gas joins or leaves the trunk there:
 * - at the trunk's head (its upstream end): that is where the trunk starts, so everything is downstream of it;
 * - pass-throughs: a point where another line's part ends AND another line's part starts, i.e. another route
 *   continuing past the trunk. Europipe I comes ashore at the Dornum landfall and goes on as the onshore line to
 *   Emden; Zeepipe I's two Sodir segments meet where it crosses Franpipe.
 */
function flowJunctions(chain: Position[], distances: number[], others: LinePart[]): Junction[] {
  const length = distances.at(-1)!;
  const candidates: Junction[] = [];
  for (const part of others) {
    for (const [kind, point] of [['start', part.points[0]!], ['end', part.points.at(-1)!]] as const) {
      const alongKm = alongPath(chain, distances, point);
      if (alongKm !== null) candidates.push({kind, point, alongKm});
    }
  }
  const passThrough = (j: Junction) =>
    candidates.some((other) => other.kind !== j.kind && haversineKm(other.point, j.point) <= END_TOLERANCE_KM);
  return candidates.filter(
    (j) => j.alongKm > END_TOLERANCE_KM && j.alongKm < length - END_TOLERANCE_KM && !passThrough(j),
  );
}

/** Split a path at a distance along it (km): the part before and the part after, sharing the cut point. */
function splitPath(path: Position[], distances: number[], alongKm: number): [Position[], Position[]] {
  const i = Math.max(0, distances.findIndex((d) => d >= alongKm) - 1);
  const span = distances[i + 1]! - distances[i]!;
  const t = span === 0 ? 0 : (alongKm - distances[i]!) / span;
  // A cut exactly on a vertex is that vertex, not a duplicate of it.
  if (t <= 0) return [path.slice(0, i + 1), path.slice(i)];
  if (t >= 1) return [path.slice(0, i + 2), path.slice(i + 1)];
  const cut = interpolate(path[i]!, path[i + 1]!, t);
  return [[...path.slice(0, i + 1), cut], [cut, ...path.slice(i + 1)]];
}

/** The last stretch of a single trunk into a landing point, which carries that point's gas. */
export interface FinalTrunk {
  landingPointId: string;
  landingPointName: string;
  /** The pipeline (parent id) the trunk belongs to. */
  lineId: string;
  /** From the last junction (or the trunk's head) to the landing point, downstream. */
  path: Position[];
  lengthKm: number;
  /** The landing point's value (today's nomination), mcm/d; null when there is none. */
  flowMcmd: number | null;
  feeder: boolean;
}

export interface ParticlePath {
  path: Position[];
  feeder: boolean;
  /** The pipeline (parent id) it belongs to: the simulator fades out a cut line's particles. */
  lineId?: string;
}

/** Which paths get particles: the final trunks (flow-scaled), and every other downstream path (uniform). */
export interface ParticlePlan {
  trunks: FinalTrunk[];
  uniform: ParticlePath[];
}

/** `valueById`: mcm/d per landing-point id (layers.ts passes today's nominations, the numbers on the dots). */
export function planParticles(network: NetworkFile, valueById: ReadonlyMap<string, number | null>): ParticlePlan {
  const parts = lineFeatureParts(network);
  const used = new Set<LinePart>();
  const trunks: FinalTrunk[] = [];
  const uniform: ParticlePath[] = [];

  for (const feature of network.features) {
    const {properties, geometry} = feature;
    if (properties.type !== 'landing_point' || geometry?.type !== 'Point') continue;
    const parents = parentsEndingAt(parts, geometry.coordinates);
    if (parents.length !== 1) continue; // none, or several (Emden, St Fergus): their flow cannot be put on one line
    const own = parts.filter((p) => p.parent === parents[0] && p.downstream && !used.has(p));
    const last = own.find((p) => haversineKm(p.points.at(-1)!, geometry.coordinates) <= END_TOLERANCE_KM);
    if (!last) continue; // the one line ending here has no known direction
    // Walk upstream through the line's own parts (Sodir segments and schematic links), end to start.
    const chainParts = [last];
    let chain = [...last.points];
    for (;;) {
      const previous = own.find((p) => !chainParts.includes(p) && haversineKm(p.points.at(-1)!, chain[0]!) <= END_TOLERANCE_KM);
      if (!previous) break;
      chainParts.unshift(previous);
      // Where the two parts share their joint vertex (a link starts where the Sodir line ends), keep it once.
      const shared = haversineKm(previous.points.at(-1)!, chain[0]!) < 0.001;
      chain = [...previous.points, ...(shared ? chain.slice(1) : chain)];
    }
    const distances = cumulativeKm(chain);
    const others = parts.filter((p) => p.parent !== parents[0]);
    const cutKm = Math.max(0, ...flowJunctions(chain, distances, others).map((j) => j.alongKm));
    const [upstream, downstream] = cutKm > 0 ? splitPath(chain, distances, cutKm) : [[], chain];
    for (const p of chainParts) used.add(p);
    const feeder = chainParts.some((p) => p.feeder);
    if (pathLengthKm(upstream) >= MIN_PATH_KM) uniform.push({path: upstream, feeder, lineId: parents[0]!});
    trunks.push({
      landingPointId: properties.id,
      landingPointName: properties.name,
      lineId: parents[0]!,
      path: downstream,
      lengthKm: pathLengthKm(downstream),
      flowMcmd: valueById.get(properties.id) ?? null,
      feeder,
    });
  }
  for (const part of parts) {
    if (part.downstream && !used.has(part) && pathLengthKm(part.points) >= MIN_PATH_KM) {
      uniform.push({path: part.points, feeder: part.feeder, lineId: part.parent});
    }
  }
  return {trunks, uniform};
}

// ------------------------------------------------------------------------------------------------------------
// Trips: the timestamps flowLayer.ts (a TripsLayer) animates
// ------------------------------------------------------------------------------------------------------------
//
// TripsLayer draws each path only where its timestamps lie in [currentTime - trailLength, currentTime], fading
// towards the tail: a comet whose head is where timestamp = currentTime. Here a timestamp is a DISTANCE in km, so
// the head moves 1 km per unit of currentTime, and currentTime = seconds * speed gives the same speed everywhere.
//
// For a train of particles S km apart, each path is repeated K + 1 times, copy k shifted by k * S:
//     timestamp_i(k) = distance_i + (K_max - k + phase) * S
//     currentTime    = K_max * S + ((seconds * speed) mod S)
// so copy k has its head at distance (k - phase) * S + c (c = the mod term, 0 <= c < S). When c wraps from S back to
// 0, copy k takes the place copy k + 1 had: the animation loops with no jump. K = ceil((L + trail) / S + phase) copies
// are enough for the last particle (and its trail) to leave a path of length L.
//
// `phase` (0 to 1, fixed per path) shifts a whole train, so lines side by side do not march in step. Within one line
// the particles stay exactly S apart: on a final trunk that distance is the flow, so it is never jittered.

export interface Trip {
  path: Position[];
  timestamps: number[];
  /** Opacity at each vertex: 0 at the path's ends, 1 inside, so no particle pops in or out. */
  fades: number[];
  feeder: boolean;
  lineId?: string;
}

/** One TripsLayer: paths sharing one spacing. */
export interface TripSet {
  id: string;
  spacingKm: number;
  /** K_max above. */
  slots: number;
  trips: Trip[];
}

/** A path's phase, 0 to 1: a hash (FNV-1a) of where it starts and ends, so it is the same on every visit. */
export function pathPhase(path: Position[]): number {
  let hash = 0x811c9dc5;
  for (const character of [path[0]!, path.at(-1)!].join()) hash = Math.imul(hash ^ character.charCodeAt(0), 0x01000193);
  return (hash >>> 0) / 2 ** 32;
}

/** A path with a vertex added where each end's fade is complete, and the opacity at every vertex. */
export function fadeEnds(path: Position[], fadeKm: number = PARTICLES.fadeKm): {path: Position[]; distances: number[]; fades: number[]} {
  const length = pathLengthKm(path);
  const fade = Math.min(fadeKm, length / 3);
  if (fade <= 0) return {path, distances: cumulativeKm(path), fades: path.map(() => 1)};
  const [start, rest] = splitPath(path, cumulativeKm(path), fade);
  const [middle, end] = splitPath(rest, cumulativeKm(rest), pathLengthKm(rest) - fade);
  const whole = [...start, ...middle.slice(1), ...end.slice(1)];
  const distances = cumulativeKm(whole);
  const total = distances.at(-1)!;
  return {path: whole, distances, fades: distances.map((d) => Math.min(1, d / fade, (total - d) / fade))};
}

export function tripSet(id: string, paths: ParticlePath[], spacingKm: number, trailKm: number): TripSet {
  const measured = paths.map((p) => ({...p, ...fadeEnds(p.path), phase: pathPhase(p.path)}));
  const copiesOf = (m: {distances: number[]; phase: number}) => Math.ceil((m.distances.at(-1)! + trailKm) / spacingKm + m.phase);
  const slots = Math.max(0, ...measured.map(copiesOf));
  const trips = measured.flatMap((m) =>
    Array.from({length: copiesOf(m) + 1}, (_, k) => ({
      path: m.path,
      timestamps: m.distances.map((d) => d + (slots - k + m.phase) * spacingKm),
      fades: m.fades,
      feeder: m.feeder,
      lineId: m.lineId,
    })),
  );
  return {id, spacingKm, slots, trips};
}

/** currentTime for a trip set after `seconds` of animation. */
export const loopTime = (set: TripSet, seconds: number, speedKmPerSecond = PARTICLES.speedKmPerSecond): number =>
  set.slots * set.spacingKm + ((seconds * speedKmPerSecond) % set.spacingKm);

/**
 * Spacing on a final trunk: proportional density, so spacing = uniform spacing * reference flow / flow. A trunk
 * carrying the reference flow (50 mcm/d) looks like any other line; twice the flow, twice the particles per km.
 * Floored so a very large flow does not become a solid line.
 */
export const trunkSpacingKm = (flowMcmd: number, uniformSpacingKm: number = PARTICLES.spacingKm): number =>
  Math.max(PARTICLES.minSpacingKm, (uniformSpacingKm * PARTICLES.referenceFlowMcmd) / flowMcmd);

export const tripCount = (sets: TripSet[]): number => sets.reduce((sum, set) => sum + set.trips.length, 0);

/**
 * The trip sets to draw: one for the uniform trunk paths, one (sparser) for the feeders, one per final trunk with a
 * value. A trunk with no value (null) shows direction only, like any other line; a trunk with zero gets no particles,
 * because nothing flows. If the total would pass the cap, every spacing is stretched by the same factor, which keeps
 * the trunks' densities in proportion.
 */
export function buildTripSets(plan: ParticlePlan, maxTrips: number = PARTICLES.maxTrips): TripSet[] {
  const build = (stretch: number) => {
    const uniformSpacing = PARTICLES.spacingKm * stretch;
    const directionOnly = plan.trunks.filter((t) => t.flowMcmd === null).map((t) => ({path: t.path, feeder: t.feeder, lineId: t.lineId}));
    const paths = [...plan.uniform, ...directionOnly];
    const sets = [tripSet('particles-uniform', paths.filter((p) => !p.feeder), uniformSpacing, PARTICLES.trailKm)];
    const feeders = paths.filter((p) => p.feeder);
    if (feeders.length) {
      sets.push(tripSet('particles-feeder', feeders, uniformSpacing * PARTICLES.feederSpacingFactor, PARTICLES.trailKm));
    }
    for (const trunk of plan.trunks) {
      if (trunk.flowMcmd === null || trunk.flowMcmd <= 0) continue;
      const spacing = trunkSpacingKm(trunk.flowMcmd, uniformSpacing);
      sets.push(tripSet(`particles-${trunk.landingPointId}`, [{path: trunk.path, feeder: trunk.feeder, lineId: trunk.lineId}], spacing, PARTICLES.trailKm));
    }
    return sets;
  };
  let stretch = 1;
  let sets = build(stretch);
  for (let i = 0; i < 10 && tripCount(sets) > maxTrips; i++) {
    stretch *= tripCount(sets) / maxTrips;
    sets = build(stretch);
  }
  return sets;
}

// ------------------------------------------------------------------------------------------------------------
// The simulator's cut lines, and reduced motion
// ------------------------------------------------------------------------------------------------------------

/** The trip sets without the cut lines' trips, and those trips apart, on the same timing (so they do not jump). */
export function splitTripSets(sets: TripSet[], cutLines: readonly string[]): {running: TripSet[]; cut: TripSet[]} {
  if (!cutLines.length) return {running: sets, cut: []};
  const isCut = (trip: Trip) => trip.lineId !== undefined && cutLines.includes(trip.lineId);
  const pick = (wanted: boolean, suffix: string) =>
    sets.map((set) => ({...set, id: set.id + suffix, trips: set.trips.filter((t) => isCut(t) === wanted)})).filter((set) => set.trips.length);
  return {running: pick(false, ''), cut: pick(true, '-cut')};
}

/**
 * A cut line's particles `elapsed` seconds after the cut: how far their own clock has moved on (it slows evenly to a
 * stop, starting from full speed) and their opacity. Null once they are gone.
 */
export function cutMotion(elapsed: number, duration: number = PARTICLES.cutSeconds): {seconds: number; opacity: number} | null {
  const u = Math.max(0, elapsed) / duration;
  return u >= 1 ? null : {seconds: duration * (u - (u * u) / 2), opacity: 1 - u};
}

/** A still direction mark on a line. */
export interface Chevron {
  /** The middle of the mark, on the line. */
  position: Position;
  /** Direction of flow, degrees counter-clockwise from east. */
  angle: number;
  /** Its two strokes: one arm's end, the tip, the other arm's end. */
  path: Position[];
  feeder: boolean;
  lineId?: string;
}

/** ">" turned to `angle`: two arms at 40 degrees to the line, the tip ahead of `centre` so the mark sits on it. */
function chevronPath(centre: Position, angle: number, armKm: number): Position[] {
  const at = (km: number, degrees: number): Position => {
    const radians = (degrees * Math.PI) / 180;
    const latitude = centre[1] + (km * Math.sin(radians)) / KM_PER_DEGREE;
    return [centre[0] + (km * Math.cos(radians)) / (KM_PER_DEGREE * Math.cos((centre[1] * Math.PI) / 180)), latitude];
  };
  const ahead = (armKm * Math.cos((40 * Math.PI) / 180)) / 2;
  const half = Math.hypot(ahead, armKm * Math.sin((40 * Math.PI) / 180));
  const turn = (Math.acos(-ahead / half) * 180) / Math.PI;
  return [at(half, angle + turn), at(ahead, angle), at(half, angle - turn)];
}

/**
 * Reduced motion: chevrons on the lines that would have particles. Evenly spaced on every line, trunks into a landing
 * point included: a still mark says direction only. As with particles, none on a trunk with nothing nominated.
 */
export function buildChevrons(plan: ParticlePlan): Chevron[] {
  const paths: ParticlePath[] = [...plan.uniform, ...plan.trunks.filter((t) => t.flowMcmd === null || t.flowMcmd > 0)];
  return paths.flatMap(({path, feeder, lineId}) => {
    const distances = cumulativeKm(path);
    const length = distances.at(-1)!;
    const count = Math.max(1, Math.round(length / (feeder ? CHEVRONS.feederSpacingKm : CHEVRONS.spacingKm)));
    return Array.from({length: count}, (_, n) => {
      const along = ((n + 0.5) * length) / count;
      const i = Math.max(1, distances.findIndex((d) => d >= along));
      const [a, b] = [path[i - 1]!, path[i]!];
      const position = interpolate(a, b, (along - distances[i - 1]!) / (distances[i]! - distances[i - 1]!));
      // A degree of longitude is shorter than one of latitude by cos(latitude).
      const angle = (Math.atan2(b[1] - a[1], (b[0] - a[0]) * Math.cos((position[1] * Math.PI) / 180)) * 180) / Math.PI;
      return {position, angle, path: chevronPath(position, angle, feeder ? CHEVRONS.feederArmKm : CHEVRONS.armKm), feeder, lineId};
    });
  });
}
