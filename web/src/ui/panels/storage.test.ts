import {describe, expect, it} from 'vitest';
import {lastTwelveMonths, storageSentence} from './storage';
import {storage} from '../../test/fixtures';
import type {StoragePoint} from '../../types/contracts';

const latest = storage.series.at(-1)!;
const at = (eu: number, avg: number | null): StoragePoint => ({...latest, eu_pct: eu, avg5y_pct: avg});

describe('storageSentence', () => {
  it('says how full storage is and how far from the 5-year average, in percentage points', () => {
    expect(storageSentence(latest)).toBe('60.1% full, 19.8 pts below the 5-year average.');
    expect(storageSentence(at(85.26, 80))).toBe('85.3% full, 5.3 pts above the 5-year average.');
  });

  it('says "level with" when the difference rounds to zero', () => {
    expect(storageSentence(at(80.04, 80))).toBe('80.0% full, level with the 5-year average.');
  });

  it('says when there is no 5-year average for the day', () => {
    expect(storageSentence(storage.series[0]!)).toBe('61.0% full; no 5-year average for this day.');
  });
});

describe('lastTwelveMonths', () => {
  const day = (date: string): StoragePoint => ({...latest, date});

  it('keeps the days after the same date one year before the latest', () => {
    const series = ['2025-12-06', '2025-12-07', '2025-12-08', '2026-06-01', '2026-12-07'].map(day);
    expect(lastTwelveMonths(series).map((p) => p.date)).toEqual(['2025-12-08', '2026-06-01', '2026-12-07']);
  });

  it('returns nothing for an empty series', () => {
    expect(lastTwelveMonths([])).toEqual([]);
  });
});
