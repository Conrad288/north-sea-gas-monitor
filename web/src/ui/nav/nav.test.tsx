// Phase 4.5 navigation: the hash router round-trips, the tabs' and the page's keys, and the key-numbers strip shows
// exactly what the sections show on today's real data.
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {realMeta, realNominations, realOutages, realPrices, realStorage, realFlows} from '../../test/realData';
import {inForceList} from '../../map/outages';
import {NorwayPanel, OutagesPanel, PricePanel, StoragePanel} from '../panels/Panels';
import {storageSentence} from '../panels/storage';
import {storagePlain} from '../panels/plain';
import {DEFAULT_ROUTE, SECTIONS, availableSections, parseHash, routeHash, type Route} from './route';
import {isTypingTarget, keyAction, keyboardHelp, nextTabIndex} from './keys';
import {keyNumbers} from './tiles';
import {SectionTabs} from './SectionTabs';
import {KeyNumbers} from './KeyNumbers';
import {SECTION_LABELS} from './route';

const text = (html: string) =>
  html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('the hash router', () => {
  it('round-trips every section', () => {
    for (const section of SECTIONS) {
      const route: Route = {view: 'site', section, sim: null};
      expect(routeHash(route)).toBe(`#${section}`);
      expect(parseHash(routeHash(route))).toEqual(route);
    }
  });

  it('keeps #methods', () => {
    expect(parseHash('#methods')).toEqual({view: 'methods'});
    expect(routeHash({view: 'methods'})).toBe('#methods');
  });

  it('keeps every #sim link exactly, and opens Simulate with it', () => {
    for (const hash of ['#sim', '#sim=kollsnes', '#sim=kollsnes&d=3&m=cut', '#sim&x=1']) {
      const route = parseHash(hash);
      expect(route).toEqual({view: 'site', section: 'simulate', sim: hash});
      expect(routeHash(route)).toBe(hash);
    }
    expect(parseHash('#simulate')).toEqual({view: 'site', section: 'simulate', sim: null});
  });

  it('opens Today for no hash and anything unknown', () => {
    for (const hash of ['', '#', '#nowhere', '#Today', '#sims=1', '#simulator', '#panels', '#methods/x']) {
      expect(parseHash(hash)).toEqual(DEFAULT_ROUTE);
    }
    expect(DEFAULT_ROUTE).toEqual({view: 'site', section: 'today', sim: null});
  });

  it('opens Today for a section the site does not have', () => {
    const noPrice = availableSections(false);
    expect(noPrice).toEqual(['today', 'storage', 'simulate', 'about']);
    expect(parseHash('#price', noPrice)).toEqual(DEFAULT_ROUTE);
    expect(availableSections(true)).toEqual([...SECTIONS]);
  });
});

describe('the tabs keyboard (WAI-ARIA tabs pattern)', () => {
  it('Left and Right move and wrap; Home and End go to the ends; other keys do nothing', () => {
    expect(nextTabIndex('ArrowRight', 0, 5)).toBe(1);
    expect(nextTabIndex('ArrowRight', 4, 5)).toBe(0);
    expect(nextTabIndex('ArrowLeft', 0, 5)).toBe(4);
    expect(nextTabIndex('ArrowLeft', 3, 5)).toBe(2);
    expect(nextTabIndex('Home', 3, 5)).toBe(0);
    expect(nextTabIndex('End', 1, 5)).toBe(4);
    for (const key of ['ArrowUp', 'ArrowDown', 'Enter', ' ', 'a', '1']) expect(nextTabIndex(key, 2, 5)).toBeNull();
    expect(nextTabIndex('ArrowRight', 0, 0)).toBeNull();
  });

  it('renders a tablist: one tab selected and in the Tab order, each controlling its panel', () => {
    const html = renderToStaticMarkup(<SectionTabs sections={SECTIONS} active="storage" onSelect={() => undefined} />);
    expect(html).toContain('role="tablist"');
    expect(html.match(/role="tab"/g)).toHaveLength(5);
    expect(html.match(/aria-selected="true"/g)).toHaveLength(1);
    expect(html).toMatch(/id="tab-storage"[^>]*aria-selected="true"[^>]*aria-controls="panel-storage"[^>]*tabindex="0"/);
    expect(html.match(/tabindex="-1"/g)).toHaveLength(4);
    expect(text(html).trim()).toBe('Today Storage Price Simulate About');
  });
});

