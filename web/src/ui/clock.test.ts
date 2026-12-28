import {describe, expect, it} from 'vitest';
import {createClock, MAX_STEP_MS} from './clock';

/** A browser stand-in: `frame(ms)` runs the pending frame at that time; `hide` hides the tab. */
function fake(from = 0) {
  let pending: ((now: number) => void) | null = null;
  let hidden = false;
  const seen: number[] = [];
  const clock = createClock(
    {requestFrame: (tick) => ((pending = tick), 1), cancelFrame: () => (pending = null), hidden: () => hidden},
    (seconds) => seen.push(Math.round(seconds * 1e6) / 1e6),
    from,
  );
  return {
    clock,
    seen,
    frame: (now: number) => pending?.(now),
    waiting: () => pending !== null,
    hide: (value: boolean) => {
      hidden = value;
      clock.onVisibilityChange();
    },
  };
}

describe('the animation clock', () => {
  it('runs on the frame timestamps, not in whole steps', () => {
    const t = fake();
    t.clock.start();
    for (const now of [1000, 1008.3, 1016.7]) t.frame(now);
    expect(t.seen).toEqual([0, 0.0083, 0.0167]);
  });

  it('asks for no frames while the tab is hidden, and goes on where it stopped', () => {
    const t = fake(5);
    t.clock.start();
    t.frame(1000);
    t.frame(1016);
    t.hide(true);
    expect(t.waiting()).toBe(false);
    t.hide(false);
    t.frame(61_016); // a minute later
    t.frame(61_032);
    expect(t.seen).toEqual([5, 5.016, 5.016, 5.032]);
  });

  it('does not start in a hidden tab', () => {
    const t = fake();
    t.hide(true);
    t.clock.start();
    expect(t.waiting()).toBe(false);
  });

  it('counts a stalled frame as at most 0.1 s, so nothing jumps', () => {
    const t = fake();
    t.clock.start();
    t.frame(0);
    t.frame(3000);
    expect(t.seen.at(-1)).toBe(MAX_STEP_MS / 1000);
  });
});
