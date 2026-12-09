import {describe, expect, it} from 'vitest';
import {PathStyleExtension} from '@deck.gl/extensions';
import {
  buildLayers,
  coastlinePaths,
  fieldFillColor,
  joinLandingPoints,
  landingPointLabel,
  landingPointRadius,
  pipelineColor,
  pipelineDash,
  prepareMapData,
  splitNetwork,
} from './layers';
import {COLORS, GLOBE_DOT_SCALE, RADII, SCHEMATIC_DASH, SOLID} from './style';
import {flows, land, network} from '../test/fixtures';

const ids = (features: {properties: {id: string}}[]) => features.map((f) => f.properties.id);
const byId = (id: string) => network.features.find((f) => f.properties.id === id)!.properties;
const mapData = prepareMapData({land50m: land, land10mNorthSea: land, network, flows});

describe('splitNetwork', () => {
  it('sends each feature type to its own layer group, and draws no group', () => {
    const parts = splitNetwork(network);
    expect(ids(parts.fields)).toEqual(['troll', 'heimdal']);
    expect(ids(parts.pipelines)).toEqual(['statpipe', 'flags']);
    expect(ids(parts.facilities)).toEqual(['kaarstoe', 'draupner-s']);
    expect(ids(parts.landingPoints)).toEqual(['dornum', 'st-fergus', 'easington']);
    expect(ids(parts.groups)).toEqual(['gassled-area-d']);
  });
});

describe('buildLayers', () => {
  it('stacks the layers bottom to top, each with its own features', () => {
    const layers = buildLayers(mapData, true);
    expect(layers.map((l) => l.id)).toEqual([
      'ocean', 'land-0', 'land-1', 'coastline', 'fields', 'pipelines', 'facilities', 'landing-points', 'landing-labels',
    ]);
    const data = (id: string) => layers.find((l) => l.id === id)!.props.data as {properties?: {id: string}; id?: string}[];
    expect(data('fields').map((f) => f.properties!.id)).toEqual(['troll', 'heimdal']);
    expect(data('pipelines').map((f) => f.properties!.id)).toEqual(['statpipe', 'flags']);
    expect(data('landing-points').map((p) => p.id)).toEqual(['dornum', 'st-fergus', 'easington']);
  });

  it('gives the layers the same data arrays on every rebuild (so deck.gl does not re-upload them)', () => {
    const first = buildLayers(mapData, false);
    const second = buildLayers(mapData, true);
    for (const [i, layer] of first.entries()) expect(second[i]!.props.data).toBe(layer.props.data);
  });

  it('hides the labels and halves the dots on the whole globe', () => {
    const find = (zoomedIn: boolean, id: string) => buildLayers(mapData, zoomedIn).find((l) => l.id === id)!;
    expect(find(false, 'landing-labels').props.visible).toBe(false);
    expect(find(true, 'landing-labels').props.visible).toBe(true);
    expect(find(false, 'landing-points').props).toMatchObject({radiusScale: GLOBE_DOT_SCALE});
    expect(find(true, 'landing-points').props).toMatchObject({radiusScale: 1});
  });

  it('turns on dashing for the pipeline layer', () => {
    const pipelines = buildLayers(mapData, true).find((l) => l.id === 'pipelines')!;
    const extension = pipelines.props.extensions[0];
    expect(extension).toBeInstanceOf(PathStyleExtension);
    expect(extension!.opts).toMatchObject({dash: true});
  });
});

describe('pipeline style', () => {
  it('draws routes outside Gassled dimmer', () => {
    expect(pipelineColor(byId('statpipe'))).toEqual(COLORS.pipeline);
    expect(pipelineColor(byId('flags'))).toEqual(COLORS.pipelineOutsideGassled);
    expect(COLORS.pipelineOutsideGassled[3]).toBeLessThan(COLORS.pipeline[3]);
  });

  it('dashes schematic lines and only those', () => {
    expect(pipelineDash(byId('flags'))).toEqual(SCHEMATIC_DASH);
    expect(pipelineDash(byId('statpipe'))).toEqual(SOLID);
  });
});

describe('field style', () => {
  it('draws shut-down fields dimmer', () => {
    expect(fieldFillColor(byId('heimdal'))[3]).toBeLessThan(fieldFillColor(byId('troll'))[3]);
  });
});

describe('landingPointRadius', () => {
  it('grows with the square root of the flow, so area is proportional to flow', () => {
    expect(landingPointRadius(64)).toBeGreaterThan(landingPointRadius(16));
    expect(landingPointRadius(64)).toBeCloseTo(2 * landingPointRadius(16)); // 4x the flow, 2x the radius
  });

  it('keeps small flows visible with a floor', () => {
    expect(landingPointRadius(1)).toBe(RADII.landingPointMin);
    expect(landingPointRadius(0)).toBe(RADII.landingPointMin);
  });

  it('gives a point with no data the no-data radius, not a zero-size dot', () => {
    expect(landingPointRadius(null)).toBe(RADII.landingPointNoData);
  });
});

describe('joinLandingPoints', () => {
  const points = joinLandingPoints(splitNetwork(network).landingPoints, flows);
  const point = (id: string) => points.find((p) => p.id === id)!;

  it('attaches the flow of the latest gas day', () => {
    expect(point('dornum')).toMatchObject({flowMcmd: 67.4, status: 'Provisional', inNorwayTotal: true, gasDay: '2026-12-07'});
    expect(landingPointLabel(point('dornum'))).toBe('Dornum  67.4 mcm/d');
  });

  it('keeps a null flow as no data, never zero', () => {
    expect(point('st-fergus')).toMatchObject({flowMcmd: null, inNorwayTotal: false, note: 'Includes UK-sector gas.'});
    expect(landingPointLabel(point('st-fergus'))).toBe('St. Fergus  no data');
  });

  it('shows a point missing from flows.json as no data', () => {
    expect(point('easington')).toMatchObject({flowMcmd: null, status: null, inNorwayTotal: false});
  });
});

describe('coastlinePaths', () => {
  it('traces the land outline but skips the edge along a cut line', () => {
    const paths = coastlinePaths(land);
    // The square's ring is [28,60] -> [30,60] -> [30,61] -> [28,61] -> [28,60]; the edge [30,60]-[30,61] is the cut.
    expect(paths).toEqual([
      [[28, 60], [30, 60]],
      [[30, 61], [28, 61], [28, 60]],
      [[5, 60], [5.1, 60], [5.1, 60.1], [5, 60]],
    ]);
  });
});
