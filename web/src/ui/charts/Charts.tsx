// The small charts, as plain SVG: a 90-day sparkline (Norway measured flow, TTF closes), EU storage against its
// 5-year band, the price outlook's fan (Phase 4.7) and the event study's event-time small multiples (Phase 3).
// The maths (scales, paths with gaps) is in paths.ts. Both charts have a crosshair: move the pointer over the chart,
// or focus it (Tab) and use the arrow keys, and the readout line above it shows that day's values.
import {useState, type KeyboardEvent, type PointerEvent, type ReactNode} from 'react';
import type {EventTimeCurve, OutlookFanPoint, OutlookLevel, StoragePoint} from '../../types/contracts';
import {bandPath, extent, linear, linePath, nearestIndex, zeroDomain, type Series} from './paths';
import {formatDay, formatEur, formatPct, formatSigned} from '../../format';

/** Chart width in SVG units = the panel's inner width in pixels, so 1 unit = 1 px and strokes stay crisp. */
export const WIDTH = 292;

/** Hover/keyboard state shared by the charts: which day the crosshair is on, or null. `width`: the SVG's viewBox width. */
export function useCrosshair(count: number, x: (i: number) => number, width = WIDTH) {
  const [active, setActive] = useState<number | null>(null);
  const onPointerMove = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    setActive(nearestIndex(((event.clientX - box.left) / box.width) * width, count, x));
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
export const Readout = ({children}: {children: ReactNode}) => <div className="chart-readout">{children}</div>;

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

// ------------------------------------------------------------------------------------------------------------
// Price outlook (Phase 4.7): the 50, 80 and 95% ranges from the last close to the contract's last trading day
// ------------------------------------------------------------------------------------------------------------

const FAN_LEVELS: OutlookLevel[] = [95, 80, 50]; // widest first, so the narrower ones are drawn on top

interface OutlookFanProps {
  /** The last close, EUR/MWh: where the fan starts. */
  close: number;
  closeDate: string;
  /** price_outlook.json's fan: one point per trading day after the close. */
  fan: OutlookFanPoint[];
}

/**
 * Three shaded ranges opening from the last close. There is no line through the middle on purpose: a line would read
 * as a forecast, and the outlook has no direction (docs/design.md, "Price outlook").
 */
export function OutlookFan({close, closeDate, fan}: OutlookFanProps) {
  const height = 66;
  const pad = {top: 6, right: 8, bottom: 6, left: 44};
  // Day 0 is the close itself: every range starts there with no width.
  const at = (level: OutlookLevel, end: 'low' | 'high') => [close, ...fan.map((p) => p.bands.find((b) => b.level === level)![end])];
  const days = [closeDate, ...fan.map((p) => p.date)];
  const [low, high] = extent([...at(95, 'low'), ...at(95, 'high')])!;
  const x = linear([0, days.length - 1], [pad.left, WIDTH - pad.right]);
  const y = linear([low, high], [height - pad.bottom, pad.top]);
  const {active, svgProps} = useCrosshair(days.length, x);
  const range = (i: number, level: OutlookLevel) => `${formatEur(at(level, 'low')[i]!)}–${formatEur(at(level, 'high')[i]!)}`;
  const last = days.length - 1;

  return (
    <figure className="chart outlook-fan">
      <Readout>
        {active === null ? (
          <>From the last close, EUR/MWh</>
        ) : active === 0 ? (
          <><span className="num">{closeDate}</span> · close <span className="num">{formatEur(close)}</span></>
        ) : (
          <>
            <span className="num">{days[active]!.slice(5)}</span> · 80% <span className="num">{range(active, 80)}</span> · 95%{' '}
            <span className="num">{range(active, 95)}</span>
          </>
        )}
      </Readout>
      <svg
        viewBox={`0 0 ${WIDTH} ${height}`}
        role="img"
        aria-label={
          `Range of the TTF close from ${formatDay(closeDate)} (${formatEur(close)} EUR/MWh) to ${formatDay(days[last]!)}: ` +
          `by then 50% ${range(last, 50)}, 80% ${range(last, 80)}, 95% ${range(last, 95)} EUR/MWh`
        }
        {...svgProps}
      >
        {[low, close, high].map((tick) => (
          <g key={tick}>
            <line className="chart-grid" x1={pad.left} x2={tick === close ? pad.left + 4 : WIDTH - pad.right} y1={y(tick)} y2={y(tick)} />
            <text className="chart-tick" x={pad.left - 6} y={y(tick)} dy="0.35em" textAnchor="end">{formatEur(tick)}</text>
          </g>
        ))}
        {FAN_LEVELS.map((level) => (
          <path key={level} className={`fan-band fan-${level}`} d={bandPath(at(level, 'low'), at(level, 'high'), x, y)} />
        ))}
        {active !== null && <line className="chart-crosshair" x1={x(active)} x2={x(active)} y1={pad.top} y2={height - pad.bottom} />}
        <EndDot cx={x(0)} cy={y(close)} className="chart-gas-fill" />
      </svg>
      <div className="chart-axis">
        <span>{closeDate}</span>
        <span>{days[last]}</span>
      </div>
      <div className="chart-legend">
        <span><i className="key-dot" />last close</span>
        {[...FAN_LEVELS].reverse().map((level) => (
          <span key={level}><i className={`key-band key-fan-${level}`} />{level}%</span>
        ))}
      </div>
    </figure>
  );
}

// ------------------------------------------------------------------------------------------------------------
// Event time (Phase 3): the TTF front-month around the news, unplanned outages next to the planned placebo
// ------------------------------------------------------------------------------------------------------------

/** "+1.2%" with a true minus sign. */
const signed = (value: number) => `${formatSigned(value, 1)}%`;
/** "+3", "0", "−5": a relative trading day. */
const dayLabel = (day: number) => (day === 0 ? 'day 0' : `day ${day > 0 ? '+' : '−'}${Math.abs(day)}`);

interface EventTimeChartsProps {
  /** The main curve, then the placebo (event_study.json, event_time). */
  curves: EventTimeCurve[];
  /** A title per curve, e.g. "Unplanned outages". */
  titles: string[];
  /** The readout line when nothing is hovered. */
  caption: string;
}

/**
 * Small multiples on one shared y scale: the mean cumulative move (%) since the close before the news, with its
 * 95% bootstrap band, from day −5 to day +10. The crosshair moves on both charts at once, so the readout compares
 * the two on the same day. The same numbers are in a table on the methods page (#methods).
 */
export function EventTimeCharts({curves, titles, caption}: EventTimeChartsProps) {
  const gap = 12;
  const width = (WIDTH - gap) / 2;
  const height = 108;
  const pad = {top: 6, right: 6, bottom: 18, left: 30};
  const days = curves[0]?.points.map((p) => p.day) ?? [];
  const [low, high] = zeroDomain(curves.flatMap((c) => c.points.flatMap((p) => [p.lower, p.upper])), 1);
  const x = linear([0, Math.max(days.length - 1, 1)], [pad.left, width - pad.right]);
  const y = linear([low, high], [height - pad.bottom, pad.top]);
  const {active, svgProps} = useCrosshair(days.length, x, width);
  const zero = days.indexOf(0);
  const shown = active;

  return (
    <figure className="chart event-time">
      <Readout>
        {shown !== null ? (
          <>
            <span className="num">{dayLabel(days[shown]!)}</span>
            {curves.map((curve) => {
              const p = curve.points[shown]!;
              return (
                <span key={curve.id}>
                  {' '}· {curve.id === 'main' ? 'unplanned' : 'placebo'} <span className="num">{signed(p.mean)}</span> ({signed(p.lower)} to {signed(p.upper)})
                </span>
              );
            })}
          </>
        ) : (
          <>{caption}</>
        )}
      </Readout>
      <div className="event-time-row">
        {curves.map((curve, i) => {
          const mean = curve.points.map((p) => p.mean);
          const line = linePath(mean, x, y);
          const area = bandPath(curve.points.map((p) => p.lower), curve.points.map((p) => p.upper), x, y);
          const at0 = curve.points[zero]!;
          const last = curve.points.at(-1)!;
          const tone = curve.id === 'main' ? 'unplanned' : 'planned';
          return (
            <div key={curve.id} className="event-time-cell">
              <div className="event-time-title">
                {titles[i]} <span className="num">n = {curve.n_events}</span>
              </div>
              <svg
                viewBox={`0 0 ${width} ${height}`}
                role="img"
                aria-label={
                  `${titles[i]}: mean move since the close before the news, day 0 ${signed(at0.mean)} ` +
                  `(95% band ${signed(at0.lower)} to ${signed(at0.upper)}), day +10 ${signed(last.mean)} ` +
                  `(${signed(last.lower)} to ${signed(last.upper)})`
                }
                {...svgProps}
              >
                {[low, high].map((tick) => (
                  <g key={tick}>
                    <line className="chart-grid" x1={pad.left} x2={width - pad.right} y1={y(tick)} y2={y(tick)} />
                    <text className="chart-tick" x={pad.left - 4} y={y(tick)} dy="0.35em" textAnchor="end">{formatSigned(tick, 0)}</text>
                  </g>
                ))}
                <line className="chart-zero" x1={pad.left} x2={width - pad.right} y1={y(0)} y2={y(0)} />
                <text className="chart-tick" x={pad.left - 4} y={y(0)} dy="0.35em" textAnchor="end">0</text>
                <line className="chart-day0" x1={x(zero)} x2={x(zero)} y1={pad.top} y2={height - pad.bottom} />
                <path className={`chart-band-${tone}`} d={area} />
                <path className={`chart-line chart-${tone}`} d={line.d} />
                {[0, zero, days.length - 1].map((i) => (
                  <text key={i} className="chart-tick" x={x(i)} y={height - 4} textAnchor="middle">
                    {days[i] === 0 ? '0' : formatSigned(days[i]!, 0)}
                  </text>
                ))}
                {shown !== null && (
                  <>
                    <line className="chart-crosshair" x1={x(shown)} x2={x(shown)} y1={pad.top} y2={height - pad.bottom} />
                    <EndDot cx={x(shown)} cy={y(mean[shown]!)} className={`chart-${tone}-fill`} />
                  </>
                )}
              </svg>
            </div>
          );
        })}
      </div>
      <div className="chart-legend">
        <span>Shaded: 95% band (bootstrap over events)</span>
        <span>trading days from the news · % since the close before it</span>
      </div>
    </figure>
  );
}
