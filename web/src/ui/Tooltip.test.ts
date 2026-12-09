import {describe, expect, it} from 'vitest';
import {tooltipContent} from './Tooltip';
import {joinLandingPoints, splitNetwork} from '../map/layers';
import {flows, network} from '../test/fixtures';

const feature = (id: string) => ({kind: 'feature' as const, properties: network.features.find((f) => f.properties.id === id)!.properties});
const landingPoints = joinLandingPoints(splitNetwork(network).landingPoints, flows);
const landingPoint = (id: string) => ({kind: 'landing_point' as const, point: landingPoints.find((p) => p.id === id)!});

describe('tooltipContent', () => {
  it('says a pipeline is outside Gassled and drawn, not surveyed', () => {
    expect(tooltipContent(feature('flags'))).toEqual({
      title: 'FLAGS (UK)',
      lines: ['Pipeline', 'Outside Gassled (UK system)', 'Schematic: drawn, not surveyed'],
    });
  });

  it('says a surveyed Gassled pipeline is a Gassled route, with no schematic line', () => {
    expect(tooltipContent(feature('statpipe')).lines).toEqual(['Pipeline', 'Gassled route']);
  });

  it("gives a field's status as Sodir publishes it", () => {
    expect(tooltipContent(feature('heimdal')).lines).toEqual(['Gas field', 'Status: Shut down']);
  });

  it('gives a landing point its flow, gas day and status', () => {
    expect(tooltipContent(landingPoint('dornum'))).toEqual({
      title: 'Dornum',
      lines: ['Landing point, DE', '67.4 mcm/d on gas day 2026-12-07 (provisional)'],
      note: undefined,
    });
  });

  it('says when a point is not in the Norway total, why (the note), and when it has no data', () => {
    expect(tooltipContent(landingPoint('st-fergus'))).toEqual({
      title: 'St. Fergus',
      lines: ['Landing point, GB', 'No data for gas day 2026-12-07', 'Not in the Norway total'],
      note: 'Includes UK-sector gas.',
    });
  });
});
