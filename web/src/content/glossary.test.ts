import {describe, expect, it} from 'vitest';
import {GLOSSARY, glossaryEntries, glossaryLookup} from './glossary';

describe('glossary', () => {
  it('has every term the site promises', () => {
    // mcm/d, TWh, gas day, TTF, UMM/outage message, planned vs unplanned, Gassled, landing point,
    // nomination vs measured flow, storage 5-year band.
    expect(Object.keys(GLOSSARY)).toEqual([
      'mcmd',
      'twh',
      'gas-day',
      'ttf',
      'umm',
      'planned-unplanned',
      'gassled',
      'landing-point',
      'nomination-measured',
      'storage-band',
    ]);
  });

  it('finds an entry by id, term or alias, in any case', () => {
    expect(glossaryLookup('gas-day')?.term).toBe('gas day');
    expect(glossaryLookup('Gas Day')?.id).toBe('gas-day');
    expect(glossaryLookup('  mcm/d ')?.id).toBe('mcmd');
    expect(glossaryLookup('UMM')?.id).toBe('umm');
    expect(glossaryLookup('unplanned')?.id).toBe('planned-unplanned');
    expect(glossaryLookup('5-year average')?.id).toBe('storage-band');
    expect(glossaryLookup('Title Transfer Facility')?.id).toBe('ttf');
  });

  it('returns nothing for a word it does not define', () => {
    expect(glossaryLookup('LNG')).toBeUndefined();
    expect(glossaryLookup('')).toBeUndefined();
  });

  it('keeps definitions short, and every alias points to one entry only', () => {
    const seen = new Map<string, string>();
    for (const entry of glossaryEntries()) {
      expect(entry.definition.length).toBeGreaterThan(20);
      expect(entry.definition.length).toBeLessThan(400);
      for (const word of [entry.term, ...(entry.aliases ?? [])].map((w) => w.toLowerCase())) {
        expect(seen.get(word), `"${word}" is in ${seen.get(word)} and ${entry.id}`).toBeUndefined();
        seen.set(word, entry.id);
      }
    }
  });

  it('cites the regulation for the gas day and REMIT for outage messages', () => {
    expect(GLOSSARY['gas-day'].definition).toContain('06:00 to 06:00');
    expect(GLOSSARY['gas-day'].source).toContain('2017/459');
    expect(GLOSSARY.umm.source).toContain('1227/2011');
  });
});
