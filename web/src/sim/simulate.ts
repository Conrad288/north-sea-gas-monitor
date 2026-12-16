// One scenario in, everything the simulator shows out: the landing-point table, the storage path, the price range,
// the flags and the plain sentence (Simple and Trader wording). Pure, tested in simulate.test.ts.
//
// Wording rules (Phase 4 brief): never "will" (a simulation says what "would" follow from its inputs); no single
// number without its band or "up to"; no price range at all outside the data (Phase 4.6), only the closest real outages.
// The storage sentence says when gas meant for the UK is counted against EU storage (the default, A-eu).
import type {SimAsset, SimulatorParamsFile} from '../types/contracts';
import {formatDay} from '../format';
import {Network, type Nominations, type PhysicalResult} from './network';
import {priceRange, type PriceResult} from './price';
import {DEFAULT_UPRATE_MCMD, type Scenario} from './scenario';
import {baselineDays, storageEffect, storageGapOn, type KeyDateEffect, type StorageResult} from './storage';

export type FlagLevel = 'extrapolation' | 'warning' | 'info';

export interface Flag {
  id: string;
  level: FlagLevel;
  text: string;
  /** The assumption behind it, if any (simulator_params.json's assumptions). */
  assumption?: string;
}

/** The scenario with its defaults filled in. */
export interface Resolved {
  asset: SimAsset;
  mode: Scenario['mode'];
  volume: number;
  start: string;
  durationDays: number;
  lngCoverPct: number;
  lagDays: number;
  euOnly: boolean;
  baseline: Scenario['baseline'];
}

export interface SimResult {
  resolved: Resolved;
  physical: PhysicalResult;
  /** Gas that no longer arrives at the landing points counted for storage (all, or EU only), mcm/d. */
  countedLossMcmd: number;
  storage: StorageResult;
  /** Null for an uprate: the event study looked at outages only. */
  price: PriceResult | null;
  flags: Flag[];
  sentence: {simple: string; trader: string};
}

export class ScenarioError extends Error {}

const one = (value: number): string => (Math.round(value * 10) / 10).toFixed(1);
/** A % full pair, with two decimals when one would show no difference. */
const pctPair = (key: KeyDateEffect): [string, string] => {
  const digits = Math.abs(key.deltaPp) < 0.1 ? 2 : 1;
  return [key.shockPct.toFixed(digits), key.baselinePct.toFixed(digits)];
};
const signedPoints = (value: number): string => `${value > 0 ? '+' : value < 0 ? '−' : ''}${Math.abs(value).toFixed(2)} points`;
const two = (value: number): string => value.toFixed(2);
const list = (names: string[]): string =>
  names.length <= 1 ? (names[0] ?? '') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
const days = (n: number): string => `${Number.isInteger(n) ? n : one(n)} day${n === 1 ? '' : 's'}`;

/** Fill in the defaults: volume (A-cut), start date (today = the nominations' gas day, inside the baseline path). */
export function resolve(params: SimulatorParamsFile, network: Network, scenario: Scenario, today: string): {resolved: Resolved; flags: Flag[]} {
  const asset = network.assets.get(scenario.assetId);
  if (!asset) throw new ScenarioError(`unknown asset ${scenario.assetId}`);
  if (!asset.modelled) throw new ScenarioError(`${asset.name} is not modelled: ${asset.reason}`);
  if (scenario.mode === 'uprate' && !asset.can_uprate) throw new ScenarioError(`${asset.name} cannot be run harder`);
  const flags: Flag[] = [];
  const fallback = scenario.mode === 'uprate' ? DEFAULT_UPRATE_MCMD : network.defaultCut(asset);
  const volume = scenario.volume ?? fallback;
  if (volume === null || !(volume > 0)) throw new ScenarioError(`${asset.name}: no volume to cut`);
  const path = baselineDays(params, scenario.baseline);
  const first = path[0]!.date;
  const last = path[path.length - 1]!.date;
  let start = scenario.start ?? today;
  if (start < first || start > last) {
    const moved = start < first ? first : last;
    flags.push({id: 'start-moved', level: 'warning',
      text: `The storage path runs from ${formatDay(first)} to ${formatDay(last)}; the start date ${formatDay(start)} is outside it, so the shock starts on ${formatDay(moved)}.`});
    start = moved;
  }
  return {
    resolved: {asset, mode: scenario.mode, volume, start, durationDays: scenario.durationDays, lngCoverPct: scenario.lngCoverPct,
      lagDays: scenario.lagDays, euOnly: scenario.euOnly, baseline: scenario.baseline},
    flags,
  };
}

/** The key date the sentence quotes: the first one on or after the shock's effect ends. */
function quotedKeyDate(storage: StorageResult) {
  return storage.keyDates.find((k) => k.date >= storage.effectEnd) ?? storage.keyDates[storage.keyDates.length - 1] ?? null;
}

