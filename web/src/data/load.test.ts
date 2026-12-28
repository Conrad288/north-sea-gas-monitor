import {afterEach, describe, expect, it, vi} from 'vitest';
import {
  checkBaseGeo,
  checkEventStudy,
  checkFlows,
  checkMeta,
  checkNetwork,
  checkNominations,
  checkOutages,
  checkPriceOutlook,
  checkPrices,
  checkSimulatorParams,
  checkStorage,
  DataLoadError,
  loadSimulatorParams,
  loadSiteData,
} from './load';
import {copy, flows, land, meta, network, nominations, outages, prices, storage} from '../test/fixtures';
import {realEventStudy, realMeta, realPriceOutlook, realSimulatorParams} from '../test/realData';

describe('checkFlows', () => {
  it('accepts a good file', () => {
    expect(checkFlows(flows)).toEqual([]);
  });

  it('names a missing field', () => {
    const broken = copy(flows) as unknown as Record<string, unknown>;
    delete broken.latest_gas_day;
    expect(checkFlows(broken)).toEqual(['latest_gas_day: missing']);
  });

  it('accepts a null flow (a point outside the total with no value)', () => {
    const file = copy(flows);
    expect(file.points[1]!.flow_mcmd).toBeNull();
    expect(checkFlows(file)).toEqual([]);
  });

  it('rejects a flow that is not a number', () => {
    const broken = copy(flows) as unknown as {points: Record<string, unknown>[]};
    broken.points[0]!.flow_mcmd = '67.4';
    expect(checkFlows(broken)).toEqual(['points[0].flow_mcmd: should be a number (mcm/d) or null, got "67.4"']);
  });

  it('rejects something that is not an object (e.g. an HTML page parsed as a string)', () => {
    expect(checkFlows('<!doctype html>')).toEqual(['is not a JSON object']);
    expect(checkFlows(null)).toEqual(['is not a JSON object']);
  });

  it('accepts a null Norway total in the history (a gap in the sparkline) and rejects a missing history', () => {
    const file = copy(flows);
    file.history[0]!.norway_total_mcmd = null;
    expect(checkFlows(file)).toEqual([]);
    const broken = copy(flows) as unknown as Record<string, unknown>;
    delete broken.history;
    expect(checkFlows(broken)).toEqual(['history: missing or not a list']);
  });
});

describe('checkMeta', () => {
  it('accepts a good file', () => {
    expect(checkMeta(meta)).toEqual([]);
  });

  it("requires the network's licence credit", () => {
    const broken = copy(meta);
    delete broken.datasets.network!.credit;
    expect(checkMeta(broken)).toEqual(['datasets.network.credit: missing']);
  });

  it('names a missing dataset', () => {
    const broken = copy(meta);
    delete broken.datasets.flows;
    expect(checkMeta(broken)).toEqual(['datasets.flows: missing']);
  });

  it("requires GIE's credit for the storage data", () => {
    const broken = copy(meta);
    delete broken.datasets.storage!.credit;
    expect(checkMeta(broken)).toEqual(['datasets.storage.credit: missing']);
  });

  it('accepts a missing checked_at (before the first daily run) but not a wrong type', () => {
    const file = copy(meta);
    delete file.checked_at;
    expect(checkMeta(file)).toEqual([]);
    expect(checkMeta({...copy(meta), checked_at: 5})).toEqual(['checked_at: should be a timestamp string or null, got 5']);
    expect(checkMeta({...copy(meta), outages_checked_at: 5})).toEqual([
      'outages_checked_at: should be a timestamp string or null, got 5',
    ]);
  });

  it('requires the nominations dataset; prices are optional, but need their label when listed', () => {
    const noNominations = copy(meta);
    delete noNominations.datasets.nominations;
    expect(checkMeta(noNominations)).toEqual(['datasets.nominations: missing']);
    const noPrices = copy(meta);
    delete noPrices.datasets.prices;
    expect(checkMeta(noPrices)).toEqual([]);
    const unlabelled = copy(meta);
    delete unlabelled.datasets.prices!.credit;
    expect(checkMeta(unlabelled)).toEqual(['datasets.prices.credit: missing']);
  });
});

describe('checkNominations', () => {
  it('accepts a good file', () => {
    expect(checkNominations(nominations)).toEqual([]);
  });

  it('names a wrong kind and a missing total', () => {
    const broken = copy(nominations) as unknown as Record<string, unknown> & {exits: Record<string, unknown>[]};
    delete broken.ncs_total_mcmd;
    broken.exits[3]!.kind = 'uk';
    expect(checkNominations(broken)).toEqual([
      'ncs_total_mcmd: missing',
      'exits[3] (segal).kind: should be landing_point | segal | other, got "uk"',
    ]);
  });
});

describe('checkPrices', () => {
  it('accepts a good file', () => {
    expect(checkPrices(prices)).toEqual([]);
  });

  it('rejects an empty series and a close that is not a number', () => {
    expect(checkPrices({...copy(prices), series: []})).toEqual(['series: missing, empty or not a list']);
    const broken = copy(prices) as unknown as {series: Record<string, unknown>[]};
    broken.series[0]!.close = null;
    expect(checkPrices(broken)).toEqual(['series[0].close: should be a number (EUR/MWh), got null']);
  });
});

