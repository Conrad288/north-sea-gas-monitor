// Which outages the site shows, and how: the in-force rule, the rings on the map and the lists in the panel.
// Pure functions of (outages.json, the anchors, "now"), tested in outages.test.ts.
//
// "Now" is the reader's clock (Date.now() in the app), because "in force" means "right now". outages.json's own
// as_of (the newest message in the source) is shown next to it. Gassco publishes only when something changes, so an
// old newest message is normal; what is flagged is the pipeline not having checked the feed for 7 h
// (meta.json outages_checked_at, isCheckOverdue).
import type {Outage, Position} from '../types/contracts';
import {RINGS} from './style';

const HOUR_MS = 3_600_000;
const DAY_MS = 24 * HOUR_MS;
/**
 * The outage panel warns when the hourly job's last successful outage check (meta.json outages_checked_at) is older
 * than this. The job runs hourly; a run that changes nothing refreshes the time only on the sixth hourly run
 * (pipeline/transform/publish.py, OUTAGES_CHECK_REFRESH less OUTAGES_CHECK_SLACK), so in a quiet stretch a healthy
 * pipeline's time is up to 6 h old plus the minutes a run takes to deploy. 7 h = that refresh plus one hourly run:
 * the warning means at least one check was missed. docs/design.md, "Freshness", says why.
 */
export const CHECK_OVERDUE_HOURS = 7;
/** The panel lists planned outages that start within this many days. */
export const UPCOMING_DAYS = 7;

const time = (iso: string) => Date.parse(iso);
/** start <= now < end: an outage that starts this instant is in force; one that ends this instant is not. */
const coversNow = (o: Outage, now: number) => time(o.start) <= now && now < time(o.end);

/** In force now: status Active (the latest version stands) and now inside [start, end). */
export const isInForce = (o: Outage, now: number): boolean => o.status === 'Active' && coversNow(o, now);

/**
 * Dismissed (the operator withdrew the message) and now inside [start, end): it would be in force otherwise. Shown
 * only with the "Show dismissed" toggle, dimmed. Inactive messages (REMIT "no longer relevant") are never shown.
 */
export const isDismissedNow = (o: Outage, now: number): boolean => o.status === 'Dismissed' && coversNow(o, now);

/** Unplanned first (the market news), then the larger volume first; ties by start, then id, so the order is stable. */
export function byImportance(a: Outage, b: Outage): number {
  if (a.type !== b.type) return a.type === 'unplanned' ? -1 : 1;
  if (a.volume_mcmd !== b.volume_mcmd) return b.volume_mcmd - a.volume_mcmd;
  return time(a.start) - time(b.start) || a.id.localeCompare(b.id);
}

/** The panel's main list: outages in force now, most important first. */
export const inForceList = (records: Outage[], now: number): Outage[] =>
  records.filter((o) => isInForce(o, now)).sort(byImportance);

export const dismissedList = (records: Outage[], now: number): Outage[] =>
  records.filter((o) => isDismissedNow(o, now)).sort(byImportance);

/** Planned outages (status Active) that start after now and within the next 7 days, soonest first. */
export function upcomingPlanned(records: Outage[], now: number, days = UPCOMING_DAYS): Outage[] {
  const until = now + days * DAY_MS;
  return records
    .filter((o) => o.status === 'Active' && o.type === 'planned' && time(o.start) > now && time(o.start) <= until)
    .sort((a, b) => time(a.start) - time(b.start) || a.id.localeCompare(b.id));
}

/**
 * True when the last outage check is MORE than 7 h before now (exactly 7 h is not overdue), or when meta.json has
 * no record of one: then nobody can say the list is current.
 */
export const isCheckOverdue = (checkedAt: string | null | undefined, now: number): boolean =>
  !checkedAt || now - time(checkedAt) > CHECK_OVERDUE_HOURS * HOUR_MS;

/** Whole hours between a time and now, for "last checked 5 h ago". */
export const ageHours = (since: string, now: number): number => Math.floor((now - time(since)) / HOUR_MS);

// ------------------------------------------------------------------------------------------------------------
// Rings
// ------------------------------------------------------------------------------------------------------------

/** One ring on the map: every shown outage at one asset, summed. */
export interface Ring {
  /** network.geojson feature id (outages.json topology_id). */
  topologyId: string;
  /** The feature's name in network.geojson, for the tooltip title. */
  name: string;
  position: Position;
  /** The outages at this asset, most important first. */
  outages: Outage[];
  /** Sum of their unavailable capacity, mcm/d. The ring's size. */
  totalMcmd: number;
  /** True if any of them is unplanned: the ring is drawn in the bright tint. */
  unplanned: boolean;
  /** A ring of dismissed messages (shown only with the toggle, dimmed). Never mixed with in-force ones. */
  dismissed: boolean;
}

/**
 * Ring radius in pixels. Like the landing-point dots, it grows with the SQUARE ROOT of the volume, so the ring's
 * area is proportional to the unavailable mcm/d. A floor keeps a 1 mcm/d outage visible.
 */
export const ringRadius = (totalMcmd: number): number =>
  Math.max(RINGS.minRadius, Math.sqrt(Math.max(totalMcmd, 0)) * RINGS.radiusPerSqrtMcmd);

export interface RingsResult {
  rings: Ring[];
  /** topology_ids with no anchor on the map (should never happen; the panel says so if it does). */
  unplaced: string[];
}

/**
 * The rings to draw: outages in force grouped by asset, plus (with the toggle) dismissed ones grouped apart.
 * Larger rings come first, so deck.gl draws the small ones on top of them.
 */
export function buildRings(
  records: Outage[],
  now: number,
  anchors: Map<string, Position>,
  names: Map<string, string>,
  showDismissed: boolean,
): RingsResult {
  const groups = new Map<string, Ring>();
  const unplaced = new Set<string>();
  const add = (outage: Outage, dismissed: boolean) => {
    const position = anchors.get(outage.topology_id);
    if (!position) return void unplaced.add(outage.topology_id);
    const key = `${outage.topology_id}|${dismissed}`;
    const ring = groups.get(key) ?? {
      topologyId: outage.topology_id,
      name: names.get(outage.topology_id) ?? outage.asset_name,
      position,
      outages: [],
      totalMcmd: 0,
      unplanned: false,
      dismissed,
    };
    ring.outages.push(outage);
    ring.totalMcmd += outage.volume_mcmd;
    ring.unplanned ||= outage.type === 'unplanned';
    groups.set(key, ring);
  };
  for (const outage of inForceList(records, now)) add(outage, false);
  if (showDismissed) for (const outage of dismissedList(records, now)) add(outage, true);
  const rings = [...groups.values()].sort((a, b) => b.totalMcmd - a.totalMcmd || a.topologyId.localeCompare(b.topologyId));
  return {rings, unplaced: [...unplaced].sort()};
}
