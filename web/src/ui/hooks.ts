// Small React hooks: the animation clock, media queries (small screen, reduced motion), "now" and the URL's hash.
// A hook is a function whose name starts with "use"; React lets a component call it to keep state or run effects.
import {useEffect, useRef, useState} from 'react';

/**
 * Seconds of animation so far, advanced once per screen refresh (requestAnimationFrame) while `running` is true.
 * Each new value re-renders the component that calls it; GlobeMap then rebuilds its layer list, where only the
 * particles' currentTime and the pulse's size and opacity change.
 *
 * Paused while the tab is hidden (the visibilitychange event), and it resumes where it stopped: a frame gap is
 * counted as at most 0.1 s, so particles never jump after a pause.
 */
export function useAnimationClock(running: boolean): number {
  const [seconds, setSeconds] = useState(0);
  // useRef keeps a value between renders without causing one: the running total survives the clock being stopped.
  const total = useRef(0);
  useEffect(() => {
    if (!running) return;
    let frame = 0;
    let last: number | null = null;
    const tick = (now: number) => {
      if (last !== null) total.current += Math.min(now - last, 100) / 1000;
      last = now;
      setSeconds(total.current);
      frame = requestAnimationFrame(tick);
    };
    const start = () => {
      if (frame || document.hidden) return;
      last = null;
      frame = requestAnimationFrame(tick);
    };
    const stop = () => {
      cancelAnimationFrame(frame);
      frame = 0;
    };
    const onVisibilityChange = () => (document.hidden ? stop() : start());
    document.addEventListener('visibilitychange', onVisibilityChange);
    start();
    // Cleanup: runs when `running` turns false or the component goes away.
    return () => {
      stop();
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, [running]);
  return seconds;
}

/** True while a CSS media query matches, e.g. '(max-width: 767px)'; follows changes (rotating a phone, a setting). */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const list = window.matchMedia(query);
    const onChange = () => setMatches(list.matches);
    onChange();
    list.addEventListener('change', onChange);
    return () => list.removeEventListener('change', onChange);
  }, [query]);
  return matches;
}

/** Below this width the panels stack under the map and there are no particles (docs/design.md, "Mobile"). */
export const SMALL_SCREEN = '(max-width: 767px)';
export const REDUCED_MOTION = '(prefers-reduced-motion: reduce)';

/** The browser clock (ms), refreshed every minute: "in force now" moves on while the page stays open. */
export function useNow(intervalMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}

/** The URL's hash ("#methods", or "" for the map), following the back and forward buttons and in-page links. */
export function useHash(): string {
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const onChange = () => setHash(window.location.hash);
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);
  return hash;
}
