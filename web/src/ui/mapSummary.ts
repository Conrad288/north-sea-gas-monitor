// What the map shows, in words and as table rows: for screen readers (a visually hidden summary next to the map)
// and for anyone who prefers a table ("View as table"). Same data as the map: today's nomination and the latest
// measured flow at each landing point, and the outages in force. Pure, tested in mapSummary.test.ts.
import type {NominationsFile, Outage} from '../types/contracts';
import type {LandingPointView} from '../map/layers';
import {countryName} from '../content/countries';
import {formatMcmd} from '../format';

export interface LandingRow {
  id: string;
  name: string;
  country: string;
  /** Today's nomination, mcm/d; null when the feed has none for this point. */
  today: number | null;
  /** Latest measured flow, mcm/d; null when ENTSOG has no value. */
  measured: number | null;
  measuredGasDay: string;
  provisional: boolean;
  /** One of the six points of the Norway total (St Fergus is not: its ENTSOG figure includes UK-sector gas). */
  inNorwayTotal: boolean;
  /** flows.json's note on the measured value, if any. */
  note: string | null;
}

export interface OutageRow {
  id: string;
  name: string;
  type: 'Planned' | 'Unplanned';
  volume: number;
  start: string;
  end: string;
}

export interface MapSummary {
  gasDay: string;
  landing: LandingRow[];
  outages: OutageRow[];
  /** The same, as sentences: what a screen reader reads. */
  sentences: string[];
}

/** Landing points largest nomination first; outages in the panel's order (most important first). */
export function mapSummary(
  landingPoints: LandingPointView[],
  inForce: Outage[],
  names: Map<string, string>,
  nominations: NominationsFile,
): MapSummary {
  const landing: LandingRow[] = landingPoints
    .map((lp) => ({
      id: lp.id,
      name: lp.name,
      country: countryName(lp.country),
      today: lp.todayMcmd,
      measured: lp.measuredMcmd,
      measuredGasDay: lp.measuredGasDay,
      provisional: lp.measuredStatus === 'Provisional',
      inNorwayTotal: lp.inNorwayTotal,
      note: lp.measuredNote,
    }))
    .sort((a, b) => (b.today ?? -1) - (a.today ?? -1) || a.name.localeCompare(b.name));
  const outages: OutageRow[] = inForce.map((o) => ({
    id: o.id,
    name: names.get(o.topology_id) ?? o.asset_name,
    type: o.type === 'unplanned' ? 'Unplanned' : 'Planned',
    volume: o.volume_mcmd,
    start: o.start.slice(0, 10),
    end: o.end.slice(0, 10),
  }));

  const mcmd = (value: number | null) => (value === null ? 'no data' : `${formatMcmd(value)} mcm/d`);
  const sentences = [
    `Map of Norway's gas export pipelines to Europe and the UK. Gas day ${nominations.gas_day}: ` +
      `${formatMcmd(nominations.ncs_total_mcmd)} mcm/d nominated at all Norwegian exits.`,
    `Nominated today at the ${landing.length} landing points: ` +
      landing.map((row) => `${row.name}, ${row.country}: ${mcmd(row.today)}`).join('; ') + '.',
    `Latest measured flow: ` +
      landing
        .map((row) => `${row.name} ${mcmd(row.measured)} on gas day ${row.measuredGasDay}${row.inNorwayTotal ? '' : ' (not in the Norway total)'}`)
        .join('; ') + '.',
    outages.length
      ? `Outages in force: ` +
        outages.map((o) => `${o.name}, ${o.type.toLowerCase()}, ${formatMcmd(o.volume)} mcm/d offline until ${o.end}`).join('; ') + '.'
      : 'No outages in force.',
  ];
  return {gasDay: nominations.gas_day, landing, outages, sentences};
}
