// The simulator's UI: the URL state, the live nominations, the asset search, the map roles, and the panel rendered
// to HTML (no browser) in both views for every preset: the words the brief requires are there, "will" is not.
import {renderToStaticMarkup} from 'react-dom/server';
import {afterEach, describe, expect, it, vi} from 'vitest';
import {realMeta, realNominations, realSimulatorParams} from '../../test/realData';
import {tinyParams} from '../../test/simFixture';
import {snapshotNominations} from '../../sim/network';
import {PRESETS, decodeScenario, defaultScenario, encodeScenario} from '../../sim/scenario';
import {simulate} from '../../sim/simulate';
import {labelSide, simRoles} from '../../map/simOverlay';
import {Legend} from '../Legend';
import {OutagesPanel} from '../panels/Panels';
import {fold, searchAssets} from './AssetPicker';
import {SimulatorPanel, activePreset} from './SimulatorPanel';
import {hashAssetId, isSimHash, liveNominations, writeHash} from './simState';

const params = realSimulatorParams();
const meta = realMeta();
const nominations = realNominations();
const text = (html: string) =>
  html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('the URL', () => {
  it('knows the simulator hashes and nothing else', () => {
    expect(['#sim', '#sim=kollsnes&d=3', '#sim&x=1'].map(isSimHash)).toEqual([true, true, true]);
    expect(['', '#', '#methods', '#simulator', '#sims=1'].map(isSimHash)).toEqual([false, false, false, false, false]);
    expect(hashAssetId('#sim=nowhere&d=3')).toBe('nowhere');
    expect(hashAssetId('#sim')).toBeNull();
    expect(hashAssetId('#methods')).toBeNull();
  });

  it('round-trips a scenario changed in the panel through the hash', () => {
    const changed = {...defaultScenario('nyhamna'), durationDays: 9.5, lngCoverPct: 25, lagDays: 1, euOnly: true};
    expect(decodeScenario(`#${encodeScenario(changed)}`, params)).toEqual(changed);
  });

  afterEach(() => vi.unstubAllGlobals());

  it('pushes when the simulator opens or closes, replaces on every change, and tells useHash', () => {
    const calls: string[] = [];
    vi.stubGlobal('HashChangeEvent', class extends Event {});
    vi.stubGlobal('window', {
      location: {pathname: '/north-sea-gas-monitor/', search: ''},
      history: {pushState: (_s: unknown, _t: string, url: string) => calls.push(`push ${url}`),
        replaceState: (_s: unknown, _t: string, url: string) => calls.push(`replace ${url}`)},
      dispatchEvent: (event: Event) => calls.push(`event ${event.type}`),
    });
    writeHash('sim', 'push');
    writeHash('sim=kollsnes&d=3', 'replace');
    writeHash('', 'push');
    expect(calls).toEqual([
      'push /north-sea-gas-monitor/#sim', 'event hashchange',
      'replace /north-sea-gas-monitor/#sim=kollsnes&d=3', 'event hashchange',
      'push /north-sea-gas-monitor/', 'event hashchange',
    ]);
  });
});

describe('live nominations', () => {
  it('start from the nominations.json the map shows, and name any exit taken from the snapshot', () => {
    const {values, fromSnapshot} = liveNominations(params, nominations);
    for (const exit of nominations.exits) if (exit.id in values) expect(values[exit.id]).toBe(exit.nomination_mcmd);
    expect(Object.keys(values).sort()).toEqual(params.exits.map((x) => x.id).sort());
    const without = {...nominations, exits: nominations.exits.filter((x) => x.id !== 'segal')};
    expect(liveNominations(params, without).fromSnapshot).toEqual(['SEGAL (St Fergus)']);
    expect(fromSnapshot).toEqual([]);
  });
});

describe('the asset search', () => {
  it('ignores accents and case, groups by kind and lists the unmodelled with their reason', () => {
    expect(fold('Kårstø')).toBe('karsto');
    const hits = searchAssets(params.assets, 'karsto');
    expect(hits.flatMap((g) => g.assets.map((a) => a.id))).toContain('kaarstoe');
    const all = searchAssets(params.assets, '');
    expect(all.reduce((n, g) => n + g.assets.length, 0)).toBe(params.assets.length);
    for (const group of all) {
      const flags = group.assets.map((a) => a.modelled);
      expect(flags).toEqual([...flags].sort((a, b) => Number(b) - Number(a)));
    }
    expect(searchAssets(params.assets, 'zzzz')).toEqual([]);
  });
});

describe('the map during a simulation', () => {
  const tiny = tinyParams();
  const start = tiny.baseline.variants[0]!.days[0]!.date;
  it('draws the cut pipeline, the rerouted line, what stops more and each landing point\'s change', () => {
    const result = simulate(tiny, snapshotNominations(tiny), {...defaultScenario('a'), start}, start);
    const roles = simRoles(result, tiny);
    expect(roles.cutLines).toEqual(['a']);
    expect(roles.reroutedLines).toEqual(['b']);
    expect(roles.bottleneckPoints).toEqual(['e2']);
    expect(roles.exits).toEqual([{id: 'e1', delta: -25}, {id: 'e2', delta: 15}]);
  });

  it('marks an uprated field and its bottleneck, and no cut line', () => {
    const result = simulate(tiny, snapshotNominations(tiny), {...defaultScenario('f'), mode: 'uprate', volume: 30, start}, start);
    const roles = simRoles(result, tiny);
    expect(roles.cutLines).toEqual([]);
    expect(roles.assetPoints).toEqual(['f']);
    expect(roles.bottleneckPoints).toEqual(['p']);
  });

  it('puts change labels on the other side from the landing labels, nudged further apart', () => {
    expect(labelSide('st-fergus').left).toBe(false);
    expect(labelSide('emden')).toEqual({left: true, nudge: 7 * 1.6});
  });
});

