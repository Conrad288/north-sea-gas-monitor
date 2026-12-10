// Simple view: the plain sentence each panel leads with (docs/design.md, "Simple and Trader"). Same data as the
// Trader view, fewer numbers, units in words. Pure, tested in plain.test.ts.
import type {StoragePoint} from '../../types/contracts';
import {formatDay, formatEur, formatMcmd, formatPct} from '../../format';
import type {dayChange} from './prices';
import {pointsVsAverage} from './storage';

/**
 * Norway panel: what the title line's figure is ("328.8 mcm/d today"), without repeating it (Phase 3a: the title
 * and the sentence both said it).
 */
export const norwayPlain = (): string =>
  'That is the Norwegian gas scheduled to flow today, in million cubic metres a day (mcm/d).';

/** Outages panel: how many are in force and how much capacity they take offline. */
export function outagesPlain(count: number, totalMcmd: number): string {
  if (count === 0) return 'No outage is holding back Norwegian gas right now.';
  const verb = count === 1 ? 'outage is' : 'outages are';
  return `${count} ${verb} taking ${formatMcmd(totalMcmd)} mcm/d of capacity offline right now.`;
}

/** Storage panel: how full, and whether that is more or less than usual for the date (the 5-year average). */
export function storagePlain(point: StoragePoint): {full: string; comparison: string | null} {
  const full = `Europe's gas stores are ${formatPct(point.eu_pct)} full`;
  // The same number as storageSentence: one decimal of percentage points.
  const difference = pointsVsAverage(point);
  if (difference === null) return {full: `${full}.`, comparison: null};
  const comparison = difference === 0 ? 'level with' : difference < 0 ? 'below' : 'above';
  return {full: `${full},`, comparison};
}

/** Price panel: the last close in words, and the day's change in % unless it compares two contracts. */
export function pricePlain(close: number, date: string, change: ReturnType<typeof dayChange>): string {
  const base = `${formatEur(close)} euros per megawatt-hour at the close on ${formatDay(date)}`;
  if (!change || change.acrossRoll) return `${base}.`;
  if (change.pct === 0) return `${base}, unchanged on the day.`;
  return `${base}, ${change.pct > 0 ? 'up' : 'down'} ${Math.abs(change.pct).toFixed(1)}% on the day.`;
}
