// The simulator's storage chart: EU storage with no shock (the baseline, dashed) and with it (vermilion), against
// the 5-year range and average, with the shock's days shaded and the key dates marked. Same conventions as the
// storage panel's chart (Charts.tsx): 0-100 % scale, crosshair by pointer or arrow keys, readout above.
import type {StorageResult} from '../../sim/storage';
import {bandPath, linear, linePath} from '../charts/paths';
import {Readout, useCrosshair, WIDTH} from '../charts/Charts';
import {formatDay, formatPct} from '../../format';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "1 Feb": a key date's short label under the chart. */
const shortDay = (iso: string): string => `${Number(iso.slice(8, 10))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;

export function SimStorageChart({storage}: {storage: StorageResult}) {
  const days = storage.path;
  // 104 (was 120): the result's sentence grew a clause in Phase 4.6 (when UK gas is counted), and the chart must still
  // end above the fold at 1366x768 (e2e/fold.spec.ts).
  const height = 104;
  const pad = {top: 6, right: 8, bottom: 16, left: 32};
  const x = linear([0, Math.max(days.length - 1, 1)], [pad.left, WIDTH - pad.right]);
  const y = linear([0, 100], [height - pad.bottom, pad.top]);
  const index = new Map(days.map((d, i) => [d.date, i]));
  const band = bandPath(days.map((d) => d.min5y), days.map((d) => d.max5y), x, y);
  const average = linePath(days.map((d) => d.avg5y), x, y);
  const baseline = linePath(days.map((d) => d.baselinePct), x, y);
  const shock = linePath(days.map((d) => d.shockPct), x, y);
  const {active, svgProps} = useCrosshair(days.length, x);
  const hovered = active !== null ? days[active] : undefined;
  const from = index.get(storage.effectStart);
  const to = index.get(storage.effectEnd) ?? (from !== undefined ? days.length - 1 : undefined);
  const keys = storage.keyDates.filter((k) => index.has(k.date));
  const first = days[0]?.date ?? '';
  const last = days.at(-1)?.date ?? '';

  return (
    <figure className="chart">
      <Readout>
        {hovered ? (
          <>
            <span className="num">{hovered.date}</span> · no shock <span className="num">{formatPct(hovered.baselinePct)}</span> · with
            it <span className="num">{formatPct(hovered.shockPct)}</span>
            {hovered.avg5y !== null && (
              <> · 5-yr avg <span className="num">{formatPct(hovered.avg5y)}</span></>
            )}
          </>
        ) : (
          <>EU storage, % full, {formatDay(first)} to {formatDay(last)}</>
        )}
      </Readout>
      <svg
        viewBox={`0 0 ${WIDTH} ${height}`}
        role="img"
        aria-label={
          `EU gas storage, % full, projected from ${formatDay(first)} to ${formatDay(last)} with and without the shock, ` +
          `against the range and average of the 5 previous years. ` +
          keys.map((k) => `${formatDay(k.date)}: ${formatPct(k.shockPct)} with the shock, ${formatPct(k.baselinePct)} without.`).join(' ')
        }
        {...svgProps}
      >
        {[0, 50, 100].map((tick) => (
          <g key={tick}>
            <line className="chart-grid" x1={pad.left} x2={WIDTH - pad.right} y1={y(tick)} y2={y(tick)} />
            <text className="chart-tick" x={pad.left - 6} y={y(tick)} dy="0.35em" textAnchor="end">{tick}%</text>
          </g>
        ))}
        {from !== undefined && to !== undefined && (
          <rect className="sim-window" x={x(from)} width={Math.max(x(to) - x(from), 1.5)} y={pad.top} height={height - pad.bottom - pad.top} />
        )}
        <path className="chart-band" d={band} />
        <path className="chart-line chart-reference" d={average.d} />
        <path className="chart-line sim-baseline" d={baseline.d} />
        <path className="chart-line sim-shock" d={shock.d} />
        {keys.map((k) => {
          const i = index.get(k.date)!;
          return (
            <g key={k.date}>
              <line className="chart-mark" x1={x(i)} x2={x(i)} y1={pad.top} y2={height - pad.bottom + 3} />
              <text className="chart-tick" x={x(i)} y={height - 3} textAnchor="middle">{shortDay(k.date)}</text>
            </g>
          );
        })}
        {active !== null && <line className="chart-crosshair" x1={x(active)} x2={x(active)} y1={pad.top} y2={height - pad.bottom} />}
        {hovered && <circle className="sim-shock-fill chart-dot" cx={x(active!)} cy={y(hovered.shockPct)} r={4} />}
      </svg>
      <div className="chart-legend">
        <span><i className="key-line sim-key-shock" />With the shock</span>
        <span><i className="key-line sim-key-baseline" />No shock</span>
        <span><i className="key-line key-reference" />5-year average</span>
        <span><i className="key-band" />5-year range</span>
        <span><i className="sim-key-window" />Shock days</span>
      </div>
    </figure>
  );
}
