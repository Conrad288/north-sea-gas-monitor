// The pill behind the active item of a segmented control (the section tabs, the phone's tab bar, Simple / Trader). One
// element that slides, instead of a background on each item: it shows where you came from and where you are. The items
// are equally wide, so its place is only "index out of count" and CSS does the rest (styles.css .pill): nothing is
// measured, and it is right on the first paint and at every width.
import type {CSSProperties} from 'react';

/** The pill's place as CSS variables. An unknown item (-1) hides it. */
export function pillStyle(index: number, count: number): CSSProperties {
  if (index < 0 || index >= count) return {visibility: 'hidden'};
  return {'--pill-index': index, '--pill-count': count} as CSSProperties;
}

export const Pill = ({index, count}: {index: number; count: number}) => (
  <span className="pill" aria-hidden="true" style={pillStyle(index, count)} />
);
