// An on/off switch: a real checkbox underneath (role="switch"), so the label, the keyboard and form tools work as for
// any checkbox. styles.css draws the track and the knob, which stretches a little while pressed.
import type {ReactNode} from 'react';

export const Switch = ({checked, onChange, children}: {checked: boolean; onChange: (checked: boolean) => void; children: ReactNode}) => (
  <label className="switch">
    <input type="checkbox" role="switch" checked={checked} onChange={(event) => onChange(event.target.checked)} />
    <span>{children}</span>
  </label>
);
