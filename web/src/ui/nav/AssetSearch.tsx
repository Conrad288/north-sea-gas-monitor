// "Find an asset": a small button in the top bar that opens into a search box, on a click or on "/" (App.tsx), and goes
// back to a button when it is left empty or on Escape (searchState.ts has the rules). Open, it is the WAI-ARIA combobox
// pattern: type, Up and Down move through the results, Enter picks one, Escape closes the list. Picking flies the map to
// the asset and opens its card (AssetCard.tsx).
import {useEffect, useImperativeHandle, useReducer, useRef, type KeyboardEvent, type Ref} from 'react';
import {KIND_SINGULAR, searchIndex, type AssetEntry} from './assets';
import {CLOSED, searchReducer} from './searchState';

export const SEARCH_ID = 'asset-search';
const LIST_ID = 'asset-results';
const optionId = (i: number) => `asset-option-${i}`;
/** The name of the button and of the box it becomes. */
const LABEL = 'Find an asset: a field, plant, pipeline or landing point';

/** What App.tsx can ask of the search. */
export interface AssetSearchHandle {
  /** Open the box and put the cursor in it ("/"). */
  open: () => void;
  /** Put the focus back on the search as it is, box or button (the asset card closed). */
  focus: () => void;
}

interface AssetSearchProps {
  entries: AssetEntry[];
  onPick: (entry: AssetEntry) => void;
  /** First use: the simulator's asset list (capacities, the card's "Simulate this") starts loading. */
  onFirstUse: () => void;
  ref?: Ref<AssetSearchHandle>;
}

export function AssetSearch({entries, onPick, onFirstUse, ref}: AssetSearchProps) {
  const [{expanded, query, listOpen, active}, send] = useReducer(searchReducer, CLOSED);
  const input = useRef<HTMLInputElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  /** The button and the box replace each other: after a switch by the reader, the focus goes to the new one. */
  const followFocus = useRef(false);
  useEffect(() => {
    if (!followFocus.current) return;
    followFocus.current = false;
    (expanded ? input.current : button.current)?.focus();
  }, [expanded]);
  const open = () => {
    if (expanded) return input.current?.focus();
    followFocus.current = true;
    send({type: 'expand'});
  };
  useImperativeHandle(ref, () => ({open, focus: () => (input.current ?? button.current)?.focus()}));

  const results = searchIndex(entries, query);
  const showList = listOpen && results.length > 0;
  const highlighted = Math.min(active, results.length - 1);
  const pick = (entry: AssetEntry) => {
    send({type: 'pick', name: entry.name});
    onPick(entry);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      send({type: 'move', step: event.key === 'ArrowDown' ? 1 : -1, count: results.length});
    } else if (event.key === 'Enter' && showList) {
      event.preventDefault();
      pick(results[highlighted]!);
    } else if (event.key === 'Escape') {
      event.preventDefault(); // the browser's own Escape in a search box clears it, list or not
      followFocus.current = !showList;
      send({type: 'escape', count: results.length});
    }
  };

  return (
    <div className={`asset-search${expanded ? ' expanded' : ''}`}>
      <svg className="icon search-icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
        <circle cx="7" cy="7" r="4.5" />
        <path d="M10.5 10.5l3.5 3.5" />
      </svg>
      {!expanded ? (
        <button type="button" ref={button} className="search-button" aria-label={LABEL} aria-expanded={false} aria-keyshortcuts="/"
          title="Find an asset  /" onClick={open} />
      ) : (
        <>
          <label className="visually-hidden" htmlFor={SEARCH_ID}>
            {LABEL}
          </label>
          <input
            id={SEARCH_ID}
            ref={input}
            type="search"
            role="combobox"
            autoComplete="off"
            spellCheck={false}
            placeholder="Find an asset  /"
            aria-autocomplete="list"
            aria-expanded={showList}
            aria-controls={LIST_ID}
            aria-activedescendant={showList ? optionId(highlighted) : undefined}
            aria-keyshortcuts="/"
            value={query}
            onFocus={onFirstUse}
            onChange={(event) => send({type: 'type', query: event.target.value})}
            onBlur={() => send({type: 'blur'})}
            onKeyDown={onKeyDown}
          />
          <ul id={LIST_ID} role="listbox" aria-label="Assets" className="asset-results" hidden={!showList}>
            {showList &&
              results.map((entry, i) => (
                <li
                  key={entry.id}
                  id={optionId(i)}
                  role="option"
                  aria-selected={i === highlighted}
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
        </>
      )}
    </div>
  );
}
