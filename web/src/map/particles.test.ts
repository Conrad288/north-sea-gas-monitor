import {describe, expect, it} from 'vitest';
import {buildChevrons, buildTripSets, cutMotion, fadeEnds, isParticleLine, loopTime, pathPhase, planParticles, splitTripSets, tripCount, tripSet, trunkSpacingKm} from './particles';
import {haversineKm, pathLengthKm} from './geometry';
import {CHEVRONS, PARTICLES} from './style';
import type {NetworkFeature, NetworkFeatureProperties, NetworkFile, Position} from '../types/contracts';
import {nominationValues} from './layers';
import {realNetwork, realNominations} from '../test/realData';

const props = (id: string, type: NetworkFeatureProperties['type'], extra: Partial<NetworkFeatureProperties> = {}) => ({
  id,
  type,
  name: id.toUpperCase(),
  country: null,
  geometry_quality: 'sodir' as const,
  source: 'test',
  source_url: 'test',
  members: null,
  part_of: null,
  gassled: type === 'pipeline' ? true : null,
  status: null,
  direction: type === 'pipeline' ? ('downstream' as const) : null,
  tier: type === 'pipeline' ? ('trunk' as const) : null,
  ...extra,
});
const point = (id: string, coordinates: Position): NetworkFeature => ({
  type: 'Feature',
  geometry: {type: 'Point', coordinates},
  properties: props(id, 'landing_point'),
});
const line = (id: string, coordinates: Position[], extra: Partial<NetworkFeatureProperties> = {}): NetworkFeature => ({
  type: 'Feature',
  geometry: {type: 'LineString', coordinates},
  properties: props(id, 'pipeline', extra),
});

/**
 * A made-up network with one case per rule, all lines oriented downstream unless said otherwise:
 * - "trunk" (with its schematic link "trunk--a") is the only line ending at landing point A;
 * - "branch" leaves the trunk at [10, 56.5] and is the only line ending at B: gas leaves the trunk there;
 * - "crossing" passes the trunk at [10, 57]: its first part ends there and its second starts there;
 * - "feeder" (tier feeder) ends at the trunk's head [10, 58];
 * - C has two lines ending at it; "mystery" (direction unknown) is the only line at D.
 */
const testNetwork: NetworkFile = {
  type: 'FeatureCollection',
  generated_at: '2026-12-09T00:00:00Z',
  as_of: '2026-12-09T00:00:00Z',
  features: [
    point('a', [10, 55]),
    point('b', [12, 56.5]),
    point('c', [5, 55]),
    point('d', [20, 60]),
    line('trunk', [[10, 58], [10, 57], [10, 56.5], [10, 55.5]]),
    line('trunk--a', [[10, 55.5], [10, 55]], {part_of: 'trunk', geometry_quality: 'schematic'}),
    line('branch', [[10, 56.5], [12, 56.5]]),
    {
      type: 'Feature',
      geometry: {type: 'MultiLineString', coordinates: [[[8, 57], [10, 57]], [[10, 57], [12, 57.2]]]},
      properties: props('crossing', 'pipeline'),
    },
    line('feeder', [[9, 58.5], [10, 58]], {tier: 'feeder'}),
    line('c1', [[4, 56], [5, 55]]),
    line('c2', [[6, 56], [5, 55]], {gassled: false}),
    line('mystery', [[19, 61], [20, 60]], {direction: 'unknown'}),
  ],
};
/** mcm/d per landing point (the app passes today's nominations): A has a value, B none. */
const testValues = new Map<string, number | null>([['a', 100], ['b', null]]);
const plan = planParticles(testNetwork, testValues);
const near = (p: Position, q: Position) => haversineKm(p, q) < 0.01;

describe('which lines get particles', () => {
  it('only pipelines whose direction is known', () => {
    expect(isParticleLine(props('x', 'pipeline'))).toBe(true);
    expect(isParticleLine(props('x', 'pipeline', {direction: 'unknown'}))).toBe(false);
    expect(isParticleLine(props('x', 'field'))).toBe(false);
  });

  it('draws no particles on a line whose direction is unknown', () => {
    const all = [...plan.uniform.map((p) => p.path), ...plan.trunks.map((t) => t.path)];
    expect(all.some((path) => path.some((p) => near(p, [20, 60])))).toBe(false);
  });
});

