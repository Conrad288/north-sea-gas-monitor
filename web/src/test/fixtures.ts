// Small hand-made data for the tests: a few features of each kind, not the live files. The live files change every
// day (the Actions bot); fixtures keep the tests about the code, not about today's data.
import type {
  BaseGeoFile,
  FlowsFile,
  MetaFile,
  NetworkFeature,
  NetworkFile,
  NominationsFile,
  Outage,
  OutagesFile,
  PricesFile,
  StorageFile,
} from '../types/contracts';

const props = (overrides: Partial<NetworkFeature['properties']> & Pick<NetworkFeature['properties'], 'id' | 'type' | 'name'>) => ({
  country: null,
  geometry_quality: 'sodir' as const,
  source: 'test',
  source_url: 'test',
  members: null,
  part_of: null,
  gassled: null,
  status: null,
  direction: null,
  tier: null,
  ...overrides,
});

const square: [number, number][] = [[2, 60], [2.1, 60], [2.1, 60.1], [2, 60.1], [2, 60]];

export const network: NetworkFile = {
  type: 'FeatureCollection',
  generated_at: '2026-12-09T07:58:38Z',
  as_of: '2026-10-27T23:00:00Z',
  features: [
    {type: 'Feature', geometry: {type: 'Polygon', coordinates: [square]}, properties: props({id: 'troll', type: 'field', name: 'Troll', status: 'Producing'})},
    {type: 'Feature', geometry: {type: 'MultiPolygon', coordinates: [[square]]}, properties: props({id: 'heimdal', type: 'field', name: 'Heimdal', status: 'Shut down'})},
    {
      type: 'Feature',
      geometry: {type: 'MultiLineString', coordinates: [[[2, 60], [4, 58]]]},
      properties: props({id: 'statpipe', type: 'pipeline', name: 'Statpipe', gassled: true, direction: 'downstream', tier: 'trunk'}),
    },
    {
      type: 'Feature',
      geometry: {type: 'LineString', coordinates: [[1, 61], [-1.85, 57.55]]},
      properties: props({id: 'flags', type: 'pipeline', name: 'FLAGS (UK)', gassled: false, geometry_quality: 'schematic', direction: 'downstream', tier: 'feeder'}),
    },
    {type: 'Feature', geometry: {type: 'Point', coordinates: [5.3, 59.3]}, properties: props({id: 'kaarstoe', type: 'plant', name: 'Kårstø'})},
    {type: 'Feature', geometry: {type: 'Point', coordinates: [2.3, 58.2]}, properties: props({id: 'draupner-s', type: 'hub', name: 'Draupner S'})},
    {type: 'Feature', geometry: {type: 'Point', coordinates: [7.326, 53.6472]}, properties: props({id: 'dornum', type: 'landing_point', name: 'Dornum', country: 'DE'})},
    {type: 'Feature', geometry: {type: 'Point', coordinates: [-1.8517, 57.5526]}, properties: props({id: 'st-fergus', type: 'landing_point', name: 'St. Fergus', country: 'GB'})},
    {type: 'Feature', geometry: {type: 'Point', coordinates: [0.1541, 53.6409]}, properties: props({id: 'easington', type: 'landing_point', name: 'Easington', country: 'GB'})},
    {type: 'Feature', geometry: null, properties: props({id: 'gassled-area-d', type: 'group', name: 'Gassled area D', geometry_quality: 'none', members: ['statpipe']})},
  ],
};

/** Dornum has a flow; St. Fergus has none on the latest day (allowed: it is outside the total); Easington is absent. */
export const flows: FlowsFile = {
  generated_at: '2026-12-08T15:42:44Z',
  as_of: '2026-12-08T05:00:00Z',
  source: 'ENTSOG Transparency Platform',
  unit: 'mcm/d',
  conversion: {kwh_per_m3: 11.111, reference: 'test', source_url: 'test'},
  latest_gas_day: '2026-12-07',
  norway_total_mcmd: 67.4,
  points: [
    {landing_point_id: 'dornum', name: 'Dornum', country: 'DE', flow_mcmd: 67.4, status: 'Provisional', in_norway_total: true, note: null},
    {
      landing_point_id: 'st-fergus',
      name: 'St. Fergus',
      country: 'GB',
      flow_mcmd: null,
      status: null,
      in_norway_total: false,
      note: 'Includes UK-sector gas.',
    },
  ],
  history: [{gas_day: '2026-12-07', norway_total_mcmd: 67.4, points: {dornum: 67.4, 'st-fergus': null}}],
};

