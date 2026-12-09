// The small charts, as plain SVG: a 90-day sparkline (Norway measured flow, TTF closes) and EU storage against its
// 5-year band.
// The maths (scales, paths with gaps) is in paths.ts. Both charts have a crosshair: move the pointer over the chart,
// or focus it (Tab) and use the arrow keys, and the readout line above it shows that day's values.
import {useState, type KeyboardEvent, type PointerEvent, type ReactNode} from 'react';
import type {StoragePoint} from '../../types/contracts';
import {bandPath, extent, linear, linePath, nearestIndex, type Series} from './paths';
import {formatPct} from '../../format';

/** Chart width in SVG units = the panel's inner width in pixels, so 1 unit = 1 px and strokes stay crisp. */
const WIDTH = 292;

/** Hover/keyboard state shared by both charts: which day the crosshair is on, or null. */
function useCrosshair(count: number, x: (i: number) => number) {
  const [active, setActive] = useState<number | null>(null);
  const onPointerMove = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    setActive(nearestIndex(((event.clientX - box.left) / box.width) * WIDTH, count, x));
  };
  const onKeyDown = (event: KeyboardEvent<SVGSVGElement>) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const step = event.key === 'ArrowLeft' ? -1 : 1;
    setActive((i) => Math.max(0, Math.min(count - 1, (i ?? count - 1) + (i === null ? 0 : step))));
  };
  const svgProps = {
    onPointerMove,
    onPointerLeave: () => setActive(null),
    onKeyDown,
    onBlur: () => setActive(null),
    tabIndex: 0,
  };
  return {active, svgProps};
}

/** The readout line above a chart: the hovered day's values, or the default caption. */
const Readout = ({children}: {children: ReactNode}) => <div className="chart-readout">{children}</div>;

/** A dot with a ring in the panel colour, so it stays readable where it sits on a line. */
const EndDot = ({cx, cy, className}: {cx: number; cy: number; className: string}) => (
  <circle className={`${className} chart-dot`} cx={cx} cy={cy} r={4} />
);

// ------------------------------------------------------------------------------------------------------------
// Sparkline: one series over its own range (Norway measured flow, TTF closes)
// ------------------------------------------------------------------------------------------------------------

interface SparklineProps {
  days: string[];
  values: Series;
  /** Number format for the axis and the readout, e.g. formatMcmd. */
  format: (value: number) => string;
  /** "mcm/d", "EUR/MWh". */
  unit: string;
  /** The readout line when nothing is hovered, e.g. "Measured, last 90 gas days, mcm/d". */
  caption: string;
  /** What the chart is, for screen readers: "Norway exports measured by ENTSOG". */
  label: string;
  /** Indices to mark with a small tick under the line (TTF roll days), and what a mark means. */
  marks?: number[];
  markLabel?: string;
}

export function Sparkline({days, values, format, unit, caption, label, marks = [], markLabel}: SparklineProps) {
  const height = 54;
  const pad = {top: 6, right: 8, bottom: 8, left: 44};
  const [low, high] = extent(values) ?? [0, 1];
  // The y range is the data's own range (a sparkline shows the shape); the min and max are written on the axis.
  const x = linear([0, Math.max(values.length - 1, 1)], [pad.left, WIDTH - pad.right]);
  const y = linear([low, high], [height - pad.bottom, pad.top]);
  const {d, dots} = linePath(values, x, y);
  const {active, svgProps} = useCrosshair(values.length, x);
  // The last day with a value (the newest day may be null: then the dot sits on the last day that has one).
  const lastIndex = values.reduce<number>((found, v, i) => (v !== null ? i : found), -1);
  const shown = active !== null ? active : null;

  return (
    <figure className="chart">
      <Readout>
        {shown !== null ? (
          <>
            <span className="num">{days[shown]}</span> ·{' '}
            {values[shown] === null ? 'no data' : <span className="num">{format(values[shown]!)} {unit}</span>}
            {marks.includes(shown) && markLabel && <> · {markLabel}</>}
          </>
        ) : (
          <>{caption}</>
        )}
      </Readout>
      <svg viewBox={`0 0 ${WIDTH} ${height}`} role="img" aria-label={`${label}, last ${values.length} days, from ${format(low)} to ${format(high)} ${unit}`} {...svgProps}>
        <line className="chart-grid" x1={pad.left} x2={WIDTH - pad.right} y1={y(high)} y2={y(high)} />
        <line className="chart-grid" x1={pad.left} x2={WIDTH - pad.right} y1={y(low)} y2={y(low)} />
        <text className="chart-tick" x={pad.left - 6} y={y(high)} dy="0.35em" textAnchor="end">{format(high)}</text>
        <text className="chart-tick" x={pad.left - 6} y={y(low)} dy="0.35em" textAnchor="end">{format(low)}</text>
        {marks.map((i) => (
          <line key={i} className="chart-mark" x1={x(i)} x2={x(i)} y1={height - pad.bottom + 2} y2={height} />
        ))}
        <path className="chart-line chart-gas" d={d} />
        {dots.map(([cx, cy]) => (
          <circle key={cx} className="chart-gas-fill" cx={cx} cy={cy} r={1.5} />
        ))}
        {shown !== null && <line className="chart-crosshair" x1={x(shown)} x2={x(shown)} y1={pad.top} y2={height - pad.bottom} />}
        {shown !== null && values[shown] !== null && <EndDot cx={x(shown)} cy={y(values[shown]!)} className="chart-gas-fill" />}
        {shown === null && lastIndex >= 0 && <EndDot cx={x(lastIndex)} cy={y(values[lastIndex]!)} className="chart-gas-fill" />}
      </svg>
      <div className="chart-axis">
        <span>{days[0]}</span>
        <span>{days.at(-1)}</span>
      </div>
      {marks.length > 0 && markLabel && (
        <div className="chart-legend">
          <span><i className="key-mark" />{markLabel}</span>
        </div>
      )}
    </figure>
  );
}

