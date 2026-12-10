// "Find an asset": the search box in the top bar ("/" moves to it, App.tsx). The WAI-ARIA combobox pattern: type,
// Up and Down move through the results, Enter picks one, Escape closes the list (and then clears the box). Picking
// flies the map to the asset and opens its card (AssetCard.tsx).
import {useState, type KeyboardEvent} from 'react';
import {KIND_SINGULAR, searchIndex, type AssetEntry} from './assets';

export const SEARCH_ID = 'asset-search';
const LIST_ID = 'asset-results';
const optionId = (i: number) => `asset-option-${i}`;

interface AssetSearchProps {
  entries: AssetEntry[];
  onPick: (entry: AssetEntry) => void;
  /** First use: the simulator's asset list (capacities, the card's "Simulate this") starts loading. */
  onFirstUse: () => void;
}

export function AssetSearch({entries, onPick, onFirstUse}: AssetSearchProps) {
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const results = searchIndex(entries, query);
  const expanded = open && results.length > 0;

  const pick = (entry: AssetEntry) => {
    setOpen(false);
    setQuery(entry.name);
    onPick(entry);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!expanded) return setOpen(true);
      const step = event.key === 'ArrowDown' ? 1 : -1;
      setActive((i) => (i + step + results.length) % results.length);
    } else if (event.key === 'Enter' && expanded) {
      event.preventDefault();
      pick(results[Math.min(active, results.length - 1)]!);
    } else if (event.key === 'Escape') {
      if (expanded) setOpen(false);
      else setQuery('');
    }
  };

  return (
    <div className="asset-search">
      <label className="visually-hidden" htmlFor={SEARCH_ID}>
        Find an asset: a field, plant, pipeline or landing point
      </label>
      <input
        id={SEARCH_ID}
        type="search"
        role="combobox"
        autoComplete="off"
        spellCheck={false}
        placeholder="Find an asset  /"
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={LIST_ID}
        aria-activedescendant={expanded ? optionId(Math.min(active, results.length - 1)) : undefined}
        aria-keyshortcuts="/"
        value={query}
        onFocus={onFirstUse}
        onChange={(event) => {
          setQuery(event.target.value);
          setActive(0);
          setOpen(true);
        }}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      <ul id={LIST_ID} role="listbox" aria-label="Assets" className="asset-results" hidden={!expanded}>
        {expanded &&
          results.map((entry, i) => (
            <li
              key={entry.id}
              id={optionId(i)}
              role="option"
              aria-selected={i === Math.min(active, results.length - 1)}
              // mousedown, not click: the box would lose focus (and close the list) before the click lands.
              onMouseDown={(event) => {
                event.preventDefault();
                pick(entry);
              }}
            >
              <span className="asset-name">{entry.name}</span> <span className="asset-kind">{KIND_SINGULAR[entry.kind]}</span>
            </li>
          ))}
      </ul>
    </div>
  );
}
