// The simulator's physical side: which landing points lose gas when an asset is cut, how much can go round it, and
// how much extra gas an uprated asset can send out. Pure, tested in network.test.ts.
//
// What is known and what is not (docs/analysis.md, the Phase 4 brief): only the flow at each landing point is known
// (Gassco's nominations). Flows inside the network are never asserted. A node or edge carries today's nominations of
// the exits it alone supplies (`sole_supply_of`, built in Python); everything else on it is treated as free, so
// rerouted gas is an upper bound ("up to") and a loss is a lower bound. Assumption ids (A-...) refer to
// simulator_params.json's assumptions list.
import type {SimAsset, SimEdge, SimNode, SimulatorParamsFile} from '../types/contracts';
import {EPSILON, maxFlow, type Arc} from './flow';

/** Exit id -> mcm/d on one gas day. */
export type Nominations = Record<string, number>;

export type ShockMode = 'cut' | 'uprate';

export interface ExitEffect {
  id: string;
  name: string;
  eu: boolean;
  /** Today's nomination, mcm/d. */
  before: number;
  /** Gas that stops arriving because of the cut (A-split), before any rerouting. */
  lost: number;
  /** Gas that arrives by another route (cut), or the uprate's extra gas. */
  added: number;
  after: number;
}

/** A capacity the model raised to today's nominations because the data disagree (A-conflict). */
export interface CapacityConflict {
  id: string;
  label: string;
  published: number;
  nominated: number;
}

export interface Bottleneck {
  id: string;
  label: string;
}

export interface PhysicalResult {
  mode: ShockMode;
  assetId: string;
  /** The cut or uprate volume, mcm/d. */
  volume: number;
  /** Cut: the part of it the asset's landing points do not receive today (not flowing, so nobody loses it). */
  notFlowing: number;
  /** Sum of the exits' losses before rerouting. */
  lost: number;
  /** Sum of the gas that goes round the cut ("up to": A-spare). */
  rerouted: number;
  /** Sum before minus sum after: the gas that no longer arrives (negative: more arrives). */
  netLoss: number;
  /** Uprate: extra gas that reaches a landing point, and the rest. */
  exported: number;
  blocked: number;
  exits: ExitEffect[];
  /** Extra flow per graph edge (rerouted or uprated gas), mcm/d. */
  edgeFlows: Map<string, number>;
  /** Where more gas could not get through (uprate) or round (cut). */
  bottlenecks: Bottleneck[];
  /** Pipes and nodes with no published capacity that the extra flow used: not a limit, so not modelled. */
  unconstrained: Bottleneck[];
  /** Capacities raised to today's nominations among the ones this scenario touches. */
  conflicts: CapacityConflict[];
}

const sum = (values: Iterable<number>): number => {
  let total = 0;
  for (const value of values) total += value;
  return total;
};

/** Today's nominations known to flow through an element: those of the exits it alone supplies. */
export const knownUse = (soleSupplyOf: string[], nominations: Nominations): number =>
  sum(soleSupplyOf.map((exit) => nominations[exit] ?? 0));

/** The capacity the model uses: unknown is no limit; below today's known flow, the known flow (A-conflict). */
export const effectiveCapacity = (capacity: number | null, used: number): number =>
  capacity === null ? Infinity : Math.max(capacity, used);

/** Nominations by exit from simulator_params.json's snapshot. */
export const snapshotNominations = (params: SimulatorParamsFile): Nominations =>
  Object.fromEntries(params.exits.map((exit) => [exit.id, exit.nomination_mcmd]));

export class Network {
  readonly nodes: Map<string, SimNode>;
  readonly edges: Map<string, SimEdge>;
  readonly assets: Map<string, SimAsset>;
  private readonly pipelineNames: Map<string, string>;

  constructor(readonly params: SimulatorParamsFile, readonly nominations: Nominations) {
    this.nodes = new Map(params.nodes.map((n) => [n.id, n]));
    this.edges = new Map(params.edges.map((e) => [e.id, e]));
    this.assets = new Map(params.assets.map((a) => [a.id, a]));
    this.pipelineNames = new Map(params.assets.filter((a) => a.kind === 'pipeline').map((a) => [a.id, a.name]));
  }

