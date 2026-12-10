// The price side: what the event study saw in past outages of this size, never a forecast (A-price). Pure, tested in
// price.test.ts.
//
// The range is beta L + gamma L G with its 95% band from the (beta, gamma) block of the HC3 covariance: the part of
// the event study's fit that scales with the outage. The price panel adds alpha (the average move on outage days of
// any size); the simulator asks what the outage's size adds. L is the cut in units of 10 mcm/d as a UMM would
// announce it (before any rerouting), G the storage gap on the day before the shock starts (the event study's rule).
import type {SimPrice} from '../types/contracts';
import {band, closestObservedGap, type ClosestGap} from '../ui/panels/eventStudy';
import {formatSigned} from '../format';

export interface PriceResult {
  /** The move scaled by the outage, % of the front-month price, and its 95% band. */
  mean: number;
  low: number;
  high: number;
  /** The band excludes 0. */
  clear: boolean;
  volumeInside: boolean;
  durationInside: boolean;
  /** The storage gap used, after moving it into the observed range (Phase 4a's rule). */
  gap: ClosestGap;
  gapNote: string | null;
  /** Volume or duration outside the data: the range is grey and says "extrapolation". */
  extrapolation: boolean;
  sentence: string;
}

/** "2021–2026": the years of the event study's sample. */
export const sampleYears = (price: SimPrice): string => `${price.first_day0.slice(0, 4)}–${price.last_day0.slice(0, 4)}`;

const pts = (value: number): string => `${formatSigned(value, 1)} pts`;

export function priceRange(price: SimPrice, volumeMcmd: number, gapPp: number, durationDays: number, gapDate: string): PriceResult {
  const gap = closestObservedGap(price, gapPp);
  const lost = volumeMcmd / price.lost_unit_mcmd;
  const g = gap.gap;
  const mean = lost * (price.beta + price.gamma * g);
  // Var(L beta + L G gamma) = L^2 (Var beta + G^2 Var gamma + 2 G Cov(beta, gamma)); cov is ordered (alpha, beta, gamma).
  const variance = lost * lost * (price.cov[1]![1]! + g * g * price.cov[2]![2]! + 2 * g * price.cov[1]![2]!);
  const half = price.t_critical * Math.sqrt(Math.max(variance, 0));
  const low = mean - half;
  const high = mean + half;
  const [lostLow, lostHigh] = price.lost_range_mcmd;
  const [durLow, durHigh] = price.duration_range_days;
  const volumeInside = volumeMcmd >= lostLow && volumeMcmd <= lostHigh;
  const durationInside = durationDays >= durLow && durationDays <= durHigh;
  const clear = low > 0 || high < 0;
  const range = band(low, high);
  const sentence = clear
    ? `In past outages of this size, the front-month price moved about ${formatSigned(mean, 1)}% on the day the outage was announced (range ${range}).`
    : `In past outages of this size, the front-month price showed no clear reaction (range ${range}).`;
  const gapNote = gap.outside === null ? null :
    `The storage gap on ${gapDate} (${pts(gap.input)}) is ${gap.outside === 'below' ? 'lower' : 'higher'} than anything in ` +
    `${sampleYears(price)}; using the closest observed case (${pts(gap.gap)}).`;
  return {mean, low, high, clear, volumeInside, durationInside, gap, gapNote, extrapolation: !volumeInside || !durationInside, sentence};
}
