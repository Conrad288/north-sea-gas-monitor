import {describe, expect, it} from 'vitest';
import type {SimPrice} from '../types/contracts';
import {realEventStudy, realSimulatorParams} from '../test/realData';
import {formatSigned} from '../format';
import {CLOSEST_COUNT, closestOutages, outsideVolume, priceRange, sampleYears} from './price';

const params = realSimulatorParams();
const price = params.price;
const names = new Map(params.assets.map((a) => [a.id, a.name]));
const [low, high] = price.lost_range_mcmd;
const [dLow, dHigh] = price.duration_range_days;
const midDuration = (dLow + dHigh) / 2;

describe('priceRange', () => {
  it('uses the event study\'s numbers and its events, unchanged', () => {
    const study = realEventStudy();
    const calc = study.calculator;
    expect(price.beta).toBe(calc.beta);
    expect(price.gamma).toBe(calc.gamma);
    expect(price.lost_range_mcmd).toEqual(calc.lost_range_mcmd);
    expect(price.gap_range_pp).toEqual(calc.gap_range_pp);
    expect(price.events).toEqual(study.events);
  });

  it('is beta L + gamma L G with the band from the covariance', () => {
    const p: SimPrice = {...price, beta: 0.5, gamma: 0.01, cov: [[1, 0, 0], [0, 0.04, 0.001], [0, 0.001, 0.0004]], t_critical: 2,
      gap_range_pp: [-30, 30]};
    const result = priceRange(p, 20, -10, 3, '1 Jan 2027');
    // L = 2, G = -10: mean = 2 (0.5 - 0.1) = 0.8; var = 4 (0.04 + 100 * 0.0004 - 20 * 0.001) = 0.24.
    const range = result.range!;
    expect(range.mean).toBeCloseTo(0.8, 12);
    expect(range.high - range.mean).toBeCloseTo(2 * Math.sqrt(0.24), 12);
    expect(range.mean - range.low).toBeCloseTo(2 * Math.sqrt(0.24), 12);
    expect(range.clear).toBe(false);
    expect(result.sentence.simple).toBe('In past outages of this size, the front-month price showed no clear reaction (range −0.2% to +1.8%).');
    expect(result.outside).toEqual([]);
  });

  it('says how much it moved when the band excludes zero, never "will"', () => {
    const p: SimPrice = {...price, beta: 5, gamma: 0, cov: [[1, 0, 0], [0, 0.01, 0], [0, 0, 0]], gap_range_pp: [-30, 30]};
    const result = priceRange(p, 20, 0, 3, '1 Jan 2027');
    expect(result.range!.clear).toBe(true);
    expect(result.sentence.simple).toMatch(/^In past outages of this size, the front-month price moved about \+10\.0%/);
    for (const text of [result.sentence.simple, result.sentence.trader]) expect(text).not.toMatch(/\bwill\b/i);
  });

  it('never gives a range for a size or duration outside the data', () => {
    const volumes = [0.1, low - 0.01, low, (low + high) / 2, high, high + 0.01, 158.3, 400];
    const durations = [0.1, dLow - 0.01, dLow, midDuration, dHigh, dHigh + 0.01, 17, 365];
    for (const v of volumes) {
      for (const d of durations) {
        const inside = v >= low && v <= high && d >= dLow && d <= dHigh;
        const result = priceRange(price, v, 0, d, 'x', names);
        expect(result.range === null, `${v} mcm/d, ${d} days`).toBe(!inside);
        expect(result.outside.length === 0).toBe(inside);
        if (!inside) {
          expect(result.sentence.simple).toMatch(/^Outside the data: /);
          expect(result.sentence.simple).not.toMatch(/%/); // no number, no band
        }
      }
    }
  });

  it('names the largest outage in the sample when the cut is bigger than any', () => {
    const result = priceRange(price, 158.3, 0, 3, 'x', names);
    const largest = result.outside[0]!;
    expect([largest.kind, largest.side, largest.bound]).toEqual(['volume', 'above', high]);
    expect(largest.event.event_id).toBe(price.range_events.volume_high);
    expect(largest.event.first_volume_mcmd).toBe(high);
    expect(result.sentence.simple).toBe(
      `Outside the data: the largest outage in the sample was ${high} mcm/d (Kårstø, 23 Sep 2024). ` +
      'The model can\'t say what a 158.3 mcm/d outage would do.');
    expect(result.sentence.trader).toMatch(/^Outside the sample: max first-message volume 86 mcm\/d \(Kårstø, 2024-09-23\)/);
  });

  it('names the shortest or longest outage for a duration outside the data', () => {
    const long = priceRange(price, 50, 0, dHigh + 3, 'x', names);
    expect(long.outside.map((o) => [o.kind, o.side])).toEqual([['duration', 'above']]);
    expect(long.outside[0]!.event.event_id).toBe(price.range_events.duration_high);
    expect(long.sentence.simple).toMatch(/^Outside the data: the longest outage in the sample was expected to last 15\.0 days/);
    const both = priceRange(price, 300, 0, 0.1, 'x', names);
    expect(both.outside.map((o) => [o.kind, o.side])).toEqual([['volume', 'above'], ['duration', 'below']]);
  });

  it('moves a storage gap outside the data to the closest observed one, with a note', () => {
    const [gLow] = price.gap_range_pp;
    const result = priceRange(price, 50, gLow - 5, 3, '10 Dec 2026');
    expect(result.gap.gap).toBeCloseTo(gLow, 1); // the panel rounds to 0.1 points
    expect(result.gap.outside).toBe('below');
    expect(result.gapNote).toContain(`is lower than anything in ${sampleYears(price)}`);
    expect(result.gapNote).toContain('10 Dec 2026');
    expect(priceRange(price, 50, gLow + 1, 3, 'x').gapNote).toBeNull();
  });
});

