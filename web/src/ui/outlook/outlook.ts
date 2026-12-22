// The words and numbers of the price outlook (Phase 4.7), all from price_outlook.json. Pure, tested in outlook.test.tsx.
//
// Rules from the brief and docs/analysis.md ("Price outlook: frozen specification"): always a range, never a single
// number or a direction, never "will". "An 80% chance" only for a horizon whose 80% range passed its backtest;
// otherwise the share of past ranges that held is stated instead.
import type {BacktestRow, OutlookBand, OutlookHorizon, OutlookHorizonId, OutlookLevel, PriceOutlookFile} from '../../types/contracts';
import {formatDay, formatEur} from '../../format';

/** The title before and after the colon: the panel's heading, and the line beside it ("a range, not a prediction or advice"). */
export function titleParts(file: PriceOutlookFile): [string, string] {
  const at = file.title.indexOf(': ');
  return [file.title.slice(0, at), file.title.slice(at + 2)];
}

export const bandAt = (bands: OutlookBand[], level: OutlookLevel): OutlookBand | undefined => bands.find((b) => b.level === level);

/** "57.66–76.59". */
export const rangeText = (b: OutlookBand): string => `${formatEur(b.low)}–${formatEur(b.high)}`;

/** "76.7%" for a share of 0.767. */
export const share = (value: number): string => `${(100 * value).toFixed(1)}%`;

/** Short row names for the backtest tables. */
export const HORIZON_NAMES: Record<OutlookHorizonId, string> = {'5d': '1 week', expiry: 'To expiry'};

export const backtestRow = (file: PriceOutlookFile, id: OutlookHorizonId, level: OutlookLevel): BacktestRow | undefined =>
  file.backtest.rows.find((r) => r.horizon === id && r.level === level);

/**
 * A horizon of the live contract: "1 week", "To expiry", or "23 trading days" when the contract trades on after the
 * longest horizon the specification allows, so that a range is never called "to expiry" when it is not.
 */
export const horizonName = (file: PriceOutlookFile, h: OutlookHorizon): string =>
  h.id === 'expiry' && h.target_date !== null && h.target_date !== file.contract.expected_last_trading_day
    ? `${h.h} trading days`
    : HORIZON_NAMES[h.id];

/** The horizon the lead sentence is about: to expiry, the end of the fan. */
const leadHorizon = (file: PriceOutlookFile): OutlookHorizon => file.horizons.find((h) => h.id === 'expiry')!;

const NOT_DIRECTION = 'This is a range, not a forecast of direction.';

/** The panel's lead sentence (Simple) and the same in a trader's terms. */
export function leadSentence(file: PriceOutlookFile, trader: boolean): string {
  const horizon = leadHorizon(file);
  const band = bandAt(horizon.bands, 80);
  const contract = file.contract.label;
  if (!band || horizon.target_date === null) return `No range for the ${contract} contract: ${horizon.unavailable_reason}`;
  const day = formatDay(horizon.target_date);
  if (trader) {
    const when = horizon.target_date === file.contract.expected_last_trading_day ? `at its last trading day (${day})` : `on ${day}`;
    return (
      `${contract} contract, 80% range ${when}: ${rangeText(band)} EUR/MWh, around the ` +
      `${formatEur(file.close)} close of ${formatDay(file.close_date)}.`
    );
  }
  const row = backtestRow(file, 'expiry', 80);
  if (row?.passes) {
    return (
      `Based on how much TTF has moved lately, the ${contract} contract has an 80% chance of closing between ` +
      `${formatEur(band.low)} and ${formatEur(band.high)} EUR/MWh on ${day}, if the next weeks are like the recent past. ${NOT_DIRECTION}`
    );
  }
  const held = row ? ` Since ${file.backtest.first_origin.slice(0, 4)}, ranges built this way held ${share(row.coverage)} of the time.` : '';
  return (
    `Based on how much TTF has moved lately, the range for the ${contract} contract's close on ${day} is ` +
    `${formatEur(band.low)} to ${formatEur(band.high)} EUR/MWh.${held} ${NOT_DIRECTION}`
  );
}

/** How often the 80% ranges held in the backtest, in one sentence (Simple). */
export function testedSentence(file: PriceOutlookFile): string {
  const week = backtestRow(file, '5d', 80)!;
  const expiry = backtestRow(file, 'expiry', 80)!;
  return (
    `Tested on every trading day since ${formatDay(file.backtest.first_origin)}, with only what was known that day: the 80% range held ` +
    `${share(week.coverage)} of the time a week ahead and ${share(expiry.coverage)} of the time to expiry.`
  );
}

/** "EWMA volatility 75.3% a year (4.74% a day), λ = 0.94; realized over the last 3 months: 66.0% a year." */
export function volatilityText(file: PriceOutlookFile): string {
  const v = file.volatility;
  return (
    `EWMA volatility ${v.annualized_pct.toFixed(1)}% a year (${v.daily_pct.toFixed(2)}% a day), λ = ${v.lam}; ` +
    `realized over the last 3 months: ${v.realized_3m_annualized_pct.toFixed(1)}% a year.`
  );
}

/** A p-value for a table: "0.22", "< 0.001". */
export const pText = (p: number): string => (p < 0.001 ? '< 0.001' : p.toFixed(3));
