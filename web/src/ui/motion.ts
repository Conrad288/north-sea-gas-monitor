// The motion system's TypeScript half (docs/design.md, "Motion"). The durations live in styles.css as --motion-fast,
// --motion-base and --motion-slow; the same numbers are here for the few places where React has to wait for a CSS
// transition before it removes something. motion.test.ts checks that the two agree.
import {useEffect, useState} from 'react';

export const MOTION = {fast: 120, base: 200, slow: 320} as const;

/** Has the reader asked for less motion? Read when something is about to move. (False outside a browser: unit tests.) */
export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** How long to wait for an exit animation: none under reduced motion, where styles.css has none either. */
export const exitMs = (duration: number, reduced = prefersReducedMotion()): number => (reduced ? 0 : duration);

/**
 * Keeps showing a value for `duration` ms after it became null, so the thing it describes can animate out before React
 * removes it. `leaving` is true during that time (for the CSS class).
 */
export function useLeaving<T>(value: T | null, duration: number): {shown: T | null; leaving: boolean} {
  const [kept, setKept] = useState<T | null>(value);
  useEffect(() => {
    if (value !== null) {
      setKept(() => value);
      return;
    }
    const wait = exitMs(duration);
    if (wait === 0) {
      setKept(null);
      return;
    }
    const timer = window.setTimeout(() => setKept(null), wait);
    return () => window.clearTimeout(timer);
  }, [value, duration]);
  // With nothing to animate it is gone in this same render, not when the effect above gets its turn.
  return {shown: value ?? (exitMs(duration) === 0 ? null : kept), leaving: value === null};
}
