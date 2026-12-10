// Loads the site's static files and checks their shape before anything is drawn.
//
// The pipeline already validates every file with pydantic before writing it, so these checks are not a second
// contract. They catch what can still go wrong between the pipeline and the browser: a file missing from the
// build, an HTML error page served instead of JSON, or a contract changed on one side only. They check only the
// fields the site reads, and say in plain words what is wrong, so the error panel can show it instead of a
// blank globe.
import type {
  BaseGeoFile,
  EventStudyFile,
  FlowsFile,
  MetaFile,
  NetworkFile,
  NominationsFile,
  OutagesFile,
  PricesFile,
  StorageFile,
} from '../types/contracts';

// ------------------------------------------------------------------------------------------------------------
// Shape checks: each returns a list of problems; an empty list means the file is usable.
// ------------------------------------------------------------------------------------------------------------

type Check = (value: unknown) => boolean;
const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
const isString: Check = (v) => typeof v === 'string';
const isNumber: Check = (v) => typeof v === 'number' && Number.isFinite(v);
const isBoolean: Check = (v) => typeof v === 'boolean';
const orNull = (check: Check): Check => (v) => v === null || check(v);
const oneOf = (...allowed: string[]): Check => (v) => typeof v === 'string' && allowed.includes(v);

/** Adds "<path>: <what>" to problems if obj[key] fails the check. */
function expectField(problems: string[], path: string, obj: Record<string, unknown>, key: string, check: Check, what: string) {
  if (!(key in obj)) problems.push(`${path}${key}: missing`);
  else if (!check(obj[key])) problems.push(`${path}${key}: should be ${what}, got ${JSON.stringify(obj[key])}`);
}

// A malformed file can fail on every one of hundreds of features; the first few say enough.
const MAX_PROBLEMS = 8;
const firstFew = (problems: string[]) =>
  problems.length > MAX_PROBLEMS
    ? [...problems.slice(0, MAX_PROBLEMS), `... and ${problems.length - MAX_PROBLEMS} more`]
    : problems;

/** flows.json (pydantic FlowsFile): the fields the headline, dots, labels and tooltips use. */
export function checkFlows(data: unknown): string[] {
  if (!isObject(data)) return ['is not a JSON object'];
  const p: string[] = [];
  expectField(p, '', data, 'as_of', isString, 'a timestamp string');
  expectField(p, '', data, 'latest_gas_day', isString, 'a date string');
  expectField(p, '', data, 'norway_total_mcmd', isNumber, 'a number (mcm/d)');
  if (!Array.isArray(data.points)) {
    p.push('points: missing or not a list');
  } else {
    data.points.forEach((point: unknown, i) => {
      const path = `points[${i}].`;
      if (!isObject(point)) return void p.push(`points[${i}]: not an object`);
      expectField(p, path, point, 'landing_point_id', isString, 'a string');
      expectField(p, path, point, 'name', isString, 'a string');
      expectField(p, path, point, 'country', isString, 'a country code');
      // null is allowed: a point outside the Norway total can have no value on the latest gas day.
      expectField(p, path, point, 'flow_mcmd', orNull(isNumber), 'a number (mcm/d) or null');
      expectField(p, path, point, 'status', orNull(oneOf('Confirmed', 'Provisional')), '"Confirmed", "Provisional" or null');
      expectField(p, path, point, 'in_norway_total', isBoolean, 'true or false');
      expectField(p, path, point, 'note', orNull(isString), 'a string or null');
    });
  }
  // The 90-day history drives the sparkline. A null total is a gap in the line, never a zero.
  if (!Array.isArray(data.history)) {
    p.push('history: missing or not a list');
  } else {
    data.history.forEach((day: unknown, i) => {
      const path = `history[${i}].`;
      if (!isObject(day)) return void p.push(`history[${i}]: not an object`);
      expectField(p, path, day, 'gas_day', isString, 'a date string');
      expectField(p, path, day, 'norway_total_mcmd', orNull(isNumber), 'a number (mcm/d) or null');
    });
  }
  return firstFew(p);
}