describe('loadSiteData', () => {
  afterEach(() => vi.unstubAllGlobals());

  /** A fake server: the files by path; anything else is a 404. Records every URL asked for. */
  const serve = (files: Record<string, unknown>) => {
    const asked: string[] = [];
    vi.stubGlobal('fetch', async (url: string) => {
      asked.push(url);
      const name = Object.keys(files).find((path) => url.endsWith(path));
      return name ? new Response(JSON.stringify(files[name])) : new Response('not found', {status: 404});
    });
    return asked;
  };
  const required = {
    'data/flows.json': flows,
    'data/network.geojson': network,
    'data/nominations.json': nominations,
    'data/outages.json': outages,
    'data/storage.json': storage,
    'geo/land-50m.geojson': land,
    'geo/land-10m-north-sea.geojson': land,
    'geo/borders-50m-europe.geojson': land,
  };

  it('fetches prices.json only when meta.json lists the dataset (so no 404 in the console)', async () => {
    const withoutPrices = copy(meta);
    delete withoutPrices.datasets.prices;
    const asked = serve({...required, 'data/meta.json': withoutPrices});
    const data = await loadSiteData();
    expect(data.prices).toBeNull();
    expect(asked.some((url) => url.endsWith('prices.json'))).toBe(false);
  });

  it('fetches event_study.json (Phase 3) only when meta.json lists it', async () => {
    const asked = serve({...required, 'data/meta.json': meta, 'data/prices.json': prices});
    expect((await loadSiteData()).event_study).toBeNull();
    expect(asked.some((url) => url.endsWith('event_study.json'))).toBe(false);

    const study = realEventStudy();
    const listed = copy(meta);
    listed.datasets.event_study = realMeta().datasets.event_study!;
    serve({...required, 'data/meta.json': listed, 'data/prices.json': prices, 'data/event_study.json': study});
    expect((await loadSiteData()).event_study?.main.n).toBe(study.main.n);
  });

  it('checks a listed event_study entry (GIE credit included) and file', () => {
    const listed = copy(meta) as unknown as {datasets: Record<string, unknown>};
    listed.datasets.event_study = {name: 'Event study', as_of: '2026-12-09T00:00:00Z', source_url: 'https://example.org'};
    expect(checkMeta(listed)).toEqual(['datasets.event_study.credit: missing']);
    expect(realMeta().datasets.event_study?.credit).toContain('Data: GIE (Gas Infrastructure Europe) AGSI+');
    expect(checkEventStudy(realEventStudy())).toEqual([]);
    expect(checkEventStudy([])).toEqual(['is not a JSON object']);
    const broken = copy(realEventStudy());
    (broken.calculator as {cov: unknown}).cov = [[1, 2], [3, 4]];
    delete (broken.main.beta as Partial<typeof broken.main.beta>).ci_low;
    (broken as {findings: unknown}).findings = ['fine', ''];
    expect(checkEventStudy(broken)).toEqual([
      'findings: should be a list of sentences',
      'main.beta.ci_low: missing',
      'calculator.cov: should be a 3 x 3 list of numbers',
    ]);
  });

  it('checks a listed price_outlook entry (both credits) and file', () => {
    expect(checkPriceOutlook(realPriceOutlook())).toEqual([]);
    const listed = copy(realMeta());
    expect(checkMeta(listed)).toEqual([]);
    delete listed.datasets.price_outlook!.credit;
    expect(checkMeta(listed)).toEqual(['datasets.price_outlook.credit: missing']);

    const broken = copy(realPriceOutlook());
    // Set here, not taken from the file: late in a contract's life it has no 5-day range.
    const two = ([50, 80] as const).map((level) => ({level, low: 60, high: 70}));
    broken.horizons[0] = {...broken.horizons[0]!, h: 5, target_date: '2026-12-29', bands: two, unavailable_reason: null};
    broken.backtest.rows.pop();
    delete (broken as Partial<typeof broken>).close;
    expect(checkPriceOutlook(broken)).toEqual([
      'close: missing',
      'horizons[0].bands: should be the 50, 80 and 95% bands',
      'backtest.rows: should be 6 rows',
    ]);

    // A contract with no trading days left has no range: a reason instead, and an empty fan.
    const expired = copy(realPriceOutlook());
    expired.horizons = expired.horizons.map((h) => ({...h, h: null, target_date: null, bands: [], unavailable_reason: 'expires today'}));
    expired.fan = [];
    expect(checkPriceOutlook(expired)).toEqual([]);
  });

  it('checks the simulator_params entry (GIE credit included) and file, and loads the file on demand', async () => {
    const listed = copy(meta) as unknown as {datasets: Record<string, unknown>};
    listed.datasets.simulator_params = {name: 'Simulator', as_of: '2026-12-09T05:00:00Z', source_url: 'https://example.org'};
    expect(checkMeta(listed)).toEqual(['datasets.simulator_params.credit: missing']);
    expect(realMeta().datasets.simulator_params?.credit).toContain('Data: GIE (Gas Infrastructure Europe) AGSI+');
    const params = realSimulatorParams();
    expect(checkSimulatorParams(params)).toEqual([]);
    expect(checkSimulatorParams('<html>')).toEqual(['is not a JSON object']);
    const broken = copy(params);
    broken.edges[0] = {...broken.edges[0]!, to_node: 'atlantis'};
    broken.assets[0] = {...broken.assets[0]!, edges: ['nowhere']};
    (broken.price as {cov: unknown}).cov = [[1]];
    expect(checkSimulatorParams(broken)).toEqual([
      'edges[0].to_node: "atlantis" is not a node',
      'assets[0].edges: unknown edge',
      'price.cov: should be a 3 x 3 list of numbers',
    ]);
    const asked = serve({'data/simulator_params.json': params});
    expect((await loadSimulatorParams()).exits).toHaveLength(params.exits.length);
    expect(asked).toHaveLength(1);
    serve({});
    await expect(loadSimulatorParams()).rejects.toBeInstanceOf(DataLoadError);
  });

  it('loads prices.json when listed, and fails loudly if a listed file is missing', async () => {
    serve({...required, 'data/meta.json': meta, 'data/prices.json': prices});
    expect((await loadSiteData()).prices?.series).toHaveLength(5);
    serve({...required, 'data/meta.json': meta});
    await expect(loadSiteData()).rejects.toBeInstanceOf(DataLoadError);
  });
});

