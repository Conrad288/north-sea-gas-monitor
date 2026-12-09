import {describe, expect, it} from 'vitest';
import {tooltipContent} from './Tooltip';
import {joinLandingPoints, splitNetwork} from '../map/layers';
import {anchorsById} from '../map/anchors';
import {buildRings} from '../map/outages';
import type {FinalTrunk} from '../map/particles';
import {NOW, flows, network, outages} from '../test/fixtures';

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

  it('says what the particles on a final trunk mean, and that a line of unknown direction has none', () => {
    const trunk: FinalTrunk = {
      landingPointId: 'dornum', landingPointName: 'Dornum', lineId: 'statpipe', path: [], lengthKm: 262.7,
      flowMcmd: 67.4, gassled: true,
    };
    expect(tooltipContent({...feature('statpipe'), trunk}).lines).toEqual([
      'Pipeline', 'Gassled route', 'Last 263 km into Dornum: particle density = its flow (67.4 mcm/d)',
    ]);
    const unknown = {kind: 'feature' as const, properties: {...feature('statpipe').properties, direction: 'unknown' as const}};
    expect(tooltipContent(unknown).lines).toContain('Flow direction not known: no particles');
  });

  it('lists every outage at a ring: type, volume, UTC and Oslo times, last update, UMM id', () => {
    const anchors = anchorsById(network);
    const names = new Map(network.features.map((f) => [f.properties.id, f.properties.name]));
    const troll = buildRings(outages.records, NOW, anchors, names, false).rings.find((r) => r.topologyId === 'troll')!;
    expect(tooltipContent({kind: 'outage', ring: troll})).toEqual({
      title: 'Troll',
      lines: ['2 outages in force · 16.0 mcm/d unavailable'],
      items: [
        {
          heading: 'Unplanned · 6.0 mcm/d unavailable',
          lines: [
            '2026-12-09 08:00 → 2026-12-10 08:00 UTC',
            '2026-12-09 09:00 → 2026-12-10 09:00 Oslo',
            'Last update 2026-11-02 08:00 UTC',
            'UMM troll-unplanned (Troll)',
          ],
        },
        {
          heading: 'Planned · 10.0 mcm/d unavailable',
          lines: [
            '2026-12-01 05:00 → 2026-12-20 05:00 UTC',
            '2026-12-01 06:00 → 2026-12-20 06:00 Oslo',
            'Last update 2026-11-02 08:00 UTC',
            'UMM troll-planned (Troll)',
          ],
        },
      ],
      note: undefined,
    });
  });

  it('says a dismissed ring is dismissed, not in force', () => {
    const anchors = anchorsById(network);
    const dismissed = buildRings(outages.records, NOW, anchors, new Map(), true).rings.find((r) => r.dismissed)!;
    const content = tooltipContent({kind: 'outage', ring: dismissed});
    expect(content.lines).toEqual(['Dismissed: 1 withdrawn message, not in force · 4.0 mcm/d unavailable']);
    expect(content.items![0]!.heading).toBe('Planned · 4.0 mcm/d unavailable · Dismissed');
  });

  it('says when a point is not in the Norway total, why (the note), and when it has no data', () => {
    expect(tooltipContent(landingPoint('st-fergus'))).toEqual({
      title: 'St. Fergus',
      lines: ['Landing point, GB', 'No data for gas day 2026-12-07', 'Not in the Norway total'],
      note: 'Includes UK-sector gas.',
    });
  });
});