/** meta.json (pydantic MetaFile): every panel's source and as-of time, and the credits the sources require. */
export function checkMeta(data: unknown): string[] {
  if (!isObject(data)) return ['is not a JSON object'];
  if (!isObject(data.datasets)) return ['datasets: missing or not an object'];
  const p: string[] = [];
  // Absent until the first daily run; the "pipeline checked" line is left out then.
  for (const key of ['checked_at', 'outages_checked_at']) {
    if (key in data && !orNull(isString)(data[key])) {
      p.push(`${key}: should be a timestamp string or null, got ${JSON.stringify(data[key])}`);
    }
  }
  for (const id of ['flows', 'network', 'nominations', 'outages', 'storage']) {
    const entry = data.datasets[id];
    if (!isObject(entry)) {
      p.push(`datasets.${id}: missing`);
      continue;
    }
    expectField(p, `datasets.${id}.`, entry, 'as_of', isString, 'a timestamp string');
    expectField(p, `datasets.${id}.`, entry, 'source_url', isString, 'a URL string');
  }
  // Sodir's licence (NLOD) requires the credit wherever the network is shown: no credit, no map.
  const network = data.datasets.network;
  if (isObject(network)) expectField(p, 'datasets.network.', network, 'credit', isString, 'the licence credit text');
  // GIE's terms require "Data: GIE (Gas Infrastructure Europe) AGSI+" wherever its data appears: no credit, no panel.
  const storage = data.datasets.storage;
  if (isObject(storage)) expectField(p, 'datasets.storage.', storage, 'credit', isString, 'the GIE credit text');
  // Optional datasets: checked when listed. The price label ("... via Yahoo Finance (TTF=F), unofficial") goes
  // wherever the price appears.
  const prices = data.datasets.prices;
  if (prices !== undefined) {
    if (!isObject(prices)) p.push('datasets.prices: should be an object');
    else for (const key of ['as_of', 'source_url', 'credit']) expectField(p, 'datasets.prices.', prices, key, isString, 'a string');
  }
  // Phase 3's event study: its name, as-of and credit go under the "What happens to the price?" panel. The credit
  // includes GIE's, because the storage gap is built from AGSI+ data: no credit, no panel.
  const eventStudy = data.datasets.event_study;
  if (eventStudy !== undefined) {
    if (!isObject(eventStudy)) p.push('datasets.event_study: should be an object');
    else for (const key of ['name', 'as_of', 'source_url', 'credit']) expectField(p, 'datasets.event_study.', eventStudy, key, isString, 'a string');
  }
  return firstFew(p);
}

/** nominations.json (pydantic NominationsFile): the headline, the dots, the labels and the Norway panel's table. */
export function checkNominations(data: unknown): string[] {
  if (!isObject(data)) return ['is not a JSON object'];
  const p: string[] = [];
  for (const key of ['as_of', 'updated_at', 'gas_day']) expectField(p, '', data, key, isString, 'a string');
  expectField(p, '', data, 'ncs_total_mcmd', isNumber, 'a number (mcm/d)');
  expectField(p, '', data, 'norway_total_mcmd', isNumber, 'a number (mcm/d)');
  if (!Array.isArray(data.exits) || data.exits.length === 0) return firstFew([...p, 'exits: missing, empty or not a list']);
  data.exits.forEach((exit: unknown, i) => {
    if (!isObject(exit)) return void p.push(`exits[${i}]: not an object`);
    const path = `exits[${i}] (${String(exit.id)}).`;
    expectField(p, path, exit, 'id', isString, 'a string');
    expectField(p, path, exit, 'kind', oneOf('landing_point', 'segal', 'other'), 'landing_point | segal | other');
    expectField(p, path, exit, 'name', isString, 'a string');
    expectField(p, path, exit, 'nomination_mcmd', isNumber, 'a number (mcm/d)');
    expectField(p, path, exit, 'in_norway_total', isBoolean, 'true or false');
    expectField(p, path, exit, 'note', orNull(isString), 'a string or null');
  });
  return firstFew(p);
}

