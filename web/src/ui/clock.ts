// The animation clock without React, so its two promises can be tested (clock.test.ts): it stands still while the tab
// is hidden, and a pause or a slow frame never makes anything jump. ui/hooks.ts useAnimationClock runs it.

/** What the clock needs from the browser. */
export interface ClockEnvironment {
  requestFrame: (tick: (now: number) => void) => number;
  cancelFrame: (id: number) => void;
  hidden: () => boolean;
}

/** A frame gap counts as at most this long: after a stall, things go on from where they were. */
export const MAX_STEP_MS = 100;

export interface Clock {
  /** Start, or start again, unless the tab is hidden. */
  start: () => void;
  stop: () => void;
  /** Call when the tab is hidden or shown. */
  onVisibilityChange: () => void;
}

/**
 * Calls `onTick` once per screen refresh with the seconds run so far, starting from `from`. The time is the frame's own
 * timestamp: performance.now()'s clock, taken once per refresh. Calling performance.now() inside the callback instead
 * would add however long the browser took to get there, a millisecond or two that differs from frame to frame, which is
 * the jitter this avoids.
 */
export function createClock(environment: ClockEnvironment, onTick: (seconds: number) => void, from = 0): Clock {
  let seconds = from;
  let frame: number | null = null;
  let last: number | null = null;
  const tick = (now: number) => {
    if (last !== null) seconds += Math.min(Math.max(now - last, 0), MAX_STEP_MS) / 1000;
    last = now;
    frame = environment.requestFrame(tick);
    onTick(seconds);
  };
  const start = () => {
    if (frame !== null || environment.hidden()) return;
    last = null;
    frame = environment.requestFrame(tick);
  };
  const stop = () => {
    if (frame !== null) environment.cancelFrame(frame);
    frame = null;
  };
  return {start, stop, onVisibilityChange: () => (environment.hidden() ? stop() : start())};
}
