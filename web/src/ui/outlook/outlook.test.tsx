// The price outlook's words, panel and methods section (Phase 4.7), on the real price_outlook.json and on copies
// changed to the cases it does not show today. The rules: a range with its label everywhere, never "will", "an 80%
// chance" only when the backtest supports it, and nothing the file does not say.
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import type {PriceOutlookFile} from '../../types/contracts';
import {formatDay, formatEur} from '../../format';
import {realMeta, realPriceOutlook} from '../../test/realData';
import {copy} from '../../test/fixtures';
import {OutlookFan} from '../charts/Charts';
import {OutlookMethods} from './OutlookMethods';
import {OutlookPanel} from './OutlookPanel';
import {backtestRow, bandAt, horizonName, leadSentence, pText, rangeText, titleParts} from './outlook';

const meta = realMeta();
const text = (html: string) =>
  html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

/** The real file with a live 5-day and to-expiry range, whatever day it was built on. */
function live(): PriceOutlookFile {
  const file = copy(realPriceOutlook());
  file.close = 66.4;
  file.close_date = '2026-12-21';
  file.contract = {started_on: '2026-11-30', delivery_month: '2027-01', label: 'January 2027', expected_last_trading_day: '2026-12-30', trading_days_left: 6};
  const bands = (wide: number) => ([50, 80, 95] as const).map((level, i) => ({level, low: 66.4 - wide * (i + 1), high: 66.4 + wide * (i + 1)}));
  file.fan = ['22', '23', '24', '28', '29', '30'].map((d, i) => ({date: `2026-12-${d}`, h: i + 1, bands: bands(i + 1)}));
  file.horizons = [
    {id: '5d', label: '1 week', h: 5, target_date: '2026-12-29', bands: bands(5), unavailable_reason: null},
    {id: 'expiry', label: 'To expiry', h: 6, target_date: '2026-12-30', bands: bands(6), unavailable_reason: null},
  ];
  for (const row of file.backtest.rows) row.passes = true;
  return file;
}

describe('the lead sentence', () => {
  it('says "80% chance" only when the 80% to-expiry range passed its backtest', () => {
    const file = live();
    expect(leadSentence(file, false)).toBe(
      'Based on how much TTF has moved lately, the January 2027 contract has an 80% chance of closing between 54.40 and 78.40 ' +
        'EUR/MWh on 30 Dec 2026, if the next weeks are like the recent past. This is a range, not a forecast of direction.',
    );
    const row = backtestRow(file, 'expiry', 80)!;
    row.passes = false;
    row.coverage = 0.712;
    const failed = leadSentence(file, false);
    expect(failed).not.toContain('chance');
    expect(failed).toContain('54.40 to 78.40 EUR/MWh');
    expect(failed).toContain('ranges built this way held 71.2% of the time');
  });

  it('trader: the range, the day and the close it starts from', () => {
    expect(leadSentence(live(), true)).toBe(
      'January 2027 contract, 80% range at its last trading day (30 Dec 2026): 54.40–78.40 EUR/MWh, around the 66.40 close of 21 Dec 2026.',
    );
  });

  it('on the last trading day there is no range, and a contract longer than the longest horizon is not "to expiry"', () => {
    const file = live();
    file.fan = [];
    file.horizons = file.horizons.map((h) => ({...h, h: null, target_date: null, bands: [], unavailable_reason: 'it stops trading today.'}));
    expect(leadSentence(file, false)).toBe('No range for the January 2027 contract: it stops trading today.');
    const html = renderToStaticMarkup(<OutlookPanel outlook={file} meta={meta} mode="simple" />);
    expect(html).not.toContain('outlook-fan');
    expect(html).not.toMatch(/NaN|undefined/);

    const long = live();
    long.contract.expected_last_trading_day = '2027-01-28';
    expect(horizonName(long, long.horizons[1]!)).toBe('6 trading days');
    expect(leadSentence(long, true)).not.toContain('last trading day');
    expect(horizonName(live(), live().horizons[1]!)).toBe('To expiry');
  });
});

