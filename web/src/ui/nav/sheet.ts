// The phone's bottom sheet (Phase 4.5): the open section over the map, at one of three heights. Peek shows the
// section's title and lead sentence, half the map's height, full nearly all of it. The handle cycles through them
// (a tap, or Enter and Space on the button) or is dragged and snaps to the nearest. Pure, tested in nav.test.tsx.

export const SHEET_HEIGHTS = ['peek', 'half', 'full'] as const;
export type SheetHeight = (typeof SHEET_HEIGHTS)[number];

/** Peek at most, in px: the handle, the section's title line and a two- or three-line lead sentence (Simple view). */
export const PEEK_PX = 184;
/** The tab bar along the bottom of a phone screen (styles.css --tabbar): the sheet sits on it, over the map. */
export const TABBAR_PX = 52;
/** Space left under the last whole block at peek, px. */
export const PEEK_PADDING_PX = 8;

/** The handle's words: its accessible name says the height now and what a press does. */
export const SHEET_LABELS: Record<SheetHeight, string> = {
  peek: 'Section panel: lead only. Show more',
  half: 'Section panel: half height. Show all',
  full: 'Section panel: full height. Show the map',
};

/** A tap on the handle: peek → half → full → peek. */
export const nextSheet = (height: SheetHeight): SheetHeight =>
  SHEET_HEIGHTS[(SHEET_HEIGHTS.indexOf(height) + 1) % SHEET_HEIGHTS.length]!;

/**
 * Each height in px for a map area `available` px tall, as styles.css draws it: peek is `peekPx` (measured, see
 * peekHeight), half is calc(50% − tab bar / 2), full calc(100% − tab bar − 8px).
 */
export const sheetPx = (height: SheetHeight, available: number, peekPx: number = PEEK_PX): number =>
  height === 'peek'
    ? Math.min(peekPx, available)
    : height === 'half'
      ? Math.max(Math.round(available / 2 - TABBAR_PX / 2), 0)
      : Math.max(available - TABBAR_PX - 8, 0);

/** The end of a drag: the height nearest to where the sheet was let go. */
export function snapSheet(px: number, available: number, peekPx: number = PEEK_PX): SheetHeight {
  let best: SheetHeight = 'peek';
  for (const height of SHEET_HEIGHTS) {
    if (Math.abs(sheetPx(height, available, peekPx) - px) < Math.abs(sheetPx(best, available, peekPx) - px)) best = height;
  }
  return best;
}

/** A block of the open section: its top and bottom edge, in px from the sheet's top edge. */
export interface Block {
  top: number;
  bottom: number;
}

/**
 * The peek height that ends on a clean line (Phase 4.6): under the last block that fits whole in PEEK_PX, with a
 * little space, but never into the next block (so no chart or line is cut through at the sheet's edge, not even its
 * top pixel). `blocks` are the section's blocks in order, its title line first. With no block that fits, the full
 * PEEK_PX (the sheet then scrolls as before).
 */
export function peekHeight(blocks: Block[], max: number = PEEK_PX, padding: number = PEEK_PADDING_PX): number {
  const shown = blocks.filter((b) => b.bottom > b.top); // an empty or hidden block takes no room
  let end = 0;
  let next = Infinity;
  for (const [i, block] of shown.entries()) {
    if (block.bottom + padding > max) break;
    end = block.bottom;
    next = shown[i + 1]?.top ?? Infinity;
  }
  return end > 0 ? Math.floor(Math.min(end + padding, Math.max(next, end))) : max;
}

/**
 * The map's bottom inset on a phone (map/camera.ts): what the sheet and the tab bar cover. At full height the map is
 * hidden, so null: the camera keeps the view it had.
 */
export const mapInsetBottom = (height: SheetHeight, available: number, peekPx: number = PEEK_PX): number | null =>
  height === 'full' ? null : TABBAR_PX + sheetPx(height, available, peekPx);
