import {describe, expect, it} from 'vitest';
import {bandPath, extent, linear, linePath, nearestIndex, runs, zeroDomain} from './paths';

const x = (i: number) => i * 10;
const y = (v: number) => 100 - v;

describe('sparkline gaps', () => {
  it('splits the series into runs at every null', () => {
    expect(runs([1, 2, null, 4, 5, 6, null, null, 9])).toEqual([[0, 1], [3, 5], [8, 8]]);
    expect(runs([null, null])).toEqual([]);
    expect(runs([])).toEqual([]);
  });

  it('draws a gap for a null day, never a drop to zero', () => {
    const {d, dots} = linePath([10, 20, null, 40, 50], x, y);
    // Two separate pieces (two "M" moves), and no point at y(0) = 100.
    expect(d).toBe('M0.0,90.0L10.0,80.0M30.0,60.0L40.0,50.0');
    expect(d).not.toContain(',100.0');
    expect(dots).toEqual([]);
  });

  it('returns a value with nulls on both sides as a dot, since one point is not a line', () => {
    expect(linePath([null, 30, null], x, y)).toEqual({d: '', dots: [[10, 70]]});
  });

  it('ignores nulls when finding the range', () => {
    expect(extent([null, 3, 1, null, 2])).toEqual([1, 3]);
    expect(extent([null])).toBeNull();
  });
});

describe('band', () => {
  it('closes one shape per run of days where both edges are known', () => {
    const low = [10, 10, null, 10, 10];
    const high = [20, 20, 20, 20, 20];
    expect(bandPath(low, high, x, y)).toBe('M0.0,80.0L10.0,80.0L10.0,90.0L0.0,90.0ZM30.0,80.0L40.0,80.0L40.0,90.0L30.0,90.0Z');
  });
});

describe('scales', () => {
  it('maps a data interval onto pixels, upside down for SVG y', () => {
    const scale = linear([0, 100], [110, 0]);
    expect(scale(0)).toBe(110);
    expect(scale(50)).toBe(55);
    expect(scale(100)).toBe(0);
    expect(linear([5, 5], [0, 10])(5)).toBe(5); // a flat series sits in the middle
  });

  it('snaps the crosshair to the nearest day', () => {
    expect(nearestIndex(14, 5, x)).toBe(1);
    expect(nearestIndex(16, 5, x)).toBe(2);
    expect(nearestIndex(-50, 5, x)).toBe(0);
    expect(nearestIndex(500, 5, x)).toBe(4);
  });
});

describe('zeroDomain', () => {
  it('holds every value and 0, on whole steps', () => {
    expect(zeroDomain([-1.2, 4.6], 2)).toEqual([-2, 6]);
    expect(zeroDomain([0.5, 1.5], 1)).toEqual([0, 2]);
    expect(zeroDomain([-3.1, -0.2], 1)).toEqual([-4, 0]);
    expect(zeroDomain([0, 0], 1)).toEqual([-1, 0]);
  });
});