  edgeLabel(edge: SimEdge): string {
    const ends = `${this.nodes.get(edge.from_node)?.name ?? edge.from_node} to ${this.nodes.get(edge.to_node)?.name ?? edge.to_node}`;
    if (edge.kind !== 'pipeline') return ends;
    return `${this.pipelineNames.get(edge.asset_id ?? '') ?? edge.asset_id} (${ends})`;
  }

  /** The default cut: a landing point's nomination; otherwise the sourced capacity, or more if more flows (A-cut). */
  defaultCut(asset: SimAsset): number | null {
    if (asset.kind === 'landing_point') return this.nominations[asset.id] ?? 0;
    if (asset.capacity_mcmd === null) return null;
    return Math.max(asset.capacity_mcmd, knownUse(asset.sole_supply_of, this.nominations));
  }

  /**
   * A-split: the landing points only this asset supplies lose first (in proportion to today's nominations if the cut
   * is smaller than what they receive); the rest of the cut is shared by the other landing points it reaches, in
   * proportion to their nominations. Nobody loses more than it receives; what is left over is not flowing today.
   */
  allocateCut(asset: SimAsset, volume: number): {lost: Map<string, number>; notFlowing: number} {
    const lost = new Map<string, number>();
    const sole = asset.kind === 'landing_point' ? [asset.id] : asset.sole_supply_of;
    const others = asset.kind === 'landing_point' ? [] : asset.reaches.filter((x) => !sole.includes(x));
    const share = (exits: string[], amount: number): number => {
      const total = knownUse(exits, this.nominations);
      if (total <= EPSILON || amount <= EPSILON) return amount;
      const taken = Math.min(amount, total);
      for (const exit of exits) lost.set(exit, (lost.get(exit) ?? 0) + (taken * (this.nominations[exit] ?? 0)) / total);
      return amount - taken;
    };
    const rest = share(sole, volume);
    const notFlowing = share(others, rest);
    return {lost, notFlowing: Math.max(notFlowing, 0)};
  }

  /**
   * The graph as flow arcs, with each node split in two (in -> out, its capacity) and every capacity what is left of
   * its effective capacity after the known flows, given the losses. Removed nodes and edges (the cut asset) are left
   * out. Exits drain into "T".
   */
  private arcs(lost: Map<string, number>, removedNodes: Set<string>, removedEdges: Set<string>): Arc[] {
    const after = (exits: string[]): number =>
      sum(exits.map((x) => Math.max((this.nominations[x] ?? 0) - (lost.get(x) ?? 0), 0)));
    const residual = (capacity: number | null, soleSupplyOf: string[]): number =>
      Math.max(effectiveCapacity(capacity, knownUse(soleSupplyOf, this.nominations)) - after(soleSupplyOf), 0);
    const arcs: Arc[] = [];
    for (const node of this.params.nodes) {
      if (removedNodes.has(node.id)) continue;
      arcs.push({from: `${node.id}#in`, to: `${node.id}#out`, capacity: residual(node.capacity_mcmd, node.sole_supply_of), tag: `node:${node.id}`});
    }
    for (const edge of this.params.edges) {
      if (removedEdges.has(edge.id) || removedNodes.has(edge.from_node) || removedNodes.has(edge.to_node)) continue;
      arcs.push({from: `${edge.from_node}#out`, to: `${edge.to_node}#in`, capacity: residual(edge.capacity_mcmd, edge.sole_supply_of), tag: edge.id});
    }
    for (const exit of this.params.exits) {
      if (!removedNodes.has(exit.id)) arcs.push({from: `${exit.id}#out`, to: 'T', capacity: Infinity, tag: `exit:${exit.id}`});
    }
    return arcs;
  }

  /** Nodes from which gas can reach any of `targets` (the targets included), avoiding the removed edges. */
  upstreamOf(targets: string[], removedEdges: Set<string>): string[] {
    const found = new Set(targets);
    const queue = [...targets];
    while (queue.length) {
      const node = queue.shift()!;
      for (const edge of this.params.edges) {
        if (edge.to_node === node && !removedEdges.has(edge.id) && !found.has(edge.from_node)) {
          found.add(edge.from_node);
          queue.push(edge.from_node);
        }
      }
    }
    return [...found];
  }

