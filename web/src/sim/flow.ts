// Maximum flow on a small directed graph (Edmonds-Karp: shortest augmenting paths, breadth first). The simulator's
// graph has about 50 nodes, so clarity beats speed. Pure, tested in flow.test.ts.
//
// Capacities may be Infinity (an unknown capacity is not a limit, assumption A-capacity); a finite source arc keeps
// every flow finite. Arcs are visited in the order they were added, so the same graph always gives the same flow.

export interface Arc {
  from: string;
  to: string;
  capacity: number;
  /** What the arc stands for, for reading the result: an edge id, "node:<id>", "exit:<id>" or "source". */
  tag: string;
}

export interface FlowResult {
  value: number;
  /** Flow on each arc, by tag (arcs that share a tag are added). */
  byTag: Map<string, number>;
  /** Arcs filled to capacity on the source side of a minimum cut: what stops more gas getting through. */
  cut: string[];
}

interface Edge {
  to: number;
  capacity: number;
  flow: number;
  reverse: number;
  tag: string | null;
}

/** Flow below this is rounding noise (mcm/d). */
export const EPSILON = 1e-9;

export function maxFlow(arcs: Arc[], source: string, sink: string): FlowResult {
  const index = new Map<string, number>();
  const id = (name: string): number => {
    let i = index.get(name);
    if (i === undefined) {
      i = index.size;
      index.set(name, i);
      adjacency.push([]);
    }
    return i;
  };
  const adjacency: Edge[][] = [];
  const s = id(source);
  const t = id(sink);
  for (const arc of arcs) {
    if (!(arc.capacity >= 0)) throw new Error(`arc ${arc.tag}: capacity ${arc.capacity} is not >= 0`);
    const a = id(arc.from);
    const b = id(arc.to);
    adjacency[a]!.push({to: b, capacity: arc.capacity, flow: 0, reverse: adjacency[b]!.length, tag: arc.tag});
    adjacency[b]!.push({to: a, capacity: 0, flow: 0, reverse: adjacency[a]!.length - 1, tag: null});
  }

  let value = 0;
  for (;;) {
    const previous: ([number, number] | null)[] = adjacency.map(() => null);
    const queue = [s];
    const seen = new Set([s]);
    while (queue.length && !seen.has(t)) {
      const u = queue.shift()!;
      adjacency[u]!.forEach((edge, k) => {
        if (!seen.has(edge.to) && edge.capacity - edge.flow > EPSILON) {
          seen.add(edge.to);
          previous[edge.to] = [u, k];
          queue.push(edge.to);
        }
      });
    }
    if (!seen.has(t)) break;
    let push = Infinity;
    for (let v = t; v !== s; ) {
      const [u, k] = previous[v]!;
      const edge = adjacency[u]![k]!;
      push = Math.min(push, edge.capacity - edge.flow);
      v = u;
    }
    if (!Number.isFinite(push)) throw new Error('unbounded flow: give the source a finite arc');
    for (let v = t; v !== s; ) {
      const [u, k] = previous[v]!;
      const edge = adjacency[u]![k]!;
      edge.flow += push;
      adjacency[v]![edge.reverse]!.flow -= push;
      v = u;
    }
    value += push;
  }

  // The source side of a minimum cut: what the residual graph still reaches from the source.
  const reached = new Set([s]);
  const queue = [s];
  while (queue.length) {
    const u = queue.shift()!;
    for (const edge of adjacency[u]!) {
      if (!reached.has(edge.to) && edge.capacity - edge.flow > EPSILON) {
        reached.add(edge.to);
        queue.push(edge.to);
      }
    }
  }
  const byTag = new Map<string, number>();
  const cut: string[] = [];
  adjacency.forEach((edges, u) => {
    for (const edge of edges) {
      if (edge.tag === null) continue;
      if (edge.flow > EPSILON) byTag.set(edge.tag, (byTag.get(edge.tag) ?? 0) + edge.flow);
      if (reached.has(u) && !reached.has(edge.to) && edge.capacity > EPSILON) cut.push(edge.tag);
    }
  });
  return {value, byTag, cut};
}
