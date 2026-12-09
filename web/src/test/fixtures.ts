// Small hand-made data for the tests: a few features of each kind, not the live files. The live files change every
// day (the Actions bot); fixtures keep the tests about the code, not about today's data.
import type {BaseGeoFile, FlowsFile, MetaFile, NetworkFeature, NetworkFile} from '../types/contracts';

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
      properties: props({id: 'statpipe', type: 'pipeline', name: 'Statpipe', gassled: true, direction: 'downstream'}),
    },
    {
      type: 'Feature',
      geometry: {type: 'LineString', coordinates: [[1, 61], [-1.85, 57.55]]},
      properties: props({id: 'flags', type: 'pipeline', name: 'FLAGS (UK)', gassled: false, geometry_quality: 'schematic', direction: 'downstream'}),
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

export const meta: MetaFile = {
  generated_at: '2026-12-09T07:04:55Z',
  datasets: {
    flows: {name: 'Norwegian pipeline exports', as_of: '2026-12-08T05:00:00Z', source_url: 'https://transparency.entsog.eu'},
    network: {name: 'Network', as_of: '2026-10-27T23:00:00Z', source_url: 'https://factmaps.sodir.no', credit: 'Contains data under the NLOD.'},
  },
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