/**
 * Today's nominations: Dornum and Easington in the Norway total, St Fergus outside it (Vesterled only), SEGAL and
 * "other". Emden has no entry here, so its dot would show "no data". Sums: six points 110.1, all exits 125.3.
 */
export const nominations: NominationsFile = {
  generated_at: '2026-12-09T15:17:27Z',
  as_of: '2026-12-09T15:13:10Z',
  source: 'Gassco',
  unit: 'mcm/d',
  gas_day: '2026-12-09',
  updated_at: '2026-12-09T15:13:10Z',
  exits: [
    {id: 'dornum', kind: 'landing_point', name: 'Dornum', gassco_name: 'Exit Nomination Dornum (MSm3)', country: 'DE', nomination_mcmd: 70.1, in_norway_total: true, note: null},
    {id: 'easington', kind: 'landing_point', name: 'Easington', gassco_name: 'Exit Nomination Easington (MSm3)', country: 'GB', nomination_mcmd: 40, in_norway_total: true, note: null},
    {id: 'st-fergus', kind: 'landing_point', name: 'St. Fergus', gassco_name: 'Exit Nomination St.Fergus (MSm3)', country: 'GB', nomination_mcmd: 3.8, in_norway_total: false, note: 'Vesterled only.'},
    {id: 'segal', kind: 'segal', name: 'Fields delivering into SEGAL', gassco_name: 'Fields Delivering into SEGAL (MSm3)', country: null, nomination_mcmd: 10.7, in_norway_total: false, note: null},
    {id: 'other', kind: 'other', name: 'Other exit nominations', gassco_name: 'Other Exit Nominations (MSm3)', country: null, nomination_mcmd: 0.7, in_norway_total: false, note: null},
  ],
  ncs_total_mcmd: 125.3,
  norway_total_mcmd: 110.1,
};

/**
 * TTF closes: one row more than 90 days before the last (outside the sparkline), then a roll on Mon 2026-11-30
 * (the December contract expired on Fri 2026-11-27), and the last close 2026-12-08, down 1.23 from 2026-12-07.
 */
export const prices: PricesFile = {
  generated_at: '2026-12-09T07:00:00Z',
  as_of: '2026-12-08T00:00:00Z',
  source: 'Yahoo Finance TTF=F',
  label: 'TTF front-month, ICE Endex, via Yahoo Finance (TTF=F), end-of-day, unofficial',
  unit: 'EUR/MWh',
  series: [
    {date: '2026-09-08', close: 35.5, is_roll_day: false},
    {date: '2026-11-27', close: 30.5, is_roll_day: false},
    {date: '2026-11-30', close: 32, is_roll_day: true},
    {date: '2026-12-07', close: 80.67, is_roll_day: false},
    {date: '2026-12-08', close: 79.44, is_roll_day: false},
  ],
};

export const meta: MetaFile = {
  generated_at: '2026-12-09T07:04:55Z',
  checked_at: '2026-12-09T07:09:11Z',
  outages_checked_at: '2026-12-09T11:00:00Z',
  datasets: {
    flows: {name: 'Norwegian pipeline exports', as_of: '2026-12-08T05:00:00Z', source_url: 'https://transparency.entsog.eu'},
    network: {name: 'Network', as_of: '2026-10-27T23:00:00Z', source_url: 'https://factmaps.sodir.no', credit: 'Contains data under the NLOD.'},
    nominations: {name: 'Norwegian exit nominations, gas day in progress', as_of: '2026-12-09T15:13:10Z', source_url: 'https://umm.gassco.no/realTimeAtom.xml'},
    outages: {name: 'Norwegian gas outages (UMM)', as_of: '2026-12-09T06:00:00Z', source_url: 'https://umm.gassco.no'},
    storage: {name: 'EU gas storage', as_of: '2026-12-08T05:00:00Z', source_url: 'https://agsi.gie.eu', credit: 'Data: GIE (Gas Infrastructure Europe) AGSI+'},
    prices: {
      name: 'TTF front-month gas price',
      as_of: '2026-12-08T00:00:00Z',
      source_url: 'https://finance.yahoo.com/quote/TTF%3DF/',
      credit: 'TTF front-month, ICE Endex, via Yahoo Finance (TTF=F), end-of-day, unofficial',
    },
  },
};

/** "Now" for the outage tests: the browser clock in the app, fixed here. */
export const NOW = Date.parse('2026-12-09T12:00:00Z');

const outage = (overrides: Partial<Outage> & Pick<Outage, 'id' | 'topology_id' | 'start' | 'end'>): Outage => ({
  asset_id: overrides.topology_id,
  asset_name: overrides.topology_id,
  type: 'planned',
  volume_mcmd: 5,
  published_at: '2026-11-01T08:00:00Z',
  updated_at: '2026-11-02T08:00:00Z',
  status: 'Active',
  incident_id: overrides.id,
  ...overrides,
});