  /** Where the cut asset's gas came from: the nodes upstream of where it enters the asset. */
  private rerouteSources(asset: SimAsset): string[] {
    const removedEdges = new Set(asset.edges);
    if (asset.kind === 'pipeline') {
      const sections = asset.edges.map((id) => this.edges.get(id)!);
      const ends = new Set(sections.map((e) => e.to_node));
      const entries = [...new Set(sections.filter((e) => !ends.has(e.from_node)).map((e) => e.from_node))];
      return this.upstreamOf(entries, removedEdges);
    }
    // A hub or landing point: everything upstream of it, not the asset itself.
    return this.upstreamOf(asset.nodes, removedEdges).filter((n) => !asset.nodes.includes(n));
  }

  private readFlow(result: ReturnType<typeof maxFlow>, arcs: Arc[]) {
    const edgeFlows = new Map<string, number>();
    const unconstrained: Bottleneck[] = [];
    for (const arc of arcs) {
      const flow = result.byTag.get(arc.tag) ?? 0;
      if (flow <= EPSILON) continue;
      if (this.edges.has(arc.tag)) {
        edgeFlows.set(arc.tag, flow);
        const edge = this.edges.get(arc.tag)!;
        if (edge.kind === 'pipeline' && edge.capacity_mcmd === null) unconstrained.push({id: edge.id, label: this.edgeLabel(edge)});
      } else if (arc.tag.startsWith('node:')) {
        const node = this.nodes.get(arc.tag.slice(5))!;
        if (node.kind !== 'junction' && node.capacity_mcmd === null) unconstrained.push({id: node.id, label: node.name});
      }
    }
    const bottlenecks: Bottleneck[] = result.cut
      .filter((tag) => tag !== 'source' && !tag.startsWith('exit:'))
      .map((tag) => {
        if (tag.startsWith('node:')) {
          const node = this.nodes.get(tag.slice(5))!;
          return {id: node.id, label: node.kind === 'landing_point' ? `${node.name} (landing point full)` : node.name};
        }
        const edge = this.edges.get(tag)!;
        return {id: edge.id, label: this.edgeLabel(edge)};
      });
    return {edgeFlows, unconstrained, bottlenecks};
  }

  /** Capacities raised to today's nominations among the asset's own parts and the elements extra gas used. */
  private conflictsFor(asset: SimAsset, edgeFlows: Map<string, number>, nodeIds: Iterable<string>): CapacityConflict[] {
    const out: CapacityConflict[] = [];
    const check = (id: string, label: string, capacity: number | null, sole: string[]) => {
      const nominated = knownUse(sole, this.nominations);
      if (capacity !== null && nominated > capacity + EPSILON && !out.some((c) => c.id === id)) {
        out.push({id, label, published: capacity, nominated});
      }
    };
    const own = asset.capacity_mcmd !== null && asset.kind !== 'landing_point';
    if (own) check(asset.id, asset.name, asset.capacity_mcmd, asset.sole_supply_of);
    // The asset's own sections say the same as the asset when it has a conflict: listed once.
    const ownEdges = own && out.length ? [] : asset.edges;
    for (const id of [...ownEdges, ...edgeFlows.keys()]) {
      const edge = this.edges.get(id)!;
      check(edge.id, this.edgeLabel(edge), edge.capacity_mcmd, edge.sole_supply_of);
    }
    for (const id of [...asset.nodes, ...nodeIds]) {
      const node = this.nodes.get(id);
      if (node) check(node.id, node.name, node.capacity_mcmd, node.sole_supply_of);
    }
    return out;
  }

  private exitsFrom(lost: Map<string, number>, added: Map<string, number>): ExitEffect[] {
    return this.params.exits.map((exit) => {
      const before = this.nominations[exit.id] ?? 0;
      const l = lost.get(exit.id) ?? 0;
      const a = added.get(exit.id) ?? 0;
      return {id: exit.id, name: exit.name, eu: exit.eu, before, lost: l, added: a, after: before - l + a};
    });
  }

