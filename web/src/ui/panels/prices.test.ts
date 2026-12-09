import {describe, expect, it} from 'vitest';
import {dayChange, lastDays} from './prices';
import {prices} from '../../test/fixtures';
import {formatSigned} from '../../format';

describe('dayChange (TTF)', () => {
  it('is the last close minus the close before, in EUR/MWh and in %, to the cent and the tenth', () => {
    expect(dayChange(prices.series)).toEqual({
      date: '2026-12-08',
      close: 79.44,
      previousDate: '2026-12-07',
      previousClose: 80.67,
      change: -1.23,
      pct: -1.5, // -1.23 / 80.67 = -1.525 %
      acrossRoll: false,
    });
  });

  it('says when the last close is a roll day: the change then compares two contracts', () => {
    const toRoll = prices.series.slice(0, 3); // ends on Mon 2026-11-30, the roll day
    expect(dayChange(toRoll)).toMatchObject({change: 1.5, pct: 4.9, acrossRoll: true});
  });

  it('has no change with fewer than two closes', () => {
    expect(dayChange(prices.series.slice(0, 1))).toBeNull();
    expect(dayChange([])).toBeNull();
  });

  it('writes the sign the way the panel shows it, with a true minus', () => {
    expect(formatSigned(-1.23)).toBe('−1.23');
    expect(formatSigned(1.5)).toBe('+1.50');
    expect(formatSigned(-0.001)).toBe('0.00');
    expect(formatSigned(-1.525, 1)).toBe('−1.5');
  });
});

describe('lastDays', () => {
  it('keeps the trading days of the last 90 calendar days', () => {
    // 2026-09-08 is 91 days before 2026-12-08: left out.
    expect(lastDays(prices.series).map((p) => p.date)).toEqual(['2026-11-27', '2026-11-30', '2026-12-07', '2026-12-08']);
    expect(lastDays(prices.series, 1).map((p) => p.date)).toEqual(['2026-12-08']);
    expect(lastDays([])).toEqual([]);
  });
});
