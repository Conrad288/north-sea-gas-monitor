// The key-numbers strip (Phase 4.5): four tiles at the top of the screen, each the main number of a section, with a
// one-word status and, on hover or focus, its source and as-of. Pure, tested in tiles.test.ts against the panels
// on today's data. Nothing new is computed here: every value comes from the helpers the panels use.
import type {MetaFile, NominationsFile, Outage, PricesFile, StoragePoint} from '../../types/contracts';
import {formatEur, formatMcmd, formatOsloTime, formatPct, formatShortUtc, formatSigned, formatUtc} from '../../format';
import {pointsVsAverage} from '../panels/storage';
import {storagePlain} from '../panels/plain';
import {dayChange} from '../panels/prices';
import type {SectionId} from './route';

export type TileId = 'norway' | 'outages' | 'storage' | 'ttf';

export interface Tile {
  id: TileId;
  /** The section the tile opens. */
  section: SectionId;
  label: string;
  /** The number, as the section shows it ("337.1", "2", "59.4%", "78.87"). */
  value: string;
  unit: string;
  /** A second number, when the tile has one ("19.2 mcm/d", "−20.1 pts", "+1.2%"). */
  extra: string | null;
  /** One word: what the number is doing or what it is. */
  status: string;
  /** Source and as-of, shown on hover and focus (and read as the tile's description). */
  asOf: string;
}

export interface KeyNumbersInput {
  nominations: NominationsFile;
  /** Outages in force now (map/outages.ts inForceList): the same list the Outages panel shows. */
  inForce: Outage[];
  outagesAsOf: string;
  /** The latest storage day. */
  storage: StoragePoint;
  /** Only when meta.json lists prices.json (data/load.ts); no TTF tile otherwise. */
  prices: PricesFile | null;
  meta: MetaFile;
}

/** Signed points, with formatSigned's true minus sign: "−20.1 pts". */
const signedPoints = (points: number): string => `${formatSigned(points, 1)} pts`;

export function keyNumbers({nominations, inForce, outagesAsOf, storage, prices, meta}: KeyNumbersInput): Tile[] {
  const offline = inForce.reduce((sum, o) => sum + o.volume_mcmd, 0);
  const storageEntry = meta.datasets.storage;
  const points = pointsVsAverage(storage);
  const tiles: Tile[] = [
    {
      id: 'norway',
      section: 'today',
      label: 'Norway exports',
      value: formatMcmd(nominations.ncs_total_mcmd),
      unit: 'mcm/d',
      extra: null,
      // Nominations: what shippers have scheduled for today (the headline's definition).
      status: 'scheduled',
      asOf: `Gassco nominations, gas day ${nominations.gas_day}, updated ${formatOsloTime(nominations.updated_at)}`,
    },
    {
      id: 'outages',
      section: 'today',
      label: 'Outages in force',
      value: String(inForce.length),
      unit: inForce.length === 1 ? 'outage' : 'outages',
      extra: `${formatMcmd(offline)} mcm/d`,
      status: inForce.length === 0 ? 'none' : inForce.some((o) => o.type === 'unplanned') ? 'unplanned' : 'planned',
      asOf: `Gassco UMM, last message ${formatShortUtc(meta.datasets.outages?.as_of ?? outagesAsOf)}`,
    },
    {
      id: 'storage',
      section: 'storage',
      label: 'EU storage',
      value: formatPct(storage.eu_pct),
      unit: 'full',
      extra: points === null ? null : signedPoints(points),
      // Against the 5-year average for the date, as the panel's sentence: "below avg", "above avg", "at avg".
      status: `${storagePlain(storage).comparison?.replace('level with', 'at') ?? 'no'} avg`,
      // GIE's terms: the credit wherever AGSI+ data appears (meta.json, checked in load.ts).
      asOf: `${storageEntry?.credit ?? 'GIE AGSI+'}${storageEntry?.as_of ? ` · as of ${formatUtc(storageEntry.as_of)}` : ''}`,
    },
  ];
  const last = prices?.series.at(-1);
  if (prices && last) {
    const change = dayChange(prices.series);
    tiles.push({
      id: 'ttf',
      section: 'price',
      label: 'TTF front-month',
      value: formatEur(last.close),
      unit: 'EUR/MWh',
      // No % across a contract roll: it would compare two contracts (pricePlain says the same).
      extra: change && !change.acrossRoll ? `${formatSigned(change.pct, 1)}%` : null,
      status: !change ? 'last close' : change.acrossRoll ? 'roll' : change.pct > 0 ? 'up' : change.pct < 0 ? 'down' : 'unchanged',
      asOf: `${prices.label} · close of ${last.date}`,
    });
  }
  return tiles;
}