// ------------------------------------------------------------------------------------------------------------
// EU storage: % full against the 5-year range and average
// ------------------------------------------------------------------------------------------------------------

export function StorageChart({points}: {points: StoragePoint[]}) {
  const height = 100;
  const pad = {top: 6, right: 8, bottom: 6, left: 32};
  const x = linear([0, Math.max(points.length - 1, 1)], [pad.left, WIDTH - pad.right]);
  // 0-100 % full: the honest scale for "how full", and the same every day, so the chart never rescales.
  const y = linear([0, 100], [height - pad.bottom, pad.top]);
  const eu = points.map((p) => p.eu_pct);
  const band = bandPath(points.map((p) => p.min5y_pct), points.map((p) => p.max5y_pct), x, y);
  const average = linePath(points.map((p) => p.avg5y_pct), x, y);
  const line = linePath(eu, x, y);
  const {active, svgProps} = useCrosshair(points.length, x);
  const last = points.length - 1;
  const hovered = active !== null ? points[active] : undefined;

  return (
    <figure className="chart">
      <Readout>
        {hovered ? (
          <>
            <span className="num">{hovered.date}</span> · <span className="num">{formatPct(hovered.eu_pct)}</span>
            {hovered.avg5y_pct !== null && (
              <>
                {' '}· avg <span className="num">{formatPct(hovered.avg5y_pct)}</span> · range{' '}
                <span className="num">
                  {formatPct(hovered.min5y_pct!)}–{formatPct(hovered.max5y_pct!)}
                </span>
              </>
            )}
          </>
        ) : (
          <>% full, last 12 months</>
        )}
      </Readout>
      <svg viewBox={`0 0 ${WIDTH} ${height}`} role="img" aria-label="EU gas storage, % full over the last 12 months, against the range and average of the 5 previous years" {...svgProps}>
        {[0, 50, 100].map((tick) => (
          <g key={tick}>
            <line className="chart-grid" x1={pad.left} x2={WIDTH - pad.right} y1={y(tick)} y2={y(tick)} />
            <text className="chart-tick" x={pad.left - 6} y={y(tick)} dy="0.35em" textAnchor="end">{tick}%</text>
          </g>
        ))}
        <path className="chart-band" d={band} />
        <path className="chart-line chart-reference" d={average.d} />
        <path className="chart-line chart-gas" d={line.d} />
        {active !== null && <line className="chart-crosshair" x1={x(active)} x2={x(active)} y1={pad.top} y2={height - pad.bottom} />}
        <EndDot cx={x(active ?? last)} cy={y(eu[active ?? last]!)} className="chart-gas-fill" />
      </svg>
      <div className="chart-axis">
        <span>{points[0]?.date}</span>
        <span>{points.at(-1)?.date}</span>
      </div>
      <div className="chart-legend">
        <span><i className="key-line key-gas" />EU % full</span>
        <span><i className="key-line key-reference" />5-year average</span>
        <span><i className="key-band" />5-year range (min–max)</span>
      </div>
    </figure>
  );
}
