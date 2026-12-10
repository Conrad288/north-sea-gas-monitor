// The storage side: gas that no longer arrives comes out of EU storage one for one (A-demand), less the share extra
// LNG covers (A-lng), from the start date plus the transport lag (A-lag), converted to TWh at 11.111 kWh/Sm3
// (A-conversion). Pure, tested in storage.test.ts.
import type {BaselineDay, SimulatorParamsFile} from '../types/contracts';

export type BaselineId = 'all' | 'ex2022';

export interface StorageInput {
  /** Gas that no longer arrives at the counted landing points, mcm/d (negative: more arrives). */
  netLossMcmd: number;
  /** The shock's first gas day, "2026-12-10". */
  start: string;
  durationDays: number;
  lagDays: number;
  /** 0-100. */
  lngCoverPct: number;
  baseline: BaselineId;
}

export interface StorageDay {
  date: string;
  baselinePct: number;
  shockPct: number;
  /** The baseline's spread (each gas year's own profile), and the same spread with the shock taken off. */
  baselineLow: number;
  baselineHigh: number;
  shockLow: number;
  shockHigh: number;
  avg5y: number | null;
  min5y: number | null;
  max5y: number | null;
}

export interface KeyDateEffect {
  date: string;
  label: string;
  baselinePct: number;
  shockPct: number;
  /** shockPct - baselinePct, points. */
  deltaPp: number;
  baselineLow: number;
  baselineHigh: number;
  shockLow: number;
  shockHigh: number;
  avg5y: number | null;
}

export interface StorageResult {
  /** Into storage per day after LNG cover, mcm/d. */
  storageLossMcmd: number;
  /** Days of the shock inside the baseline path (less than asked if it runs past the end). */
  days: number;
  totalMcm: number;
  totalTwh: number;
  /** totalTwh as points of EU storage capacity. */
  totalPp: number;
  /** The first and last gas day the storage path changes on. */
  effectStart: string;
  effectEnd: string;
  truncated: boolean;
  /** The shock path would fall below empty somewhere: shown at 0 instead. */
  belowZero: boolean;
  path: StorageDay[];
  keyDates: KeyDateEffect[];
  /** The arithmetic, one line: "141.6 mcm/d × (1 − 0%) × 3 days = 424.8 mcm × 0.011111 TWh/mcm = 4.72 TWh". */
  arithmetic: string;
}

const DAY_MS = 86_400_000;
export const dayIndex = (from: string, to: string): number =>
  Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY_MS);
export const addDays = (date: string, days: number): string =>
  new Date(Date.parse(`${date}T00:00:00Z`) + days * DAY_MS).toISOString().slice(0, 10);

const number = (value: number, decimals: number): string =>
  value.toLocaleString('en-GB', {minimumFractionDigits: decimals, maximumFractionDigits: decimals}).replace('-', '−');

export function baselineDays(params: SimulatorParamsFile, id: BaselineId): BaselineDay[] {
  const variant = params.baseline.variants.find((v) => v.id === id);
  if (!variant) throw new Error(`no baseline variant ${id}`);
  return variant.days;
}

/**
 * The storage path with the shock: the baseline minus the cumulative loss. Day i of the path is the level at the end
 * of that gas day, so a shock starting on day s (after the lag) has taken one day's loss by the end of day s.
 */
export function storageEffect(params: SimulatorParamsFile, input: StorageInput): StorageResult {
  const days = baselineDays(params, input.baseline);
  const capacity = params.baseline.capacity_twh;
  const twhPerMcm = params.conversion.twh_per_mcm;
  const first = days[0]!.date;
  const startIndex = Math.max(dayIndex(first, input.start), 0) + input.lagDays;
  const storageLossMcmd = input.netLossMcmd * (1 - input.lngCoverPct / 100);
  const ratePct = (storageLossMcmd * twhPerMcm * 100) / capacity;
  const fraction = (i: number): number => Math.min(Math.max(i - startIndex + 1, 0), input.durationDays);
  const daysInside = Math.min(Math.max(days.length - startIndex, 0), input.durationDays);
  let belowZero = false;
  const path: StorageDay[] = days.map((day, i) => {
    const shift = ratePct * fraction(i);
    const shockPct = day.pct - shift;
    if (shockPct < 0) belowZero = true;
    return {
      date: day.date, baselinePct: day.pct, shockPct: Math.max(shockPct, 0),
      baselineLow: day.low_pct, baselineHigh: day.high_pct,
      shockLow: Math.max(day.low_pct - shift, 0), shockHigh: Math.max(day.high_pct - shift, 0),
      avg5y: day.avg5y_pct, min5y: day.min5y_pct, max5y: day.max5y_pct,
    };
  });
  const byDate = new Map(path.map((d) => [d.date, d]));
  const keyDates = params.baseline.key_dates.flatMap((key) => {
    const day = byDate.get(key.date);
    if (!day) return [];
    return [{
      date: key.date, label: key.label, baselinePct: day.baselinePct, shockPct: day.shockPct,
      deltaPp: day.shockPct - day.baselinePct, baselineLow: day.baselineLow, baselineHigh: day.baselineHigh,
      shockLow: day.shockLow, shockHigh: day.shockHigh, avg5y: day.avg5y,
    }];
  });
  const totalMcm = storageLossMcmd * daysInside;
  const totalTwh = totalMcm * twhPerMcm;
  const lng = input.lngCoverPct;
  const arithmetic =
    `${number(input.netLossMcmd, 1)} mcm/d × (1 − ${lng}% LNG cover) × ${number(daysInside, daysInside % 1 ? 1 : 0)} days ` +
    `= ${number(totalMcm, 1)} mcm × ${twhPerMcm} TWh/mcm = ${number(totalTwh, 2)} TWh ` +
    `= ${number((totalTwh / capacity) * 100, 2)} points of EU storage (${number(capacity, 0)} TWh)`;
  const effectStart = addDays(first, startIndex);
  return {
    storageLossMcmd, days: daysInside, totalMcm, totalTwh, totalPp: (totalTwh / capacity) * 100,
    effectStart, effectEnd: addDays(effectStart, Math.max(Math.ceil(input.durationDays) - 1, 0)),
    truncated: startIndex + input.durationDays > days.length, belowZero, path, keyDates, arithmetic,
  };
}

/** EU storage vs its 5-year average on a day of the path: the event study's storage gap (G), from the "all" band. */
export function storageGapOn(params: SimulatorParamsFile, baseline: BaselineId, date: string): {date: string; gap: number} | null {
  const days = baselineDays(params, baseline);
  const reference = new Map(baselineDays(params, 'all').map((d) => [d.date, d.avg5y_pct]));
  const day = days.find((d) => d.date === date) ?? null;
  const avg = reference.get(date) ?? null;
  if (!day || avg === null) return null;
  return {date, gap: day.pct - avg};
}
