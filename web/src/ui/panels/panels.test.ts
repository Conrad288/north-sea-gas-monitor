import {describe, expect, it} from 'vitest';
import {exitRows, MEASURED_FOOTNOTE, outageFreshness} from './Panels';
import {creditLines} from '../Credits';
import {NOW, flows, meta, nominations} from '../../test/fixtures';

describe('outageFreshness (the line under the outage title)', () => {
  const asOf = '2026-12-07T06:52:31Z'; // 53 h before NOW: normal, Gassco publishes on change

  it('says when Gassco last published and why that can be old, with no warning while checks are recent', () => {
    expect(outageFreshness(asOf, '2026-12-09T09:00:00Z', NOW)).toEqual({
      last: 'Last Gassco message: 7 Dec 06:52 UTC. Gassco publishes only when something changes.',
      warning: null,
    });
  });

  it('warns once the last outage check is more than 7 h old, or unknown', () => {
    expect(outageFreshness(asOf, '2026-12-09T05:00:00Z', NOW).warning).toBeNull(); // exactly 7 h
    expect(outageFreshness(asOf, '2026-12-09T04:00:00Z', NOW).warning).toBe(
      'Outage check overdue: last successful check 8 h ago (9 Dec 04:00 UTC). The list may be out of date.',
    );
    expect(outageFreshness(asOf, null, NOW).warning).toBe('No record of the last outage check: the list may be out of date.');
  });
});

describe('exitRows (the Norway panel table)', () => {
  it("pairs each exit's nomination with its measured flow; SEGAL and other have no measured point", () => {
    expect(exitRows(nominations, flows)).toEqual([
      {id: 'dornum', name: 'Dornum', today: 70.1, measured: 67.4, note: null, measuredNotNorwayOnly: false},
      {id: 'easington', name: 'Easington', today: 40, measured: null, note: null, measuredNotNorwayOnly: false},
      {id: 'st-fergus', name: 'St. Fergus', today: 3.8, measured: null, note: 'Vesterled only.', measuredNotNorwayOnly: true},
      {id: 'segal', name: 'Fields delivering into SEGAL', today: 10.7, measured: null, note: null, measuredNotNorwayOnly: false},
      {id: 'other', name: 'Other exit nominations', today: 0.7, measured: null, note: null, measuredNotNorwayOnly: false},
    ]);
  });

  it('flags the measured values that are not Norway-only (a flows.json note on the point), as on the live data', () => {
    const live = {
      ...flows,
      points: [
        ...flows.points,
        {landing_point_id: 'easington', name: 'Easington', country: 'GB', flow_mcmd: 73.97, status: 'Provisional' as const,
          in_norway_total: true, note: 'Winter values can include some non-Norwegian gas.'},
      ],
    };
    const rows = exitRows(nominations, live);
    expect(rows.filter((r) => r.measuredNotNorwayOnly).map((r) => r.id)).toEqual(['easington', 'st-fergus']);
    expect(rows.find((r) => r.id === 'easington')!.measured).toBe(73.97);
    expect(MEASURED_FOOTNOTE).toMatch(/^\* Not Norway-only/);
  });
});

describe('creditLines (Sources & credits)', () => {
  it('lists every meta.json dataset, network first, with its credit when it has one', () => {
    const lines = creditLines(meta);
    expect(lines.map((l) => l.id)).toEqual(['network', 'nominations', 'flows', 'outages', 'storage', 'prices']);
    expect(lines[0]!.credit).toBe('Contains data under the NLOD.');
    expect(lines.find((l) => l.id === 'storage')!.credit).toBe('Data: GIE (Gas Infrastructure Europe) AGSI+');
    expect(lines.find((l) => l.id === 'prices')!.credit).toMatch(/via Yahoo Finance \(TTF=F\), end-of-day, unofficial$/);
  });
});
