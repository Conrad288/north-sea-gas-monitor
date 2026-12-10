import {describe, expect, it} from 'vitest';
import {realSimulatorParams} from '../test/realData';
import {addDays, baselineDays, dayIndex, storageEffect, storageGapOn, type StorageInput} from './storage';

const params = realSimulatorParams();
const days = baselineDays(params, 'all');
const first = days[0]!.date;
const capacity = params.baseline.capacity_twh;
const input = (over: Partial<StorageInput> = {}): StorageInput => ({
  netLossMcmd: 100, start: first, durationDays: 3, lagDays: 0, lngCoverPct: 0, baseline: 'all', ...over,
});

describe('storageEffect', () => {
  it('converts mcm to TWh at 11.111 kWh/Sm3 and shows the arithmetic', () => {
    expect(params.conversion.twh_per_mcm).toBe(0.011111);
    const result = storageEffect(params, input());
    expect(result.totalMcm).toBeCloseTo(300, 9);
    expect(result.totalTwh).toBeCloseTo(3.3333, 9);
    expect(result.totalPp).toBeCloseTo((3.3333 / capacity) * 100, 9);
    expect(result.arithmetic).toContain('100.0 mcm/d × (1 − 0% LNG cover) × 3 days = 300.0 mcm × 0.011111 TWh/mcm = 3.33 TWh');
  });

  it('takes one day of loss at the end of each shock day, then holds the gap', () => {
    const result = storageEffect(params, input());
    const step = (100 * 0.011111 * 100) / capacity;
    const gap = (i: number) => result.path[i]!.baselinePct - result.path[i]!.shockPct;
    expect(gap(0)).toBeCloseTo(step, 9);
    expect(gap(2)).toBeCloseTo(3 * step, 9);
    expect(gap(30)).toBeCloseTo(3 * step, 9);
    expect(result.effectStart).toBe(first);
    expect(result.effectEnd).toBe(addDays(first, 2));
  });

  it('starts later by the transport lag and later still from a later start date', () => {
    const lagged = storageEffect(params, input({lagDays: 2}));
    expect(lagged.path[1]!.shockPct).toBe(lagged.path[1]!.baselinePct);
    expect(lagged.path[2]!.shockPct).toBeLessThan(lagged.path[2]!.baselinePct);
    expect(lagged.effectStart).toBe(addDays(first, 2));
    const later = storageEffect(params, input({start: addDays(first, 10)}));
    expect(later.path[9]!.shockPct).toBe(later.path[9]!.baselinePct);
    expect(later.path[10]!.shockPct).toBeLessThan(later.path[10]!.baselinePct);
  });

  it('takes LNG cover off the loss, and adds gas for a negative loss (an uprate)', () => {
    expect(storageEffect(params, input({lngCoverPct: 40})).totalTwh).toBeCloseTo(3.3333 * 0.6, 9);
    expect(storageEffect(params, input({lngCoverPct: 100})).totalTwh).toBe(0);
    const uprate = storageEffect(params, input({netLossMcmd: -10}));
    expect(uprate.path[5]!.shockPct).toBeGreaterThan(uprate.path[5]!.baselinePct);
  });

  it('shifts the spread by the same amount and reports the key dates', () => {
    const result = storageEffect(params, input({durationDays: 10}));
    expect(result.keyDates.map((k) => k.date)).toEqual(params.baseline.key_dates.map((k) => k.date));
    for (const key of result.keyDates) {
      expect(key.deltaPp).toBeCloseTo(-result.totalPp, 9);
      expect(key.baselineLow - key.shockLow).toBeCloseTo(result.totalPp, 6);
      expect(key.shockHigh).toBeGreaterThanOrEqual(key.shockPct);
    }
  });

  it('counts only the days inside the path and says when the shock runs past its end', () => {
    const last = days[days.length - 1]!.date;
    const result = storageEffect(params, input({start: addDays(last, -1), durationDays: 10}));
    expect(result.truncated).toBe(true);
    expect(result.days).toBe(2);
    expect(storageEffect(params, input()).truncated).toBe(false);
  });

  it('never shows storage below empty, and flags it', () => {
    const result = storageEffect(params, input({netLossMcmd: 100_000, durationDays: 365}));
    expect(result.belowZero).toBe(true);
    expect(Math.min(...result.path.map((d) => d.shockPct))).toBe(0);
  });

  it('reads the storage gap against the "all" 5-year average', () => {
    const gap = storageGapOn(params, 'all', first)!;
    expect(gap.gap).toBeCloseTo(days[0]!.pct - days[0]!.avg5y_pct!, 9);
    expect(storageGapOn(params, 'all', '1990-01-01')).toBeNull();
    expect(dayIndex('2026-12-10', '2027-01-01')).toBe(22);
  });
});
