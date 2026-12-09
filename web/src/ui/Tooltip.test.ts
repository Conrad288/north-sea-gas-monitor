import {describe, expect, it} from 'vitest';
import {tooltipContent} from './Tooltip';
import {joinLandingPoints, splitNetwork} from '../map/layers';
import {anchorsById} from '../map/anchors';
import {buildRings} from '../map/outages';
import type {FinalTrunk} from '../map/particles';
import {NOW, flows, network, nominations, outages} from '../test/fixtures';

const feature = (id: string) => ({kind: 'feature' as const, properties: network.features.find((f) => f.properties.id === id)!.properties});
const landingPoints = joinLandingPoints(splitNetwork(network).landingPoints, nominations, flows);
const landingPoint = (id: string) => ({kind: 'landing_point' as const, point: landingPoints.find((p) => p.id === id)!});

describe('tooltipContent', () => {
  it('says what the legend leaves out: field pipeline, outside Gassled, dashed = drawn, not surveyed', () => {
    expect(tooltipContent(feature('flags'))).toEqual({
      title: 'FLAGS (UK)',
      lines: ['Field pipeline', 'Outside Gassled (UK system)', 'Dashed: drawn, not surveyed'],
    });
  });

  it('says a surveyed Gassled trunk is a main export pipeline on a Gassled route, with no dashed line', () => {
    expect(tooltipContent(feature('statpipe')).lines).toEqual(['Main export pipeline', 'Gassled route']);
  });

  it("gives a field's status as Sodir publishes it", () => {
    expect(tooltipContent(feature('heimdal')).lines).toEqual(['Gas field', 'Status: Shut down']);
  });

  it("gives a landing point today's nomination and the latest measured flow, each with gas day and source", () => {
    expect(tooltipContent(landingPoint('dornum'))).toEqual({
      title: 'Dornum',
      lines: [
        'Landing point, DE',
        'Nominated today: 70.1 mcm/d (gas day 2026-12-09, Gassco)',
        'Measured: 67.4 mcm/d on gas day 2026-12-07 (ENTSOG, provisional)',
      ],
      note: undefined,
    });
  });

  it('says what the particles on a final trunk mean, and that a line of unknown direction has none', () => {
    const trunk: FinalTrunk = {
      landingPointId: 'dornum', landingPointName: 'Dornum', lineId: 'statpipe', path: [], lengthKm: 262.7,
      flowMcmd: 70.1, feeder: false,
    };
    expect(tooltipContent({...feature('statpipe'), trunk}).lines).toEqual([
      'Main export pipeline', 'Gassled route', "Last 263 km into Dornum: particle density = today's nomination (70.1 mcm/d)",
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

  it('says when a point is not in the Norway total, why (both notes), and when it has no measured data', () => {
    expect(tooltipContent(landingPoint('st-fergus'))).toEqual({
      title: 'St. Fergus',
      lines: [
        'Landing point, GB',
        'Nominated today: 3.8 mcm/d (gas day 2026-12-09, Gassco)',
        'Measured: no data for gas day 2026-12-07',
        'Not in the Norway total',
      ],
      note: 'Nomination: Vesterled only. Measured: Includes UK-sector gas.',
    });
  });
});