/** prices.json (pydantic PricesFile): the TTF panel. Optional: fetched only when meta.json lists it. */
export function checkPrices(data: unknown): string[] {
  if (!isObject(data)) return ['is not a JSON object'];
  const p: string[] = [];
  expectField(p, '', data, 'as_of', isString, 'a timestamp string');
  expectField(p, '', data, 'label', isString, 'the source label');
  expectField(p, '', data, 'unit', oneOf('EUR/MWh'), '"EUR/MWh"');
  if (!Array.isArray(data.series) || data.series.length === 0) return firstFew([...p, 'series: missing, empty or not a list']);
  data.series.forEach((point: unknown, i) => {
    if (!isObject(point)) return void p.push(`series[${i}]: not an object`);
    expectField(p, `series[${i}].`, point, 'date', isString, 'a date string');
    expectField(p, `series[${i}].`, point, 'close', isNumber, 'a number (EUR/MWh)');
    expectField(p, `series[${i}].`, point, 'is_roll_day', isBoolean, 'true or false');
  });
  return firstFew(p);
}

const NODE_TYPES = ['field', 'plant', 'pipeline', 'landing_point', 'group', 'hub'];
const GEOMETRY_TYPES = ['Point', 'LineString', 'MultiLineString', 'Polygon', 'MultiPolygon'];

/** network.geojson (pydantic NetworkFile): every feature's properties the layers and tooltips read. */
export function checkNetwork(data: unknown): string[] {
  if (!isObject(data)) return ['is not a JSON object'];
  const p: string[] = [];
  expectField(p, '', data, 'type', oneOf('FeatureCollection'), '"FeatureCollection"');
  if (!Array.isArray(data.features)) return firstFew([...p, 'features: missing or not a list']);
  data.features.forEach((feature: unknown, i) => {
    if (!isObject(feature)) return void p.push(`features[${i}]: not an object`);
    const props = feature.properties;
    if (!isObject(props)) return void p.push(`features[${i}].properties: missing`);
    const path = `features[${i}] (${String(props.id)}).`;
    expectField(p, path, props, 'id', isString, 'a string');
    expectField(p, path, props, 'type', oneOf(...NODE_TYPES), NODE_TYPES.join(' | '));
    expectField(p, path, props, 'name', isString, 'a string');
    expectField(p, path, props, 'geometry_quality', oneOf('sodir', 'schematic', 'none'), 'sodir | schematic | none');
    expectField(p, path, props, 'gassled', orNull(isBoolean), 'true, false or null');
    expectField(p, path, props, 'status', orNull(isString), 'a string or null');
    expectField(p, path, props, 'part_of', orNull(isString), 'a string or null');
    expectField(p, path, props, 'direction', orNull(oneOf('downstream', 'unknown')), 'downstream, unknown or null');
    expectField(p, path, props, 'tier', orNull(oneOf('trunk', 'feeder')), 'trunk, feeder or null');
    const geometry = feature.geometry;
    if (geometry !== null) {
      if (!isObject(geometry) || !oneOf(...GEOMETRY_TYPES)(geometry.type) || !Array.isArray(geometry.coordinates)) {
        p.push(`${path}geometry: should be null or a GeoJSON ${GEOMETRY_TYPES.join(' | ')}`);
      }
    }
  });
  return firstFew(p);
}

/** outages.json (pydantic OutagesFile): every field the rings, the outage panel and the ring tooltip read. */
export function checkOutages(data: unknown): string[] {
  if (!isObject(data)) return ['is not a JSON object'];
  const p: string[] = [];
  expectField(p, '', data, 'as_of', isString, 'a timestamp string');
  if (!Array.isArray(data.records)) return firstFew([...p, 'records: missing or not a list']);
  data.records.forEach((record: unknown, i) => {
    if (!isObject(record)) return void p.push(`records[${i}]: not an object`);
    const path = `records[${i}] (${String(record.id)}).`;
    for (const key of ['id', 'topology_id', 'asset_name', 'start', 'end', 'published_at', 'updated_at']) {
      expectField(p, path, record, key, isString, 'a string');
    }
    expectField(p, path, record, 'type', oneOf('planned', 'unplanned'), 'planned | unplanned');
    expectField(p, path, record, 'volume_mcmd', isNumber, 'a number (mcm/d)');
    expectField(p, path, record, 'status', oneOf('Active', 'Dismissed', 'Inactive'), 'Active | Dismissed | Inactive');
  });
  return firstFew(p);
}

