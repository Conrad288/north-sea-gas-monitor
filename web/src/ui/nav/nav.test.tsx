// Phase 4.5 navigation: the hash router round-trips, the tabs' and the page's keys, and the key-numbers strip shows
// exactly what the sections show on today's real data.
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {realFlows, realMeta, realNetwork, realNominations, realOutages, realPrices, realSimulatorParams, realStorage} from '../../test/realData';
import {inForceList} from '../../map/outages';
import {NorwayPanel, OutagesPanel, PricePanel, StoragePanel} from '../panels/Panels';
import {storageSentence} from '../panels/storage';
import {storagePlain} from '../panels/plain';
import {DEFAULT_ROUTE, SECTIONS, availableSections, parseHash, routeHash, type Route} from './route';
import {isTypingTarget, keyAction, keyboardHelp, nextTabIndex} from './keys';
import {keyNumbers} from './tiles';
import {SectionTabs} from './SectionTabs';
import {KeyNumbers} from './KeyNumbers';
import {SECTION_CAMERA, SECTION_LABELS} from './route';
import {buildAssetIndex, capacityLine, outagesOn, searchIndex} from './assets';
import {AssetCard} from './AssetCard';
import {mapInsetBottom, nextSheet, PEEK_PADDING_PX, PEEK_PX, peekHeight, SHEET_LABELS, sheetPx, snapSheet, TABBAR_PX} from './sheet';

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
    const points = t.extra!.replace(' pts', '').replace('−', '-');
    expect(storageSentence(latest)).toContain(`${Math.abs(Number(points)).toFixed(1)} pts`);
    expect(t.status).toBe(`${storagePlain(latest).comparison === 'level with' ? 'at' : storagePlain(latest).comparison} avg`);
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

describe('find an asset (Phase 4.5b)', () => {
  const network = realNetwork();
  const params = realSimulatorParams();
  const index = buildAssetIndex(network, params.assets);

  it('finds every landing point and pipeline in network.geojson by its name', () => {
    const wanted = network.features.filter((f) => f.properties.type === 'landing_point' || f.properties.type === 'pipeline');
    expect(wanted.length).toBeGreaterThan(40);
    for (const feature of wanted) {
      const {id, name, part_of} = feature.properties;
      // A schematic link is found as the pipeline it belongs to.
      const expected = part_of ?? id;
      const ids = searchIndex(index, name, 100).map((e) => e.id);
      expect(ids, name).toContain(expected);
    }
  });

  it('finds every simulator asset too (including SEGAL, which the map does not draw)', () => {
    for (const asset of params.assets) expect(searchIndex(index, asset.name, 100).map((e) => e.id), asset.name).toContain(asset.id);
  });

  it('ignores accents and case, puts names starting with the query first, and returns nothing for nothing', () => {
    expect(searchIndex(index, 'KARSTO')[0]!.name).toBe('Kårstø');
    expect(searchIndex(index, 'dorn')[0]!.id).toBe('dornum');
    expect(searchIndex(index, '   ')).toEqual([]);
    expect(searchIndex(index, 'zzzz')).toEqual([]);
    expect(searchIndex(index, 'e', 5)).toHaveLength(5);
  });

  it('has no schematic link as a result of its own', () => {
    expect(index.some((e) => network.features.find((f) => f.properties.id === e.id)?.properties.part_of)).toBe(false);
  });

  it('the card: capacity from the simulator, or "not modelled"; outages on the asset or its links', () => {
    expect(capacityLine(params.assets.find((a) => a.id === 'kollsnes'))).toMatch(/^158\.3 mcm\/d: /);
    expect(capacityLine(null)).toBe('not modelled');
    expect(capacityLine({...params.assets[0]!, modelled: false, capacity_text: null})).toBe('not modelled');
    const europipe = index.find((e) => e.id === 'europipe-ii')!;
    expect(europipe.memberIds).toContain('europipe-ii--dornum');
    const outage = {...realOutages().records[0]!, topology_id: 'europipe-ii--dornum'};
    expect(outagesOn(europipe, [outage])).toEqual([outage]);
    expect(outagesOn(index.find((e) => e.id === 'dornum')!, [outage])).toEqual([]);
  });

  it('the card shows the nomination for landing points only, and "Simulate this" for modelled assets', () => {
    const nominations = realNominations();
    const card = (id: string) =>
      text(
        renderToStaticMarkup(
          <AssetCard entry={index.find((e) => e.id === id)!} nominations={nominations} outages={[]}
            simAsset={params.assets.find((a) => a.id === id) ?? null} onSimulate={() => undefined} onClose={() => undefined} />,
        ),
      );
    const dornum = card('dornum');
    const exit = nominations.exits.find((e) => e.id === 'dornum')!;
    expect(dornum).toContain(`Nominated today ${exit.nomination_mcmd.toFixed(1)} mcm/d`);
    expect(dornum).toContain('Simulate this');
    expect(dornum).toContain('Outages in force none');
    const kollsnes = card('kollsnes');
    expect(kollsnes).not.toContain('Nominated today');
    expect(kollsnes).toContain('processing plant');
    const unmodelled = params.assets.find((a) => !a.modelled)!;
    const entry = index.find((e) => e.id === unmodelled.id);
    if (entry) {
      const html = card(unmodelled.id);
      expect(html).not.toContain('Simulate this');
      expect(html).toContain('Not in the simulator');
    }
  });
});