describe('OutlookPanel', () => {
  for (const mode of ['simple', 'trader'] as const) {
    it(`${mode}: the label, both ranges, the fan, both credits; never "will"`, () => {
      const file = realPriceOutlook();
      const html = renderToStaticMarkup(<OutlookPanel outlook={file} meta={meta} mode={mode} />);
      const words = text(html);
      const [title, label] = titleParts(file);
      expect(`${title}: ${label}`).toBe('Price outlook: a range, not a prediction or advice');
      expect(words).toContain(title);
      expect(words).toContain(label);
      for (const h of file.horizons) {
        if (h.target_date === null) expect(words).toContain(h.unavailable_reason);
        else {
          expect(words).toContain(formatDay(h.target_date));
          for (const level of mode === 'trader' ? ([50, 80, 95] as const) : ([80, 95] as const)) {
            expect(words).toContain(rangeText(bandAt(h.bands, level)!));
          }
        }
      }
      expect(words).toContain('Yahoo Finance (TTF=F), unofficial');
      expect(words).toContain('Data: GIE (Gas Infrastructure Europe) AGSI+');
      expect(words).not.toMatch(/\bwill\b/i);
      expect(words.includes(file.challenger.verdict)).toBe(mode === 'trader');
      expect(words.includes('λ = 0.94')).toBe(mode === 'trader');
      expect(words.includes(file.forward_curve_reason)).toBe(mode === 'trader');
    });
  }
});

describe('OutlookFan', () => {
  it('draws three ranges and the close, and no line through the middle', () => {
    const file = live();
    const html = renderToStaticMarkup(<OutlookFan close={file.close} closeDate={file.close_date} fan={file.fan} />);
    expect(html.match(/class="fan-band fan-\d+"/g)).toEqual(['class="fan-band fan-95"', 'class="fan-band fan-80"', 'class="fan-band fan-50"']);
    expect(html).not.toContain('chart-line');
    expect(html.match(/<circle/g)).toHaveLength(1);
    expect(html).toContain(`80% ${rangeText(bandAt(file.horizons[1]!.bands, 80)!)}`);
    expect(html).toContain(formatEur(file.close));
  });
});

describe('OutlookMethods', () => {
  it('has the freeze, the whole spec, every backtest and challenger row and what it does not claim', () => {
    const file = realPriceOutlook();
    const words = text(renderToStaticMarkup(<OutlookMethods outlook={file} meta={meta} />));
    expect(words).toContain(file.frozen_on);
    expect(words).toContain(file.frozen_spec_commit.slice(0, 7));
    for (const line of [...file.spec, ...file.not_claimed, file.challenger.rule, file.challenger.verdict, file.forward_curve_reason]) {
      expect(words).toContain(line);
    }
    for (const r of file.backtest.rows) expect(words).toContain(`${pText(r.kupiec_p)} ( ${r.n_test} )`.replace('( ', '(').replace(' )', ')'));
    for (const r of file.challenger.rows) expect(words).toContain(r.ratio.toFixed(2));
    expect(words).not.toMatch(/\bwill\b/i);
  });

  it('keeps the year columns aligned when only one horizon has a year, and names a rejected range', () => {
    const file = live();
    for (const r of file.backtest.rows) if (r.horizon === '5d') r.by_year.push({year: 2027, n: 3, coverage: 1});
    file.backtest.rows[1]!.passes = false;
    const html = renderToStaticMarkup(<OutlookMethods outlook={file} meta={meta} />);
    const table = html.slice(html.indexOf('outlook-backtest'), html.indexOf('</table>'));
    const cells = [...table.matchAll(/<tr>(.*?)<\/tr>/g)].map((m) => (m[1]!.match(/<t[hd]/g) ?? []).length);
    expect(new Set(cells).size).toBe(1);
    expect(table).toContain('–');
    expect(text(html)).toContain('Rejected: 1 week 80%.');
  });
});