/** storage.json (pydantic StorageFile): the series the storage chart and sentence read. */
export function checkStorage(data: unknown): string[] {
  if (!isObject(data)) return ['is not a JSON object'];
  const p: string[] = [];
  expectField(p, '', data, 'as_of', isString, 'a timestamp string');
  expectField(p, '', data, 'source', oneOf('GIE AGSI+'), '"GIE AGSI+"');
  if (!Array.isArray(data.series) || data.series.length === 0) return firstFew([...p, 'series: missing, empty or not a list']);
  data.series.forEach((point: unknown, i) => {
    if (!isObject(point)) return void p.push(`series[${i}]: not an object`);
    const path = `series[${i}].`;
    expectField(p, path, point, 'date', isString, 'a date string');
    expectField(p, path, point, 'eu_twh', isNumber, 'a number (TWh)');
    expectField(p, path, point, 'eu_pct', isNumber, 'a number (% full)');
    for (const key of ['avg5y_pct', 'min5y_pct', 'max5y_pct']) expectField(p, path, point, key, orNull(isNumber), 'a number or null');
    expectField(p, path, point, 'status', oneOf('E', 'C', 'N'), 'E | C | N');
  });
  return firstFew(p);
}

/** A Natural Earth land file (web/scripts/build-geo.mjs): a FeatureCollection, and its cut lines if it has any. */
export function checkBaseGeo(data: unknown): string[] {
  if (!isObject(data) || data.type !== 'FeatureCollection' || !Array.isArray(data.features)) {
    return ['is not a GeoJSON FeatureCollection'];
  }
  if ('cuts' in data) {
    const cuts = data.cuts;
    const numbers = (v: unknown) => Array.isArray(v) && v.every((n) => isNumber(n));
    if (!isObject(cuts) || !numbers(cuts.lon) || !numbers(cuts.lat)) {
      return ['cuts: should be {lon: [numbers], lat: [numbers]}'];
    }
  }
  return [];
}

// ------------------------------------------------------------------------------------------------------------
// Fetching
// ------------------------------------------------------------------------------------------------------------

export interface SiteData {
  flows: FlowsFile;
  meta: MetaFile;
  network: NetworkFile;
  nominations: NominationsFile;
  outages: OutagesFile;
  storage: StorageFile;
  /** Optional: null when meta.json does not list a "prices" dataset (the TTF panel is then left out). */
  prices: PricesFile | null;
  /** Optional: Phase 3's event study, null when meta.json does not list an "event_study" dataset. */
  event_study: EventStudyFile | null;
  /** The world at 1:50m with the North Sea box cut out. */
  land50m: BaseGeoFile;
  /** The North Sea box at 1:10m. */
  land10mNorthSea: BaseGeoFile;
}

/** One file that could not be used, and why. */
export interface FileProblem {
  file: string;
  problems: string[];
}

/** Thrown by loadSiteData when any file is missing or malformed; the error panel lists every problem. */
export class DataLoadError extends Error {
  constructor(readonly files: FileProblem[]) {
    super(files.map((f) => `${f.file}: ${f.problems.join('; ')}`).join('\n'));
    this.name = 'DataLoadError';
  }
}

// Paths under web/public/. BASE_URL is Vite's `base` ("/" locally, "/north-sea-gas-monitor/" on GitHub Pages),
// so the same code works under any sub-path.
const FILES = {
  flows: {path: 'data/flows.json', check: checkFlows},
  meta: {path: 'data/meta.json', check: checkMeta},
  network: {path: 'data/network.geojson', check: checkNetwork},
  nominations: {path: 'data/nominations.json', check: checkNominations},
  outages: {path: 'data/outages.json', check: checkOutages},
  storage: {path: 'data/storage.json', check: checkStorage},
  land50m: {path: 'geo/land-50m.geojson', check: checkBaseGeo},
  land10mNorthSea: {path: 'geo/land-10m-north-sea.geojson', check: checkBaseGeo},
} as const;

