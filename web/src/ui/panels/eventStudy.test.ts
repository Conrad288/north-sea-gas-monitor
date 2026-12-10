import {describe, expect, it} from 'vitest';
import {
  band,
  eurMove,
  extrapolationText,
  fittedMove,
  gapWords,
  leadSentence,
  outsideWhat,
  sampleYears,
  sliderDefaults,
  stepWords,
} from './eventStudy';
import {checkEventStudy} from '../../data/load';
import {realEventStudy} from '../../test/realData';
import type {Calculator, EventStudyFile} from '../../types/contracts';

const calc: Calculator = {
  alpha: 0.1,
  beta: 0.4,
  gamma: 0.01,
  cov: [
    [2, -0.8, 0.007],
    [-0.8, 0.4, -0.004],
    [0.007, -0.004, 0.0006],
  ],
  df_resid: 67,
  t_critical: 2,
  lost_unit_mcmd: 10,
  lost_range_mcmd: [10, 86],
  gap_range_pp: [-18.42, 21.41],
  median_lost_mcmd: 15.8,
  today_gap_pp: -20.14,
  today_gap_day: '2026-12-08',
};

describe('fittedMove', () => {
  it('is alpha + beta L + gamma L G with a band of t x sqrt(g V g)', () => {
    const move = fittedMove(calc, 30, -10);
    // L = 3, G = -10: 0.1 + 1.2 - 0.3 = 1.0
    expect(move.mean).toBeCloseTo(1.0, 10);
    // g = (1, 3, -30): V-weighted sum by hand
    const g = [1, 3, -30];
    let v = 0;
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) v += g[i]! * calc.cov[i]![j]! * g[j]!;
    expect(move.high - move.mean).toBeCloseTo(2 * Math.sqrt(v), 10);
    expect(move.mean - move.low).toBeCloseTo(2 * Math.sqrt(v), 10);
    expect(move.inside).toBe(true);
  });

  it('marks inputs outside the observed ranges, each on its own', () => {
    expect(fittedMove(calc, 120, 0)).toMatchObject({lostInside: false, gapInside: true, inside: false});
    expect(fittedMove(calc, 30, -20.14)).toMatchObject({lostInside: true, gapInside: false, inside: false});
    expect(fittedMove(calc, 10, 21.41).inside).toBe(true); // the edges are inside
  });
});

describe('words and numbers', () => {
  it('turns a log-return move into EUR/MWh at a price', () => {
    expect(eurMove(0, 30)).toBe(0);
    expect(eurMove(10, 30)).toBeCloseTo(30 * (Math.exp(0.1) - 1), 10);
    expect(eurMove(-10, 30)).toBeLessThan(0);
  });

  it('writes bands and storage gaps with true minus signs', () => {
    expect(band(-1.234, 2.71)).toBe('−1.2% to +2.7%');
    expect(gapWords(-20.14)).toBe('20.1 points below its 5-year average');
    expect(gapWords(3)).toBe('3.0 points above its 5-year average');
    expect(gapWords(0.04)).toBe('at its 5-year average');
  });
});

describe('the published event_study.json', () => {
  const file: EventStudyFile = realEventStudy();

  it('passes the load-time check', () => {
    expect(checkEventStudy(file)).toEqual([]);
  });

  it('leads with "No clear effect" exactly when beta is not significant, and never says "will"', () => {
    for (const trader of [false, true]) {
      const sentence = leadSentence(file, trader);
      expect(sentence.startsWith('No clear effect')).toBe(!file.main.significant);
      expect(sentence).not.toMatch(/\bwill\b/i);
    }
    const flipped = structuredClone(file);
    flipped.main.significant = !file.main.significant;
    expect(leadSentence(flipped, false).startsWith('No clear effect')).toBe(file.main.significant);
  });

  it('starts the sliders at the median outage and today\'s storage gap, and says when that is outside the data', () => {
    const start = sliderDefaults(file);
    expect(start.outage).toBe(Math.round(file.calculator.median_lost_mcmd));
    expect(start.gap).toBeCloseTo(file.calculator.today_gap_pp, 1);
    const move = fittedMove(file.calculator, start.outage, start.gap);
    const [low, high] = file.calculator.gap_range_pp;
    expect(move.gapInside).toBe(start.gap >= low && start.gap <= high);
    if (!move.inside) expect(outsideWhat(file, move)).not.toBe('');
    expect(extrapolationText(file)).toBe(`Outside anything in the ${sampleYears(file)} data: an extrapolation`);
    expect(sampleYears(file)).toMatch(/^\d{4}–\d{4}$/);
  });

  it('agrees with the pipeline on the calculator: beta and gamma are the main estimate', () => {
    expect(file.calculator.beta).toBe(file.main.beta.estimate);
    expect(file.calculator.gamma).toBe(file.main.gamma.estimate);
    // At L = 0 the band is alpha ± t x se(alpha): the covariance's first diagonal entry.
    const zero = fittedMove(file.calculator, 0, 0);
    expect(zero.high - zero.mean).toBeCloseTo(file.calculator.t_critical * Math.sqrt(file.calculator.cov[0]![0]!), 8);
  });

  it('names every step of the funnel in words', () => {
    for (const {step} of file.sample.counts) expect(stepWords(step, file)).not.toBe(step);
  });
});
