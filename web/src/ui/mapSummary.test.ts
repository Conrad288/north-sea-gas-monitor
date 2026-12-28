import {describe, expect, it} from 'vitest';
import {mapSummary} from './mapSummary';
import {inForceList} from '../map/outages';
import {prepareMapData} from '../map/layers';
import {flows, land, network, nominations, NOW, outages} from '../test/fixtures';

const mapData = prepareMapData({land50m: land, land10mNorthSea: land, borders: land, network, flows, nominations});
const inForce = inForceList(outages.records, NOW);
const summary = mapSummary(mapData.landingPoints, inForce, mapData.names, nominations);

describe('accessible map summary', () => {
  it('lists every landing point, largest nomination first, with country and measured flow', () => {
    expect(summary.landing.map((row) => [row.name, row.country, row.today, row.measured, row.provisional])).toEqual([
      ['Dornum', 'Germany', 70.1, 67.4, true],
      ['Easington', 'UK', 40, null, false],
      ['St. Fergus', 'UK', 3.8, null, false],
    ]);
    const stFergus = summary.landing.find((row) => row.id === 'st-fergus')!;
    expect([stFergus.inNorwayTotal, stFergus.note]).toEqual([false, 'Includes UK-sector gas.']);
  });

  it('lists the outages in force in the panel order, with type in words (not only colour)', () => {
    expect(summary.outages.map((o) => [o.name, o.type, o.volume, o.end])).toEqual([
      ['Troll', 'Unplanned', 6, '2026-12-10'],
      ['Gassled area D', 'Unplanned', 2, '2026-12-09'],
      ['Kårstø', 'Planned', 20, '2026-12-11'],
      ['Troll', 'Planned', 10, '2026-12-20'],
    ]);
  });

  it('says it all in sentences for a screen reader', () => {
    expect(summary.sentences).toEqual([
      "Map of Norway's gas export pipelines to Europe and the UK. Gas day 2026-12-09: 125.3 mcm/d nominated at all Norwegian exits.",
      'Nominated today at the 3 landing points: Dornum, Germany: 70.1 mcm/d; Easington, UK: 40.0 mcm/d; St. Fergus, UK: 3.8 mcm/d.',
      'Latest measured flow: Dornum 67.4 mcm/d on gas day 2026-12-07; Easington no data on gas day 2026-12-07; ' +
        'St. Fergus no data on gas day 2026-12-07 (not in the Norway total).',
      'Outages in force: Troll, unplanned, 6.0 mcm/d offline until 2026-12-10; Gassled area D, unplanned, 2.0 mcm/d offline until 2026-12-09; ' +
        'Kårstø, planned, 20.0 mcm/d offline until 2026-12-11; Troll, planned, 10.0 mcm/d offline until 2026-12-20.',
    ]);
  });

  it('says so when no outage is in force', () => {
    expect(mapSummary(mapData.landingPoints, [], mapData.names, nominations).sentences.at(-1)).toBe('No outages in force.');
  });
});