describe('final trunks (the single-trunk rule)', () => {
  const trunk = (id: string) => plan.trunks.find((t) => t.landingPointId === id);

  it('finds a trunk only where exactly one line ends with a known direction', () => {
    expect(plan.trunks.map((t) => t.landingPointId).sort()).toEqual(['a', 'b']); // not C (two lines), not D (unknown)
    expect(trunk('a')).toMatchObject({lineId: 'trunk', flowMcmd: 100});
    expect(trunk('b')).toMatchObject({lineId: 'branch', flowMcmd: null});
  });

  it('starts the trunk below the last branch, joining the line and its schematic link', () => {
    // The branch leaves at [10, 56.5]; the crossing at [10, 57] passes through; the feeder meets the head.
    expect(trunk('a')!.path).toEqual([[10, 56.5], [10, 55.5], [10, 55]]);
    expect(trunk('a')!.lengthKm).toBeCloseTo(166.8, 0); // 1.5 degrees of latitude
  });

  it('keeps the part above the branch, with direction-only particles', () => {
    expect(plan.uniform.some((p) => near(p.path[0]!, [10, 58]) && near(p.path.at(-1)!, [10, 56.5]))).toBe(true);
  });

  it('gives the whole line when nothing joins or leaves it', () => {
    expect(trunk('b')!.path).toEqual([[10, 56.5], [12, 56.5]]);
  });
});

describe('density', () => {
  it('is proportional to the landing-point flow on a final trunk (spacing = 1 / flow), with a floor', () => {
    expect(trunkSpacingKm(PARTICLES.referenceFlowMcmd)).toBe(PARTICLES.spacingKm);
    expect(trunkSpacingKm(2 * PARTICLES.referenceFlowMcmd)).toBe(PARTICLES.spacingKm / 2);
    expect(trunkSpacingKm(10_000)).toBe(PARTICLES.minSpacingKm);
  });

  it('gives each flow-scaled trunk its own trip set; a trunk with no flow value shows direction only', () => {
    const sets = buildTripSets(plan);
    expect(sets.map((s) => s.id)).toEqual(['particles-uniform', 'particles-feeder', 'particles-a']);
    expect(sets[2]!.spacingKm).toBe(trunkSpacingKm(100));
    // B's trunk (flow null) is among the uniform paths.
    expect(sets[0]!.trips.some((t) => near(t.path[0]!, [10, 56.5]) && near(t.path.at(-1)!, [12, 56.5]))).toBe(true);
  });

  it('draws nothing on a trunk with zero flow', () => {
    const zero = new Map<string, number | null>([['a', 0], ['b', 0]]);
    expect(buildTripSets(planParticles(testNetwork, zero)).map((s) => s.id)).toEqual(['particles-uniform', 'particles-feeder']);
  });

  it('gives feeders fewer particles than trunks, in a set of their own (drawn thinner and dimmer)', () => {
    const [uniform, feeder] = buildTripSets(plan);
    expect(feeder!.spacingKm).toBe(uniform!.spacingKm * PARTICLES.feederSpacingFactor);
    expect(feeder!.trips.every((t) => t.feeder)).toBe(true);
    expect(uniform!.trips.some((t) => t.feeder)).toBe(false);
    expect(feeder!.trips.some((t) => near(t.path[0]!, [9, 58.5]))).toBe(true);
  });

  it('stretches every spacing by the same factor to stay under the trip cap', () => {
    const capped = buildTripSets(plan, 20);
    expect(tripCount(capped)).toBeLessThanOrEqual(20);
    const ratio = (sets: typeof capped) => sets[1]!.spacingKm / sets[0]!.spacingKm;
    expect(ratio(capped)).toBeCloseTo(ratio(buildTripSets(plan)), 6);
  });
});

