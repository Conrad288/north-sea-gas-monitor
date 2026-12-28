// The motion system (docs/design.md, "Motion"): one set of durations, everything off under reduced motion, and the small
// components' logic: the pill's place, a number's roll, the copy confirmation, the skeleton's hand-over.
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {COPIED_MS, COPY_LABELS, copyText, CopyLink} from './CopyLink';
import {exitMs, MOTION} from './motion';
import {Pill, pillStyle} from './Pill';
import {nextRoll, numberParts, Rolling, RollingText, type Roll} from './Rolling';
import {SiteSkeleton} from './Skeleton';
import {Switch} from './Switch';
import {SectionTabs} from './nav/SectionTabs';
import {AssetSearch} from './nav/AssetSearch';
import {SECTIONS} from './nav/route';
import {ViewToggle} from './ViewToggle';

const css = readFileSync(new URL('../styles.css', import.meta.url), 'utf8').replace(/\r\n/g, '\n').replace(/\/\*[\s\S]*?\*\//g, '');
const noop = () => undefined;

describe('the tokens', () => {
  it('are the same in styles.css and motion.ts', () => {
    for (const [name, ms] of Object.entries(MOTION)) expect(css).toContain(`--motion-${name}: ${ms}ms;`);
  });

  it('time every transition and animation: no duration is written out anywhere else', () => {
    const timed = [...css.matchAll(/(?:transition|animation)(?:-duration|-delay)?: ([^;]+);/g)].map((m) => m[1]!);
    expect(timed.length).toBeGreaterThan(20);
    for (const value of timed) {
      expect(value.replace(/\b0s\b/g, ''), value).not.toMatch(/\d(ms|s)\b/);
      if (!value.startsWith('none') && value !== '0s') expect(value).toContain('var(--motion-');
    }
  });

  it('move only transform, scale, opacity and colours, with two exceptions', () => {
    const allowed = /^(opacity|transform|scale|color|background-color|border-color|visibility|display|content-visibility)$/;
    const others = [...css.matchAll(/\btransition: ([^;]+);/g)]
      .flatMap((m) => m[1]!.replace(/\([^)]*\)/g, '').split(','))
      .map((part) => part.trim().split(/\s+/)[0]!)
      .filter((property) => property !== 'none' && !allowed.test(property));
    // The search box (its neighbours make room) and the phone's sheet (its content is laid out for its height).
    expect(others.sort()).toEqual(['height', 'width']);
  });

  it('are all off under reduced motion, in the last rule of the file, so nothing after it can bring motion back', () => {
    const at = css.lastIndexOf('@media (prefers-reduced-motion: reduce)');
    const last = css.slice(at);
    expect(last).toMatch(/\*,\s*\*::before,\s*\*::after \{\s*animation: none !important;\s*transition: none !important;/);
    expect(last).toMatch(/\*::details-content \{\s*transition: none !important;/);
    expect(last).toMatch(/button:active \{\s*scale: none !important;/);
    let depth = 0;
    const end = [...last].findIndex((c) => (c === '{' && depth++ < 0) || (c === '}' && --depth === 0));
    expect(last.slice(end + 1).trim()).toBe('');
    // What React times itself is off too.
    expect(exitMs(MOTION.base, true)).toBe(0);
    expect(exitMs(MOTION.base, false)).toBe(200);
    expect(nextRoll({value: '1', previous: null, turn: 0}, '2', true).previous).toBeNull();
  });

  it('use one spacing scale and one radius scale', () => {
    const rules = css.slice(css.indexOf('--tabbar'));
    const px = [...rules.matchAll(/(?<![-\w])((?:padding|margin|gap)[a-z-]*|border-radius): ([^;]*\dpx[^;]*);/g)].map((m) => `${m[1]}: ${m[2]}`);
    expect(px.sort()).toEqual([
      'margin-left: 32px', // the charts' axis labels start at the plot's left edge (Charts.tsx)
      'margin: -1px', // .visually-hidden
      'padding: var(--s-5) max(var(--s-4), calc((100vw - 880px) / 2)) var(--s-6)', // the methods page's 880 px column
    ]);
  });
});

describe('the pill', () => {
  it('sits behind the active item, and hides when there is none', () => {
    expect(pillStyle(0, 5)).toEqual({'--pill-index': 0, '--pill-count': 5});
    expect(pillStyle(4, 5)).toEqual({'--pill-index': 4, '--pill-count': 5});
    expect(pillStyle(-1, 5)).toEqual({visibility: 'hidden'});
    expect(pillStyle(5, 5)).toEqual({visibility: 'hidden'});
    expect(renderToStaticMarkup(<Pill index={1} count={2} />)).toBe('<span class="pill" aria-hidden="true" style="--pill-index:1;--pill-count:2"></span>');
  });

  it('follows the open section and the view, one pill each', () => {
    SECTIONS.forEach((section, i) => {
      const html = renderToStaticMarkup(<SectionTabs sections={SECTIONS} active={section} onSelect={noop} />);
      expect(html.match(/class="pill"/g)).toHaveLength(1);
      expect(html).toContain(`--pill-index:${i};--pill-count:5`);
    });
    // Price missing: Simulate is the third of four.
    expect(renderToStaticMarkup(<SectionTabs sections={['today', 'storage', 'simulate', 'about']} active="simulate" onSelect={noop} />)).toContain('--pill-index:2;--pill-count:4');
    expect(renderToStaticMarkup(<ViewToggle mode="trader" onChange={noop} />)).toContain('--pill-index:1;--pill-count:2');
  });
});

describe('a number that changes', () => {
  const rest: Roll = {value: '328.9', previous: null, turn: 0};
  it('shows the old and the new value only, never one in between', () => {
    const rolled = nextRoll(rest, '342.8', false);
    expect(rolled).toEqual({value: '342.8', previous: '328.9', turn: 1});
    expect(nextRoll(rolled, '342.8', false)).toBe(rolled); // the same value again: nothing restarts
    expect(nextRoll(rolled, '350.0', false)).toEqual({value: '350.0', previous: '342.8', turn: 2});
  });

  it('is plain text at rest', () => {
    expect(renderToStaticMarkup(<Rolling value="328.9" />)).toBe('328.9');
    const sentence = 'If Kollsnes were offline for 3 days from 28 Dec 2026, 158.3 mcm/d would stop, 0.4 points less.';
    expect(renderToStaticMarkup(<RollingText text={sentence} />)).toBe(sentence);
    expect(numberParts(sentence).filter((_, i) => i % 2)).toEqual(['3', '28', '2026', '158.3', '0.4']);
  });
});

describe('"Copy link"', () => {
  it('confirms only what happened', async () => {
    const written: string[] = [];
    expect(await copyText('https://x/#sim=kollsnes', {writeText: async (text) => void written.push(text)})).toBe('copied');
    expect(written).toEqual(['https://x/#sim=kollsnes']);
    expect(await copyText('x', {writeText: () => Promise.reject(new Error('NotAllowedError'))})).toBe('failed');
    expect(await copyText('x', undefined)).toBe('failed');
  });

  it('shows one label, keeps the others from screen readers, and has a live region', () => {
    const html = renderToStaticMarkup(<CopyLink />);
    expect(html).toContain(`<span class="shown" aria-hidden="false">${COPY_LABELS.idle}</span>`);
    expect(html.match(/aria-hidden="true"/g)).toHaveLength(2);
    expect(html).toContain('<span class="visually-hidden" aria-live="polite"></span>');
    expect(COPIED_MS).toBe(1500);
  });
});

describe('the other controls', () => {
  it('a switch is a real checkbox with its label', () => {
    expect(renderToStaticMarkup(<Switch checked onChange={noop}>EU landing points only</Switch>)).toBe(
      '<label class="switch"><input type="checkbox" role="switch" checked=""/><span>EU landing points only</span></label>',
    );
  });

  it('the search starts as a labelled button, without a box', () => {
    const html = renderToStaticMarkup(<AssetSearch entries={[]} onPick={noop} onFirstUse={noop} />);
    expect(html).toMatch(/<button[^>]*aria-label="Find an asset: a field, plant, pipeline or landing point"[^>]*aria-expanded="false"/);
    expect(html).not.toContain('<input');
  });
});

describe('the skeleton', () => {
  it('says it is loading once, hides its shapes, and falls silent as the content takes over', () => {
    for (const section of SECTIONS) {
      const html = renderToStaticMarkup(<SiteSkeleton section={section} mode="simple" leaving={false} />);
      expect(html.match(/role="status"/g)).toHaveLength(1);
      expect(html).toContain('Loading the network…');
      expect(html).toMatch(/<div class="site mode-simple" aria-hidden="true">/);
      expect(html.match(/class="tile"/g)).toHaveLength(4);
      expect(html).not.toMatch(/<(button|a|input)\b/);
      const leaving = renderToStaticMarkup(<SiteSkeleton section={section} mode="simple" leaving />);
      expect(leaving).toContain('class="skeleton leaving"');
      expect(leaving).not.toContain('role="status"');
    }
    expect(renderToStaticMarkup(<SiteSkeleton section={null} mode="trader" leaving={false} />)).toContain('class="methods"');
  });
});
