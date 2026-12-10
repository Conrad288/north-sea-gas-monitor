import {describe, expect, it} from 'vitest';
import type {SimPrice} from '../types/contracts';
import {realEventStudy, realSimulatorParams} from '../test/realData';
import {priceRange, sampleYears} from './price';

const price = realSimulatorParams().price;

describe('priceRange', () => {
  it('uses the event study\'s numbers', () => {
    const calc = realEventStudy().calculator;
    expect(price.beta).toBe(calc.beta);
    expect(price.gamma).toBe(calc.gamma);
    expect(price.lost_range_mcmd).toEqual(calc.lost_range_mcmd);
    expect(price.gap_range_pp).toEqual(calc.gap_range_pp);
  });

  it('is beta L + gamma L G with the band from the covariance', () => {
    const p: SimPrice = {...price, beta: 0.5, gamma: 0.01, cov: [[1, 0, 0], [0, 0.04, 0.001], [0, 0.001, 0.0004]], t_critical: 2,
      gap_range_pp: [-30, 30]};
    const result = priceRange(p, 20, -10, 3, '1 Jan 2027');
    // L = 2, G = -10: mean = 2 (0.5 - 0.1) = 0.8; var = 4 (0.04 + 100 * 0.0004 - 20 * 0.001) = 0.24.
    expect(result.mean).toBeCloseTo(0.8, 12);
    expect(result.high - result.mean).toBeCloseTo(2 * Math.sqrt(0.24), 12);
    expect(result.mean - result.low).toBeCloseTo(2 * Math.sqrt(0.24), 12);
    expect(result.clear).toBe(false);
    expect(result.sentence).toBe('In past outages of this size, the front-month price showed no clear reaction (range −0.2% to +1.8%).');
  });

  it('says how much it moved when the band excludes zero, never "will"', () => {
    const p: SimPrice = {...price, beta: 5, gamma: 0, cov: [[1, 0, 0], [0, 0.01, 0], [0, 0, 0]], gap_range_pp: [-30, 30]};
    const result = priceRange(p, 20, 0, 3, '1 Jan 2027');
    expect(result.clear).toBe(true);
    expect(result.sentence).toMatch(/^In past outages of this size, the front-month price moved about \+10\.0%/);
    expect(result.sentence).not.toMatch(/\bwill\b/i);
  });

  it('flags volume and duration outside the data as extrapolation', () => {
    const [low, high] = price.lost_range_mcmd;
    const [dLow, dHigh] = price.duration_range_days;
    expect(priceRange(price, (low + high) / 2, 0, (dLow + dHigh) / 2, 'x').extrapolation).toBe(false);
    expect(priceRange(price, high + 1, 0, (dLow + dHigh) / 2, 'x').volumeInside).toBe(false);
    expect(priceRange(price, low - 1, 0, (dLow + dHigh) / 2, 'x').extrapolation).toBe(true);
    const long = priceRange(price, (low + high) / 2, 0, dHigh + 1, 'x');
    expect([long.durationInside, long.extrapolation]).toEqual([false, true]);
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