describe('the simulator panel', () => {
  const noms = liveNominations(params, nominations).values;
  const today = nominations.gas_day;
  const render = (scenario: (typeof PRESETS)[number]['scenario'] | null, mode: 'simple' | 'trader') => {
    const result = scenario ? simulate(params, noms, scenario, today) : null;
    return renderToStaticMarkup(
      <SimulatorPanel load={{status: 'ready', params}} scenario={scenario} result={result} problem={null} today={today}
        fromSnapshot={[]} onChange={() => undefined} onBack={() => undefined} meta={meta} mode={mode} />,
    );
  };

  for (const preset of PRESETS) {
    for (const mode of ['simple', 'trader'] as const) {
      it(`${preset.id}, ${mode}: sentence, table, storage, price or its absence, flags, assumptions; never "will"`, () => {
        const result = simulate(params, noms, preset.scenario, today);
        const html = render(preset.scenario, mode);
        const words = text(html);
        expect(words).toContain('Back to live');
        expect(words).toContain(text(mode === 'simple' ? result.sentence.simple : result.sentence.trader));
        expect(words).toContain('Landing points, mcm/d');
        expect(words).toContain('EU storage');
        expect(words).toContain('TWh/mcm');
        for (const a of params.assumptions) expect(words).toContain(a.id);
        expect(words).toContain('Data: GIE (Gas Infrastructure Europe) AGSI+');
        if (result.price?.range) {
          expect(words).toContain(text(mode === 'simple' ? result.price.sentence.simple : result.price.sentence.trader));
          expect(words).toContain('95% band');
          expect(words).not.toContain('Outside the data:');
        } else if (result.price) {
          // Outside the data (Phase 4.6): no number and no band, the sample's end named, the closest real outages.
          expect(words).toContain(text(mode === 'simple' ? result.price.sentence.simple : result.price.sentence.trader));
          const priceBlock = words.slice(words.indexOf(' Price '), words.indexOf(' Flags '));
          expect(priceBlock).toContain('No price range');
          expect(priceBlock).not.toContain('95% band');
          expect(html).not.toContain('move-number');
          expect(words.includes('Outside the data:')).toBe(result.flags.some((f) => f.level === 'extrapolation'));
        }
        if (result.price) {
          expect(words).toContain('Closest real outages by size');
          for (const c of result.price.closest) expect(words).toContain(text(mode === 'simple' ? c.text.simple : c.text.trader));
        } else {
          expect(words).toContain('No price range');
        }
        expect(words).not.toMatch(/\bwill\b/i);
        expect(html).toContain('aria-pressed="true"');
      });
    }
  }

  it('says when it is loading, and when it cannot load', () => {
    const props = {scenario: null, result: null, problem: null, today, fromSnapshot: [], onChange: () => undefined,
      onBack: () => undefined, meta, mode: 'simple' as const};
    expect(text(renderToStaticMarkup(<SimulatorPanel load={{status: 'loading'}} {...props} />))).toContain('Loading the simulator');
    expect(text(renderToStaticMarkup(<SimulatorPanel load={{status: 'error', message: 'broken'}} {...props} />))).toContain('could not load: broken');
  });

  it('opens on the asset list when no asset is chosen, with the unmodelled ones and their reasons', () => {
    const words = text(render(null, 'simple'));
    expect(words).toContain('assets to simulate');
    const off = params.assets.find((a) => !a.modelled)!;
    expect(words).toContain(`${off.name} not modelled: ${off.reason}`);
  });

  it('knows which preset is on', () => {
    expect(activePreset(PRESETS[1]!.scenario)?.id).toBe(PRESETS[1]!.id);
    expect(activePreset({...PRESETS[1]!.scenario, durationDays: 4})).toBeUndefined();
  });
});

describe('around the panel', () => {
  it('the outage panel has a working "Simulate an outage" button', () => {
    const html = renderToStaticMarkup(
      <OutagesPanel asOf="2026-12-10T05:00:00Z" meta={meta} now={Date.parse('2026-12-10T12:00:00Z')} inForce={[]} upcoming={[]}
        dismissed={[]} showDismissed={false} onShowDismissed={() => undefined} names={new Map()} unplaced={[]}
        onSelect={() => undefined} mode="simple" onSimulate={() => undefined} />,
    );
    expect(html).toMatch(/<button type="button" class="simulate-button">Simulate an outage<\/button>/);
    expect(html).not.toContain('aria-disabled');
  });

  it('the legend swaps the outage ring for the simulation key while simulating', () => {
    expect(text(renderToStaticMarkup(<Legend />))).toContain('Orange ring');
    const sim = text(renderToStaticMarkup(<Legend simulating />));
    expect(sim).not.toContain('Orange ring');
    expect(sim).toContain('Red, dashed');
    expect(sim).toContain('Yellow, dotted');
  });
});
