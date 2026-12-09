import {describe, expect, it} from 'vitest';
import {anchorsById, featureAnchor} from './anchors';
import type {NetworkFeature, Position} from '../types/contracts';
import {network} from '../test/fixtures';
import {realNetwork, realOutages} from '../test/realData';

const feature = (id: string, geometry: NetworkFeature['geometry'], members: string[] | null = null): NetworkFeature => ({
  type: 'Feature',
  geometry,
  properties: {
    id,
    type: geometry ? 'field' : 'group',
    name: id,
    country: null,
    geometry_quality: geometry ? 'sodir' : 'none',
    source: 'test',
    source_url: 'test',
    members,
    part_of: null,
    gassled: null,
    status: null,
    direction: null,
    tier: null,
  },
});
const square = (lon: number, lat: number, size: number): Position[][] => [
  [[lon, lat], [lon + size, lat], [lon + size, lat + size], [lon, lat + size], [lon, lat]],
];
const anchorOf = (f: NetworkFeature, others: NetworkFeature[] = []) =>
  featureAnchor(f, new Map([...others, f].map((x) => [x.properties.id, x])));

describe('featureAnchor', () => {
  it('puts a point feature on the point itself', () => {
    expect(anchorsById(network).get('kaarstoe')).toEqual([5.3, 59.3]);
  });

  it('puts a polygon on its centroid', () => {
    const [lon, lat] = anchorOf(feature('f', {type: 'Polygon', coordinates: square(2, 60, 0.1)}))!;
    expect(lon).toBeCloseTo(2.05, 6);
    expect(lat).toBeCloseTo(60.05, 6);
  });

  it('puts a multipolygon on the centroid of its LARGEST part, not between the parts', () => {
    const multi = feature('f', {type: 'MultiPolygon', coordinates: [square(2, 60, 0.1), square(4, 61, 0.5), square(6, 62, 0.2)]});
    const [lon, lat] = anchorOf(multi)!;
    expect(lon).toBeCloseTo(4.25, 6);
    expect(lat).toBeCloseTo(61.25, 2);
  });

  it('puts a line on the vertex nearest the middle of its longest part', () => {
    const line = feature('p', {
      type: 'MultiLineString',
      coordinates: [
        [[0, 50], [0, 50.1]],
        [[1, 60], [1, 60.5], [1, 61.9], [1, 63], [1, 64]],
      ],
    });
    // The long part runs 60 -> 64: its middle is at 62, and the vertex nearest to it is [1, 61.9].
    expect(anchorOf(line)).toEqual([1, 61.9]);
    expect(anchorOf(feature('q', {type: 'LineString', coordinates: [[0, 0], [0, 1], [0, 2]]}))).toEqual([0, 1]);
  });

  it('puts a group on the mean of its members, groups of groups included, and skips unknown members', () => {
    const a = feature('a', {type: 'Point', coordinates: [2, 58]});
    const b = feature('b', {type: 'Point', coordinates: [4, 60]});
    const inner = feature('inner', null, ['a', 'b', 'not-in-the-network']);
    const outer = feature('outer', null, ['inner', 'c']);
    const c = feature('c', {type: 'Point', coordinates: [9, 62]});
    expect(anchorOf(inner, [a, b])).toEqual([3, 59]);
    expect(anchorOf(outer, [a, b, c, inner])).toEqual([6, 60.5]);
  });

  it('gives no anchor to a group whose members have none, and stops at a group that contains itself', () => {
    expect(anchorOf(feature('empty', null, ['nothing']))).toBeNull();
    const loop = feature('loop', null, ['loop']);
    expect(anchorOf(loop)).toBeNull();
  });

  it('anchors the fixture group (Gassled area D) on its one member, Statpipe', () => {
    expect(anchorsById(network).get('gassled-area-d')).toEqual(anchorsById(network).get('statpipe'));
  });
});

describe('anchors on the real data', () => {
  const anchors = anchorsById(realNetwork());
  const ids = [...new Set(realOutages().records.map((o) => o.topology_id))].sort();

  it('gives EVERY topology_id in outages.json an anchor on the map', () => {
    expect(ids.length).toBeGreaterThan(0);
    expect(ids.filter((id) => !anchors.has(id))).toEqual([]);
  });

  it('places every outage anchor in the network area (North Sea to the Barents Sea, UK to the Baltic)', () => {
    for (const id of ids) {
      const [lon, lat] = anchors.get(id)!;
      expect(lon, id).toBeGreaterThan(-5);
      expect(lon, id).toBeLessThan(30);
      expect(lat, id).toBeGreaterThan(50);
      expect(lat, id).toBeLessThan(72);
    }
  });
});
