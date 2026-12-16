import {describe, expect, it} from 'vitest';
import {realSimulatorParams} from '../test/realData';
import {PRESETS, TROLL_OVERRUN_DAYS, TROLL_PLANNED, decodeScenario, defaultScenario, encodeScenario, type Scenario} from './scenario';

const params = realSimulatorParams();

describe('the #sim= URL', () => {
  it('round-trips every preset and a scenario with every setting changed', () => {
    const full: Scenario = {assetId: 'troll', mode: 'uprate', volume: 12.5, durationDays: 9, start: '2027-01-15', lngCoverPct: 40,
      lagDays: 2, euOnly: true, baseline: 'ex2022'};
    for (const scenario of [...PRESETS.map((p) => p.scenario), full]) {
      expect(decodeScenario(`#${encodeScenario(scenario)}`, params)).toEqual(scenario);
    }
  });

  it('leaves defaults out', () => {
    expect(encodeScenario(defaultScenario('kollsnes'))).toBe('sim=kollsnes&d=3');
  });

  it('refuses unknown and unmodelled assets, and a hash with no scenario', () => {
    expect(decodeScenario('#sim=nowhere', params)).toBeNull();
    const unmodelled = params.assets.find((a) => !a.modelled)!;
    expect(decodeScenario(`#sim=${unmodelled.id}`, params)).toBeNull();
    expect(decodeScenario('#methods', params)).toBeNull();
    expect(decodeScenario('', params)).toBeNull();
  });

  it('pulls values into range and falls back on anything unreadable', () => {
    const s = decodeScenario('#sim=kollsnes&v=-4&d=9999&lng=250&lag=7&start=tomorrow&mode=sideways&base=1999', params)!;
    expect(s.volume).toBe(0.1);
    expect(s.durationDays).toBe(365);
    expect(s.lngCoverPct).toBe(100);
    expect(s.lagDays).toBe(3);
    expect(s.start).toBeNull();
    expect(s.mode).toBe('cut');
    expect(s.baseline).toBe('all');
    expect(decodeScenario('#sim=kollsnes&d=abc', params)!.durationDays).toBe(3);
  });

  it('does not uprate what cannot be uprated', () => {
    expect(decodeScenario('#sim=europipe-ii&mode=uprate', params)!.mode).toBe('cut');
  });
});

describe('presets', () => {
  it('name modelled assets whose sourced capacities are the ones capacities.csv gives', () => {
    const expected: Record<string, number> = {kollsnes: 158.3, nyhamna: 80, 'europipe-ii': 73.5, kaarstoe: 97.6, troll: 141.6};
    for (const preset of PRESETS) {
      const asset = params.assets.find((a) => a.id === preset.scenario.assetId)!;
      expect(asset.modelled, preset.id).toBe(true);
      expect(asset.capacity_mcmd, preset.id).toBe(expected[asset.id]);
      const record = params.capacities.find((c) => c.id === asset.id);
      if (asset.kind !== 'pipeline') expect(record?.capacity_mcmd, preset.id).toBe(expected[asset.id]);
    }
  });

  it('match the brief: durations, the uprate and the September overrun', () => {
    const byId = Object.fromEntries(PRESETS.map((p) => [p.id, p.scenario]));
    expect(byId['kollsnes-3d']!.durationDays).toBe(3);
    expect(byId['nyhamna-2w']!.durationDays).toBe(14);
    expect(byId['europipe-ii-1w']!.durationDays).toBe(7);
    expect(byId['kaarstoe-5d']!.durationDays).toBe(5);
    expect(byId['troll-plus-10']).toMatchObject({mode: 'uprate', volume: 10});
    // Troll's planned works end on 18 September 2027 (docs/domain.md); the overrun is the 7 days after it.
    expect(byId['troll-overrun']).toMatchObject({assetId: 'troll', mode: 'cut', start: '2027-09-19', durationDays: TROLL_OVERRUN_DAYS});
    const dayAfter = new Date(`${TROLL_PLANNED.last}T00:00:00Z`);
    dayAfter.setUTCDate(dayAfter.getUTCDate() + 1);
    expect(byId['troll-overrun']!.start).toBe(dayAfter.toISOString().slice(0, 10));
    expect(TROLL_OVERRUN_DAYS).toBe(7);
    // A planned outage is never a preset (A-planned): no preset starts inside the planned window.
    for (const p of PRESETS) {
      const start = p.scenario.start;
      if (start) expect(start >= TROLL_PLANNED.first && start <= TROLL_PLANNED.last, p.id).toBe(false);
    }
  });
});
