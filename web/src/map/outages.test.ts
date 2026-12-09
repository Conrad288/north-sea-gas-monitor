import {describe, expect, it} from 'vitest';
import {
  ageHours,
  buildRings,
  byImportance,
  dismissedList,
  inForceList,
  isInForce,
  isCheckOverdue,
  CHECK_OVERDUE_HOURS,
  ringRadius,
  upcomingPlanned,
} from './outages';
import {anchorsById} from './anchors';
import {RINGS} from './style';
import {NOW, network, outages} from '../test/fixtures';
import type {Outage} from '../types/contracts';

const records = outages.records;
const byId = (id: string) => records.find((o) => o.id === id)!;
const ids = (list: Outage[]) => list.map((o) => o.id);
const anchors = anchorsById(network);
const names = new Map(network.features.map((f) => [f.properties.id, f.properties.name]));

describe('isInForce', () => {
  it('is in force from its start (inclusive) to its end (exclusive)', () => {
    expect(isInForce(byId('starts-now'), NOW)).toBe(true); // start == now
    expect(isInForce(byId('ended-now'), NOW)).toBe(false); // end == now
    expect(isInForce(byId('starts-now'), NOW - 1)).toBe(false); // one millisecond before the start
    expect(isInForce(byId('ended-now'), NOW - 1)).toBe(true); // one millisecond before the end
  });

  it('needs status Active: dismissed and inactive messages are never in force', () => {
    expect(isInForce(byId('dismissed'), NOW)).toBe(false);
    expect(isInForce(byId('inactive'), NOW)).toBe(false);
  });

  it('lists in-force outages unplanned first, then by volume', () => {
    expect(ids(inForceList(records, NOW))).toEqual(['troll-unplanned', 'group', 'starts-now', 'troll-planned']);
  });

  it('breaks ties by start, then id, so the order never flickers', () => {
    const a = {...byId('troll-planned'), id: 'b', volume_mcmd: 5};
    const b = {...a, id: 'a'};
    expect([a, b].sort(byImportance).map((o) => o.id)).toEqual(['a', 'b']);
  });
});

describe('dismissed and upcoming', () => {
  it('lists dismissed messages whose window covers now, for the toggle', () => {
    expect(ids(dismissedList(records, NOW))).toEqual(['dismissed']);
  });

  it('lists planned outages starting after now and within 7 days, soonest first', () => {
    // in-8-days starts 7 days and 1 second after now: out. unplanned-later is unplanned: out.
    expect(ids(upcomingPlanned(records, NOW))).toEqual(['in-3-days']);
    expect(ids(upcomingPlanned(records, NOW, 9))).toEqual(['in-3-days', 'in-8-days']);
  });
});

describe('outage check overdue (meta.json outages_checked_at)', () => {
  it('warns only when the last check is MORE than 7 h old: exactly 7 h is fine', () => {
    expect(isCheckOverdue('2026-12-09T05:00:00Z', NOW)).toBe(false); // exactly 7 h before NOW (12:00)
    expect(isCheckOverdue('2026-12-09T04:59:59.999Z', NOW)).toBe(true); // 7 h and 1 ms
    expect(isCheckOverdue('2026-12-09T11:59:00Z', NOW)).toBe(false);
    expect(CHECK_OVERDUE_HOURS).toBe(7);
  });

  it('does not warn in a quiet stretch while the pipeline is healthy: 6 h and the deploy are under 7 h', () => {
    // The pipeline refreshes a quiet check time on the sixth hourly run (publish.py); the site then serves it a
    // few minutes later. Just before that deploy lands, the time on the site is 6 h and a few minutes old.
    expect(isCheckOverdue('2026-12-09T05:55:00Z', NOW)).toBe(false); // 6 h 5 min
    expect(isCheckOverdue('2026-12-09T06:00:00Z', NOW)).toBe(false); // 6 h
  });

  it('never warns because the newest Gassco message is old: that is normal (Gassco publishes on change)', () => {
    // NOW is 53 h after the fixture's 2026-12-07 06:52 message; only the check time decides.
    expect(isCheckOverdue('2026-12-09T11:00:00Z', NOW)).toBe(false);
    expect(ageHours('2026-12-07T06:52:31.003Z', NOW)).toBe(53);
  });

  it('warns when there is no record of a check', () => {
    expect(isCheckOverdue(null, NOW)).toBe(true);
    expect(isCheckOverdue(undefined, NOW)).toBe(true);
  });
});

describe('buildRings', () => {
  it('draws one ring per asset, summing the volumes of the outages there', () => {
    const {rings, unplaced} = buildRings(records, NOW, anchors, names, false);
    expect(unplaced).toEqual([]);
    const troll = rings.find((r) => r.topologyId === 'troll')!;
    expect(troll.totalMcmd).toBe(16); // 10 planned + 6 unplanned
    expect(ids(troll.outages)).toEqual(['troll-unplanned', 'troll-planned']);
    expect(troll).toMatchObject({name: 'Troll', unplanned: true, dismissed: false});
    expect(rings.map((r) => r.topologyId)).toEqual(['kaarstoe', 'troll', 'gassled-area-d']); // larger first
  });

  it('places a ring on a group at its members', () => {
    const {rings} = buildRings(records, NOW, anchors, names, false);
    expect(rings.find((r) => r.topologyId === 'gassled-area-d')!.position).toEqual(anchors.get('statpipe'));
  });

  it('hides dismissed outages by default and shows them as separate, dismissed rings with the toggle', () => {
    expect(buildRings(records, NOW, anchors, names, false).rings.some((r) => r.dismissed)).toBe(false);
    const shown = buildRings(records, NOW, anchors, names, true).rings.filter((r) => r.dismissed);
    expect(shown).toHaveLength(1);
    expect(shown[0]).toMatchObject({topologyId: 'statpipe', totalMcmd: 4, unplanned: false});
  });

  it('reports an outage whose asset has no place on the map instead of dropping it silently', () => {
    const lost = {...byId('troll-planned'), id: 'lost', topology_id: 'not-in-the-network'};
    const {rings, unplaced} = buildRings([...records, lost], NOW, anchors, names, false);
    expect(unplaced).toEqual(['not-in-the-network']);
    expect(rings.find((r) => r.topologyId === 'troll')!.totalMcmd).toBe(16);
  });
});

describe('ringRadius', () => {
  it('grows with the square root of the volume, so the ring area is proportional to it', () => {
    expect(ringRadius(64)).toBeCloseTo(2 * ringRadius(16));
    expect(ringRadius(16)).toBe(4 * RINGS.radiusPerSqrtMcmd);
  });

  it('sizes a ring by the SUM at its asset: two outages of 8 make the ring of one outage of 16', () => {
    const two = buildRings(
      [
        {...byId('troll-planned'), id: 'x', volume_mcmd: 8},
        {...byId('troll-planned'), id: 'y', volume_mcmd: 8},
      ],
      NOW,
      anchors,
      names,
      false,
    ).rings;
    expect(two).toHaveLength(1);
    expect(ringRadius(two[0]!.totalMcmd)).toBe(ringRadius(16));
  });

  it('keeps a small outage visible with a floor', () => {
    expect(ringRadius(0.5)).toBe(RINGS.minRadius);
  });
});