/** Fetch one file and run its check. Resolves to the parsed JSON or to the problems found. */
async function fetchChecked(path: string, check: (data: unknown) => string[]): Promise<{data: unknown} | FileProblem> {
  const url = `${import.meta.env.BASE_URL}${path}`;
  let response: Response;
  try {
    response = await fetch(url);
  } catch (error) {
    return {file: path, problems: [`could not be fetched (${String(error)})`]};
  }
  if (!response.ok) return {file: path, problems: [`HTTP ${response.status} for ${url}`]};
  let data: unknown;
  try {
    data = await response.json();
  } catch {
    // A dev server answers a missing file with its index.html, which is not JSON.
    return {file: path, problems: ['is not valid JSON (the file may be missing and an HTML page served instead)']};
  }
  const problems = check(data);
  return problems.length ? {file: path, problems} : {data};
}

/**
 * Optional files, by meta.json dataset id. One is fetched only when meta.json lists its dataset: meta.json is the
 * index of what was published, so the site never asks for a file that is not there (a 404 would be a console error).
 * Once listed, the file must load and pass its check like any other.
 */
const OPTIONAL = {
  prices: {path: 'data/prices.json', check: checkPrices},
  event_study: {path: 'data/event_study.json', check: checkEventStudy},
} as const;

const isNumberPair: Check = (v) => Array.isArray(v) && v.length === 2 && v.every((n) => isNumber(n));

/** One pydantic `Coefficient`: every number the tables and the calculator read. */
function checkCoefficient(p: string[], path: string, value: unknown) {
  if (!isObject(value)) return void p.push(`${path}: missing or not an object`);
  for (const key of ['estimate', 'se', 'ci_low', 'ci_high', 'p']) expectField(p, `${path}.`, value, key, isNumber, 'a number');
}

/** One pydantic `Estimate` (a row of the methods page's tables). */
function checkEstimate(p: string[], path: string, value: unknown) {
  if (!isObject(value)) return void p.push(`${path}: missing or not an object`);
  expectField(p, `${path}.`, value, 'id', isString, 'a string');
  expectField(p, `${path}.`, value, 'label', isString, 'a string');
  expectField(p, `${path}.`, value, 'h', (v) => v === 1 || v === 3 || v === 5, '1, 3 or 5');
  for (const key of ['n', 'r2', 'max_leverage']) expectField(p, `${path}.`, value, key, isNumber, 'a number');
  expectField(p, `${path}.`, value, 'se_type', oneOf('HC3', 'cluster'), 'HC3 | cluster');
  expectField(p, `${path}.`, value, 'units', oneOf('pct_per_10_mcmd', 'pct_per_10_mcm'), 'pct_per_10_mcmd | pct_per_10_mcm');
  expectField(p, `${path}.`, value, 'significant', isBoolean, 'true or false');
  expectField(p, `${path}.`, value, 'note', orNull(isString), 'a string or null');
  checkCoefficient(p, `${path}.beta`, value.beta);
  checkCoefficient(p, `${path}.gamma`, value.gamma);
  if (!isObject(value.dropped)) p.push(`${path}.dropped: missing`);
}

