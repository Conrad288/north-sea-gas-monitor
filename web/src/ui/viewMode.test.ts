import {describe, expect, it} from 'vitest';
import {DEFAULT_VIEW_MODE, readViewMode, saveViewMode, VIEW_MODE_KEY} from './viewMode';
import {browserStorage, readKey, writeKey, type KeyValueStore} from './storage';

/** A working store backed by a Map. */
const memoryStore = (): KeyValueStore & {data: Map<string, string>} => {
  const data = new Map<string, string>();
  return {data, getItem: (key) => data.get(key) ?? null, setItem: (key, value) => void data.set(key, value)};
};

/** A store that throws on every access, as a browser does when storage is blocked or full. */
const brokenStore: KeyValueStore = {
  getItem: () => {
    throw new DOMException('The operation is insecure.', 'SecurityError');
  },
  setItem: () => {
    throw new DOMException('Quota exceeded', 'QuotaExceededError');
  },
};

describe('Simple / Trader view', () => {
  it('is Simple on a first visit', () => {
    expect(DEFAULT_VIEW_MODE).toBe('simple');
    expect(readViewMode(memoryStore())).toBe('simple');
  });

  it('remembers the choice', () => {
    const store = memoryStore();
    expect(saveViewMode(store, 'trader')).toBe(true);
    expect(store.data.get(VIEW_MODE_KEY)).toBe('trader');
    expect(readViewMode(store)).toBe('trader');
    saveViewMode(store, 'simple');
    expect(readViewMode(store)).toBe('simple');
  });

  it('falls back to Simple for a value it does not know', () => {
    const store = memoryStore();
    store.data.set(VIEW_MODE_KEY, 'expert');
    expect(readViewMode(store)).toBe('simple');
  });

  it('works without storage: no store at all', () => {
    expect(readViewMode(null)).toBe('simple');
    expect(saveViewMode(null, 'trader')).toBe(false);
  });

  it('works without storage: a store that throws on read and on write', () => {
    expect(() => readViewMode(brokenStore)).not.toThrow();
    expect(readViewMode(brokenStore)).toBe('simple');
    expect(() => saveViewMode(brokenStore, 'trader')).not.toThrow();
    expect(saveViewMode(brokenStore, 'trader')).toBe(false);
  });

  it('finds no browser storage where there is no window (and does not throw)', () => {
    expect(browserStorage()).toBeNull();
    expect(readKey(null, 'x')).toBeNull();
    expect(writeKey(null, 'x', 'y')).toBe(false);
  });
});
