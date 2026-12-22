// The numbers of the "What happens to the price?" panel and the methods page, all from event_study.json (Phase 3).
// Pure, tested in eventStudy.test.ts.
//
// Rules from the Phase 3 brief and docs/analysis.md ("The site's number"): every number is "historically, on
// average" over the sample and comes with its 95% band; nothing says "will". An input outside what the sample saw
// gets no number and no band, only words and the closest real outages (Phase 4.7, the simulator's rule). When beta's 95% interval contains 0 the panel says
// "No clear effect" first.
import type {Calculator, Estimate, EventStudyFile} from '../../types/contracts';
import {formatSigned} from '../../format';

/** The average day-0 move for an outage size and a storage gap, with its 95% band and whether the data saw it. */
export interface FittedMove {
  /** % of the TTF front-month price (log return x 100), from the close before day 0 to the close of day 0. */
  mean: number;
  low: number;
  high: number;
  /** The outage size is within the first-message volumes of the main regression. */
  lostInside: boolean;
  /** The storage gap is within the gaps of the main regression. */
  gapInside: boolean;
  /** Both: only then does the panel show the number. */
  inside: boolean;
}

/**
 * alpha + beta L + gamma L G with the controls at their sample means (pipeline/analysis/event_study.py, fitted_move).
 * The band is mean ± t × sqrt(g' V g), g = (1, L, L G), V the HC3 covariance of (alpha, beta, gamma).
 */
export function fittedMove(calc: Calculator, outageMcmd: number, gapPp: number): FittedMove {
  const lost = outageMcmd / calc.lost_unit_mcmd;
  const g = [1, lost, lost * gapPp];
  const mean = calc.alpha + calc.beta * lost + calc.gamma * lost * gapPp;
  let variance = 0;
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) variance += g[i]! * calc.cov[i]![j]! * g[j]!;
  const half = calc.t_critical * Math.sqrt(Math.max(variance, 0));
  const [lostLow, lostHigh] = calc.lost_range_mcmd;
  const [gapLow, gapHigh] = calc.gap_range_pp;
  const lostInside = outageMcmd >= lostLow && outageMcmd <= lostHigh;
  const gapInside = gapPp >= gapLow && gapPp <= gapHigh;
  return {mean, low: mean - half, high: mean + half, lostInside, gapInside, inside: lostInside && gapInside};
}

/**
 * A % move in EUR/MWh at a reference price: P (e^(m/100) − 1), because the model's move is a log return. Only an
 * illustration: the estimate is in %, and the price on any future day is unknown.
 */
export const eurMove = (pct: number, price: number): number => price * (Math.expm1(pct / 100));

/** "2021–2026": the years of the sample's first and last day 0. */
export const sampleYears = (file: EventStudyFile): string =>
  `${file.sample.first_day0.slice(0, 4)}–${file.sample.last_day0.slice(0, 4)}`;

/** The sliders. Outages: up to Kollsnes's capacity (about 160 mcm/d); storage gap: ±40 pp covers every gas day since 2021. */
export const OUTAGE_SLIDER = {min: 5, max: 160, step: 1} as const;
export const GAP_SLIDER = {min: -40, max: 40, step: 0.1} as const;

/** A storage gap moved to the nearest gap the sample saw, on the slider's 0.1 pp steps. */
export interface ClosestGap {
  /** The gap to show: the input itself if the sample saw it, else the nearest end of the observed range. */
  gap: number;
  /** The input rounded to 0.1 pp, as the slider would show it. */
  input: number;
  /** Where the input lay: below the lowest observed gap, above the highest, or inside (null). */
  outside: 'below' | 'above' | null;
}

/**
 * The closest storage gap the sample saw (Phase 4a). The ends are rounded INTO the range (up at the low end, down at
 * the high end) so the clamped value is never an extrapolation itself: −18.42 → −18.4, not −18.5.
 */
export function closestObservedGap(calc: Pick<Calculator, 'gap_range_pp'>, gapPp: number): ClosestGap {
  const [low, high] = calc.gap_range_pp;
  const input = Math.round(gapPp * 10) / 10;
  if (gapPp < low) return {gap: Math.ceil(low * 10) / 10, input, outside: 'below'};
  if (gapPp > high) return {gap: Math.floor(high * 10) / 10, input, outside: 'above'};
  return {gap: input, input, outside: null};
}

/** "−20.1 pts": a signed gap in points, as the clamp note says it. */
const signedPts = (value: number): string => `${formatSigned(value, 1)} pts`;

/**
 * The visible note when today's gap is outside the data and the panel shows the closest observed case instead:
 * "Today's storage gap (−20.1 pts) is lower than anything in 2021–2026; showing the closest observed case (−18.4 pts)."
 * Null when nothing was clamped.
 */
export function clampNote(file: EventStudyFile, closest: ClosestGap): string | null {
  if (closest.outside === null) return null;
  const word = closest.outside === 'below' ? 'lower' : 'higher';
  return (
    `Today's storage gap (${signedPts(closest.input)}) is ${word} than anything in ${sampleYears(file)}; ` +
    `showing the closest observed case (${signedPts(closest.gap)}).`
  );
}