/** event_study.json (pydantic EventStudyFile): the price panel's calculator and charts, and the methods page. */
export function checkEventStudy(data: unknown): string[] {
  if (!isObject(data)) return ['is not a JSON object'];
  const p: string[] = [];
  for (const key of ['as_of', 'frozen_on', 'frozen_commit']) expectField(p, '', data, key, isString, 'a string');
  for (const key of ['spec', 'findings']) {
    const lines = data[key];
    if (!Array.isArray(lines) || lines.length === 0 || !lines.every((line) => isString(line) && line.trim() !== '')) {
      p.push(`${key}: should be a list of sentences`);
    }
  }
  const sample = data.sample;
  if (!isObject(sample)) p.push('sample: missing');
  else {
    for (const key of ['first_day0', 'last_day0', 'cutoff']) expectField(p, 'sample.', sample, key, isString, 'a string');
    for (const key of ['n_events', 'threshold_mcmd', 'overlap_window_days']) expectField(p, 'sample.', sample, key, isNumber, 'a number');
    if (!Array.isArray(sample.counts)) p.push('sample.counts: missing or not a list');
  }
  checkEstimate(p, 'main', data.main);
  for (const key of ['horizons', 'robustness', 'post_hoc']) {
    if (!Array.isArray(data[key])) p.push(`${key}: missing or not a list`);
    else (data[key] as unknown[]).forEach((e, i) => checkEstimate(p, `${key}[${i}]`, e));
  }
  checkEstimate(p, 'placebo', data.placebo);
  const calc = data.calculator;
  if (!isObject(calc)) p.push('calculator: missing');
  else {
    for (const key of ['alpha', 'beta', 'gamma', 'df_resid', 't_critical', 'lost_unit_mcmd', 'median_lost_mcmd', 'today_gap_pp']) {
      expectField(p, 'calculator.', calc, key, isNumber, 'a number');
    }
    expectField(p, 'calculator.', calc, 'today_gap_day', isString, 'a date string');
    for (const key of ['lost_range_mcmd', 'gap_range_pp']) expectField(p, 'calculator.', calc, key, isNumberPair, '[low, high]');
    const cov = calc.cov;
    if (!Array.isArray(cov) || cov.length !== 3 || !cov.every((row) => Array.isArray(row) && row.length === 3 && row.every((v) => isNumber(v)))) {
      p.push('calculator.cov: should be a 3 x 3 list of numbers');
    }
  }
  if (!Array.isArray(data.event_time) || data.event_time.length !== 2) p.push('event_time: should be a list of two curves');
  else {
    data.event_time.forEach((curve: unknown, i) => {
      if (!isObject(curve) || !Array.isArray(curve.points)) return void p.push(`event_time[${i}]: missing points`);
      expectField(p, `event_time[${i}].`, curve, 'id', oneOf('main', 'placebo'), 'main | placebo');
      curve.points.forEach((point: unknown, j) => {
        if (!isObject(point)) return void p.push(`event_time[${i}].points[${j}]: not an object`);
        for (const key of ['day', 'mean', 'lower', 'upper', 'n']) expectField(p, `event_time[${i}].points[${j}].`, point, key, isNumber, 'a number');
      });
    });
  }
  for (const [block, keys] of [
    ['permutation', ['n_draws', 'beta_real', 'p_two_sided', 'percentile', 'draws_low', 'draws_high', 'n_days_pool']],
    ['power', ['mde_pct_per_10_mcmd', 'mde_analytic', 'sigma_daily_pct', 'n']],
  ] as const) {
    const value = data[block];
    if (!isObject(value)) p.push(`${block}: missing`);
    else for (const key of keys) expectField(p, `${block}.`, value, key, isNumber, 'a number');
  }
  return firstFew(p);
}

/** Load every file the site needs, in parallel, then the optional ones meta.json lists. Throws DataLoadError. */
export async function loadSiteData(): Promise<SiteData> {
  const keys = Object.keys(FILES) as (keyof typeof FILES)[];
  const results = await Promise.all(keys.map((key) => fetchChecked(FILES[key].path, FILES[key].check)));
  const failed = results.filter((r): r is FileProblem => 'problems' in r);
  if (failed.length) throw new DataLoadError(failed);
  const byKey: Record<string, unknown> = Object.fromEntries(keys.map((key, i) => [key, (results[i] as {data: unknown}).data]));
  const listed = (byKey.meta as MetaFile).datasets;
  const optional = (Object.keys(OPTIONAL) as (keyof typeof OPTIONAL)[]).filter((key) => key in listed);
  const extra = await Promise.all(optional.map((key) => fetchChecked(OPTIONAL[key].path, OPTIONAL[key].check)));
  const failedExtra = extra.filter((r): r is FileProblem => 'problems' in r);
  if (failedExtra.length) throw new DataLoadError(failedExtra);
  for (const key of Object.keys(OPTIONAL)) byKey[key] = null;
  optional.forEach((key, i) => (byKey[key] = (extra[i] as {data: unknown}).data));
  // The checks above passed, so the cast says what we have verified (the fields the site reads); the rest of
  // each file is as the pipeline's pydantic models wrote it.
  return byKey as unknown as SiteData;
}