describe('trip timing', () => {
  const path: Position[] = [[0, 60], [0, 62]]; // about 222 km
  const length = pathLengthKm(path);
  const set = tripSet('t', [{path, feeder: false}], 100, 40);
  /** Where each copy's head is: km along the path (negative = not entered yet, past the length = gone). */
  const allHeads = (seconds: number) => set.trips.map((trip) => loopTime(set, seconds) - trip.timestamps[0]!);
  /** The heads of the particles on the path or with their trail still on it, rounded to a metre, sorted. */
  const heads = (seconds: number) =>
    allHeads(seconds)
      .filter((d) => d >= 0 && d <= length + 40)
      .map((d) => Math.round(d * 1000) / 1000)
      .sort((a, b) => a - b);

  it('moves every particle at the same speed: each head advances at PARTICLES.speedKmPerSecond', () => {
    const before = allHeads(0.2);
    allHeads(0.7).forEach((d, i) => expect(d - before[i]!).toBeCloseTo(0.5 * PARTICLES.speedKmPerSecond, 6));
  });

  it('spaces particles evenly and loops without a jump (one period later, the same picture)', () => {
    const period = 100 / PARTICLES.speedKmPerSecond;
    expect(heads(0.3)).toEqual(heads(0.3 + period));
    const gaps = heads(0.3).slice(1).map((d, i) => d - heads(0.3)[i]!);
    for (const gap of gaps) expect(gap).toBeCloseTo(100, 2);
  });

  it('has enough copies that the last particle and its trail have left the path when the loop wraps', () => {
    for (const seconds of [0, 0.4, 0.8, 1.2, 1.6]) expect(Math.max(...allHeads(seconds))).toBeGreaterThanOrEqual(length + 40);
  });
});

describe('no visible loop (Phase 4.8)', () => {
  const path: Position[] = [[0, 60], [0, 61], [0, 62]];

  it('fades every path in from its start and out to its end', () => {
    const {path: whole, distances, fades} = fadeEnds(path, 45);
    const length = pathLengthKm(path);
    expect([fades[0], fades.at(-1)]).toEqual([0, 0]);
    expect(whole).toHaveLength(5); // the three vertices, plus one where each fade is complete
    expect(distances.at(-1)).toBeCloseTo(length, 6);
    expect(distances[1]).toBeCloseTo(45, 1);
    expect(distances[3]).toBeCloseTo(length - 45, 1);
    for (const i of [1, 2, 3]) expect(fades[i]).toBeCloseTo(1, 3);
  });

  it('keeps an unfaded middle third on a path too short for two whole fades', () => {
    const {distances, fades} = fadeEnds([[0, 60], [0, 60.1]], 45);
    expect(distances[1]).toBeCloseTo(distances.at(-1)! / 3, 3);
    expect(Math.max(...fades)).toBeCloseTo(1, 3);
  });

  it('shows the same picture on both sides of a wrap', () => {
    const set = tripSet('t', [{path, feeder: false}], 100, 70);
    const period = 100 / PARTICLES.speedKmPerSecond;
    const visible = (seconds: number) =>
      set.trips.map((t) => loopTime(set, seconds) - t.timestamps[0]!).filter((d) => d >= 0 && d <= pathLengthKm(path) + 70).sort((a, b) => a - b);
    const [before, after] = [visible(period - 1e-6), visible(period + 1e-6)];
    expect(after.length).toBe(before.length);
    after.forEach((d, i) => expect(d).toBeCloseTo(before[i]!, 2));
  });
});

describe('phase offsets (Phase 4.8)', () => {
  it('are fixed per path, between 0 and 1, and differ between paths', () => {
    const other: Position[] = [[1, 60], [1, 62]];
    expect(pathPhase([[0, 60], [0, 62]])).toBe(pathPhase([[0, 60], [0, 62]]));
    const phases = [...plan.uniform.map((p) => pathPhase(p.path)), pathPhase(other)];
    for (const phase of phases) expect(phase >= 0 && phase < 1).toBe(true);
    expect(new Set(phases).size).toBe(phases.length);
  });

  it('shift a whole line: the spacing within it stays exact', () => {
    const set = tripSet('t', [{path: [[0, 60], [0, 62]], feeder: false}, {path: [[3, 60], [3, 62]], feeder: false}], 100, 70);
    for (const lon of [0, 3]) {
      const starts = set.trips.filter((t) => t.path[0]![0] === lon).map((t) => t.timestamps[0]!);
      starts.slice(1).forEach((s, i) => expect(starts[i]! - s).toBeCloseTo(100, 6));
    }
  });
});

