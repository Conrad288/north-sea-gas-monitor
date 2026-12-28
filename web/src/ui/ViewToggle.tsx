// Simple / Trader: two buttons, the pressed one is the view shown (aria-pressed), with the pill behind it. viewMode.ts
// remembers the choice. Two named views, not on/off, so it is a segmented control and not a switch.
import {Pill} from './Pill';
import type {ViewMode} from './viewMode';

interface ViewToggleProps {
  mode: ViewMode;
  onChange: (mode: ViewMode) => void;
}

const LABELS: Record<ViewMode, {label: string; hint: string}> = {
  simple: {label: 'Simple', hint: 'Plain words, fewer numbers, bigger text'},
  trader: {label: 'Trader', hint: 'Every number, gas days and sources'},
};

const MODES = Object.keys(LABELS) as ViewMode[];

export function ViewToggle({mode, onChange}: ViewToggleProps) {
  return (
    <div className="view-toggle" role="group" aria-label="View">
      <Pill index={MODES.indexOf(mode)} count={MODES.length} />
      {MODES.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={mode === option}
          title={LABELS[option].hint}
          onClick={() => onChange(option)}
        >
          {LABELS[option].label}
        </button>
      ))}
    </div>
  );
}
