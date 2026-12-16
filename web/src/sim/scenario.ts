// What the user asks the simulator: the asset, cut or uprate, size, duration, start date and the three settings
// (LNG cover, transport lag, EU landing points only), plus the baseline variant. Kept in the URL as
// "#sim=kollsnes&d=3" so a scenario can be shared. Pure, tested in scenario.test.ts.
import type {SimulatorParamsFile} from '../types/contracts';
import type {ShockMode} from './network';
import type {BaselineId} from './storage';

export interface Scenario {
  assetId: string;
  mode: ShockMode;
  /** mcm/d; null: the default (a cut: the asset's capacity or a landing point's nomination; an uprate: 10). */
  volume: number | null;
  durationDays: number;
  /** The first gas day; null: today (the nominations' gas day). */
  start: string | null;
  lngCoverPct: number;
  lagDays: number;
  euOnly: boolean;
  baseline: BaselineId;
}

export const DEFAULT_DURATION_DAYS = 3;
export const DEFAULT_UPRATE_MCMD = 10;
export const LIMITS = {
  volume: {min: 0.1, max: 400},
  duration: {min: 0.5, max: 365},
  lng: {min: 0, max: 100},
  lag: {min: 0, max: 3},
} as const;

export const defaultScenario = (assetId: string): Scenario => ({
  assetId, mode: 'cut', volume: null, durationDays: DEFAULT_DURATION_DAYS, start: null, lngCoverPct: 0, lagDays: 0,
  euOnly: false, baseline: 'all',
});

export interface Preset {
  id: string;
  label: string;
  scenario: Scenario;
  /** Said under the result when the preset is chosen. */
  note?: string;
}

/** Troll's planned September 2027 maintenance (docs/domain.md: 2–18 September, Argus, late 2025) and its overrun. */
export const TROLL_PLANNED = {first: '2027-09-02', last: '2027-09-18'} as const;
export const TROLL_OVERRUN_DAYS = 7;

/**
 * The brief's presets, and Troll's September maintenance overrunning by a week (Phase 4.6). Planned maintenance itself
 * is never a preset (A-planned): the baseline already contains each year's maintenance season, and the event study
 * looked at unplanned outages. Checked against capacities.csv in tests.
 */
export const PRESETS: Preset[] = [
  {id: 'kollsnes-3d', label: 'Troll/Kollsnes offline 3 days', scenario: {...defaultScenario('kollsnes'), durationDays: 3},
    note: 'Kollsnes processes Troll, Kvitebjørn and Visund gas, so a Kollsnes outage takes Troll offline too.'},
  {id: 'nyhamna-2w', label: 'Nyhamna offline 2 weeks', scenario: {...defaultScenario('nyhamna'), durationDays: 14}},
  {id: 'europipe-ii-1w', label: 'Europipe II offline 1 week', scenario: {...defaultScenario('europipe-ii'), durationDays: 7}},
  {id: 'kaarstoe-5d', label: 'Kårstø offline 5 days', scenario: {...defaultScenario('kaarstoe'), durationDays: 5}},
  {id: 'troll-plus-10', label: 'Run Troll harder (+10 mcm/d)',
    scenario: {...defaultScenario('troll'), mode: 'uprate', volume: DEFAULT_UPRATE_MCMD, durationDays: 7}},
  {id: 'troll-overrun', label: "Troll's September maintenance overruns by a week",
    scenario: {...defaultScenario('troll'), durationDays: TROLL_OVERRUN_DAYS, start: '2027-09-19'},
    note: "Gassco's maintenance plan had Troll offline 2–18 September 2027 (Argus, late 2025; docs/domain.md). The " +
      'planned works are already in the storage baseline, which averages past years with their maintenance; this ' +
      'preset adds only the week after Troll was due back, from 19 September (A-planned).'},
];

const DATE = /^\d{4}-\d{2}-\d{2}$/;
const clamp = (value: number, {min, max}: {min: number; max: number}): number => Math.min(Math.max(value, min), max);

/** "sim=kollsnes&d=3": the scenario as the part of the URL after "#". Defaults are left out. */
export function encodeScenario(s: Scenario): string {
  const parts = [`sim=${encodeURIComponent(s.assetId)}`];
  if (s.mode !== 'cut') parts.push(`mode=${s.mode}`);
  if (s.volume !== null) parts.push(`v=${s.volume}`);
  parts.push(`d=${s.durationDays}`);
  if (s.start !== null) parts.push(`start=${s.start}`);
  if (s.lngCoverPct !== 0) parts.push(`lng=${s.lngCoverPct}`);
  if (s.lagDays !== 0) parts.push(`lag=${s.lagDays}`);
  if (s.euOnly) parts.push('eu=1');
  if (s.baseline !== 'all') parts.push(`base=${s.baseline}`);
  return parts.join('&');
}

const numberOr = (text: string | null, fallback: number): number => {
  if (text === null || text.trim() === '') return fallback;
  const value = Number(text);
  return Number.isFinite(value) ? value : fallback;
};

/**
 * The scenario in a URL hash ("#sim=..." or "sim=..."), or null if there is none or its asset is unknown or not
 * modelled. Values out of range are pulled into range; anything unreadable falls back to its default.
 */
export function decodeScenario(hash: string, params?: SimulatorParamsFile): Scenario | null {
  const query = new URLSearchParams(hash.replace(/^#/, ''));
  const assetId = query.get('sim');
  if (!assetId) return null;
  const asset = params?.assets.find((a) => a.id === assetId);
  if (params && (!asset || !asset.modelled)) return null;
  const base = defaultScenario(assetId);
  const mode: ShockMode = query.get('mode') === 'uprate' && (!asset || asset.can_uprate) ? 'uprate' : 'cut';
  const volumeText = query.get('v');
  const volume = volumeText === null ? null : clamp(numberOr(volumeText, LIMITS.volume.min), LIMITS.volume);
  const start = query.get('start');
  return {
    assetId, mode, volume,
    durationDays: clamp(numberOr(query.get('d'), base.durationDays), LIMITS.duration),
    start: start && DATE.test(start) ? start : null,
    lngCoverPct: clamp(numberOr(query.get('lng'), 0), LIMITS.lng),
    lagDays: Math.round(clamp(numberOr(query.get('lag'), 0), LIMITS.lag)),
    euOnly: query.get('eu') === '1',
    baseline: query.get('base') === 'ex2022' ? 'ex2022' : 'all',
  };
}
