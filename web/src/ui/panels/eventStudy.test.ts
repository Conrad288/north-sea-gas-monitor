import {describe, expect, it} from 'vitest';
import {
  band,
  clampNote,
  closestObservedGap,
  eurMove,
  fittedMove,
  gapWords,
  leadSentence,
  outsideGap,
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

describe('closest observed gap (Phase 4a)', () => {
  const file = {...realEventStudy(), calculator: calc};

  it('clamps a gap below the data to the lowest observed gap, rounded into the range, with the brief\'s note', () => {
    const closest = closestObservedGap(calc, -20.14);
    expect(closest).toEqual({gap: -18.4, input: -20.1, outside: 'below'});
    expect(fittedMove(calc, 15, closest.gap).gapInside).toBe(true);
    expect(clampNote(file, closest)).toBe(
      `Today's storage gap (−20.1 pts) is lower than anything in ${sampleYears(file)}; showing the closest observed case (−18.4 pts).`,
    );
  });

  it('clamps a gap above the data down, and leaves a gap inside alone with no note', () => {
    const above = closestObservedGap(calc, 30);
    expect(above).toEqual({gap: 21.4, input: 30, outside: 'above'});
    expect(clampNote(file, above)).toContain('is higher than anything');
    const inside = closestObservedGap(calc, -5.04);
    expect(inside).toEqual({gap: -5, input: -5, outside: null});
    expect(clampNote(file, inside)).toBeNull();
    // The edges themselves are inside.
    expect(closestObservedGap(calc, -18.42).outside).toBeNull();
  });

  it('never rounds the clamped value out of the range', () => {
    const odd: Calculator = {...calc, gap_range_pp: [-18.46, 21.44]};
    expect(closestObservedGap(odd, -30).gap).toBe(-18.4);
    expect(closestObservedGap(odd, 30).gap).toBe(21.4);
  });

  it('opens the panel at the closest gap when today is outside, and at today when it is inside', () => {
    const below = sliderDefaults(file);
    expect(below).toMatchObject({gap: -18.4, todayGap: -20.1});
    expect(below.note).toContain('closest observed case');
    const insideFile = {...file, calculator: {...calc, today_gap_pp: -12.34}};
    expect(sliderDefaults(insideFile)).toMatchObject({gap: -12.3, todayGap: -12.3, note: null});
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

  it('starts the sliders at the median outage and at today\'s gap, or the closest observed gap with a note', () => {
    const start = sliderDefaults(file);
    expect(start.outage).toBe(Math.round(file.calculator.median_lost_mcmd));
    expect(start.todayGap).toBeCloseTo(file.calculator.today_gap_pp, 1);
    const [low, high] = file.calculator.gap_range_pp;
    const todayInside = file.calculator.today_gap_pp >= low && file.calculator.today_gap_pp <= high;
    // The panel always opens on a gap the data saw; the note appears exactly when today's had to be moved.
    expect(fittedMove(file.calculator, start.outage, start.gap).gapInside).toBe(true);
    expect(start.note === null).toBe(todayInside);
    if (todayInside) expect(start.gap).toBe(start.todayGap);
    // Today's gap itself has no estimate when it is outside, and the panel says what the data covers.
    const today = fittedMove(file.calculator, start.outage, start.todayGap);
    expect(today.gapInside).toBe(todayInside);
    expect(outsideGap(file, today, start.todayGap) === null).toBe(todayInside);
    expect(outsideGap(file, fittedMove(file.calculator, start.outage, start.gap), start.gap)).toBeNull();
    const far = outsideGap(file, fittedMove(file.calculator, start.outage, -40), -40)!;
    expect(far.simple).toBe(
      `Outside the data: in the sample, EU storage was between ${Math.abs(low).toFixed(1)} points below and ${high.toFixed(1)} points ` +
        "above its 5-year average. The model can't say what an outage would do with storage 40.0 points below its 5-year average.",
    );
    expect(far.trader).toContain('no estimate at −40.0 pp');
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
