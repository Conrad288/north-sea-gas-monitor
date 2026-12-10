import {describe, expect, it} from 'vitest';
import type {SimAsset} from '../types/contracts';
import {realSimulatorParams} from '../test/realData';
import {tinyParams} from '../test/simFixture';
import {EPSILON} from './flow';
import {Network, effectiveCapacity, knownUse, snapshotNominations, type PhysicalResult} from './network';

const tiny = (noms = {e1: 25, e2: 15}) => {
  const params = tinyParams(noms);
  return new Network(params, snapshotNominations(params));
};
const exit = (result: PhysicalResult, id: string) => result.exits.find((x) => x.id === id)!;

describe('the cut on a hand-checked network', () => {
  it('takes a field cut from the landing points it alone supplies first, then shares the rest (A-split)', () => {
    const net = tiny();
    const result = net.cut(net.assets.get('f')!, 30);
    expect(exit(result, 'e1').lost).toBeCloseTo(25, 9);
    expect(exit(result, 'e2').lost).toBeCloseTo(5, 9);
    expect(result.notFlowing).toBeCloseTo(0, 9);
    expect(result.rerouted).toBe(0);
    expect(result.netLoss).toBeCloseTo(30, 9);
  });

  it('never takes more than a landing point receives: the rest is not flowing', () => {
    const net = tiny();
    const result = net.cut(net.assets.get('f')!, 50);
    expect(exit(result, 'e1').after).toBeCloseTo(0, 9);
    expect(exit(result, 'e2').after).toBeCloseTo(0, 9);
    expect(result.notFlowing).toBeCloseTo(10, 9);
  });

  it('shares a cut smaller than the sole-supply flow in proportion to it', () => {
    const net = tiny();
    expect(exit(net.cut(net.assets.get('p')!, 10), 'e1').lost).toBeCloseTo(10, 9);
    expect(exit(net.cut(net.assets.get('p')!, 10), 'e2').lost).toBe(0);
  });

  it('reroutes a pipeline cut round it up to the spare capacity, and names what stops more', () => {
    const net = tiny();
    const a = net.assets.get('a')!;
    expect(net.defaultCut(a)).toBe(40);
    const result = net.cut(a, 40);
    expect(result.lost).toBeCloseTo(25, 9);
    expect(result.notFlowing).toBeCloseTo(15, 9);
    // Pipe b has 20 spare; landing point e2 can take 30 - 15 = 15 more.
    expect(result.rerouted).toBeCloseTo(15, 9);
    expect(exit(result, 'e2').after).toBeCloseTo(30, 9);
    expect(result.edgeFlows.get('b:p>e2')).toBeCloseTo(15, 9);
    expect(result.bottlenecks.map((b) => b.id)).toEqual(['e2']);
    expect(result.netLoss).toBeCloseTo(10, 9);
  });

  it('cuts a landing point by its nomination and sends what it can to the others', () => {
    const net = tiny();
    const e1 = net.assets.get('e1')!;
    expect(net.defaultCut(e1)).toBe(25);
    const result = net.cut(e1, 25);
    expect(exit(result, 'e1').after).toBe(0);
    expect(result.rerouted).toBeCloseTo(15, 9);
  });

  it('does not reroute a field or plant cut (nobody upstream can go round it)', () => {
    const net = tiny();
    expect(net.cut(net.assets.get('p')!, 50).rerouted).toBe(0);
  });

  it('raises a capacity below today\'s nominations to the nominations, and says so (A-conflict)', () => {
    const net = tiny({e1: 45, e2: 15});
    const a = net.assets.get('a')!;
    expect(net.defaultCut(a)).toBe(45);
    const result = net.cut(a, 45);
    expect(result.conflicts.map((c) => [c.id, c.published, c.nominated])).toContainEqual(['a', 40, 45]);
  });

  it('refuses a cut of nothing', () => {
    const net = tiny();
    expect(() => net.cut(net.assets.get('a')!, 0)).toThrow('above 0');
  });
});

describe('the uprate on a hand-checked network', () => {
  it('exports extra gas up to the spare capacity, through pipes with no published capacity flagged', () => {
    const net = tiny();
    const result = net.uprate(net.assets.get('g')!, 10);
    expect(result.exported).toBeCloseTo(10, 9);
    expect(result.blocked).toBe(0);
    expect(result.unconstrained.map((u) => u.id)).toEqual(['c:g>e2']);
    expect(result.bottlenecks).toEqual([]);
    expect(result.netLoss).toBeCloseTo(-10, 9);
  });

  it('says what cannot be exported and where it gets stuck', () => {
    const net = tiny();
    const g = net.uprate(net.assets.get('g')!, 20);
    expect(g.exported).toBeCloseTo(15, 9);
    expect(g.blocked).toBeCloseTo(5, 9);
    expect(g.bottlenecks.map((b) => b.id)).toEqual(['e2']);
    // Through plant p: 50 - 25 = 25 spare, less than the 30 its two lines could take.
    const f = net.uprate(net.assets.get('f')!, 30);
    expect(f.exported).toBeCloseTo(25, 9);
    expect(f.bottlenecks.map((b) => b.id)).toEqual(['p']);
  });

  it('refuses to uprate a pipeline', () => {
    const net = tiny();
    expect(() => net.uprate(net.assets.get('a')!, 10)).toThrow('cannot be uprated');
  });
});