/** The sliders' starting values. */
export interface SliderStart {
  /** A typical outage of the sample: its median first-message volume, rounded. */
  outage: number;
  /** Today's storage gap, or the closest gap the sample saw when today's is outside it (Phase 4a). */
  gap: number;
  /** Today's gap itself (0.1 pp), for "Use today's gap". */
  todayGap: number;
  /** The clamp note, or null when today's gap is inside the data. */
  note: string | null;
}

/**
 * Starting values: the median outage and today's storage gap, clamped to the closest observed gap with a note when
 * today's is outside the data (Conrad's decision, Phase 4a: open on a number the data can speak to, and say why).
 */
export function sliderDefaults(file: EventStudyFile): SliderStart {
  const calc = file.calculator;
  const closest = closestObservedGap(calc, calc.today_gap_pp);
  return {outage: Math.round(calc.median_lost_mcmd), gap: closest.gap, todayGap: closest.input, note: clampNote(file, closest)};
}

/** "+0.9%", "−1.2%": a signed percentage with a true minus sign. */
export const signedPct = (value: number, decimals = 1): string => `${formatSigned(value, decimals)}%`;

/** "−1.2% to +2.7%": a 95% band. */
export const band = (low: number, high: number, decimals = 1): string =>
  `${signedPct(low, decimals)} to ${signedPct(high, decimals)}`;

/** "20.1 points below its 5-year average", "at its 5-year average". */
export function gapWords(gapPp: number): string {
  const rounded = Math.round(gapPp * 10) / 10;
  if (rounded === 0) return 'at its 5-year average';
  return `${Math.abs(rounded).toFixed(1)} points ${rounded < 0 ? 'below' : 'above'} its 5-year average`;
}

/**
 * The storage slider outside the gaps the sample saw: the same words as the simulator's size and duration
 * (sim/price.ts), or null inside. There is no number beside it (Phase 4.7).
 */
export function outsideGap(file: EventStudyFile, move: FittedMove, gapPp: number): {simple: string; trader: string} | null {
  if (move.gapInside) return null;
  const [low, high] = file.calculator.gap_range_pp;
  const seen = (gap: number) => gapWords(gap).replace(' its 5-year average', '');
  return {
    simple:
      `Outside the data: in the sample, EU storage was between ${seen(low)} and ${seen(high)} its 5-year average. ` +
      `The model can't say what an outage would do with storage ${gapWords(gapPp)}.`,
    trader: `Outside the sample: storage gap ${signedPp(low)} to ${signedPp(high)}; no estimate at ${signedPp(gapPp)}.`,
  };
}

/** "+21.4 pp", "−18.4 pp". */
export const signedPp = (value: number): string => `${formatSigned(value, 1)} pp`;

/** The panel's lead sentence (Simple) and the result line (Trader), from the main estimate only. */
export function leadSentence(file: EventStudyFile, trader: boolean): string {
  const main = file.main;
  const n = `${main.n} unplanned outages, ${sampleYears(file)}`;
  if (trader) {
    const beta = `β ${signedPct(main.beta.estimate, 2)} per 10 mcm/d (95% band ${band(main.beta.ci_low, main.beta.ci_high, 2)})`;
    return main.significant ? `${beta}, n = ${n}.` : `No clear effect: ${beta}, n = ${n}.`;
  }
  if (!main.significant) {
    return (
      'No clear effect: historically, the TTF price did not move by a measurable amount on the day an unplanned ' +
      `Norwegian outage was announced (${n}).`
    );
  }
  const direction = main.beta.estimate > 0 ? 'rose' : 'fell';
  return (
    `Historically, the TTF price ${direction} on average by ${Math.abs(main.beta.estimate).toFixed(1)}% for every ` +
    `10 mcm/d of unplanned Norwegian outage, on the day it was announced (${n}).`
  );
}

/** One row of a results table: "+0.37 [−0.92, +1.65]". */
export const coefficientCell = (estimate: number, low: number, high: number, decimals = 2): string =>
  `${formatSigned(estimate, decimals)} [${formatSigned(low, decimals)}, ${formatSigned(high, decimals)}]`;

/** The unit of an estimate's beta, in words. */
export const betaUnit = (e: Estimate): string =>
  e.units === 'pct_per_10_mcm' ? '% per 10 mcm of expected lost gas' : '% per 10 mcm/d';

/** The funnel's step names (events.py's exclusion reasons) in words, for the methods page. */
export function stepWords(step: string, file: EventStudyFile): string {
  const words: Record<string, string> = {
    'UMM threads': 'Gassco UMM threads (ACER export and live feed)',
    'events (incident x type)': 'Events (one per incident and type)',
    'excluded: implausible_volume': 'Excluded: volume in m³/d under an mcm/d label',
    'excluded: capacity_increase': 'Excluded: first message is a capacity increase',
    'excluded: negative_unexplained': 'Excluded: unexplained negative volume',
    'excluded: planned': 'Excluded: planned maintenance',
    'excluded: dismissed': 'Excluded: withdrawn by Gassco (Dismissed)',
    'excluded: no_version_1': 'Excluded: first version missing',
    'excluded: below_threshold': `Excluded: first message below ${file.sample.threshold_mcmd} mcm/d`,
    'excluded: no_price_data': 'Excluded: no TTF close before or on day 0',
    'excluded: overlapping': `Excluded: within ${file.sample.overlap_window_days} trading days of an earlier event`,
    'main sample': 'Main sample',
  };
  return words[step] ?? step;
}
