// "Find an asset" (Phase 4.5): the search behind the top bar's box. Every field, plant, pipeline, landing point, hub
// and field group in network.geojson (the map's own features, so each result has a place to fly to), plus the
// simulator's assets that the map does not draw (SEGAL). A pipeline's "schematic link" segments are not results of
// their own: their names lead to the pipeline they belong to (part_of). Pure, tested in nav.test.tsx.
import type {NetworkFile, Outage, SimAsset, SimKind} from '../../types/contracts';
import {fold} from '../sim/AssetPicker';

export interface AssetEntry {
  id: string;
  name: string;
  kind: SimKind;
  /** Other names that find it: its schematic links' names. */
  aliases: string[];
  /** Topology ids that count as this asset for its outages: itself, its members (groups) and its links. */
  memberIds: string[];
}

/** One asset of a kind, for the card and the results: "processing plant". */
export const KIND_SINGULAR: Record<SimKind, string> = {
  landing_point: 'landing point',
  plant: 'processing plant',
  hub: 'hub',
  field: 'field',
  group: 'field group',
  pipeline: 'pipeline',
};

const KINDS = new Set<string>(Object.keys(KIND_SINGULAR));
/** Results by kind: what a reader most often looks for first. */
const KIND_ORDER: SimKind[] = ['landing_point', 'plant', 'field', 'pipeline', 'group', 'hub'];

export function buildAssetIndex(network: NetworkFile, simAssets: SimAsset[] | null): AssetEntry[] {
  const entries = new Map<string, AssetEntry>();
  for (const feature of network.features) {
    const {id, type, name, part_of, members} = feature.properties;
    if (!KINDS.has(type) || part_of) continue;
    entries.set(id, {id, name, kind: type as SimKind, aliases: [], memberIds: [id, ...(members ?? [])]});
  }
  // Schematic links: their names and ids lead to their pipeline.
  for (const feature of network.features) {
    const {id, name, part_of} = feature.properties;
    const parent = part_of ? entries.get(part_of) : undefined;
    if (parent) {
      parent.aliases.push(name);
      parent.memberIds.push(id);
    }
  }
  for (const asset of simAssets ?? []) {
    if (!entries.has(asset.id)) entries.set(asset.id, {id: asset.id, name: asset.name, kind: asset.kind, aliases: [], memberIds: [asset.id]});
  }
  return [...entries.values()];
}

/**
 * The results for what was typed: names (and aliases) containing it, accents and case ignored, or the id. Names
 * starting with it come first, then by kind and name. At most `limit`.
 */
export function searchIndex(entries: AssetEntry[], query: string, limit = 8): AssetEntry[] {
  const q = fold(query.trim());
  if (!q) return [];
  const score = (entry: AssetEntry): number | null => {
    const names = [entry.name, ...entry.aliases].map(fold);
    if (names.some((n) => n.startsWith(q))) return 0;
    if (names.some((n) => n.includes(q)) || entry.id.includes(q)) return 1;
    return null;
  };
  return entries
    .flatMap((entry) => {
      const s = score(entry);
      return s === null ? [] : [{entry, s}];
    })
    .sort((a, b) => a.s - b.s || KIND_ORDER.indexOf(a.entry.kind) - KIND_ORDER.indexOf(b.entry.kind) || a.entry.name.localeCompare(b.entry.name))
    .slice(0, limit)
    .map((hit) => hit.entry);
}

/** The outages in force on an asset (its own id, its members or links), in the order given. */
export const outagesOn = (entry: AssetEntry, inForce: Outage[]): Outage[] =>
  inForce.filter((outage) => entry.memberIds.includes(outage.topology_id));

/** The card's capacity line: the simulator's sourced capacity, or "not modelled". */
export function capacityLine(asset: SimAsset | null | undefined): string {
  if (!asset) return 'not modelled';
  if (asset.capacity_text) return asset.capacity_text;
  return asset.modelled ? 'no sourced capacity' : 'not modelled';
}
