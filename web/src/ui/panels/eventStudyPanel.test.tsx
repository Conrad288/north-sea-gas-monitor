// The event study panel and the methods page, rendered to HTML (no browser): the words the brief requires are there,
// the forbidden ones are not, and every robustness row reaches the page.
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {EventStudyPanel} from './Panels';
import {MethodsPage} from '../Methods';
import {fittedMove, sliderDefaults} from './eventStudy';
import {prices} from '../../test/fixtures';
import {realEventStudy, realMeta} from '../../test/realData';

const study = realEventStudy();
const meta = realMeta();
/** The visible text, roughly: tags removed, the escaped quote marks put back. */
const text = (html: string) =>
  html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('EventStudyPanel', () => {
  for (const mode of ['simple', 'trader'] as const) {
    it(`${mode}: says "historically, on average", gives a band, credits GIE and never says "will"`, () => {
      const html = renderToStaticMarkup(<EventStudyPanel study={study} meta={meta} prices={prices} mode={mode} />);
      const words = text(html);
      expect(words).toContain('Historically, on average');
      expect(words).toContain('95% band');
      expect(words).toContain('Data: GIE (Gas Infrastructure Europe) AGSI+');
      expect(words).not.toMatch(/\bwill\b/i);
      expect(words.includes('No clear effect')).toBe(!study.main.significant);
      expect(words).toContain('an illustration');
      expect(html).toContain('#methods"');
    });
  }

  it('opens on a gap the data saw: a number only if the median outage is inside, and the clamp note when needed', () => {
    const start = sliderDefaults(study);
    const inside = fittedMove(study.calculator, start.outage, start.gap).inside;
    const html = renderToStaticMarkup(<EventStudyPanel study={study} meta={meta} prices={null} mode="simple" />);
    expect(html.includes('sim-price-outside')).toBe(!inside);
    expect(text(html).includes('Outside the data:')).toBe(!inside);
    expect(text(html).includes('95% band')).toBe(inside);
    // Phase 4.7: the closest real outages are listed either way, as in the simulator.
    expect(text(html)).toContain('Closest real outages by size, 3');
    // Phase 4a: today's gap outside the data -> the closest observed case, said in a visible note.
    if (start.note) {
      expect(text(html)).toContain(start.note);
      expect(text(html)).toContain("Use today's gap anyway");
    }
    expect(text(html)).not.toContain('EUR/MWh (band'); // no prices.json: no EUR illustration
  });

  it('trader view lists the three windows', () => {
    const words = text(renderToStaticMarkup(<EventStudyPanel study={study} meta={meta} prices={prices} mode="trader" />));
    expect(words).toContain('day 0');
    expect(words).toContain('days 0–2');
    expect(words).toContain('days 0–4');
  });
});

describe('MethodsPage', () => {
  const words = text(renderToStaticMarkup(<MethodsPage study={study} outlook={null} meta={meta} />));

  it('shows the freeze, every robustness and post-hoc row, the placebo, the permutation and the power', () => {
    expect(words).toContain(study.frozen_on);
    expect(words).toContain(study.frozen_commit.slice(0, 7));
    for (const e of [...study.robustness, ...study.post_hoc]) expect(words).toContain(e.label);
    expect(words).toContain('not a search for a significant row');
    expect(words).toContain('by chance alone');
    for (const line of [...study.spec, ...study.findings]) expect(words).toContain(line);
    expect(words).toContain(study.permutation.n_draws.toLocaleString('en-GB'));
    expect(words).toContain(`${study.power.mde_pct_per_10_mcmd.toFixed(1)}%`);
    expect(words).toContain('Data: GIE (Gas Infrastructure Europe) AGSI+');
    expect(words).not.toMatch(/\bwill\b/i);
  });
});