describe('the map follows the section', () => {
  it('Today → North Sea, Storage and Price → Europe, Simulate and About stay', () => {
    expect(SECTION_CAMERA).toEqual({
      today: {kind: 'north-sea'},
      storage: {kind: 'europe'},
      price: {kind: 'europe'},
      simulate: null,
      about: null,
    });
  });
});

describe('the phone sheet', () => {
  it('a tap cycles peek → half → full → peek', () => {
    expect(nextSheet('peek')).toBe('half');
    expect(nextSheet('half')).toBe('full');
    expect(nextSheet('full')).toBe('peek');
  });

  it('a drag snaps to the nearest height', () => {
    const available = 700;
    // As styles.css draws them: half is 50% − tab bar / 2, full 100% − tab bar − 8 px.
    expect(sheetPx('peek', available)).toBe(PEEK_PX);
    expect(sheetPx('half', available)).toBe(350 - TABBAR_PX / 2);
    expect(sheetPx('full', available)).toBe(700 - TABBAR_PX - 8);
    expect(sheetPx('peek', available, 150)).toBe(150);
    expect(snapSheet(100, available)).toBe('peek');
    expect(snapSheet(300, available)).toBe('half');
    expect(snapSheet(600, available)).toBe('full');
    expect(snapSheet(5000, available)).toBe('full');
  });

  it('peek ends after the last whole block, never through one (Phase 4.6)', () => {
    const blocks = (...edges: [number, number][]) => edges.map(([top, bottom]) => ({top, bottom}));
    // Title to 64, lead 70-110, paragraph 116-152, chart 170-260: the chart does not fit in 184, so peek ends under
    // the paragraph, with the padding (152 + 8 < 170).
    expect(peekHeight(blocks([24, 64], [70, 110], [116, 152], [170, 260]))).toBe(152 + PEEK_PADDING_PX);
    // The chart starts 4 px under the paragraph: peek stops at the chart's top, not in it.
    expect(peekHeight(blocks([24, 64], [70, 110], [116, 152], [156, 260]))).toBe(156);
    // 178 + 8 > 184: that block would touch the edge.
    expect(peekHeight(blocks([24, 64], [70, 110], [116, 152], [160, 178]))).toBe(160);
    expect(peekHeight(blocks([24, 64], [0, 0], [70, 110]))).toBe(110 + PEEK_PADDING_PX); // a hidden block takes no room
    expect(peekHeight(blocks([100, 300]))).toBe(PEEK_PX); // nothing fits: the old fixed height
  });

  it('the map\'s bottom inset is the sheet plus the tab bar, and none at full height', () => {
    expect(mapInsetBottom('peek', 700, 160)).toBe(160 + TABBAR_PX);
    expect(mapInsetBottom('half', 700)).toBe(sheetPx('half', 700) + TABBAR_PX);
    expect(mapInsetBottom('full', 700)).toBeNull();
  });

  it('the handle says where the sheet is and what a press does', () => {
    for (const height of ['peek', 'half', 'full'] as const) expect(SHEET_LABELS[height]).toMatch(/^Section panel: .+\. Show /);
  });
});
