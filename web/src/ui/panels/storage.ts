// The words and the window of the EU storage panel. Pure, tested in storage.test.ts.
import type {StoragePoint} from '../../types/contracts';
import {formatPct} from '../../format';

/**
 * % full minus the 5-year average for the day, in points (percentage points: the difference between two "% full"
 * values), rounded to one decimal like the values themselves; null without an average. The storage panel, its
 * Simple sentence and the key-numbers strip all use this one number.
 */
export function pointsVsAverage(point: StoragePoint): number | null {
  if (point.avg5y_pct === null) return null;
  return Math.round((point.eu_pct - point.avg5y_pct) * 10) / 10;
}

/** One plain sentence: "60.1% full, 19.8 pts below the 5-year average." */
export function storageSentence(point: StoragePoint): string {
  const full = `${formatPct(point.eu_pct)} full`;
  const difference = pointsVsAverage(point);
  if (difference === null) return `${full}; no 5-year average for this day.`;
  if (difference === 0) return `${full}, level with the 5-year average.`;
  return `${full}, ${Math.abs(difference).toFixed(1)} pts ${difference < 0 ? 'below' : 'above'} the 5-year average.`;
}

/** The last 12 months of the series: every day after the same date one year before the latest day. */
export function lastTwelveMonths(series: StoragePoint[]): StoragePoint[] {
  const latest = series.at(-1);
  if (!latest) return [];
  const cutoff = `${Number(latest.date.slice(0, 4)) - 1}${latest.date.slice(4)}`;
  // ISO dates (YYYY-MM-DD) sort as strings in date order.
  return series.filter((point) => point.date > cutoff);
}
