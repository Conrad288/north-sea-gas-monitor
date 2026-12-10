// The keyboard for navigation (Phase 4.5), pure and tested in keys.test.ts:
// - the tabs follow the WAI-ARIA tabs pattern: Left and Right move to the previous and next tab (wrapping), Home and
//   End to the first and last;
// - anywhere on the page, 1-5 open the tabs in order and "/" moves to the asset search, but never while the reader
//   is typing (an input, a text area, a select or editable text) or holding Ctrl, Alt or Cmd (browser shortcuts).
import type {SectionId} from './route';

/** The tab to move to for a key pressed on a tab, or null for any other key. */
export function nextTabIndex(key: string, current: number, count: number): number | null {
  if (count <= 0) return null;
  switch (key) {
    case 'ArrowRight':
      return (current + 1) % count;
    case 'ArrowLeft':
      return (current - 1 + count) % count;
    case 'Home':
      return 0;
    case 'End':
      return count - 1;
    default:
      return null;
  }
}

/** What the key handler needs from a keydown event and its target (a plain object in the tests). */
export interface KeyInput {
  key: string;
  ctrlKey?: boolean;
  altKey?: boolean;
  metaKey?: boolean;
  target: {tagName?: string; isContentEditable?: boolean} | null;
}

/** True while the reader is typing: the key belongs to the field, not to the page. */
export function isTypingTarget(target: KeyInput['target']): boolean {
  if (!target) return false;
  const tag = (target.tagName ?? '').toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable === true;
}

export type KeyAction = {kind: 'section'; section: SectionId} | {kind: 'search'} | null;

/** The page-wide shortcut for a key: a section (1 to the number of tabs), the search ("/"), or nothing. */
export function keyAction(event: KeyInput, sections: readonly SectionId[]): KeyAction {
  if (event.ctrlKey || event.altKey || event.metaKey || isTypingTarget(event.target)) return null;
  if (event.key === '/') return {kind: 'search'};
  if (/^[1-9]$/.test(event.key)) {
    const section = sections[Number(event.key) - 1];
    return section ? {kind: 'section', section} : null;
  }
  return null;
}

/** The "Keyboard" line in About: what each shortcut does, in the tabs' order. */
export const keyboardHelp = (sections: readonly SectionId[], labels: Record<SectionId, string>): string =>
  `${sections.map((id, i) => `${i + 1} ${labels[id]}`).join(', ')}; / find an asset; on the tabs, ← → Home End move between them.`;
