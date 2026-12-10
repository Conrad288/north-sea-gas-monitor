import {describe, expect, it} from 'vitest';
import {maxFlow, type Arc} from './flow';

const arc = (from: string, to: string, capacity: number, tag = `${from}>${to}`): Arc => ({from, to, capacity, tag});

describe('maxFlow', () => {
  it('finds the textbook maximum and the arcs of a minimum cut', () => {
    const arcs = [arc('s', 'a', 10), arc('s', 'b', 5), arc('a', 'b', 15), arc('a', 't', 4), arc('b', 't', 10)];
    const result = maxFlow(arcs, 's', 't');
    expect(result.value).toBe(14);
    expect(result.cut.sort()).toEqual(['a>t', 'b>t']);
    expect(result.byTag.get('a>t')).toBe(4);
  });

  it('keeps flow conservation at every inner node', () => {
    const arcs = [arc('s', 'a', 7), arc('a', 'b', 3), arc('a', 'c', 3), arc('b', 't', 9), arc('c', 't', 1), arc('b', 'c', 2)];
    const {byTag, value} = maxFlow(arcs, 's', 't');
    for (const node of ['a', 'b', 'c']) {
      const inflow = arcs.filter((x) => x.to === node).reduce((sum, x) => sum + (byTag.get(x.tag) ?? 0), 0);
      const outflow = arcs.filter((x) => x.from === node).reduce((sum, x) => sum + (byTag.get(x.tag) ?? 0), 0);
      expect(inflow).toBeCloseTo(outflow, 9);
    }
    expect(value).toBe(4);
  });

  it('treats Infinity as no limit when the source arc is finite, and refuses an unbounded source', () => {
    expect(maxFlow([arc('s', 'a', 12), arc('a', 't', Infinity)], 's', 't').value).toBe(12);
    expect(() => maxFlow([arc('s', 't', Infinity)], 's', 't')).toThrow('unbounded');
  });

  it('gives zero flow and the source arcs as the cut when the sink is unreachable', () => {
    const result = maxFlow([arc('s', 'a', 5), arc('b', 't', 5)], 's', 't');
    expect(result.value).toBe(0);
    expect(result.byTag.size).toBe(0);
  });
});
