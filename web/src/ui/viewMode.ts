// Simple or Trader view (docs/design.md, "Simple and Trader"). Same data in both; Simple changes only the wording
// and the density: bigger text, fewer numbers, one plain sentence per panel. Simple is the default on a first visit.
import {useState} from 'react';
import {browserStorage, readKey, writeKey, type KeyValueStore} from './storage';

export type ViewMode = 'simple' | 'trader';

export const VIEW_MODE_KEY = 'nsgm.view-mode';
export const DEFAULT_VIEW_MODE: ViewMode = 'simple';

/** The remembered view, or Simple (first visit, an unknown value, or storage unavailable). */
export function readViewMode(store: KeyValueStore | null): ViewMode {
  const value = readKey(store, VIEW_MODE_KEY);
  return value === 'simple' || value === 'trader' ? value : DEFAULT_VIEW_MODE;
}

/** Remember the view; false when storage is unavailable (the choice then lasts for this visit only). */
export const saveViewMode = (store: KeyValueStore | null, mode: ViewMode): boolean => writeKey(store, VIEW_MODE_KEY, mode);

/** The view and a setter that also remembers it. */
export function useViewMode(): [ViewMode, (mode: ViewMode) => void] {
  const [mode, setMode] = useState<ViewMode>(() => readViewMode(browserStorage()));
  const set = (next: ViewMode) => {
    setMode(next);
    saveViewMode(browserStorage(), next);
  };
  return [mode, set];
}
