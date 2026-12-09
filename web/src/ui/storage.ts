// The browser's localStorage, used for two small choices: Simple or Trader view, and "tour already seen".
// Every access is inside try/catch: a browser can refuse storage (private mode, blocked cookies, a full quota), and
// even reading window.localStorage can throw. When it does, the page works as on a first visit and remembers nothing.

/** The two Storage methods we use; tests pass a stand-in. */
export type KeyValueStore = Pick<Storage, 'getItem' | 'setItem'>;

/** window.localStorage, or null when the browser refuses it (or there is no window, as in tests). */
export function browserStorage(): KeyValueStore | null {
  try {
    return window.localStorage ?? null;
  } catch {
    return null;
  }
}

/** The stored value, or null when absent or when storage is unavailable. */
export function readKey(store: KeyValueStore | null, key: string): string | null {
  if (!store) return null;
  try {
    return store.getItem(key);
  } catch {
    return null;
  }
}

/** Store a value; false (and no error) when storage is unavailable. */
export function writeKey(store: KeyValueStore | null, key: string, value: string): boolean {
  if (!store) return false;
  try {
    store.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}
