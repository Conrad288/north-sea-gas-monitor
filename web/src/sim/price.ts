// The price side: what the event study saw in past outages of this size, never a forecast (A-price). Pure, tested in
// price.test.ts.
//
// The range is beta L + gamma L G with its 95% band from the (beta, gamma) block of the HC3 covariance: the part of
// the event study's fit that scales with the outage. The price panel adds alpha (the average move on outage days of
// any size); the simulator asks what the outage's size adds. L is the cut in units of 10 mcm/d as a UMM would
// announce it (before any rerouting), G the storage gap on the day before the shock starts (the event study's rule).
//
// Outside the data (Phase 4.6, A-sample): when the size or the duration is outside what the sample saw, there is no
// range at all, only the outage at that end of the sample, named. Inside or outside, the closest real outages by size
// are listed with what the front-month actually did: every number of that list comes from price.events.
import type {SimPrice, StudyEvent} from '../types/contracts';
import {band, closestObservedGap, type ClosestGap} from '../ui/panels/eventStudy';
import {formatDay, formatSigned} from '../format';

/** The model's range: only for a size and duration inside the data. */
export interface PriceRange {
  /** The move scaled by the outage, % of the front-month price, and its 95% band. */
  mean: number;
  low: number;
  high: number;
  /** The band excludes 0. */
  clear: boolean;
}

/** One input outside the data, and the outage at that end of the sample. */
export interface OutsideData {
  kind: 'volume' | 'duration';
  side: 'above' | 'below';
  /** The input (mcm/d or days) and the sample's end it is past. */
  input: number;
  bound: number;
  event: StudyEvent;
  /** The event's asset as the site names it. */
  name: string;
  /** "Outside the data: the largest outage in the sample was ..." (Simple / Trader). */
  text: {simple: string; trader: string};
}

/** A real outage near the input's size. */
export interface ClosestOutage {
  event: StudyEvent;
  name: string;
  /** |first-message volume − input|, mcm/d. */
  distance: number;
  /** What the front-month did by the first close after the news, in words (Simple / Trader). */
  text: {simple: string; trader: string};
}

export interface PriceResult {
  /** Null outside the data: no number and no band (Phase 4.6). */
  range: PriceRange | null;
  /** Size first, then duration; empty inside the data. */
  outside: OutsideData[];
  /** Up to 3 real outages, nearest in size first (ties: the more recent). */
  closest: ClosestOutage[];
  volumeInside: boolean;
  durationInside: boolean;
  /** The storage gap used, after moving it into the observed range (Phase 4a's rule). */
  gap: ClosestGap;
  gapNote: string | null;
  sentence: {simple: string; trader: string};
}

export const CLOSEST_COUNT = 3;

/** "2021–2026": the years of the event study's sample. */
export const sampleYears = (price: SimPrice): string => `${price.first_day0.slice(0, 4)}–${price.last_day0.slice(0, 4)}`;

const pts = (value: number): string => `${formatSigned(value, 1)} pts`;
const one = (value: number): string => (Math.round(value * 10) / 10).toFixed(1);
/** 86 -> "86", 33.8 -> "33.8": volumes as the UMMs give them. */
const volume = (value: number): string => String(Math.round(value * 10) / 10);

/** The asset as the site names it: the topology asset's name, else the UMM's. */
export const eventName = (event: StudyEvent, names: ReadonlyMap<string, string>): string =>
  (event.topology_id !== null ? names.get(event.topology_id) : undefined) ?? event.asset_name;

/** The real outages nearest in size: by distance in first-message volume, then the more recent. */
export function closestOutages(price: Pick<SimPrice, 'events'>, volumeMcmd: number, names: ReadonlyMap<string, string>, count = CLOSEST_COUNT): ClosestOutage[] {
  return price.events
    .map((event) => ({event, distance: Math.abs(event.first_volume_mcmd - volumeMcmd)}))
    .sort((a, b) => a.distance - b.distance || b.event.day0.localeCompare(a.event.day0))
    .slice(0, count)
    .map(({event, distance}) => ({event, distance, name: eventName(event, names), text: moveText(event)}));
}

function moveText(event: StudyEvent): {simple: string; trader: string} {
  if (event.move_pct === null || event.move_eur_mwh === null) {
    return {simple: 'no clean price move to show: the front-month contract rolled over that day',
      trader: 'r₁ n/a (roll in window)'};
  }
  const pct = `${formatSigned(event.move_pct, 1)}%`;
  const eur = `${formatSigned(event.move_eur_mwh, 2)} EUR/MWh`;
  return {simple: `the front-month moved ${pct} (${eur}) by the first close after the news`, trader: `r₁ ${pct}, ${eur}`};
}