/**
 * One outage per rule the site applies (src/map/outages.ts), around NOW = 2026-12-09 12:00 UTC:
 * two at Troll in force (summed into one ring), the start and end boundaries at Kårstø, a dismissed one, an
 * inactive one, a group (Gassled area D), and planned starts inside and outside the next 7 days.
 */
export const outages: OutagesFile = {
  generated_at: '2026-12-09T06:10:00Z',
  as_of: '2026-12-09T06:00:00Z',
  records: [
    outage({id: 'troll-planned', topology_id: 'troll', asset_name: 'Troll', start: '2026-12-01T05:00:00Z', end: '2026-12-20T05:00:00Z', volume_mcmd: 10}),
    outage({id: 'troll-unplanned', topology_id: 'troll', asset_name: 'Troll', type: 'unplanned', start: '2026-12-09T08:00:00Z', end: '2026-12-10T08:00:00Z', volume_mcmd: 6}),
    outage({id: 'starts-now', topology_id: 'kaarstoe', asset_name: 'Kaarstoe', start: '2026-12-09T12:00:00Z', end: '2026-12-11T12:00:00Z', volume_mcmd: 20}),
    outage({id: 'ended-now', topology_id: 'kaarstoe', asset_name: 'Kaarstoe', start: '2026-12-08T12:00:00Z', end: '2026-12-09T12:00:00Z', volume_mcmd: 30}),
    outage({id: 'dismissed', topology_id: 'statpipe', asset_name: 'Statpipe', status: 'Dismissed', start: '2026-12-09T00:00:00Z', end: '2026-12-12T00:00:00Z', volume_mcmd: 4}),
    outage({id: 'inactive', topology_id: 'heimdal', asset_name: 'Heimdal', status: 'Inactive', start: '2026-12-01T00:00:00Z', end: '2026-12-31T00:00:00Z'}),
    outage({id: 'group', topology_id: 'gassled-area-d', asset_name: 'Area D', type: 'unplanned', start: '2026-12-09T10:00:00Z', end: '2026-12-09T18:00:00Z', volume_mcmd: 2}),
    outage({id: 'in-3-days', topology_id: 'dornum', asset_name: 'Dornum', start: '2026-12-12T05:00:00Z', end: '2026-12-13T05:00:00Z', volume_mcmd: 8}),
    outage({id: 'in-8-days', topology_id: 'dornum', asset_name: 'Dornum', start: '2026-12-17T12:00:01Z', end: '2026-12-18T05:00:00Z'}),
    outage({id: 'unplanned-later', topology_id: 'easington', asset_name: 'Easington', type: 'unplanned', start: '2026-12-10T05:00:00Z', end: '2026-12-11T05:00:00Z'}),
  ],
};

/** Three gas days: a day with no 5-year band (a year missing), then two full ones, the last still estimated (E). */
export const storage: StorageFile = {
  generated_at: '2026-12-08T07:00:00Z',
  as_of: '2026-12-08T05:00:00Z',
  source: 'GIE AGSI+',
  series: [
    {date: '2026-12-05', eu_twh: 690, eu_pct: 61, avg5y_pct: null, min5y_pct: null, max5y_pct: null, status: 'C'},
    {date: '2026-12-06', eu_twh: 685, eu_pct: 60.6, avg5y_pct: 80.3, min5y_pct: 64.1, max5y_pct: 91.9, status: 'C'},
    {date: '2026-12-07', eu_twh: 680.6481, eu_pct: 60.11, avg5y_pct: 79.95, min5y_pct: 63.9, max5y_pct: 91.48, status: 'E'},
  ],
  by_country: [{country: 'DE', name: 'Germany', date: '2026-12-07', twh: 170, pct: 68, status: 'E'}],
};

/**
 * A land square from lon 28 to 30, cut by the North Sea box at lon 30: its east edge is a cut, not coast.
 * Plus a small island with no cut edge.
 */
export const land: BaseGeoFile = {
  type: 'FeatureCollection',
  cuts: {lon: [30], lat: [72]},
  features: [
    {
      type: 'Feature',
      properties: {},
      geometry: {
        type: 'MultiPolygon',
        coordinates: [
          [[[28, 60], [30, 60], [30, 61], [28, 61], [28, 60]]],
          [[[5, 60], [5.1, 60], [5.1, 60.1], [5, 60]]],
        ],
      },
    },
  ],
};

/** A deep copy to break in one test without touching the others. */
export const copy = <T>(value: T): T => structuredClone(value);
