import {describe, expect, it} from 'vitest';
import {norwayPlain, outagesPlain, pricePlain, storagePlain} from './plain';
import {dayChange} from './prices';
import {prices, storage} from '../../test/fixtures';

describe('Simple view sentences', () => {
  it('Norway: the unit in words, without repeating the figure the title line shows', () => {
    expect(norwayPlain()).toBe('That is the Norwegian gas scheduled to flow today, in million cubic metres a day (mcm/d).');
    expect(norwayPlain()).not.toMatch(/\d/);
  });

  it('outages: none, one, several', () => {
    expect(outagesPlain(0, 0)).toBe('No outage is holding back Norwegian gas right now.');
    expect(outagesPlain(1, 13.2)).toBe('1 outage is taking 13.2 mcm/d of capacity offline right now.');
    expect(outagesPlain(2, 19.2)).toBe('2 outages are taking 19.2 mcm/d of capacity offline right now.');
  });

  it('storage: below, above, level with the 5-year average, or no average', () => {
    const latest = storage.series.at(-1)!;
    expect(storagePlain(latest)).toEqual({full: "Europe's gas stores are 60.1% full,", comparison: 'below'});
    expect(storagePlain({...latest, eu_pct: 85}).comparison).toBe('above');
    expect(storagePlain({...latest, eu_pct: 79.96}).comparison).toBe('level with');
    expect(storagePlain(storage.series[0]!)).toEqual({full: "Europe's gas stores are 61.0% full.", comparison: null});
  });

  it('price: the close in words and the day change in %, not across a contract roll', () => {
    const change = dayChange(prices.series);
    expect(pricePlain(79.44, '2026-12-08', change)).toBe(
      '79.44 euros per megawatt-hour at the close on 8 Dec 2026, down 1.5% on the day.',
    );
    expect(pricePlain(32, '2026-11-30', {...change!, acrossRoll: true})).toBe(
      '32.00 euros per megawatt-hour at the close on 30 Nov 2026.',
    );
    expect(pricePlain(32, '2026-11-30', null)).toBe('32.00 euros per megawatt-hour at the close on 30 Nov 2026.');
  });
});
