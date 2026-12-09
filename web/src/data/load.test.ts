import {describe, expect, it} from 'vitest';
import {checkBaseGeo, checkFlows, checkMeta, checkNetwork} from './load';
import {copy, flows, land, meta, network} from '../test/fixtures';

describe('checkFlows', () => {
  it('accepts a good file', () => {
    expect(checkFlows(flows)).toEqual([]);
  });

  it('names a missing field', () => {
    const broken = copy(flows) as unknown as Record<string, unknown>;
    delete broken.latest_gas_day;
    expect(checkFlows(broken)).toEqual(['latest_gas_day: missing']);
  });

  it('accepts a null flow (a point outside the total with no value)', () => {
    const file = copy(flows);
    expect(file.points[1]!.flow_mcmd).toBeNull();
    expect(checkFlows(file)).toEqual([]);
  });

  it('rejects a flow that is not a number', () => {
    const broken = copy(flows) as unknown as {points: Record<string, unknown>[]};
    broken.points[0]!.flow_mcmd = '67.4';
    expect(checkFlows(broken)).toEqual(['points[0].flow_mcmd: should be a number (mcm/d) or null, got "67.4"']);
  });

  it('rejects something that is not an object (e.g. an HTML page parsed as a string)', () => {
    expect(checkFlows('<!doctype html>')).toEqual(['is not a JSON object']);
    expect(checkFlows(null)).toEqual(['is not a JSON object']);
  });
});

describe('checkMeta', () => {
  it('accepts a good file', () => {
    expect(checkMeta(meta)).toEqual([]);
  });

  it("requires the network's licence credit", () => {
    const broken = copy(meta);
    delete broken.datasets.network!.credit;
    expect(checkMeta(broken)).toEqual(['datasets.network.credit: missing']);
  });

  it('names a missing dataset', () => {
    const broken = copy(meta);
    delete broken.datasets.flows;
    expect(checkMeta(broken)).toEqual(['datasets.flows: missing']);
  });
});

describe('checkNetwork', () => {
  it('accepts a good file, groups with a null geometry included', () => {
    expect(checkNetwork(network)).toEqual([]);
  });

  it('rejects an unknown feature type', () => {
    const broken = copy(network) as unknown as {features: {properties: Record<string, unknown>}[]};
    broken.features[0]!.properties.type = 'platform';
    const problems = checkNetwork(broken);
    expect(problems).toHaveLength(1);
    expect(problems[0]).toMatch(/^features\[0\] \(troll\)\.type: should be field \| plant/);
  });

  it('rejects a malformed geometry', () => {
    const broken = copy(network) as unknown as {features: {geometry: unknown}[]};
    broken.features[2]!.geometry = {type: 'Line', coordinates: []};
    expect(checkNetwork(broken)[0]).toMatch(/^features\[2\] \(statpipe\)\.geometry: should be null or a GeoJSON/);
  });

  it('lists the first 8 problems and counts the rest', () => {
    const broken = copy(network) as unknown as {features: {properties: Record<string, unknown>}[]};
    for (const feature of broken.features) delete feature.properties.name;
    const problems = checkNetwork(broken);
    expect(problems).toHaveLength(9);
    expect(problems[8]).toBe('... and 2 more');
  });
});

describe('checkBaseGeo', () => {
  it('accepts a land file with cut lines', () => {
    expect(checkBaseGeo(land)).toEqual([]);
  });

  it('rejects malformed cut lines', () => {
    expect(checkBaseGeo({...copy(land), cuts: {lon: ['30'], lat: []}})).toEqual([
      'cuts: should be {lon: [numbers], lat: [numbers]}',
    ]);
  });
});