function outsideSentence(o: Omit<OutsideData, 'text'>): {simple: string; trader: string} {
  const when = formatDay(o.event.day0);
  if (o.kind === 'volume') {
    const end = o.side === 'above' ? 'largest' : 'smallest';
    return {
      simple: `Outside the data: the ${end} outage in the sample was ${volume(o.bound)} mcm/d (${o.name}, ${when}). ` +
        `The model can't say what a ${volume(o.input)} mcm/d outage would do.`,
      trader: `Outside the sample: ${o.side === 'above' ? 'max' : 'min'} first-message volume ${volume(o.bound)} mcm/d ` +
        `(${o.name}, ${o.event.day0}); no estimate for ${volume(o.input)} mcm/d.`,
    };
  }
  const end = o.side === 'above' ? 'longest' : 'shortest';
  const days = (n: number) => `${one(n)} day${one(n) === '1.0' ? '' : 's'}`;
  return {
    simple: `Outside the data: the ${end} outage in the sample was expected to last ${days(o.bound)} (${o.name}, ${when}). ` +
      `The model can't say what a ${one(o.input)}-day outage would do.`,
    trader: `Outside the sample: ${o.side === 'above' ? 'max' : 'min'} expected duration ${one(o.bound)} d (${o.name}, ` +
      `${o.event.day0}); no estimate for ${one(o.input)} d.`,
  };
}

/**
 * The same rule for the Price section's calculator (Phase 4.7), from event_study.json alone: null when the size is
 * inside the sample's range, else the outage at that end (the most recent one, if several share the size).
 */
export function outsideVolume(study: {events: StudyEvent[]; range: [number, number]}, volumeMcmd: number,
  names: ReadonlyMap<string, string> = new Map()): OutsideData | null {
  const [low, high] = study.range;
  if (volumeMcmd >= low && volumeMcmd <= high) return null;
  const side = volumeMcmd > high ? 'above' : 'below';
  const bound = side === 'above' ? high : low;
  const event = study.events
    .filter((e) => e.in_regression)
    .sort((a, b) => Math.abs(a.first_volume_mcmd - bound) - Math.abs(b.first_volume_mcmd - bound) || b.day0.localeCompare(a.day0))[0];
  if (!event) return null;
  const item = {kind: 'volume' as const, side: side as OutsideData['side'], input: volumeMcmd, bound, event, name: eventName(event, names)};
  return {...item, text: outsideSentence(item)};
}

export function priceRange(price: SimPrice, volumeMcmd: number, gapPp: number, durationDays: number, gapDate: string,
  names: ReadonlyMap<string, string> = new Map()): PriceResult {
  const gap = closestObservedGap(price, gapPp);
  const [lostLow, lostHigh] = price.lost_range_mcmd;
  const [durLow, durHigh] = price.duration_range_days;
  const volumeInside = volumeMcmd >= lostLow && volumeMcmd <= lostHigh;
  const durationInside = durationDays >= durLow && durationDays <= durHigh;
  const byId = new Map(price.events.map((e) => [e.event_id, e]));
  const ends = price.range_events;
  const outside: OutsideData[] = [];
  const add = (kind: OutsideData['kind'], side: OutsideData['side'], input: number, bound: number, id: string) => {
    const event = byId.get(id);
    if (!event) return;
    const item = {kind, side, input, bound, event, name: eventName(event, names)};
    outside.push({...item, text: outsideSentence(item)});
  };
  if (!volumeInside) {
    if (volumeMcmd > lostHigh) add('volume', 'above', volumeMcmd, lostHigh, ends.volume_high);
    else add('volume', 'below', volumeMcmd, lostLow, ends.volume_low);
  }
  if (!durationInside) {
    if (durationDays > durHigh) add('duration', 'above', durationDays, durHigh, ends.duration_high);
    else add('duration', 'below', durationDays, durLow, ends.duration_low);
  }

  let range: PriceRange | null = null;
  let sentence: {simple: string; trader: string};
  if (volumeInside && durationInside) {
    const lost = volumeMcmd / price.lost_unit_mcmd;
    const g = gap.gap;
    const mean = lost * (price.beta + price.gamma * g);
    // Var(L beta + L G gamma) = L^2 (Var beta + G^2 Var gamma + 2 G Cov(beta, gamma)); cov is ordered (alpha, beta, gamma).
    const variance = lost * lost * (price.cov[1]![1]! + g * g * price.cov[2]![2]! + 2 * g * price.cov[1]![2]!);
    const half = price.t_critical * Math.sqrt(Math.max(variance, 0));
    range = {mean, low: mean - half, high: mean + half, clear: mean - half > 0 || mean + half < 0};
    const text = band(range.low, range.high);
    sentence = {
      simple: range.clear
        ? `In past outages of this size, the front-month price moved about ${formatSigned(mean, 1)}% on the day the outage was announced (range ${text}).`
        : `In past outages of this size, the front-month price showed no clear reaction (range ${text}).`,
      trader: `β·L + γ·L·G = ${formatSigned(mean, 1)}% (95% band ${text}), front-month, first close after the news; ` +
        `${range.clear ? 'band excludes 0' : 'band includes 0'}.`,
    };
  } else {
    sentence = {simple: outside.map((o) => o.text.simple).join(' '), trader: outside.map((o) => o.text.trader).join(' ')};
  }
  const gapNote = gap.outside === null ? null :
    `The storage gap on ${gapDate} (${pts(gap.input)}) is ${gap.outside === 'below' ? 'lower' : 'higher'} than anything in ` +
    `${sampleYears(price)}; using the closest observed case (${pts(gap.gap)}).`;
  return {range, outside, closest: closestOutages(price, volumeMcmd, names), volumeInside, durationInside, gap, gapNote, sentence};
}
