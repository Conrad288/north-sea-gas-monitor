// Pick what to simulate: a search box over every asset, grouped by kind. Each modelled asset is a button (Tab and
// Enter, or the arrow keys between results); an asset the simulator cannot model is listed with its reason, so
// "not modelled" is said rather than hidden. The map does the same on click (App.tsx).
import {useId, useMemo, useRef, useState, type KeyboardEvent} from 'react';
import type {SimAsset, SimKind} from '../../types/contracts';

export const KIND_LABELS: Record<SimKind, string> = {
  landing_point: 'Landing points',
  plant: 'Processing plants',
  hub: 'Hubs',
  field: 'Fields',
  group: 'Field groups',
  pipeline: 'Pipelines',
};
const KIND_ORDER: SimKind[] = ['plant', 'field', 'group', 'pipeline', 'landing_point', 'hub'];

/** "Kollsnes", "kollsnes", "Kårstø" for "karsto": accents and case do not matter. */
export const fold = (text: string): string => text.normalize('NFD').replace(/[̀-ͯ]/g, '').replace('ø', 'o').replace('æ', 'ae').toLowerCase();

/** The assets a search shows, grouped by kind in KIND_ORDER, modelled ones first in each group, then by name. */
export function searchAssets(assets: SimAsset[], query: string): {kind: SimKind; assets: SimAsset[]}[] {
  const q = fold(query.trim());
  const hits = assets.filter((a) => !q || fold(a.name).includes(q) || a.id.includes(q));
  return KIND_ORDER.map((kind) => ({
    kind,
    assets: hits
      .filter((a) => a.kind === kind)
      .sort((a, b) => Number(b.modelled) - Number(a.modelled) || a.name.localeCompare(b.name)),
  })).filter((group) => group.assets.length > 0);
}

interface AssetPickerProps {
  assets: SimAsset[];
  selected: string | null;
  onPick: (id: string) => void;
}

export function AssetPicker({assets, selected, onPick}: AssetPickerProps) {
  const [query, setQuery] = useState('');
  const ids = {search: useId(), count: useId()};
  const list = useRef<HTMLDivElement>(null);
  const groups = useMemo(() => searchAssets(assets, query), [assets, query]);
  const shown = groups.reduce((n, g) => n + g.assets.filter((a) => a.modelled).length, 0);

  /** Up and Down move between the results; Down from the search box goes to the first one. */
  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    const buttons = [...(list.current?.querySelectorAll<HTMLButtonElement>('button.sim-asset') ?? [])];
    if (!buttons.length) return;
    event.preventDefault();
    const at = buttons.indexOf(document.activeElement as HTMLButtonElement);
    const next = at < 0 ? 0 : Math.min(Math.max(at + (event.key === 'ArrowDown' ? 1 : -1), 0), buttons.length - 1);
    buttons[next]!.focus();
  };

  return (
    <div className="sim-picker" onKeyDown={onKeyDown}>
      <label className="sim-label" htmlFor={ids.search}>Find a field, plant, pipeline or landing point</label>
      <input
        id={ids.search}
        className="sim-search"
        type="search"
        value={query}
        placeholder="e.g. Troll, Kårstø, Europipe"
        autoComplete="off"
        aria-describedby={ids.count}
        onChange={(event) => setQuery(event.target.value)}
      />
      <p id={ids.count} className="sim-count" aria-live="polite">
        {shown} {shown === 1 ? 'asset' : 'assets'} to simulate{query ? ` match "${query}"` : ''}. Or click one on the map.
      </p>
      <div className="sim-asset-list" ref={list}>
        {groups.map((group) => (
          <section key={group.kind} aria-label={KIND_LABELS[group.kind]}>
            <h4>{KIND_LABELS[group.kind]}</h4>
            <ul>
              {group.assets.map((asset) => (
                <li key={asset.id}>
                  {asset.modelled ? (
                    <button
                      type="button"
                      className="sim-asset"
                      aria-pressed={asset.id === selected}
                      onClick={() => onPick(asset.id)}
                    >
                      {asset.name}
                      {asset.capacity_mcmd !== null && asset.kind !== 'landing_point' && (
                        <span className="num sim-asset-cap">{asset.capacity_mcmd} mcm/d</span>
                      )}
                    </button>
                  ) : (
                    <span className="sim-asset-off">
                      {asset.name} <span className="sim-asset-reason">not modelled: {asset.reason}</span>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
        {groups.length === 0 && <p className="panel-empty">Nothing matches.</p>}
      </div>
    </div>
  );
}
