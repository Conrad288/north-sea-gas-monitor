// The maths of the small charts (the Norway sparkline, the storage chart, the event-time charts): scales and SVG paths.
// Pure functions, tested in paths.test.ts. Hand-written SVG instead of a chart library: docs/design.md says why.
//
// A null value is a GAP: the line stops and starts again after it. It is never drawn as zero, because "no data
// for that day" and "nothing flowed" are different facts.

export type Series = (number | null)[];

/** A linear map from a data interval to a pixel interval, e.g. [0, 100] % -> [110, 0] px (SVG y grows downwards). */
export const linear =
  ([d0, d1]: [number, number], [r0, r1]: [number, number]) =>
  (value: number): number =>
    d1 === d0 ? (r0 + r1) / 2 : r0 + ((value - d0) / (d1 - d0)) * (r1 - r0);

/** [min, max] of the non-null values, or null if there are none. */
export function extent(values: Series): [number, number] | null {
  const present = values.filter((v): v is number => v !== null);
  return present.length ? [Math.min(...present), Math.max(...present)] : null;
}

/** The runs of consecutive non-null values, as [first index, last index] (inclusive). */
export function runs(values: Series): [number, number][] {
  const result: [number, number][] = [];
  let start: number | null = null;
  values.forEach((value, i) => {
    if (value !== null && start === null) start = i;
    if (value === null && start !== null) {
      result.push([start, i - 1]);
      start = null;
    }
  });
  if (start !== null) result.push([start, values.length - 1]);
  return result;
}

const point = (x: number, y: number) => `${x.toFixed(1)},${y.toFixed(1)}`;

/**
 * An SVG path for a line with gaps: one "M ... L ..." piece per run of values. A run of a single value cannot be
 * drawn as a line, so it is returned in `dots` and drawn as a small circle.
 */
export function linePath(values: Series, x: (i: number) => number, y: (v: number) => number): {d: string; dots: [number, number][]} {
  const pieces: string[] = [];
  const dots: [number, number][] = [];
  for (const [first, last] of runs(values)) {
    if (first === last) {
      dots.push([x(first), y(values[first]!)]);
      continue;
    }
    const points: string[] = [];
    for (let i = first; i <= last; i++) points.push(point(x(i), y(values[i]!)));
    pieces.push(`M${points.join('L')}`);
  }
  return {d: pieces.join(''), dots};
}

/**
 * An SVG path for a band between `low` and `high`: one closed shape per run of days where both are present
 * (along `high` left to right, back along `low` right to left).
 */
export function bandPath(low: Series, high: Series, x: (i: number) => number, y: (v: number) => number): string {
  const both = low.map((v, i) => (v !== null && high[i] !== null ? v : null));
  return runs(both)
    .filter(([first, last]) => last > first)
    .map(([first, last]) => {
      const top: string[] = [];
      const bottom: string[] = [];
      for (let i = first; i <= last; i++) top.push(point(x(i), y(high[i]!)));
      for (let i = last; i >= first; i--) bottom.push(point(x(i), y(low[i]!)));
      return `M${top.join('L')}L${bottom.join('L')}Z`;
    })
    .join('');
}

/** The data index nearest to a pixel x, for the hover crosshair. */
export function nearestIndex(px: number, count: number, x: (i: number) => number): number {
  if (count <= 1) return 0;
  const step = (x(count - 1) - x(0)) / (count - 1);
  return Math.max(0, Math.min(count - 1, Math.round((px - x(0)) / step)));
}

/**
 * A y domain that holds every value and 0, widened to whole multiples of `step` (event-time charts: 0 is the close
 * before the news, so it must always be on the scale, and the two small multiples share one domain).
 */
export function zeroDomain(values: number[], step: number): [number, number] {
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  const lo = Math.floor(low / step) * step;
  const hi = Math.ceil(high / step) * step;
  return [lo === hi ? lo - step : lo, hi];
}
