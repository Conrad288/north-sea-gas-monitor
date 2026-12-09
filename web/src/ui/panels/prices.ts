// The numbers of the TTF panel. Pure, tested in prices.test.ts. Only what the data says: the last close, the change
// from the close before, the last 90 days. No forecast, no "what this means for the price".
import type {PricePoint} from '../../types/contracts';

export interface DayChange {
  date: string;
  close: number;
  previousDate: string;
  previousClose: number;
  /** close - previousClose, EUR/MWh, to the cent. */
  change: number;
  /** change / previousClose * 100, to one decimal. */
  pct: number;
  /**
   * The last row is a roll day: the front month changed contract between the two closes, so the change compares
   * two different contracts (pipeline/sources/prices.py, roll_days).
   */
  acrossRoll: boolean;
}

/** The last close and its change from the close before; null with fewer than two closes. */
export function dayChange(series: PricePoint[]): DayChange | null {
  const last = series.at(-1);
  const previous = series.at(-2);
  if (!last || !previous) return null;
  // Rounded once, here, so the panel shows the same numbers the tests check.
  const change = Math.round((last.close - previous.close) * 100) / 100;
  return {
    date: last.date,
    close: last.close,
    previousDate: previous.date,
    previousClose: previous.close,
    change,
    pct: Math.round(((last.close - previous.close) / previous.close) * 1000) / 10,
    acrossRoll: last.is_roll_day,
  };
}

/** The trading days in the 90 calendar days up to the last one (the same window as the Norway sparkline). */
export function lastDays(series: PricePoint[], days = 90): PricePoint[] {
  const last = series.at(-1);
  if (!last) return [];
  const cutoff = Date.parse(`${last.date}T00:00:00Z`) - days * 86_400_000;
  return series.filter((p) => Date.parse(`${p.date}T00:00:00Z`) > cutoff);
}