export function simulate(params: SimulatorParamsFile, nominations: Nominations, scenario: Scenario, today: string): SimResult {
  const network = new Network(params, nominations);
  const {resolved, flags} = resolve(params, network, scenario, today);
  const {asset, volume, mode} = resolved;
  const physical = mode === 'cut' ? network.cut(asset, volume) : network.uprate(asset, volume);

  const counted = physical.exits.filter((x) => !resolved.euOnly || x.eu);
  const countedLossMcmd = counted.reduce((total, x) => total + x.before - x.after, 0);
  const storage = storageEffect(params, {
    netLossMcmd: countedLossMcmd, start: resolved.start, durationDays: resolved.durationDays, lagDays: resolved.lagDays,
    lngCoverPct: resolved.lngCoverPct, baseline: resolved.baseline,
  });

  let price: PriceResult | null = null;
  if (mode === 'cut') {
    // The storage gap on the start date (Phase 4 brief), without the shock: the baseline vs its 5-year average.
    const gap = storageGapOn(params, resolved.baseline, resolved.start);
    const names = new Map([...network.assets.values()].map((a) => [a.id, a.name]));
    if (gap) price = priceRange(params.price, volume, gap.gap, resolved.durationDays, formatDay(gap.date), names);
  }

  flags.push(...physicalFlags(physical, asset));
  flags.push(...storageFlags(params, storage, resolved));
  if (price) flags.push(...priceFlags(params, price, resolved));
  else flags.push({id: 'no-price-uprate', level: 'info', assumption: 'A-uprate',
    text: 'No price range for running an asset harder: the event study looked at outages only.'});

  return {resolved, physical, countedLossMcmd, storage, price, flags, sentence: sentences(physical, storage, resolved, countedLossMcmd)};
}

function physicalFlags(physical: PhysicalResult, asset: SimAsset): Flag[] {
  const flags: Flag[] = [];
  if (physical.notFlowing > 0.05) {
    flags.push({id: 'not-flowing', level: 'warning', assumption: 'A-split',
      text: `${one(physical.notFlowing)} mcm/d of the cut is more than ${asset.name}'s landing points receive today: that gas is not flowing, so nobody loses it.`});
  }
  if (physical.mode === 'cut' && physical.rerouted > 0.05) {
    flags.push({id: 'up-to', level: 'info', assumption: 'A-spare',
      text: `Up to ${one(physical.rerouted)} mcm/d can go round the cut. That is an upper bound: how full the other lines are is not published, so the loss could be bigger.`});
  }
  if (physical.mode === 'uprate') {
    flags.push({id: 'output-unknown', level: 'info', assumption: 'A-uprate',
      text: `${asset.name}'s output today is not published, so the simulator cannot check that it can produce ${one(physical.volume)} mcm/d more` +
        (asset.capacity_mcmd !== null ? ` (highest capacity Gassco reported: ${one(asset.capacity_mcmd)} mcm/d).` : '.')});
  }
  if (physical.unconstrained.length) {
    flags.push({id: 'unconstrained', level: 'warning', assumption: 'A-capacity',
      text: `The extra gas passes through ${list(physical.unconstrained.map((u) => u.label))}, with no published capacity: not checked against a limit (not modelled).`});
  }
  for (const conflict of physical.conflicts) {
    flags.push({id: `conflict:${conflict.id}`, level: 'warning', assumption: 'A-conflict',
      text: `Today's nominations through ${conflict.label} (${one(conflict.nominated)} mcm/d) exceed its published capacity (${one(conflict.published)} mcm/d); the simulator uses ${one(conflict.nominated)}.`});
  }
  return flags;
}

function storageFlags(params: SimulatorParamsFile, storage: StorageResult, resolved: Resolved): Flag[] {
  const flags: Flag[] = [];
  if (storage.truncated) {
    const path = baselineDays(params, resolved.baseline);
    flags.push({id: 'truncated', level: 'warning',
      text: `The shock runs past ${formatDay(path[path.length - 1]!.date)}, where the storage path ends: only ${days(storage.days)} are counted.`});
  }
  if (storage.belowZero) {
    flags.push({id: 'below-zero', level: 'warning', text: 'The shock path would fall below empty: it is shown at 0%. Long before that, prices and demand would react (A-demand).',
      assumption: 'A-demand'});
  }
  if (resolved.euOnly) {
    const uk = params.exits.filter((x) => !x.eu).map((x) => x.name);
    flags.push({id: 'eu-only', level: 'info', assumption: 'A-eu',
      text: `Only EU landing points count: ${list(uk)} are left out; their gas reaches the EU only partly, through the UK's interconnectors.`});
  }
  return flags;
}

