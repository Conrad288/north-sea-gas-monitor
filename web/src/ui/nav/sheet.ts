// The phone's bottom sheet (Phase 4.5): the open section over the map, at one of three heights. Peek shows the
// section's title and lead sentence, half the map's height, full nearly all of it. The handle cycles through them
// (a tap, or Enter and Space on the button) or is dragged and snaps to the nearest. Pure, tested in nav.test.tsx.

export const SHEET_HEIGHTS = ['peek', 'half', 'full'] as const;
export type SheetHeight = (typeof SHEET_HEIGHTS)[number];

/** Peek, in px: the handle, the section's title line and a two- or three-line lead sentence (Simple view). */
export const PEEK_PX = 184;

/** The handle's words: its accessible name says the height now and what a press does. */
export const SHEET_LABELS: Record<SheetHeight, string> = {
  peek: 'Section panel: lead only. Show more',
  half: 'Section panel: half height. Show all',
  full: 'Section panel: full height. Show the map',
};

/** A tap on the handle: peek → half → full → peek. */
export const nextSheet = (height: SheetHeight): SheetHeight =>
  SHEET_HEIGHTS[(SHEET_HEIGHTS.indexOf(height) + 1) % SHEET_HEIGHTS.length]!;

/** Each height in px for a map area `available` px tall. */
export const sheetPx = (height: SheetHeight, available: number): number =>
  height === 'peek' ? Math.min(PEEK_PX, available) : height === 'half' ? Math.round(available / 2) : Math.max(available - 8, 0);

/** The end of a drag: the height nearest to where the sheet was let go. */
export function snapSheet(px: number, available: number): SheetHeight {
  let best: SheetHeight = 'peek';
  for (const height of SHEET_HEIGHTS) {
    if (Math.abs(sheetPx(height, available) - px) < Math.abs(sheetPx(best, available) - px)) best = height;
  }
  return best;
}