describe('checkOutages', () => {
  it('accepts a good file', () => {
    expect(checkOutages(outages)).toEqual([]);
  });

  it('names the record and field that are wrong', () => {
    const broken = copy(outages) as unknown as {records: Record<string, unknown>[]};
    delete broken.records[0]!.topology_id;
    broken.records[1]!.status = 'Cancelled';
    expect(checkOutages(broken)).toEqual([
      'records[0] (troll-planned).topology_id: missing',
      'records[1] (troll-unplanned).status: should be Active | Dismissed | Inactive, got "Cancelled"',
    ]);
  });
});

describe('checkStorage', () => {
  it('accepts a good file, a day without a 5-year band included', () => {
    expect(checkStorage(storage)).toEqual([]);
  });

  it('rejects an empty series and a wrong status', () => {
    expect(checkStorage({...copy(storage), series: []})).toEqual(['series: missing, empty or not a list']);
    const broken = copy(storage) as unknown as {series: Record<string, unknown>[]};
    broken.series[2]!.status = 'X';
    expect(checkStorage(broken)).toEqual(['series[2].status: should be E | C | N, got "X"']);
  });
});

describe('checkNetwork', () => {
  it('accepts a good file, groups with a null geometry included', () => {
    expect(checkNetwork(network)).toEqual([]);
  });

  it('rejects an unknown feature type', () => {
    const broken = copy(network) as unknown as {features: {properties: Record<string, unknown>}[]};
    broken.features[0]!.properties.type = 'platform';
    const problems = checkNetwork(broken);
    expect(problems).toHaveLength(1);
    expect(problems[0]).toMatch(/^features\[0\] \(troll\)\.type: should be field \| plant/);
  });

  it('rejects a tier other than trunk, feeder or null', () => {
    const broken = copy(network) as unknown as {features: {properties: Record<string, unknown>}[]};
    broken.features[2]!.properties.tier = 'main';
    expect(checkNetwork(broken)).toEqual(['features[2] (statpipe).tier: should be trunk, feeder or null, got "main"']);
  });

  it('rejects a direction other than downstream, unknown or null', () => {
    const broken = copy(network) as unknown as {features: {properties: Record<string, unknown>}[]};
    broken.features[2]!.properties.direction = 'upstream';
    expect(checkNetwork(broken)).toEqual([
      'features[2] (statpipe).direction: should be downstream, unknown or null, got "upstream"',
    ]);
  });

  it('rejects a malformed geometry', () => {
    const broken = copy(network) as unknown as {features: {geometry: unknown}[]};
    broken.features[2]!.geometry = {type: 'Line', coordinates: []};
    expect(checkNetwork(broken)[0]).toMatch(/^features\[2\] \(statpipe\)\.geometry: should be null or a GeoJSON/);
  });

  it('lists the first 8 problems and counts the rest', () => {
    const broken = copy(network) as unknown as {features: {properties: Record<string, unknown>}[]};
    for (const feature of broken.features) delete feature.properties.name;
    const problems = checkNetwork(broken);
    expect(problems).toHaveLength(9);
    expect(problems[8]).toBe('... and 2 more');
  });
});

describe('checkBaseGeo', () => {
  it('accepts a land file with cut lines', () => {
    expect(checkBaseGeo(land)).toEqual([]);
  });

  it('rejects malformed cut lines', () => {
    expect(checkBaseGeo({...copy(land), cuts: {lon: ['30'], lat: []}})).toEqual([
      'cuts: should be {lon: [numbers], lat: [numbers]}',
    ]);
  });
});