describe('page shortcuts', () => {
  const sections = SECTIONS;
  const body = {tagName: 'BODY'};
  it('1-5 open the sections in tab order, "/" the search', () => {
    expect(SECTIONS.map((_, i) => keyAction({key: String(i + 1), target: body}, sections))).toEqual(
      SECTIONS.map((section) => ({kind: 'section', section})),
    );
    expect(keyAction({key: '/', target: body}, sections)).toEqual({kind: 'search'});
    expect(keyAction({key: '6', target: body}, sections)).toBeNull();
    expect(keyAction({key: '0', target: body}, sections)).toBeNull();
    expect(keyAction({key: 'a', target: body}, sections)).toBeNull();
    // Without Price, 3 is Simulate.
    expect(keyAction({key: '3', target: body}, availableSections(false))).toEqual({kind: 'section', section: 'simulate'});
  });

  it('are ignored while typing in a field', () => {
    for (const target of [{tagName: 'INPUT'}, {tagName: 'textarea'}, {tagName: 'SELECT'}, {tagName: 'DIV', isContentEditable: true}]) {
      expect(isTypingTarget(target)).toBe(true);
      expect(keyAction({key: '1', target}, sections)).toBeNull();
      expect(keyAction({key: '/', target}, sections)).toBeNull();
    }
    expect(isTypingTarget({tagName: 'BUTTON'})).toBe(false);
    expect(isTypingTarget(null)).toBe(false);
  });

  it('are ignored with Ctrl, Alt or Cmd (browser shortcuts)', () => {
    expect(keyAction({key: '1', ctrlKey: true, target: body}, sections)).toBeNull();
    expect(keyAction({key: '2', altKey: true, target: body}, sections)).toBeNull();
    expect(keyAction({key: '/', metaKey: true, target: body}, sections)).toBeNull();
  });

  it('are listed in About', () => {
    expect(keyboardHelp(SECTIONS, SECTION_LABELS)).toBe(
      '1 Today, 2 Storage, 3 Price, 4 Simulate, 5 About; / find an asset; on the tabs, ← → Home End move between them.',
    );
  });
});

describe('the key-numbers strip on the real data', () => {
  const meta = realMeta();
  const nominations = realNominations();
  const outages = realOutages();
  const storage = realStorage();
  const prices = realPrices();
  // A fixed "now", as the panels are given one.
  const now = Date.parse(outages.as_of);
  const inForce = inForceList(outages.records, now);
  const latest = storage.series.at(-1)!;
  const tiles = keyNumbers({nominations, inForce, outagesAsOf: outages.as_of, storage: latest, prices, meta});
  const tile = (id: string) => tiles.find((t) => t.id === id)!;

  it('has four tiles in order, each opening its section', () => {
    expect(tiles.map((t) => [t.id, t.section])).toEqual([
      ['norway', 'today'],
      ['outages', 'today'],
      ['storage', 'storage'],
      ['ttf', 'price'],
    ]);
  });

  it('Norway exports equals the Norway panel', () => {
    const html = text(renderToStaticMarkup(<NorwayPanel nominations={nominations} flows={realFlows()} meta={meta} mode="trader" />));
    expect(html).toContain(`${tile('norway').value} mcm/d today`);
  });

  it('Outages in force equals the Outages panel', () => {
    const html = text(
      renderToStaticMarkup(
        <OutagesPanel asOf={outages.as_of} meta={meta} now={now} inForce={inForce} upcoming={[]} dismissed={[]} showDismissed={false}
          onShowDismissed={() => undefined} names={new Map()} unplaced={[]} onSelect={() => undefined} mode="trader" onSimulate={() => undefined} />,
      ),
    );
    expect(html).toContain(`${tile('outages').value} in force · ${tile('outages').extra}`);
  });

  it('EU storage equals the Storage panel, in both views', () => {
    const t = tile('storage');
    for (const mode of ['simple', 'trader'] as const) {
      const html = text(renderToStaticMarkup(<StoragePanel storage={storage} meta={meta} mode={mode} />));
      expect(html).toContain(`${t.value} ${t.unit}`);
    }
    // The points: the same number, and the same direction word, as the panel's sentences.
    const points = t.extra!.replace(' pts vs avg', '').replace('−', '-');
    expect(storageSentence(latest)).toContain(`${Math.abs(Number(points)).toFixed(1)} pts`);
    expect(t.status).toBe(storagePlain(latest).comparison === 'level with' ? 'level' : storagePlain(latest).comparison);
    // GIE's credit travels with the number.
    expect(t.asOf).toContain(meta.datasets.storage!.credit!);
  });

  it('TTF front-month equals the Price panel', () => {
    const t = tile('ttf');
    const trader = text(renderToStaticMarkup(<PricePanel prices={prices} mode="trader" />));
    expect(trader).toContain(`${t.value} EUR/MWh`);
    if (t.extra) expect(trader).toContain(`( ${t.extra} ) on the day`);
    expect(t.asOf).toBe(`${prices.label} · close of ${prices.series.at(-1)!.date}`);
  });

  it('has no TTF tile without prices.json', () => {
    const without = keyNumbers({nominations, inForce, outagesAsOf: outages.as_of, storage: latest, prices: null, meta});
    expect(without.map((t) => t.id)).toEqual(['norway', 'outages', 'storage']);
  });

  it('every tile carries its source and as-of, as its description', () => {
    const html = renderToStaticMarkup(<KeyNumbers tiles={tiles} active="today" onOpen={() => undefined} />);
    for (const t of tiles) expect(t.asOf.length).toBeGreaterThan(10);
    const described = [...html.matchAll(/aria-describedby="([^"]+)"/g)].map((m) => m[1]);
    expect(described).toHaveLength(tiles.length);
    for (const id of described) expect(html).toContain(`id="${id}" role="tooltip"`);
  });
});