  /** A cut of `volume` mcm/d at the asset: losses (A-split), then rerouting round it (A-reroute, A-spare). */
  cut(asset: SimAsset, volume: number): PhysicalResult {
    if (!(volume > 0)) throw new Error(`a cut needs a volume above 0, got ${volume}`);
    const {lost, notFlowing} = this.allocateCut(asset, volume);
    const totalLost = sum(lost.values());
    // A field, plant or group cut loses its gas: nothing upstream can go round it, and nobody produces more (A-reroute).
    const canReroute = asset.kind === 'pipeline' || asset.kind === 'hub' || asset.kind === 'landing_point';
    let edgeFlows = new Map<string, number>();
    let bottlenecks: Bottleneck[] = [];
    let unconstrained: Bottleneck[] = [];
    const added = new Map<string, number>();
    if (canReroute && totalLost > EPSILON) {
      const removedNodes = new Set(asset.nodes);
      const removedEdges = new Set(asset.edges);
      const arcs = this.arcs(lost, removedNodes, removedEdges);
      arcs.push({from: 'S0', to: 'S', capacity: totalLost, tag: 'source'});
      for (const node of this.rerouteSources(asset)) arcs.push({from: 'S', to: `${node}#out`, capacity: Infinity, tag: `from:${node}`});
      const result = maxFlow(arcs, 'S0', 'T');
      ({edgeFlows, bottlenecks, unconstrained} = this.readFlow(result, arcs));
      for (const exit of this.params.exits) {
        const flow = result.byTag.get(`exit:${exit.id}`) ?? 0;
        if (flow > EPSILON) added.set(exit.id, flow);
      }
      if (result.value >= totalLost - EPSILON) bottlenecks = [];
    }
    const exits = this.exitsFrom(lost, added);
    const rerouted = sum(added.values());
    const usedNodes = [...edgeFlows.keys()].flatMap((id) => [this.edges.get(id)!.from_node, this.edges.get(id)!.to_node]);
    return {
      mode: 'cut', assetId: asset.id, volume, notFlowing, lost: totalLost, rerouted,
      netLoss: totalLost - rerouted, exported: 0, blocked: 0, exits, edgeFlows, bottlenecks, unconstrained,
      conflicts: this.conflictsFor(asset, edgeFlows, usedNodes),
    };
  }

  /**
   * Extra `volume` mcm/d from a field, plant or group, out through whatever spare capacity its routes have (A-uprate).
   * The asset's own output today is not published, so its own capacity is not applied: only the lines downstream.
   */
  uprate(asset: SimAsset, volume: number): PhysicalResult {
    if (!asset.can_uprate) throw new Error(`${asset.id} cannot be uprated`);
    if (!(volume > 0)) throw new Error(`an uprate needs a volume above 0, got ${volume}`);
    const arcs = this.arcs(new Map(), new Set(), new Set());
    arcs.push({from: 'S0', to: `${asset.id}#out`, capacity: volume, tag: 'source'});
    const result = maxFlow(arcs, 'S0', 'T');
    const {edgeFlows, bottlenecks, unconstrained} = this.readFlow(result, arcs);
    const added = new Map<string, number>();
    for (const exit of this.params.exits) {
      const flow = result.byTag.get(`exit:${exit.id}`) ?? 0;
      if (flow > EPSILON) added.set(exit.id, flow);
    }
    const exported = sum(added.values());
    const blocked = Math.max(volume - exported, 0);
    const exits = this.exitsFrom(new Map(), added);
    const usedNodes = [...edgeFlows.keys()].flatMap((id) => [this.edges.get(id)!.from_node, this.edges.get(id)!.to_node]);
    return {
      mode: 'uprate', assetId: asset.id, volume, notFlowing: 0, lost: 0, rerouted: 0, netLoss: -exported, exported,
      blocked, exits, edgeFlows, bottlenecks: blocked > EPSILON ? bottlenecks : [], unconstrained,
      conflicts: this.conflictsFor(asset, edgeFlows, usedNodes),
    };
  }
}
