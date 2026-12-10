// The numbers of the "What happens to the price?" panel and the methods page, all from event_study.json (Phase 3).
// Pure, tested in eventStudy.test.ts.
//
// Rules from the Phase 3 brief and docs/analysis.md ("The site's number"): every number is "historically, on
// average" over the sample and comes with its 95% band; nothing says "will". An input outside what the sample saw
// greys the number out and says it is an extrapolation. When beta's 95% interval contains 0 the panel says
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
  /** Both: only then is the number an estimate rather than an extrapolation. */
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

/** The brief's wording for an input outside the data. */
export const extrapolationText = (file: EventStudyFile): string =>
  `Outside anything in the ${sampleYears(file)} data: an extrapolation`;

/** The sliders. Outages: up to Kollsnes's capacity (about 160 mcm/d); storage gap: ±40 pp covers every gas day since 2021. */
export const OUTAGE_SLIDER = {min: 5, max: 160, step: 1} as const;
export const GAP_SLIDER = {min: -40, max: 40, step: 0.1} as const;

/** Starting values: a typical outage of the sample (its median, rounded) and today's storage gap. */
export function sliderDefaults(file: EventStudyFile): {outage: number; gap: number} {
  const calc = file.calculator;
  return {outage: Math.round(calc.median_lost_mcmd), gap: Math.round(calc.today_gap_pp * 10) / 10};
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

/** Which input is outside the data, in words, with the range the data covers. */
export function outsideWhat(file: EventStudyFile, move: FittedMove): string {
  const calc = file.calculator;
  const parts: string[] = [];
  if (!move.lostInside) {
    parts.push(`outages in the data: ${calc.lost_range_mcmd[0].toFixed(0)}–${calc.lost_range_mcmd[1].toFixed(0)} mcm/d`);
  }
  if (!move.gapInside) {
    parts.push(`storage in the data: ${signedPp(calc.gap_range_pp[0])} to ${signedPp(calc.gap_range_pp[1])} against normal`);
  }
  return parts.join('; ');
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
