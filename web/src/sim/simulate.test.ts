import {describe, expect, it} from 'vitest';
import {realSimulatorParams} from '../test/realData';
import {tinyParams} from '../test/simFixture';
import {snapshotNominations} from './network';
import {PRESETS, defaultScenario} from './scenario';
import {ScenarioError, simulate} from './simulate';

const params = realSimulatorParams();
const noms = snapshotNominations(params);
const today = params.nominations.gas_day;
const words = (r: ReturnType<typeof simulate>) => [r.sentence.simple, r.sentence.trader, r.price?.sentence.simple ?? '',
  r.price?.sentence.trader ?? '', ...(r.price?.closest.map((c) => c.text.simple) ?? []), ...r.flags.map((f) => f.text)];

describe('simulate on the hand-checked network', () => {
  const tiny = tinyParams();
  const tinyNoms = snapshotNominations(tiny);
  const start = tiny.baseline.variants[0]!.days[0]!.date;

  it('counts only EU landing points when asked, and says why', () => {
    const all = simulate(tiny, tinyNoms, {...defaultScenario('f'), volume: 30, start}, start);
    const eu = simulate(tiny, tinyNoms, {...defaultScenario('f'), volume: 30, start, euOnly: true}, start);
    expect(all.countedLossMcmd).toBeCloseTo(30, 9);
    expect(eu.countedLossMcmd).toBeCloseTo(5, 9);
    expect(eu.flags.map((f) => f.id)).toContain('eu-only');
    expect(eu.flags.find((f) => f.id === 'eu-only')!.text).toContain('E1');
  });

  it('flags gas that is not flowing, rerouting as "up to", and pipes with no capacity', () => {
    const cut = simulate(tiny, tinyNoms, {...defaultScenario('a'), start}, start);
    expect(cut.flags.map((f) => f.id)).toEqual(expect.arrayContaining(['not-flowing', 'up-to']));
    const uprate = simulate(tiny, tinyNoms, {...defaultScenario('g'), mode: 'uprate', start}, start);
    expect(uprate.price).toBeNull();
    expect(uprate.flags.map((f) => f.id)).toEqual(expect.arrayContaining(['unconstrained', 'no-price-uprate', 'output-unknown']));
  });

  it('refuses an unmodelled asset with its reason', () => {
    expect(() => simulate(tiny, tinyNoms, defaultScenario('x'), start)).toThrow(ScenarioError);
    expect(() => simulate(tiny, tinyNoms, defaultScenario('x'), start)).toThrow('No published capacity');
  });

  it('moves a start date outside the storage path to its end, and says so', () => {
    const result = simulate(tiny, tinyNoms, {...defaultScenario('f'), start: '2040-01-01'}, start);
    expect(result.flags.map((f) => f.id)).toContain('start-moved');
  });
});

describe('simulate on the real network', () => {
  it('runs every preset with a sentence, a storage path and (for a cut) a price band or "Outside the data"', () => {
    for (const preset of PRESETS) {
      const r = simulate(params, noms, preset.scenario, today);
      expect(r.sentence.simple.length, preset.id).toBeGreaterThan(40);
      expect(r.storage.path.length).toBe(params.baseline.variants[0]!.days.length);
      if (preset.scenario.mode === 'cut') {
        const price = r.price!;
        expect(price.closest.length, preset.id).toBe(3);
        if (price.range) {
          expect(price.range.low).toBeLessThanOrEqual(price.range.mean);
          expect(price.range.high).toBeGreaterThanOrEqual(price.range.mean);
          expect(price.sentence.simple).toMatch(/^In past outages of this size, the front-month price/);
        } else {
          expect(price.sentence.simple, preset.id).toMatch(/^Outside the data: /);
        }
      }
    }
  });

  it('shows no band for Kollsnes (158.3 mcm/d) and a band for Nyhamna 2 weeks (inside the data)', () => {
    const run = (id: string) => simulate(params, noms, PRESETS.find((p) => p.id === id)!.scenario, today).price!;
    const kollsnes = run('kollsnes-3d');
    expect(kollsnes.range).toBeNull();
    expect(kollsnes.sentence.simple).toMatch(/^Outside the data: the largest outage in the sample was 86 mcm\/d \(Kårstø, 23 Sep 2024\)\. The model can't say what a 158\.3 mcm\/d outage would do\.$/);
    expect(run('nyhamna-2w').range).not.toBeNull();
  });

  it('says when gas meant for the UK is counted, and not when only EU landing points count', () => {
    const scenario = {...defaultScenario('kollsnes'), durationDays: 3};
    const all = simulate(params, noms, scenario, today).sentence;
    const eu = simulate(params, noms, {...scenario, euOnly: true}, today).sentence;
    expect(all.simple).toContain('EU storage, counting gas meant for the UK (assuming the UK replaces it from the continent), would be');
    expect(all.trader).toContain('pp EU storage, counting UK-bound gas)');
    expect(eu.simple).toContain(' EU storage would be ');
    expect(eu.simple).not.toContain('meant for the UK');
    expect(eu.trader).toContain('pp EU storage)');
  });

  it('flags the presets the event study did not see as extrapolations', () => {
    const run = (id: string) => simulate(params, noms, PRESETS.find((p) => p.id === id)!.scenario, today);
    const ids = (id: string) => run(id).flags.filter((f) => f.level === 'extrapolation').map((f) => f.id);
    expect(ids('kollsnes-3d')).toEqual(['volume-extrapolation']); // 158.3 > 86 mcm/d
    expect(ids('kaarstoe-5d')).toEqual(['volume-extrapolation']); // 97.6
    expect(ids('nyhamna-2w')).toEqual([]); // 80 mcm/d for 14 days: inside
    expect(ids('troll-overrun')).toEqual(['volume-extrapolation']); // 141.6 mcm/d for 7 days: the size only
  });

  it('never says "will", in any sentence or flag, for any asset', () => {
    for (const asset of params.assets.filter((a) => a.modelled)) {
      const runs = [simulate(params, noms, {...defaultScenario(asset.id), durationDays: 20, lagDays: 1, euOnly: true}, today)];
      if (asset.can_uprate) runs.push(simulate(params, noms, {...defaultScenario(asset.id), mode: 'uprate', volume: 300}, today));
      for (const r of runs) for (const text of words(r)) expect(text, asset.id).not.toMatch(/\bwill\b/i);
    }
  });
});