describe('cut lines in the simulator (Phase 4.8)', () => {
  it('takes the cut line out of the running trips, on the same timing', () => {
    const sets = buildTripSets(plan);
    const {running, cut} = splitTripSets(sets, ['trunk']);
    expect(tripCount(running) + tripCount(cut)).toBe(tripCount(sets));
    expect(cut.flatMap((s) => s.trips).every((t) => t.lineId === 'trunk')).toBe(true);
    expect(running.flatMap((s) => s.trips).some((t) => t.lineId === 'trunk')).toBe(false);
    const a = cut.find((s) => s.id === 'particles-a-cut')!;
    expect(loopTime(a, 1.3)).toBe(loopTime(sets.find((s) => s.id === 'particles-a')!, 1.3));
    expect(splitTripSets(sets, []).running).toBe(sets); // nothing cut: the same arrays, nothing uploaded again
  });

  it('slows from full speed to a stop while fading out, then is gone', () => {
    expect(cutMotion(0, 0.6)).toEqual({seconds: 0, opacity: 1});
    const speed = (t: number) => (cutMotion(t + 1e-4, 0.6)!.seconds - cutMotion(t, 0.6)!.seconds) / 1e-4;
    expect(speed(0)).toBeCloseTo(1, 2);
    expect(speed(0.3)).toBeCloseTo(0.5, 2);
    expect(speed(0.59)).toBeLessThan(0.03);
    expect(cutMotion(0.3, 0.6)!.opacity).toBeCloseTo(0.5, 6);
    expect(cutMotion(0.6, 0.6)).toBeNull();
  });
});

describe('chevrons (reduced motion, Phase 4.8)', () => {
  const chevrons = buildChevrons(plan);

  it('mark only lines that have particles, pointing with the flow', () => {
    expect(chevrons.some((c) => c.lineId === 'mystery')).toBe(false);
    const south = chevrons.filter((c) => c.lineId === 'trunk');
    expect(south.length).toBeGreaterThan(0);
    for (const c of south) expect(c.angle).toBeCloseTo(-90, 6);
    expect(chevrons.find((c) => c.lineId === 'branch')!.angle).toBeCloseTo(0, 6);
  });

  it('are drawn with the tip ahead and the arms behind, level with the line', () => {
    const c = chevrons.find((x) => x.lineId === 'trunk')!; // due south
    const [left, tip, right] = c.path as [Position, Position, Position];
    expect(tip[1]).toBeLessThan(c.position[1]);
    expect(tip[0]).toBeCloseTo(c.position[0], 6);
    expect(left[1]).toBeGreaterThan(c.position[1]);
    expect(left[1]).toBeCloseTo(right[1], 6);
    expect(haversineKm(left, tip)).toBeCloseTo(CHEVRONS.armKm, 0);
  });

  it('say direction only: their number does not follow the flow, except that none is drawn at zero', () => {
    const at = (a: number | null) => buildChevrons(planParticles(testNetwork, new Map([['a', a], ['b', null]]))).length;
    expect(at(10)).toBe(at(200));
    expect(at(null)).toBe(at(200));
    expect(at(0)).toBeLessThan(at(200));
  });
});

describe('on the real network.geojson', () => {
  const real = planParticles(realNetwork(), nominationValues(realNominations()));
  const byPoint = new Map(real.trunks.map((t) => [t.landingPointId, t]));

  it('finds the five single trunks of docs/design.md, and none at Emden or St Fergus', () => {
    expect([...byPoint.keys()].sort()).toEqual(['dornum', 'dunkerque', 'easington', 'nybro', 'zeebrugge']);
    expect(Object.fromEntries([...byPoint].map(([id, t]) => [id, t.lineId]))).toEqual({
      dornum: 'europipe-ii',
      zeebrugge: 'zeepipe-i',
      dunkerque: 'franpipe',
      easington: 'langeled-south',
      nybro: 'baltic-pipe',
    });
  });

  it("starts Dornum's trunk at the Nybro tee, where the Baltic Pipe leaves Europipe II", () => {
    const baltic = realNetwork().features.find((f) => f.properties.id === 'baltic-pipe')!;
    const tee = (baltic.geometry as {coordinates: Position[]}).coordinates[0]!;
    expect(haversineKm(byPoint.get('dornum')!.path[0]!, tee)).toBeLessThan(1);
  });

  it('fits under the trip cap without stretching the spacing rules', () => {
    const [uniform] = buildTripSets(real);
    expect(uniform!.spacingKm).toBe(PARTICLES.spacingKm);
  });

  it('stays under the trip cap', () => {
    expect(tripCount(buildTripSets(real))).toBeLessThanOrEqual(PARTICLES.maxTrips);
  });
});
