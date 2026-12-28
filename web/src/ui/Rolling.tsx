// A number that has just changed: the old one slides out as the new one slides in (Phase 4.8). It never counts up through
// the values in between, because those are not in the data. At rest, and under reduced motion, it is plain text.
import {Fragment, useEffect, useState} from 'react';
import {MOTION, prefersReducedMotion} from './motion';

export interface Roll {
  value: string;
  /** The value sliding out, or null at rest. */
  previous: string | null;
  /** Counts the changes, so each one restarts the animation. */
  turn: number;
}

/** The next state when the value is `value`. The first value, the same value and reduced motion do not roll. */
export function nextRoll(roll: Roll, value: string, reduced: boolean): Roll {
  if (roll.value === value) return roll;
  return {value, previous: reduced ? null : roll.value, turn: roll.turn + 1};
}

export function Rolling({value}: {value: string}) {
  const [roll, setRoll] = useState<Roll>({value, previous: null, turn: 0});
  // Setting state while rendering: React renders again at once, so the new number is never a frame late.
  if (roll.value !== value) setRoll(nextRoll(roll, value, prefersReducedMotion()));
  useEffect(() => {
    if (roll.previous === null) return;
    const timer = window.setTimeout(() => setRoll((r) => ({...r, previous: null})), MOTION.base);
    return () => window.clearTimeout(timer);
  }, [roll.turn, roll.previous]);
  if (roll.previous === null) return <>{value}</>;
  return (
    <span className="roll" key={roll.turn}>
      <span className="roll-in">{value}</span>
      <span className="roll-out" aria-hidden="true">
        {roll.previous}
      </span>
    </span>
  );
}

/** A sentence cut into words and numbers: every second part is a number. */
export const numberParts = (text: string): string[] => text.split(/(\d(?:[\d,.]*\d)?)/);

/** A sentence whose numbers roll when they change; the words around them just change. */
export const RollingText = ({text}: {text: string}) => (
  <>
    {numberParts(text).map((part, i) => (i % 2 ? <Rolling key={i} value={part} /> : <Fragment key={i}>{part}</Fragment>))}
  </>
);