function priceFlags(params: SimulatorParamsFile, price: PriceResult, resolved: Resolved): Flag[] {
  const flags: Flag[] = [];
  const p = params.price;
  if (!price.volumeInside) {
    flags.push({id: 'volume-extrapolation', level: 'extrapolation', assumption: 'A-sample',
      text: `A ${one(resolved.volume)} mcm/d cut is outside the outages the event study saw (${p.lost_range_mcmd[0]}–${p.lost_range_mcmd[1]} mcm/d): no price range is shown.`});
  }
  if (!price.durationInside) {
    flags.push({id: 'duration-extrapolation', level: 'extrapolation', assumption: 'A-sample',
      text: `Past outages in the data lasted ${one(p.duration_range_days[0])} to ${one(p.duration_range_days[1])} days; ${days(resolved.durationDays)} is outside that: no price range is shown.`});
  }
  if (price.gapNote) flags.push({id: 'gap-clamped', level: 'info', assumption: 'A-gap', text: price.gapNote});
  return flags;
}

/**
 * What "EU storage" means in the sentence (A-eu): with the UK's landing points counted (the default), a loss there is
 * counted against EU storage on the assumption that the UK replaces it from the continent, and the sentence says so.
 */
export function storageWords(euOnly: boolean): {simple: string; trader: string} {
  return euOnly
    ? {simple: 'EU storage', trader: 'EU storage'}
    : {simple: 'EU storage, counting gas meant for the UK (assuming the UK replaces it from the continent),',
      trader: 'EU storage, counting UK-bound gas'};
}

function sentences(physical: PhysicalResult, storage: StorageResult, resolved: Resolved, countedLoss: number): {simple: string; trader: string} {
  const {asset, durationDays, start} = resolved;
  const key = quotedKeyDate(storage);
  const when = `from ${formatDay(start)}`;
  const [shockText, baseText] = key ? pctPair(key) : ['', ''];
  const keyText = key
    ? `on ${formatDay(key.date)} ${storageWords(resolved.euOnly).simple} would be ${shockText}% full instead of ${baseText}% ` +
      `(${signedPoints(key.deltaPp)}; range ${one(key.shockLow)}–${one(key.shockHigh)}%)`
    : '';
  const keyTrader = key ? `${key.label.split(' (')[0]}: ${shockText}% vs ${baseText}% base` : '';
  const store = storageWords(resolved.euOnly).trader;
  const reached = physical.exits.filter((x) => x.lost > 0.05).map((x) => x.name);
  const gained = physical.exits.filter((x) => x.added > 0.05).map((x) => x.name);
  const counted = resolved.euOnly ? 'EU landing points' : 'the landing points';
  if (physical.mode === 'uprate') {
    const blocked = physical.blocked > 0.05
      ? `; ${one(physical.blocked)} mcm/d could not be exported (${list(physical.bottlenecks.map((b) => b.label)) || 'no spare route'})`
      : '';
    return {
      simple: `If ${asset.name} ran ${one(physical.volume)} mcm/d harder for ${days(durationDays)} ${when}, up to ` +
        `${one(physical.exported)} mcm/d could reach ${list(gained) || 'no landing point'}${blocked}. That is up to ` +
        `${two(-storage.totalTwh)} TWh more in storage: ${keyText}.`,
      trader: `${asset.name} +${one(physical.volume)} mcm/d × ${days(durationDays)} ${when}: exported ≤ ${one(physical.exported)}, ` +
        `blocked ${one(physical.blocked)} mcm/d; +${two(-storage.totalTwh)} TWh (${two(-storage.totalPp)} pp ${store}); ${keyTrader}.`,
    };
  }
  const reroute = physical.rerouted > 0.05 ? ` Up to ${one(physical.rerouted)} mcm/d could go round it.` : ' None of it can go round the cut.';
  const net = countedLoss >= 0
    ? `${counted} would receive ${one(countedLoss)} mcm/d less`
    : `${counted} would receive up to ${one(-countedLoss)} mcm/d more (gas rerouted from the UK)`;
  return {
    simple: `If ${asset.name} were offline for ${days(durationDays)} ${when}, ${one(physical.lost)} mcm/d would stop reaching ` +
      `${list(reached) || 'any landing point'}.${reroute} Net, ${net}: ${two(storage.totalTwh)} TWh out of storage over ` +
      `${days(storage.days)}, and ${keyText}.`,
    trader: `${asset.name} −${one(physical.volume)} mcm/d × ${days(durationDays)} ${when}: gross −${one(physical.lost)}, ` +
      `rerouted ≤ ${one(physical.rerouted)}, net ${countedLoss >= 0 ? '−' : '+'}${one(Math.abs(countedLoss))} mcm/d; ` +
      `${countedLoss >= 0 ? '−' : '+'}${two(Math.abs(storage.totalTwh))} TWh (${two(Math.abs(storage.totalPp))} pp ${store}); ${keyTrader}.`,
  };
}
