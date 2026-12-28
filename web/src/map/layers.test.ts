import {describe, expect, it} from 'vitest';
import {PathStyleExtension} from '@deck.gl/extensions';
import {
  buildLayers,
  chevronLayer,
  coastlinePaths,
  particleLayer,
  pulseLayer,
  ringFillColor,
  ringLineWidth,
  ringLayer,
  ringLineColor,
  trunkOf,
  facilityLabels,
  fieldFillColor,
  joinLandingPoints,
  landingPointLabel,
  landingPointRadius,
  pipelineColor,
  pipelineDash,
  pipelineWidth,
  prepareMapData,
  splitNetwork,
} from './layers';
import {COLORS, FACILITY_LABELS, GLOBE_DOT_SCALE, LABEL_LEFT, RADII, RINGS, SCHEMATIC_DASH, SOLID, WIDTHS} from './style';
import {buildRings} from './outages';
import {NOW, flows, land, network, nominations, outages} from '../test/fixtures';
import {realNetwork} from '../test/realData';

const ids = (features: {properties: {id: string}}[]) => features.map((f) => f.properties.id);
const byId = (id: string) => network.features.find((f) => f.properties.id === id)!.properties;
const mapData = prepareMapData({land50m: land, land10mNorthSea: land, borders: land, network, flows, nominations});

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
      'ocean', 'land-0', 'land-1', 'coastline', 'borders', 'country-labels', 'fields', 'pipelines', 'facilities', 'landing-points', 'facility-labels',
      'landing-labels',
    ]);
    // Particles go just above the pipelines, outage rings above the landing-point dots and under their labels.
    const {rings} = buildRings(outages.records, NOW, mapData.anchors, mapData.names, false);
    const withOverlays = buildLayers(mapData, true, {
      particles: mapData.tripSets.map((set) => particleLayer(set, 0)),
      rings: [ringLayer(rings), pulseLayer(rings, 0.5)],
    });
    expect(withOverlays.map((l) => l.id)).toEqual([
      // FLAGS is the only line into St Fergus in the fixture, so St Fergus's nomination sets its particle density.
      'ocean', 'land-0', 'land-1', 'coastline', 'borders', 'country-labels', 'fields', 'pipelines', 'particles-uniform', 'particles-st-fergus',
      'facilities', 'landing-points', 'outage-rings', 'outage-pulse', 'facility-labels', 'landing-labels',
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
    expect(find(false, 'facility-labels').props.visible).toBe(false);
    expect(find(true, 'facility-labels').props.visible).toBe(true);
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

describe('pipeline style (the hierarchy)', () => {
  it('draws trunks bright and about twice as wide, feeders thin and faint', () => {
    expect(pipelineColor(byId('statpipe'))).toEqual(COLORS.pipelineTrunk);
    expect(pipelineColor(byId('flags'))).toEqual(COLORS.pipelineFeeder);
    expect(COLORS.pipelineFeeder[3]).toBeLessThan(COLORS.pipelineTrunk[3] / 2);
    expect(pipelineWidth(byId('statpipe'))).toBe(WIDTHS.pipelineTrunk);
    expect(pipelineWidth(byId('flags'))).toBe(WIDTHS.pipelineFeeder);
    expect(WIDTHS.pipelineTrunk / WIDTHS.pipelineFeeder).toBeGreaterThanOrEqual(1.8);
    expect(WIDTHS.pipelineTrunk / WIDTHS.pipelineFeeder).toBeLessThanOrEqual(2.5);
  });

  it('draws a line without a tier as a feeder: quiet, never promoted', () => {
    expect(pipelineColor({...byId('statpipe'), tier: null})).toEqual(COLORS.pipelineFeeder);
  });

  it('gives every pipeline of the real network a tier', () => {
    const pipelines = realNetwork().features.filter((f) => f.properties.type === 'pipeline');
    expect(pipelines.every((f) => f.properties.tier === 'trunk' || f.properties.tier === 'feeder')).toBe(true);
    const tier = (id: string) => pipelines.find((f) => f.properties.id === id)!.properties.tier;
    expect([tier('europipe-ii'), tier('polarled'), tier('langeled-north'), tier('troll-gassror')]).toEqual(['trunk', 'trunk', 'trunk', 'feeder']);
  });

  it('dashes schematic lines and only those', () => {
    expect(pipelineDash(byId('flags'))).toEqual(SCHEMATIC_DASH);
    expect(pipelineDash(byId('statpipe'))).toEqual(SOLID);
  });
});

describe('outage rings', () => {
  const {rings} = buildRings(outages.records, NOW, mapData.anchors, mapData.names, true);
  const ring = (id: string, dismissed = false) => rings.find((r) => r.topologyId === id && r.dismissed === dismissed)!;

  it('draws unplanned bright, planned dim and dismissed faint, in one warning hue', () => {
    expect(ringLineColor(ring('troll'))).toEqual(COLORS.ringUnplanned); // one of its two outages is unplanned
    expect(ringLineColor(ring('kaarstoe'))).toEqual(COLORS.ringPlanned);
    expect(ringLineColor(ring('statpipe', true))).toEqual(COLORS.ringDismissed);
    expect(COLORS.ringDismissed[3]).toBeLessThan(COLORS.ringPlanned[3]);
    expect(ringFillColor(ring('statpipe', true))[3]).toBeLessThan(ringFillColor(ring('kaarstoe'))[3]);
  });

  it('draws unplanned rings thicker too, so the type shows without colour', () => {
    expect(ringLineWidth(ring('troll'))).toBe(RINGS.unplannedLineWidth);
    expect(ringLineWidth(ring('kaarstoe'))).toBe(RINGS.lineWidth);
    expect(ringLineWidth(ring('statpipe', true))).toBe(RINGS.lineWidth);
    expect(RINGS.unplannedLineWidth).toBeGreaterThanOrEqual(2 * RINGS.lineWidth);
    expect(ringLayer(rings).props.getLineWidth).toBe(ringLineWidth);
  });

  it('pulses by growing and fading the whole layer, not by changing its data', () => {
    const start = pulseLayer(rings, 0);
    const middle = pulseLayer(rings, 0.5);
    expect(middle.props.data).toBe(start.props.data);
    expect(middle.props.radiusScale).toBeCloseTo(1 + RINGS.pulseGrowth / 2);
    expect(middle.props.opacity).toBeLessThan(start.props.opacity);
  });
});

describe('particles in the map data', () => {
  it('moves only currentTime between frames: the trips stay the same array', () => {
    const [set] = mapData.tripSets;
    const first = particleLayer(set!, 0);
    const later = particleLayer(set!, 1);
    expect(later.props.data).toBe(first.props.data);
    expect(later.props.currentTime).not.toBe(first.props.currentTime);
  });

  it('hands deck.gl its paths ready made, one [time, fade] per vertex (a path it cuts itself loses its times)', () => {
    const layer = particleLayer(mapData.tripSets[0]!, 0);
    const props = layer.props as unknown as {_pathType: string; getPath: (t: unknown) => number[]; getTimestamps: (t: unknown) => number[][]};
    expect(props._pathType).toBe('open');
    for (const trip of mapData.tripSets[0]!.trips) expect(props.getPath(trip).length / 3).toBe(props.getTimestamps(trip).length);
  });

  it('gives trunks a glow and feeders none', () => {
    const {tripSets} = prepareMapData({land50m: land, land10mNorthSea: land, borders: land, network: realNetwork(), flows, nominations});
    const share = (id: string) => particleLayer(tripSets.find((s) => s.id === id)!, 0).props.coreShare;
    expect(share('particles-uniform')).toBeLessThan(1);
    expect(share('particles-feeder')).toBe(1);
  });

  it('draws still chevrons in place of particles under reduced motion', () => {
    expect(mapData.chevrons.length).toBeGreaterThan(0);
    expect(chevronLayer(mapData.chevrons).props.data).toBe(mapData.chevrons);
  });

  it('knows no final trunk in the fixture network (its landing points have no line ending at them)', () => {
    expect(trunkOf(mapData, byId('statpipe'))).toBeUndefined();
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
  const points = joinLandingPoints(splitNetwork(network).landingPoints, nominations, flows);
  const point = (id: string) => points.find((p) => p.id === id)!;

  it("sizes and labels the dot with today's nomination, and keeps the latest measured flow beside it", () => {
    expect(point('dornum')).toMatchObject({
      todayMcmd: 70.1,
      todayGasDay: '2026-12-09',
      measuredMcmd: 67.4,
      measuredStatus: 'Provisional',
      measuredGasDay: '2026-12-07',
      inNorwayTotal: true,
    });
    expect(landingPointLabel(point('dornum'))).toBe('Dornum  70.1 mcm/d');
  });

  it('keeps a null measured flow as no data, never zero, and carries both notes', () => {
    expect(point('st-fergus')).toMatchObject({todayMcmd: 3.8, measuredMcmd: null, inNorwayTotal: false});
    expect(point('st-fergus')).toMatchObject({todayNote: 'Vesterled only.', measuredNote: 'Includes UK-sector gas.'});
    expect(landingPointLabel(point('st-fergus'))).toBe('St. Fergus  3.8 mcm/d');
  });

  it('shows a point missing from a file as no data for that file', () => {
    expect(point('easington')).toMatchObject({todayMcmd: 40, measuredMcmd: null, measuredStatus: null, inNorwayTotal: true});
    const none = joinLandingPoints(splitNetwork(network).landingPoints, {...nominations, exits: []}, flows);
    expect(none.find((p) => p.id === 'dornum')).toMatchObject({todayMcmd: null, measuredMcmd: 67.4});
    expect(landingPointLabel(none.find((p) => p.id === 'dornum')!)).toBe('Dornum  no data');
  });
});

describe('labels', () => {
  it('labels exactly the six plants and hubs of the design, and no field', () => {
    expect(FACILITY_LABELS.map((l) => l.text)).toEqual([
      'Kollsnes', 'Kårstø', 'Nyhamna', 'Sleipner', 'Draupner', 'Melkøya (Hammerfest LNG)',
    ]);
    const ids = new Set(FACILITY_LABELS.map((l) => l.id));
    expect(realNetwork().features.some((f) => f.properties.type === 'field' && ids.has(f.properties.id))).toBe(false);
  });

  it('places every label on a feature of the real network (one label for Draupner S and E)', () => {
    const placed = facilityLabels(splitNetwork(realNetwork()).facilities);
    expect(placed.map((l) => l.id)).toEqual(FACILITY_LABELS.map((l) => l.id));
    expect(placed.filter((l) => l.text === 'Draupner')).toHaveLength(1);
  });

  it("puts St Fergus's label left of its dot, clear of Sleipner and Draupner", () => {
    expect([...LABEL_LEFT]).toEqual(['st-fergus']);
    type LabelProps = {getTextAnchor: (p: unknown) => string; getPixelOffset: (p: unknown) => [number, number]};
    const labels = buildLayers(mapData, true).find((l) => l.id === 'landing-labels')!.props as unknown as LabelProps;
    const stFergus = mapData.landingPoints.find((p) => p.id === 'st-fergus')!;
    const dornum = mapData.landingPoints.find((p) => p.id === 'dornum')!;
    expect([labels.getTextAnchor(stFergus), labels.getTextAnchor(dornum)]).toEqual(['end', 'start']);
    expect(labels.getPixelOffset(stFergus)[0]).toBeLessThan(0);
  });

  it('puts Sleipner and Draupner, 38 km apart, on opposite sides', () => {
    const side = (id: string) => FACILITY_LABELS.find((l) => l.id === id)!.side;
    expect([side('sleipner-a'), side('draupner-s')]).toEqual(['left', 'right']);
  });

  it('places only the labels whose feature exists in the fixture (Kårstø, Draupner)', () => {
    expect(mapData.facilityLabels.map((l) => l.id)).toEqual(['kaarstoe', 'draupner-s']);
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