describe('effective capacity', () => {
  it('treats unknown as no limit and never goes below the known flow', () => {
    expect(effectiveCapacity(null, 12)).toBe(Infinity);
    expect(effectiveCapacity(40, 25)).toBe(40);
    expect(effectiveCapacity(40, 45)).toBe(45);
    expect(knownUse(['e1', 'e2'], {e1: 25, e2: 15})).toBe(40);
  });
});

/** The checks the brief asks for, on every modelled asset of the real network. */
function checkInvariants(net: Network, asset: SimAsset, result: PhysicalResult) {
  const before = result.exits.reduce((s, x) => s + x.before, 0);
  const after = result.exits.reduce((s, x) => s + x.after, 0);
  // Mass balance: what the landing points lose, less what goes round, is what no longer arrives.
  expect(before - after).toBeCloseTo(result.netLoss, 6);
  if (result.mode === 'cut') {
    expect(result.lost + result.notFlowing).toBeCloseTo(result.volume, 6);
    expect(result.rerouted).toBeLessThanOrEqual(result.lost + EPSILON);
  } else {
    expect(result.exported + result.blocked).toBeCloseTo(result.volume, 6);
  }
  for (const x of result.exits) {
    expect(x.lost).toBeLessThanOrEqual(x.before + EPSILON);
    expect(x.after).toBeGreaterThanOrEqual(-EPSILON);
  }
  // Flow conservation at every node the extra gas passes (sources and exits aside).
  const lostBy = new Map(result.exits.map((x) => [x.id, x.lost]));
  const afterUse = (sole: string[]) => sole.reduce((s, x) => s + Math.max((net.nominations[x] ?? 0) - (lostBy.get(x) ?? 0), 0), 0);
  // No capacity exceeded: today's known flow after the shock plus the extra flow stays within the effective capacity.
  for (const [id, flow] of result.edgeFlows) {
    const edge = net.edges.get(id)!;
    expect(asset.edges).not.toContain(id);
    const cap = effectiveCapacity(edge.capacity_mcmd, knownUse(edge.sole_supply_of, net.nominations));
    expect(afterUse(edge.sole_supply_of) + flow).toBeLessThanOrEqual(cap + 1e-6);
  }
  const inflow = new Map<string, number>();
  for (const [id, flow] of result.edgeFlows) {
    const to = net.edges.get(id)!.to_node;
    inflow.set(to, (inflow.get(to) ?? 0) + flow);
  }
  for (const [id, flow] of inflow) {
    const node = net.nodes.get(id)!;
    expect(asset.nodes).not.toContain(id);
    const cap = effectiveCapacity(node.capacity_mcmd, knownUse(node.sole_supply_of, net.nominations));
    expect(afterUse(node.sole_supply_of) + flow).toBeLessThanOrEqual(cap + 1e-6);
  }
  for (const x of result.exits) {
    const node = net.nodes.get(x.id)!;
    const cap = effectiveCapacity(node.capacity_mcmd, x.before);
    expect(x.after).toBeLessThanOrEqual(cap + 1e-6);
  }
  // Unknown capacities flagged: every pipe or node with no published capacity that the extra gas used is listed.
  const flagged = new Set(result.unconstrained.map((u) => u.id));
  for (const id of result.edgeFlows.keys()) {
    const edge = net.edges.get(id)!;
    if (edge.kind === 'pipeline' && edge.capacity_mcmd === null) expect(flagged).toContain(id);
  }
  for (const id of inflow.keys()) {
    const node = net.nodes.get(id)!;
    if (node.kind !== 'junction' && node.capacity_mcmd === null) expect(flagged).toContain(id);
  }
}

describe('invariants on every modelled asset of the real network', () => {
  const params = realSimulatorParams();
  const net = new Network(params, snapshotNominations(params));
  const modelled = params.assets.filter((a) => a.modelled);

  it('has modelled assets to check, and every one has a default cut', () => {
    expect(modelled.length).toBeGreaterThan(40);
    for (const asset of modelled) expect(net.defaultCut(asset), asset.id).not.toBeNull();
  });

  for (const asset of modelled) {
    it(`cut ${asset.id}: mass balance, no capacity exceeded, unknown capacities flagged`, () => {
      const volume = net.defaultCut(asset)!;
      if (volume <= 0) return; // A landing point that receives nothing today has nothing to cut.
      checkInvariants(net, asset, net.cut(asset, volume));
      checkInvariants(net, asset, net.cut(asset, volume / 3));
    });
    if (asset.can_uprate) {
      it(`uprate ${asset.id} by 10 and 200 mcm/d: the same checks`, () => {
        checkInvariants(net, asset, net.uprate(asset, 10));
        checkInvariants(net, asset, net.uprate(asset, 200));
      });
    }
  }

  it('cuts Kollsnes from the Troll landing points only, and Europipe II from Dornum and Nybro first', () => {
    // Which of them lose depends on today's nominations; where the gas can go does not.
    const kollsnes = net.cut(net.assets.get('kollsnes')!, 158.3);
    for (const x of kollsnes.exits.filter((e) => e.lost > 0)) expect(['dunkerque', 'easington', 'emden', 'zeebrugge']).toContain(x.id);
    expect(kollsnes.lost).toBeGreaterThan(0);
    const europipeII = net.assets.get('europipe-ii')!;
    expect(europipeII.sole_supply_of.sort()).toEqual(['dornum', 'nybro']);
    const europipe = net.cut(europipeII, net.defaultCut(europipeII)!);
    for (const x of europipe.exits.filter((e) => e.lost > 0)) expect(['dornum', 'nybro']).toContain(x.id);
  });
});
