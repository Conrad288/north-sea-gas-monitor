// The closest real outages by size (Phase 4.6): what the front-month actually did after each, from event_study.json's
// events. Shown under a price range, or in its place outside the data, by the simulator and by the Price section's
// calculator (Phase 4.7).
import type {ClosestOutage} from '../../sim/price';
import {formatDay} from '../../format';

export function ClosestOutages({closest, trader}: {closest: ClosestOutage[]; trader: boolean}) {
  if (!closest.length) return null;
  return (
    <div className="sim-closest">
      <p className="move-caption">Closest real outages by size, {closest.length} of the event study&apos;s sample</p>
      <ul>
        {closest.map((c) => (
          <li key={c.event.event_id}>
            <span className="num">{trader ? c.event.day0 : formatDay(c.event.day0)}</span> · {c.name} ·{' '}
            <span className="num">{Math.round(c.event.first_volume_mcmd * 10) / 10} mcm/d</span>: {trader ? c.text.trader : c.text.simple}
          </li>
        ))}
      </ul>
    </div>
  );
}