describe('outsideVolume (the Price section\'s calculator)', () => {
  const study = {events: realEventStudy().events, range: realEventStudy().calculator.lost_range_mcmd};

  it('names the same outage in the same words as the simulator, above and below', () => {
    for (const volume of [high + 34, low - 2]) {
      const simulator = priceRange(price, volume, 0, midDuration, '2026-12-08', names).outside[0]!;
      const calculator = outsideVolume(study, volume, names)!;
      expect(calculator.event.event_id).toBe(simulator.event.event_id);
      expect(calculator.text).toEqual(simulator.text);
    }
  });

  it('is null anywhere inside the data, both ends included', () => {
    for (const volume of [low, (low + high) / 2, high]) expect(outsideVolume(study, volume, names)).toBeNull();
  });
});

describe('closest real outages', () => {
  it('lists up to 3, nearest in size first, inside and outside the data', () => {
    for (const v of [12, 40, 80, 158.3]) {
      const list = priceRange(price, v, 0, 3, 'x', names).closest;
      expect(list.length).toBe(CLOSEST_COUNT);
      const distances = list.map((c) => c.distance);
      expect(distances).toEqual([...distances].sort((a, b) => a - b));
      const nearest = Math.min(...price.events.map((e) => Math.abs(e.first_volume_mcmd - v)));
      expect(distances[0]).toBe(nearest);
      // Nothing outside the list is nearer than its last entry.
      const ids = new Set(list.map((c) => c.event.event_id));
      for (const e of price.events) if (!ids.has(e.event_id)) expect(Math.abs(e.first_volume_mcmd - v)).toBeGreaterThanOrEqual(distances[2]!);
    }
  });

  it('takes every number from the events, and breaks ties by the more recent', () => {
    const list = closestOutages(price, 40, names);
    for (const c of list) {
      const e = price.events.find((x) => x.event_id === c.event.event_id)!;
      expect(c.event).toBe(e); // the event itself, not a copy with other numbers
      if (e.move_pct !== null && e.move_eur_mwh !== null) {
        const pct = `${formatSigned(e.move_pct, 1)}%`;
        const eur = `${formatSigned(e.move_eur_mwh, 2)} EUR/MWh`;
        expect(c.text.simple).toBe(`the front-month moved ${pct} (${eur}) by the first close after the news`);
      } else {
        expect(c.text.simple).toMatch(/no clean price move/);
      }
    }
    const tied = list.filter((c) => c.distance === list[0]!.distance).map((c) => c.event.day0);
    expect(tied).toEqual([...tied].sort().reverse());
  });

  it('names assets as the site does, and falls back to the UMM name', () => {
    const e = price.events.find((x) => x.topology_id === 'kaarstoe')!;
    const [first] = closestOutages({...price, events: [e]}, 86, names);
    expect(first!.name).toBe('Kårstø');
    const [bare] = closestOutages({...price, events: [{...e, topology_id: null}]}, 86, names);
    expect(bare!.name).toBe('Kaarstoe');
  });
});
