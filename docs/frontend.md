# The site (`web/`): how it works

A React + TypeScript page that draws the Norwegian gas network on a 3D globe with deck.gl: today's nominated flow
at each landing point, flow particles, rings for outages in force now, and four panels (Norway exports, outages, EU
storage, TTF price). It reads only static files: the pipeline's JSON (copied in at build time) and a Natural Earth land layer
committed in `web/public/geo/`. No API is called from the browser.

Built in 2.2 (the globe, network, flows, headline, tooltips, credits), 2.3 (particles, rings, panels, legend,
phone layout) and 2.5 (the live headline, trunk and feeder tiers, the new look, the TTF panel, Sources & credits;
then the Simple / Trader views, the guided tour, the glossary and the accessibility work). Why each looks the way
it does: `docs/design.md`.

Phase 4.5 changed where things sit, not what they say: a strip of four key numbers along the top, one section at a
time in a side panel (Today, Storage, Price, Simulate, About), one hash router, "Find an asset", and a bottom sheet
on phones. See "The URL and the layout" below and docs/design.md "Navigation".

## Run it

From `web/` (Node LTS; the version CI uses is in `web/.nvmrc`):

```
npm ci              # install the exact versions in package-lock.json
npm run dev         # copies data/public/ into web/public/data/, then serves http://localhost:5173
npm run typecheck   # tsc --noEmit for src/ and e2e/: type errors, no output files
npm run test        # vitest: the unit tests in src/**/*.test.ts
npm run e2e         # builds, serves the build with vite preview (port 4180) and runs the browser tests (below)
npm run build       # copies the data, then writes the production site to web/dist/
npm run preview     # serves web/dist/ at http://localhost:4173
```

## Data flow

```
pipeline/ (Python, GitHub Actions)
   │ writes, validated by pydantic (pipeline/models.py)
   ▼
data/public/flows.json, meta.json, network.geojson,          committed: the source of truth
            nominations.json, outages.json, storage.json
            prices.json, event_study.json, price_outlook.json (optional)
   │ npm run dev | build  →  "predev" / "prebuild"  →  scripts/copy-data.mjs
   ▼
web/public/data/*.json                                        gitignored build copy
web/public/geo/{land-*,borders-*}.geojson                     Natural Earth, committed (geo/SOURCE.md)
   │ served by Vite at <base>data/... and <base>geo/...
   ▼
src/data/load.ts      fetch every file → check its shape → SiteData
   │                  (a missing or malformed file → DataLoadError → <ErrorPanel/>; an optional file is
   │                  fetched only when meta.json lists it, and is null otherwise)
   ▼
src/App.tsx           state {status: 'ready', data}  →  <Site>: prepareMapData(data) once (layers.ts), the
   │                  outage lists and rings for "now" (outages.ts), the panels
   │ props
   ▼
src/map/GlobeMap.tsx  buildLayers(mapData, zoomedIn, {particles, rings})   (src/map/layers.ts)
   │ layers prop      (rebuilt every animation frame while something moves: see "The animation loop")
   ▼
<DeckGL views={GlobeView}>  →  deck.gl  →  luma.gl  →  WebGL2  →  the canvas on screen
```

`<base>` is Vite's `base`: `/` locally, `/north-sea-gas-monitor/` once on GitHub Pages (set with `BASE_PATH`).

## What each file does

| File | What it does |
|------|--------------|
| `index.html` | The page shell: one `<div id="root">` and the script tag for `src/main.tsx`. |
| `package.json` | Dependencies (exact versions) and the npm scripts above. `predev`/`prebuild` run `copy-data` first. |
| `package-lock.json` | The exact version of every package, direct and indirect. `npm ci` installs exactly this. |
| `.nvmrc` | The Node major version CI uses (26, the current LTS). |
| `tsconfig.json` | TypeScript settings: `strict`, plus `noUncheckedIndexedAccess` (an array lookup may be `undefined`). |
| `vite.config.ts` | Vite: the React plugin, `base` from `BASE_PATH`, the chunk-size warning limit. |
| `scripts/copy-data.mjs` | Copies `data/public/*.json` and `network.geojson` into `web/public/data/`; fails if one of the six files the site needs is missing (flows, meta, network, nominations, outages, storage). `prices.json`, `event_study.json`, `price_outlook.json` and `simulator_params.json` are optional. |
| `scripts/build-geo.mjs` | One-off: builds the land files in `public/geo/` from Natural Earth downloads. Not part of the build. |
| `scripts/build-borders.mjs` | One-off: builds `public/geo/borders-50m-europe.geojson` the same way, keeping only the borders inside the spotlight. |
| `public/geo/` | The land and border files and `SOURCE.md` (URLs, version, checksums, what was changed and why). |
| `src/main.tsx` | Mounts `<App/>` into the page. |
| `src/App.tsx` | Loads the data once; shows the skeleton, the error panel, the methods page (`#methods`) or `<Site>`: skip button, top bar (key-numbers strip, "Find an asset", view toggle, tour button), `main` (headline and legend, the map, the asset card, the side panel with the section tabs and the open section). `<Site>` holds the page's state (now, the dismissed toggle, the camera target, the view, the tour card, the asset card, the phone sheet's height) and reads the section from the hash (`ui/nav/route.ts`). |
| `src/ui/nav/route.ts` | The hash router (Phase 4.5): `parseHash` and `routeHash` for `#today`, `#storage`, `#price`, `#simulate`, `#about`, `#methods` and `#sim=...`; unknown → Today; the sections the site has; `SECTION_CAMERA`, where the map goes for each. Pure. |
| `src/ui/nav/keys.ts` | The keyboard: the tabs' arrows, Home and End (`nextTabIndex`), the page's 1-5 and "/" (`keyAction`, ignored while typing or with Ctrl, Alt, Cmd), the About "Keyboard" line. Pure. |
| `src/ui/nav/tiles.ts` | The four key-number tiles from the panels' own helpers (nothing new computed): value, unit, second number, one-word status, source and as-of. Pure. |
| `src/ui/nav/KeyNumbers.tsx` | The strip: each tile a button that opens its section; source and as-of as a tooltip on hover and focus, and as the tile's `aria-describedby`. |
| `src/ui/nav/SectionTabs.tsx` | The section tabs (WAI-ARIA tabs pattern) with their icons and the pill; the tour outlines the ones its card points at. |
| `src/ui/nav/AboutSection.tsx` | About: what the site is, the methods link, Sources & credits, Glossary, "Pipeline checked", Keyboard. |
| `src/ui/nav/assets.ts` | "Find an asset": the index (network.geojson's features, schematic links folded into their pipeline, plus simulator assets the map does not draw), the search, the outages on an asset, the capacity line. Pure. |
| `src/ui/nav/AssetSearch.tsx` | The search in the top bar: a button that opens into a box (WAI-ARIA combobox: Up, Down, Enter, Escape). |
| `src/ui/nav/searchState.ts` | When that box opens, closes and lists results, as a reducer. Pure. |
| `src/ui/nav/AssetCard.tsx` | The asset card: name and kind, today's nomination (landing points), capacity or "not modelled", outages in force, "Simulate this". |
| `src/ui/nav/sheet.ts` | The phone's bottom sheet: three heights (as styles.css draws them), the tap cycle and the snap after a drag, the peek height that ends on a clean line (`peekHeight`, from the section's measured blocks), and the map's bottom inset (`mapInsetBottom`: the sheet plus the tab bar). Pure. |
| `src/data/load.ts` | Fetches each file and checks the fields the site reads; lists every problem it finds. Optional datasets (prices, event_study, price_outlook) are fetched only when meta.json lists them, so a missing one is no 404. `loadSimulatorParams()` fetches simulator_params.json (and checks its graph) only when the simulator opens. |
| `src/types/contracts.ts` | TypeScript copies of the pydantic models (FlowsFile, NominationsFile, OutagesFile, StorageFile, PricesFile, EventStudyFile, PriceOutlookFile, SimulatorParamsFile, MetaFile, NetworkFile). Compile-time only. |
| `src/format.ts` | Number and time formats: `67.4` mcm/d, `60.1%`, `680.6 TWh`, `2026-12-08 05:00 UTC`, `2026-12-08 06:00 Oslo`. |
| `src/map/style.ts` | Every colour, width, radius, ring and particle setting, camera position, and `northSeaView()` (fits the view to the map area). |
| `src/map/layers.ts` | Pure functions: data → deck.gl layers. Sorts the network, joins flows, traces coastlines; ring, pulse and particle layers. |
| `src/map/geometry.ts` | Distances in km on the sphere, line parts, point-to-segment distance. Used by anchors and particles. |
| `src/map/anchors.ts` | Where an outage ring sits for each feature id (point, field centroid, line middle, group mean). |
| `src/map/outages.ts` | Which outages are in force now, the panel lists, the 48 h staleness check, and the rings (summed per asset). |
| `src/map/particles.ts` | Which lines get particles, the final-trunk rule, and the timestamps; the per-line offset, the fades at a line's ends, the slow-down on a cut line, and the still chevrons for reduced motion. |
| `src/map/flowLayer.ts` | `FlowLayer`, deck.gl's TripsLayer with a comet for each particle (round head, tapering tail, glow). |
| `src/map/spotlight.ts` | How bright the base map is at a place: distance to an arc along the network, and the ease from light to dark. Pure. |
| `src/map/spotlightExtension.ts` | The same formula as a deck.gl `LayerExtension`, for the ocean, land, coastline and border layers. |
| `src/map/camera.ts` | Camera targets fitted to and centred in the part of the map the panels leave free: `Insets` (right: the side panel on a wide screen, by shifting the camera, refined in a few steps because the globe is curved; bottom: the sheet and tab bar on a phone, by fitting to the strip above them, where GlobeMap draws the globe); the zoom for "fly to an outage"; `FocusTarget` (a position, the North Sea, the landing points, Europe); `projectPoint` for the tests; whether Europe is in view, and the size of the globe on screen (for the rim). |
| `src/map/GlobeMap.tsx` | The deck.gl component: GlobeView, the two fly-tos, zoom switch, animation clock, hover/tap → tooltip; while simulating, the simulation's layers and click-to-pick. |
| `src/map/simOverlay.ts` | The map during a simulation: which lines and points are cut, rerouted, a bottleneck, and each landing point's change (`simRoles`, pure), and their deck.gl layers. |
| `src/sim/flow.ts` | Maximum flow (Edmonds-Karp) with the arcs of a minimum cut: how much gas can go round a cut or out of an uprated field, and what stops more. Pure. |
| `src/sim/network.ts` | The physical side: the default cut, who loses gas (A-split), rerouting round a cut and an uprate's way out, capacities raised to today's nominations (A-conflict), pipes with no published capacity. Pure. |
| `src/sim/storage.ts` | The storage side: the loss through LNG cover and the lag to TWh at 11.111 kWh/Sm³, the path against the baseline, the key dates, the arithmetic line. Pure. |
| `src/sim/price.ts` | The price range β·L + γ·L·G with its band from the covariance, the event study's ranges, the lead sentence; the "Outside the data" words and the closest real outages, shared with the Price section's calculator (`outsideVolume`, `closestOutages`). Pure. |
| `src/sim/scenario.ts` | The scenario (asset, cut or uprate, size, duration, start, LNG, lag, EU only, baseline), the presets, and the `#sim=` URL both ways. Pure. |
| `src/sim/simulate.ts` | One scenario in, everything shown out: the defaults filled in, the three results, the flags and the Simple and Trader sentences. Pure. |
| `src/ui/sim/SimulatorPanel.tsx` | The simulator panel: presets, the asset, the inputs, the result, the flags and the assumptions. |
| `src/ui/sim/ClosestOutages.tsx` | The closest real outages by size and what the price did after each; used by the simulator and the Price section's calculator. |
| `src/ui/sim/AssetPicker.tsx` | The asset search: grouped by kind, accents ignored, arrow keys, unmodelled assets with their reason. |
| `src/ui/sim/SimStorageChart.tsx` | The storage chart with and without the shock, the 5-year band, the shock's days and the key dates. |
| `src/ui/sim/AssumptionList.tsx` | The assumptions list, compact in the panel and in full on the methods page. |
| `src/ui/sim/SimulatorMethods.tsx` | "How the simulator works" on the methods page, generated from simulator_params.json. |
| `src/ui/sim/simState.ts` | The `#sim` hash (is it open, which asset), `writeHash` (push to open and close, replace on each change) and today's nominations for the simulator. |
| `src/ui/Headline.tsx` | "Norway → Europe gas today: 328.9 mcm/d" with its source, gas day and update time; the measured line under it (Trader). |
| `src/ui/headlineText.ts` | The headline's words and its definition, from nominations.json and flows.json. Pure. |
| `src/ui/Legend.tsx` | The legend: four plain lines (bright lines, faint lines, dot size, orange ring). |
| `src/ui/Definition.tsx` | A word with a dotted underline that shows a note on hover, focus and click (the headline's definition, exit notes). |
| `src/ui/Term.tsx` | `<Term id="gas-day">gas day</Term>`: a Definition whose text comes from the glossary, with its source. |
| `src/ui/Glossary.tsx` | The "Glossary" button and dialog listing every term (in About since Phase 4.5). |
| `src/ui/Credits.tsx` | The "Sources & credits" button (in About since Phase 4.5) and dialog: every dataset's name, source link, as-of and credit from meta.json (Sodir's NLOD text, GIE's credit, the Yahoo label), plus Natural Earth. |
| `src/ui/ViewToggle.tsx` | The "Simple / Trader" buttons (`aria-pressed`) with the pill. |
| `src/ui/motion.ts` | The motion durations for React, and `useLeaving`: keep showing something while it animates out. |
| `src/ui/Pill.tsx` | The pill behind the active tab or view: its index and count as CSS variables, nothing measured. |
| `src/ui/Switch.tsx` | An on/off switch: a checkbox with `role="switch"`, drawn by CSS. |
| `src/ui/Rolling.tsx` | A number (or a sentence's numbers) that slides over to its new value; plain text at rest. |
| `src/ui/CopyLink.tsx` | "Copy link" in the simulator, with its confirmation. |
| `src/ui/Skeleton.tsx` | The page's outline while the data loads, built on the real layout's classes. |
| `src/ui/viewMode.ts` | `useViewMode()`: the view, read from and saved to localStorage (`nsgm.view-mode`); Simple when there is nothing to read. |
| `src/ui/storage.ts` | `readKey` / `writeKey`: localStorage with every access in try/catch (private windows and blocked storage throw). |
| `src/ui/tour/tourSteps.ts` | The tour's cards filled from today's data, its step logic and the "seen" flag. Pure. |
| `src/ui/tour/Tour.tsx` | The tour card: Skip, Back, Next / Done, arrow keys and Escape. |
| `src/ui/mapSummary.ts` | What the map shows, as rows and sentences: landing points (nominated today, latest measured) and outages in force. Pure. |
| `src/ui/MapTable.tsx` | The visually hidden map summary (`#map-summary`, the map's `aria-describedby`) and the "View as table" dialog. |
| `src/content/glossary.ts` | The glossary's words: ten terms, their definitions and sources. Text only. |
| `src/content/tour.ts` | The tour's words: titles, sentences with {placeholders}, button labels. Text only. |
| `src/content/countries.ts` | Country names for ISO codes ("GB" → "UK"). |
| `src/ui/panels/Panels.tsx` | The five panels (Norway exports, outages, EU storage, TTF, and "What happens to the price?" when meta.json lists event_study: sliders, the fitted move with its band, the event-time charts) and the "pipeline checked" line. Each panel shows its source and as-of; Simple and Trader differ only here and in the headline. |
| `src/ui/panels/eventStudy.ts` | The event-study panel's maths and words (Phase 3): the fitted move α + βL + γLG and its band from the covariance, the observed-range test, the EUR/MWh illustration, the slider defaults, the lead sentence ("No clear effect" when β's band includes 0), the funnel step names. Pure. |
| `src/ui/outlook/outlook.ts` | The price outlook's words (Phase 4.7): the lead sentence ("80% chance" only while the backtest supports it), the horizon names, the ranges as text. Pure. |
| `src/ui/outlook/OutlookPanel.tsx` | The "Price outlook" block in the Price section: label, lead, fan, ranges, backtest. |
| `src/ui/outlook/OutlookMethods.tsx` | "Price outlook" on the methods page, generated from price_outlook.json. |
| `src/ui/Methods.tsx` | The methods page (`#methods`): how the event study was done, every number from event_study.json; then the outlook's and the simulator's sections. |
| `src/ui/methodsHash.ts` | The methods page's hash, in a module of its own so Panels.tsx and Methods.tsx share it without an import cycle. |
| `src/ui/panels/plain.ts` | The Simple view's lead sentence for each panel. Pure. |
| `src/ui/panels/prices.ts` | The TTF day change (EUR/MWh and %, flagged across a contract roll) and the 90-day window. |
| `src/ui/panels/storage.ts` | The storage sentence ("60.1% full, 19.8 pts below the 5-year average."), `pointsVsAverage` (the one rounding the panel, its Simple sentence and the strip share) and the 12-month window. |
| `src/ui/charts/Charts.tsx` | The SVG charts (sparkline, storage band, the price outlook's fan, the event study's event-time small multiples) with their crosshair. |
| `src/ui/charts/paths.ts` | Chart maths: scales, line paths with gaps for nulls, the band shape, a y domain that always holds 0. |
| `src/ui/clock.ts` | `createClock`: seconds that run only while the tab is visible, from the browser's frame timestamps. No React, so it is tested directly. |
| `src/ui/hooks.ts` | `useAnimationClock`, `useMediaQuery` (phone width, reduced motion), `useNow` (the clock, each minute), `useHash` (the URL's hash: the methods page and the simulator). |
| `src/ui/Tooltip.tsx` | `tooltipContent()` (plain-words text for what is under the mouse) and the floating box. |
| `src/ui/ErrorPanel.tsx` | Lists which file failed and why, instead of a blank globe. |
| `src/styles.css` | The one stylesheet: the palette, the type, spacing, radius and icon scales and the motion tokens (`:root`; Simple's type one step bigger), panel and legend positions, dialogs, the tour card, the phone layout. |
| `src/test/fixtures.ts` | Small hand-made data for the tests, including one outage per in-force rule. |
| `src/test/realData.ts` | Reads the real `data/public/` files for the few tests that must hold on today's data. |
| `src/**/*.test.ts` | The unit tests (below). |

## The URL and the layout (Phase 4.5)

**One hash router.** The hash is the page's only navigation state; `ui/nav/route.ts` reads it and writes it, and
`useHash` (hooks.ts) re-renders on every change:

| Hash | Opens |
|------|-------|
| (none), or anything unknown | Today |
| `#today`, `#storage`, `#price`, `#simulate`, `#about` | that section (`#price` only when prices.json or the event study is listed in meta.json) |
| `#sim`, `#sim=kollsnes&d=3...` | Simulate, with that scenario (Phase 4's links, unchanged) |
| `#methods` | the methods page instead of the map |

Opening a section pushes a history entry (`writeHash(..., 'push')`), so Back and Forward step between sections and a
reload reopens the one shown; a simulator input change replaces the entry, as in Phase 4. Leaving Simulate and
coming back reopens the last scenario. Tests: `ui/nav/nav.test.tsx` (every hash round-trips).

**Layout.** `.site` is a two-row grid: the top bar (strip, search, view, tour), then `main`, where the map fills
everything and the side panel (400 px, `App.tsx` `PANEL_INSET` 432) floats on the right with the tabs on top and
the open section under them; the section scrolls inside itself if it must. Each section's lead sentence, main number
and main chart fit at 1366×768 without scrolling; long parts sit under "More detail" (`Panels.tsx` `MoreDetail`).
Below 768 px the section becomes a bottom sheet (peek, half, full; `ui/nav/sheet.ts`) over the map and the tabs a
bar along the bottom of the screen; the strip scrolls sideways and the legend folds behind "Map key".

**The map follows the section** (`route.ts` `SECTION_CAMERA`): Today → the North Sea, Storage and Price → Europe,
Simulate keeps its own moves, About stays. A cut under reduced motion, as every move (GlobeMap.tsx). The opening
flight goes to the section the page opened on (`App.tsx` `openingTarget`), not always the North Sea.

**The camera on a phone (Phase 4.6).** `App.tsx` measures the map area and, after every change of what the sheet
shows, where the open section's blocks end (`sheet.ts` `peekHeight`; peek is set inline at that height). GlobeMap
gets `insetBottom` = the sheet's height plus the tab bar (`mapInsetBottom`; null at full height, when the map is
covered and the camera stays) and draws the globe only in the strip above it (its GlobeView is that tall; the sheet
and tab bar are opaque), fitting and centring every target in that strip. Not by shifting the camera, as for the
desktop's side panel: a strip that short needs a zoomed-out globe, and the shift tilted Europe to the horizon. One effect handles a new target and a new
inset together, so a section change that also raises the sheet makes one flight; a new inset alone re-centres the
last target in 400 ms. The map element carries `data-camera` (the last target's kind) for the browser tests (`e2e/camera.spec.ts`).

## Motion (Phase 4.8)

What moves and why is in docs/design.md, "Motion". How:

- **Tokens.** Durations and curves are custom properties in `styles.css`; `ui/motion.ts` repeats the durations for the
  few places where React has to wait. A test compares the two, and fails on any duration written out elsewhere.
- **Opening** needs no JavaScript: `@starting-style` gives an element's look in the frame before it appears, and an
  ordinary transition runs from there. `<details>` animate through `::details-content`. Older browsers ignore both and
  simply show the thing.
- **Closing** is harder, because React removes an element at once. `useLeaving(value, ms)` keeps the last value for that
  long and says it is leaving; the component gets a class (and `inert`), CSS fades it, then it goes.
- **Origin.** A box scales from `transform-origin`. Where the trigger can be anywhere (the asset card, a definition),
  a layout effect sets that point from the trigger's place on the page; elsewhere it is a fixed corner in the CSS.
- **The pill** needs no measuring: the items are equally wide, so its place is `translateX(index × 100 %)` of its own
  width.
- **The skeleton** is an overlay over the page, fading out once the content has rendered beneath it. Tests that wait for
  the site look for `role="tabpanel"`, because the skeleton shares the layout's class names.
- **Reduced motion** is the last rule in the stylesheet (`transition: none !important` on everything) plus
  `prefersReducedMotion()` for what React times.

## Changing the words

The tour and the glossary are text files: change the words there and nothing else needs to change. Then run
`npm run typecheck && npm run test` (they catch the mistakes below) and look at the page with `npm run dev`.

**Tour** (`src/content/tour.ts`, `TOUR_TEXT`): one entry per card (`network`, `landing`, `outage` and `noOutage`,
`traders`), each a `title` and a `body` list (one paragraph per string), plus the button labels and "Step {step} of
{count}". A card with a claim from outside the site's data has `sources` (label and URL each), shown as a "Source"
line of links under its text (card 1 since Phase 3a).
- Words in `{braces}` are filled from today's data. The comment above each card lists the ones it can use (e.g.
  `{today}`, `{byCountry}`, `{volume}`). A placeholder that is not on the list would show as written, and
  `tourSteps.test.ts` fails ("has four cards, every placeholder filled").
- To add a placeholder, give it a value in `buildTourSteps` (`src/ui/tour/tourSteps.ts`): that is a code change.
- Keep the claims to what the site's data shows or a cited source. No forecasts (the last card says so).
- Adding or removing a card is a code change too: `buildTourSteps` and its test.

**Glossary** (`src/content/glossary.ts`, `GLOSSARY`): one entry per term.
- `term` is how the Glossary dialog lists it; `aliases` are other spellings, for `glossaryLookup`; `definition`
  is one to three short sentences (the test wants 20 to 400 characters); `source` names the regulation or operator
  when the definition is theirs, and is shown under it.
- The key (`'gas-day'`, `ttf`, ...) is what the page uses: `<Term id="gas-day">gas day</Term>`. Renaming a key
  breaks the build until every `<Term id>` using it is changed, which is the point. A new entry shows in the
  Glossary dialog at once; to underline it in a panel, wrap the word in `<Term>` there.
- `glossary.test.ts` checks that the ten promised terms exist, that no alias belongs to two terms, and that the gas
  day and outage messages cite their regulations.

**Other words.** The Simple view's panel sentences are in `src/ui/panels/plain.ts`, the headline's in
`src/ui/headlineText.ts`, the legend's in `src/ui/Legend.tsx`; those are code with tests (`plain.test.ts`,
`headlineText.test.ts`), so a change there may need the test's expected sentence changed with it.

## Why deck.gl's GlobeView and not MapLibre (the 2.2 spike)

In words for an interview:

> I built both options as throwaway pages and screenshotted them. The current MapLibre (6.21) breaks deck.gl's
> overlay: it reads an internal MapLibre object that MapLibre 6 removed, so nothing draws. On MapLibre 5 the
> pipelines sank into the globe surface at the North Sea zoom unless I switched off depth testing, which would let
> the far side of the globe show through. deck.gl's own GlobeView drew everything correctly with no workaround and
> half the JavaScript; its API is marked experimental, so I pinned the exact version.

Evidence, versions and quoted source lines: `docs/design.md`, "Technical spike".

## How React re-renders here

A React component is a function from props and state to what should be on screen. React calls it again (a
"re-render") when its state changes or its parent re-renders with new props. Everything else stays put.

The state that exists:

| Where | State | Changes when | Effect |
|-------|-------|--------------|--------|
| `App` | `state`: loading / error / ready | once, when `loadSiteData()` finishes (or fails) | swaps "Loading" for the site or the error panel |
| `Site` | `now` (`useNow`) | every minute | which outages are "in force now"; the rings and lists are recomputed |
| `Site` | `showDismissed` | the "Show dismissed" checkbox | dismissed rings and rows appear, dimmed |
| `Site` | `focus` | a click on an outage row; a tour card | GlobeMap flies to that asset (or the tour card's view) |
| `Site` | `mode` (`useViewMode`) | the Simple / Trader buttons | the headline and panels re-render in that view; saved to localStorage |
| `Site` | `tourStep` | first visit (after the opening flight; not over a `#sim` link), "Take the tour", Next / Back / Skip | the tour card shows that step and the camera moves to it |
| `App` / `Site` | `hash` (`useHash`) | "Simulate an outage", any input in the simulator, "Back to live", the Back button | `#sim…`: the simulator panel replaces the outage panel, its layers go on the map; the scenario is decoded from the hash and simulated (memoised on the hash) |
| `Site` | `simLoad` | the first time the simulator opens | simulator_params.json is fetched once; loading and error are shown in the panel |
| `Site` | `pickProblem` | a click on the map on something the simulator cannot model | the panel says why |
| `Definition` | `open` | hover, focus, click, Escape | its note shows or hides |
| `Site` | `smallScreen`, `reducedMotion` (`useMediaQuery`) | the window crosses 768 px; the OS motion setting changes | phone layout, no particles; no animation at all |
| `GlobeMap` | `initialViewState` | 0.5 s after the globe appears; on each `focus` | deck.gl starts a fly-to (or jumps, under reduced motion) |
| `GlobeMap` | `zoomedIn` | when the zoom crosses 3.2 (either way) | labels on/off, dot size, particles on/off |
| `GlobeMap` | `hover` | when the mouse moves over the map (or a tap, on a phone) | the tooltip moves or changes |
| `GlobeMap` | `seconds` (`useAnimationClock`) | every screen refresh, while particles or a pulse are shown | particles move, rings pulse |

What does NOT re-render React: dragging and zooming the globe, and every frame of a fly-to. deck.gl owns the camera
after `initialViewState` and redraws the canvas itself. `onViewStateChange` runs on every camera move, but it only
calls `setZoomedIn(true/false)`, and React skips the re-render when the new value equals the old one.

What DOES re-render on every frame: `GlobeMap`, while the animation clock runs. That is on purpose and cheap; see the
next section.

`useMemo` keeps work from repeating: `prepareMapData(data)` (sorting 86 features, tracing thousands of coastline
paths, anchors, planning the particle trips) runs once per data load, in `Site`. The outage lists and rings only
when `now`, the data or the toggle change.

`useEffect` runs code after a render: in `App` the fetch (once, `[]`); in `GlobeMap` the first fly-to (once) and the
fly-to on `focus`; in the hooks, the animation frames, the media-query listeners and the minute timer. Each returns a
cleanup function. In development, React's StrictMode mounts each component twice on purpose to catch missing
cleanups; the cleanups make that harmless (the first timer is cancelled, the first fetch result is ignored).

## The animation loop

Two things move: the flow particles and the pulse around each outage ring. Both are driven by one number, `seconds`,
from `useAnimationClock` (`src/ui/hooks.ts`, on top of `createClock` in `src/ui/clock.ts`):

1. `requestAnimationFrame(tick)` asks the browser to call `tick` before the next screen refresh (60 times a second
   on most screens). `tick` adds the time since the last frame to a running total (`useRef`, so it survives
   re-renders), calls `setSeconds(total)`, and asks for the next frame.
2. `setSeconds` re-renders `GlobeMap`. Its `useMemo` rebuilds the layer list with the new `seconds`: each particle
   layer gets `currentTime = loopTime(set, seconds)`, the pulse layer gets `radiusScale` and `opacity` from
   `phase = (seconds / 2.8) % 1`.
3. deck.gl compares each new layer with the old one of the same `id`. The `data` arrays are the same objects as last
   frame (made once in `prepareMapData`), so nothing is re-uploaded to the GPU: only those few numbers change, as
   shader uniforms. The GPU redraws.

When it stops:
- **Tab hidden.** A `visibilitychange` listener cancels the next frame when `document.hidden` turns true, and asks
  for one again when the tab is back. A gap between frames is counted as at most 0.1 s, so nothing jumps on return.
- **Nothing to animate.** The clock runs only if particles are shown (wide screen, zoomed in past 3.2, no reduced
  motion) or at least one in-force ring is pulsing (no reduced motion).
- **Reduced motion** (`prefers-reduced-motion: reduce`): no clock at all, so no particles and no pulse; the rings
  and the chevrons that replace the particles are drawn still, and the map opens straight on the North Sea.

## How the outage rings are built

`src/map/outages.ts` and `src/map/anchors.ts`, run in `Site` whenever `now` or the toggle changes:

1. **In force now**: `status === 'Active'` and `start <= now < end` (`now` = the reader's clock). An outage starting
   this very millisecond is in force; one ending this millisecond is not. Dismissed ones (withdrawn by the operator)
   are only shown with the toggle, and only if their window covers now; Inactive ones never.
2. **Where**: each outage has a `topology_id` (a `network.geojson` feature id). `anchorsById` gives every feature a
   point: a point is itself; a field the centroid of its largest polygon; a pipeline the vertex nearest the middle
   of its longest part; a group (e.g. "Sleipner") the mean of its members' anchors.
3. **One ring per asset**: outages at the same `topology_id` are summed (`totalMcmd`). A ring is bright orange if
   any of them is unplanned, dim amber otherwise; dismissed ones form their own faint ring.
4. **Size**: radius = 3 px × √(total mcm/d), at least 5 px, so the ring's area is proportional to the volume (like
   the landing-point dots).
5. **Drawn** by two ScatterplotLayers in `layers.ts`: `outage-rings` (outline plus a faint fill, so the whole disc is
   hoverable) and `outage-pulse` (the same rings, growing to 1.8× and fading every 2.8 s).

If an outage's `topology_id` has no anchor (it never should: a test checks every id in the real outages.json),
`buildRings` lists it in `unplaced` and the panel says so, instead of dropping it silently.

## How the particles are built

`src/map/particles.ts`, run once per data load (`prepareMapData`). The rules and why are in docs/design.md,
"What the flow data can and cannot say"; here is how the code does it.

1. **Eligible lines**: pipelines and links with `direction: "downstream"` (their coordinates run with the gas).
   `unknown` lines (tampen-link, gjoea-gassror today) get none.
2. **Final trunks**: for each landing point, the lines whose last vertex is within 1 km of it, counting a link as its
   pipeline (`part_of`). Exactly one → that line is the point's final trunk (Dornum, Zeebrugge, Dunkerque, Easington,
   Nybro). Two or more (Emden, St Fergus) → none.
3. **Where the trunk's flow starts**: walk the trunk upstream through its own parts, then look for other lines'
   ends within 1 km of it. The most downstream one starts the flow-scaled stretch, except at the trunk's head and at
   pass-throughs (a point where one line ends and another starts: a route crossing or continuing past the trunk).
   Today that cuts Europipe II at the Nybro tee: 262.7 km into Dornum. The other four trunks are scaled along their
   whole length.
4. **Trip sets**: the uniform set (all other downstream paths, 120 km apart) and one set per trunk with a flow
   (spacing = 120 km × 50 / flow, so density ∝ flow; at least 30 km). Today: 174 trips in total (cap 600).
5. **Timestamps**: each path is repeated K + 1 times, copy k shifted by k × spacing; a timestamp is a distance in km.
   `loopTime` turns `seconds` into `currentTime`, the same 42 km/s on every layer, wrapping every `spacing` km with
   no jump. The comment above `tripSet` in particles.ts has the formula.
   Phase 4.8 shifts each line by its own fixed offset (`pathPhase`, a hash of the line's id); the spacing inside a
   line is untouched.
6. **Fades**: `fadeEnds` adds vertices 45 km from each end of a line and gives every vertex an opacity, 0 at the ends.
   A copy therefore starts and finishes invisible, so the loop has no seam.
7. **Drawn** by one `FlowLayer` per set (`src/map/flowLayer.ts`), a subclass of deck.gl's `TripsLayer`
   (`@deck.gl/geo-layers`). The parent draws a path only around `currentTime`; ours changes the shader so the front is
   round and the 70 km tail tapers and fades, with a wide faint glow on trunks (additive blending).

Two things about deck.gl worth knowing here:
- On the globe, `PathLayer` cuts every path where it crosses a 10° grid line and inserts vertices there. It does not
  know about our timestamps, so past the cut each vertex got its neighbour's time (this was so until 4.8). Passing
  flat coordinate arrays with `_pathType: 'open'` turns the cutting off; the paths are short enough to need none.
- WebGL allows 16 vertex attributes and this layer was at the limit, so time and opacity travel as one pair.

**In a simulation** `splitTripSets` takes the cut lines' trips out of the running sets. They are drawn for 0.6 s more
with `cutMotion` (slower, then gone); then `reroutePass` (`simOverlay.ts`) brightens the rerouted lines once.

Particles are off on phones (`< 768 px`) and only drawn when zoomed in past 3.2. Under reduced motion the same lines
get still chevrons (`buildChevrons`, drawn as short paths), 120 km apart on trunks and 300 km on feeders.

## The spotlight (Phase 4.8)

`SpotlightExtension` (`src/map/spotlightExtension.ts`) is a deck.gl `LayerExtension`: a few lines of GLSL added to an
existing layer's shaders. On the globe deck.gl works with positions on a sphere, so the direction of a pixel from the
globe's centre is just its position normalised. The vertex shader passes it on, and the fragment shader measures the
angle to the arc in `spotlight.ts` and multiplies the colour by the brightness. Being per pixel, it is smooth even on
the ocean's huge polygons. The shader reads its numbers from `SPOTLIGHT`, the same object the tests use.

## How deck.gl layers work

A layer is a description: data plus instructions. deck.gl turns it into GPU buffers and draws it.

- **Data in.** `data` is an array (or a GeoJSON FeatureCollection). One element = one thing drawn.
- **Accessors.** Props named `get...` are functions deck.gl calls once per element to fill a GPU buffer:
  `getLineColor`, `getRadius`, `getPosition`. A constant works too (`getFillColor: COLORS.land`).
- **When it recomputes.** deck.gl matches layers between renders by `id`. It re-runs the accessors only if `data` is
  a different object, or if a value listed in `updateTriggers` changed. It does not look inside your functions.
- **Picking.** With `pickable: true`, deck.gl also draws each object in a hidden buffer, in a colour that encodes
  its index. On mouse move it reads the pixel under the cursor and hands `onHover` a `PickingInfo`:
  `{object, layer, x, y}`. `autoHighlight` lightens the hovered object.

A concrete example, the pipeline layer in `src/map/layers.ts`:

```ts
new GeoJsonLayer<NetworkFeatureProperties, DashProps>({
  id: 'pipelines',
  data: pipelines,                                        // the pipeline features from network.geojson
  getLineColor: (f) => pipelineColor(f.properties),       // per feature: dimmer if gassled === false
  lineWidthUnits: 'pixels',
  getLineWidth: WIDTHS.pipeline,                          // constant: 1.4 px
  extensions: [new PathStyleExtension({dash: true})],     // adds the getDashArray prop
  getDashArray: (f) => pipelineDash(f.properties),        // [6, 4] if schematic, [0, 0] (solid) if not
  pickable: true,                                         // hover → tooltip
  autoHighlight: true,
});
```

`pipelineColor(f.properties)` runs once per pipeline when the layer is first built, and never again, because
`pipelines` is the same array on every rebuild (`prepareMapData` made it once). That is also why there are no
`updateTriggers`: every accessor reads only its own element and constants. The rings follow the same rule: when
they change (a new minute, the dismissed toggle), `buildRings` returns a NEW array, so deck.gl re-runs their
accessors anyway. `updateTriggers` would be needed only if an accessor read something outside its element, e.g.
`getLineColor` depending on a selected outage: deck.gl would not notice the selection changing unless the layer said
`updateTriggers: {getLineColor: selectedOutageId}`.

On the globe, positions are `[longitude, latitude]` as in the GeoJSON; `GlobeView` projects them onto a sphere and
splits polygons along a 10° grid so they curve with it (the faint seams noted in docs/design.md come from that).

## What is drawn, bottom to top

`buildLayers` in `layers.ts`: ocean sphere → land (1:50m world, 1:10m North Sea) → borders → coastline → country names
(from zoom 3.2) → fields (faint;
"Shut down" dimmer) → pipelines (dimmer outside Gassled, dashed where schematic) → flow particles (one FlowLayer
per trip set) → plants and hubs (small grey dots) → landing points (dot area ∝ flow; grey with "no data" if null) →
outage rings and their pulse → landing-point labels (from zoom 3.2). Flow numbers are shown only at landing points,
where ENTSOG measures them; see docs/design.md, "What the flow data can and cannot say".

## Browser tests (`npm run e2e`, Phase 4.6)

`web/e2e/` is a Playwright suite (`@playwright/test`, Chromium only, `web/playwright.config.ts`) that runs against
the production build: `npm run e2e` builds, Playwright starts `vite preview` on port 4180 and runs two projects,
`desktop` (1366×768) and `phone` (390×844, touch). It replaces the Phase 4.5 scratch scripts:

| File | Checks |
|------|--------|
| `fixtures.ts` | Shared set-up: tour seen and Simple view unless a test says otherwise, reduced motion, and no page or console error by the end of any test (luma.gl's software-GL notes aside). `open` (a fresh load), `go` (another hash in the same page), `shot` (a screenshot to `e2e/output/screenshots/`). |
| `fold.spec.ts` | Desktop: each section's lead, main number and main chart above the fold at 1366×768, unscrolled, in both views; the price outlook's lead, range and fan too. |
| `price.spec.ts` | Both: the outlook's label, lead, two ranges and fan, in Simple and Trader; the calculator with no number or band outside the data (size, storage gap) and a band inside; the outlook's tables on the methods page. |
| `nav.spec.ts` | Desktop: tiles, number keys, the tab keys, Back / Forward / reload, typing in a field, the simulator keeping its scenario, `#methods` and `#sim=` links, a dialog keeping the keys, a tile's as-of, the skip link. |
| `phone.spec.ts` | Phone: peek shows the lead and cuts no block in two (Today, Storage, Simulate), screenshots at peek and half; a tap cycles the heights, a drag snaps, a new section raises the sheet and moves the map; the simulation banner clear of the headline, map key, top bar and sheet at three widths; "View as table" clear of the sheet at peek and half, hidden at full. |
| `camera.spec.ts` | Desktop: `#storage` and `#price` open on Europe and `#today` on the North Sea, with no other camera target on the way (the map's `data-camera`), with and without reduced motion. |
| `map.spec.ts` | Desktop: "Back to Europe" appears when the globe is turned away, works from the keyboard, and goes once home. |
| `motion.spec.ts` | With motion on: layout shift under 0.1 on load (both), the pill following the arrow keys, the search opening and closing, "Copy link" (desktop). With reduced motion: nothing animates (both). |
| `asset-card.spec.ts` | Both: "/" and the search, the card, a schematic link leading to its pipeline, "Simulate this". |
| `simulator.spec.ts` | Every preset renders a sentence and its link (desktop); Kollsnes 3 days shows "Outside the data" and no number or band, Nyhamna 2 weeks a band, both the closest real outages (both projects); a `#sim=` link round-trips through the inputs and a reload (desktop). |
| `tour.spec.ts` | Both: four cards on a first visit, each pointing at its tile and tab; Done clears the highlights and returns focus. |

**Speed.** A fresh page compiles the globe's shaders in software (SwiftShader: no GPU on CI) before its first
frames, about 10 s on a laptop, so the tests load as few pages as they can and move between sections by the hash.
Chromium needs `--enable-unsafe-swiftshader` for WebGL without a GPU; `--use-angle=swiftshader` is left out on
purpose: with it every frame took about 2.4 s instead of 35 ms, and every click waits for frames. Too many browsers at
once starve each other: if tests time out on a laptop, run fewer (`npm run e2e -- --workers=4`; the whole suite
then took 7 min on the laptop).

**Output.** Screenshots, traces of failed tests and the test results go to `web/e2e/output/` (gitignored). In CI
(`ci.yml`, job `e2e`, on pushes and pull requests that touch `web/`) they are uploaded as an artifact only when a
test fails. CI splits the suite into two shards (two jobs side by side, 2 workers each), and the phone project runs
at device scale 1: the globe is drawn in software, and one job with every test took 6.8 min (4 workers in one job
were slower still). The browser is cached by `package-lock.json`'s hash; `@playwright/test` is pinned (1.65.2), so a new
version means a new cache.

## Tests (`npm run test`)

Mostly on fixtures (`src/test/fixtures.ts`). A few tests read the real `data/public/` files (`src/test/realData.ts`),
because the rule they check must hold for today's data: every outage has an anchor, and the final trunks are the
five named in docs/design.md.

- `src/data/load.test.ts`: the shape checks accept good files, name a missing field, accept a null flow and a null
  history total, reject a wrong type, a non-object, an unknown feature type or direction, a malformed geometry, a
  missing Sodir or GIE credit, a bad outage status, an empty storage series, bad cut lines, and cap the problems;
  event_study.json is fetched only when listed, its meta entry needs a credit, and a broken file is named.
- `src/map/anchors.test.ts`: point, polygon centroid, largest part of a multipolygon, line middle vertex, group mean
  (groups of groups, unknown members, a group containing itself); every topology_id in the real outages.json.
- `src/map/outages.test.ts`: in force at the start, not at the end (to the millisecond); Dismissed and Inactive never
  in force; unplanned first, then by volume; the 7-day window; the 48 h staleness; rings summed per asset, on groups,
  dismissed apart; unplaced ids reported; ring area ∝ volume (two outages of 8 = one of 16); the floor.
- `src/map/particles.test.ts`: only `downstream` lines; the single-trunk rule (not at two lines, not at an unknown
  line); the cut at the last branch, past pass-throughs and the head; density ∝ flow; no particles at zero flow; the
  cap; same speed everywhere; even spacing and a seamless loop; the five real trunks and Dornum's start at the tee.
- `src/map/layers.test.ts`: features go to the right layer and groups to none; layer order, with particles and
  rings; the same data arrays on every rebuild and every frame; labels hidden and dots halved on the whole globe;
  dashing; `gassled: false` dimmer; schematic dashed; shut-down fields dimmer; ring colours; the pulse changes only
  layer-wide numbers; dot radius grows with √flow; flows join by id; coastlines skip cut edges.
- `src/ui/charts/paths.test.ts`: a null is a gap in the sparkline, never zero; a lone value is a dot; the band; scales;
  the event-time y domain holds 0 on whole steps.
- `src/ui/panels/eventStudy.test.ts`: the fitted move and its band against a hand calculation; each slider outside
  its range on its own; EUR/MWh; the published event_study.json passes the load check, its lead says "No clear
  effect" exactly when β is not significant and never "will", the sliders start at the median outage and today's gap,
  or at the closest observed gap with the clamp note when today's is outside the data (Phase 4a: below, above, inside,
  never rounded out of the range), the calculator's β and γ are the main estimate's.
- `src/ui/panels/eventStudyPanel.test.tsx`: the panel and the methods page rendered to HTML (react-dom/server):
  "Historically, on average", a band, GIE's credit, no "will", no number or band exactly when an input is outside the
  data, the closest real outages, the clamp note and "Use today's gap anyway" when today's gap was moved, the three windows in Trader, every robustness and post-hoc row, the frozen rules and the findings lines on the
  methods page.
- `src/ui/outlook/outlook.test.tsx`: "80% chance" only when the backtest passes; no range on the last trading day; the
  label, ranges, credits and no "will" in both views; no line in the fan; every row of the methods tables, with the
  year columns aligned.
- `src/ui/panels/storage.test.ts`: the storage sentence (below, above, level, no average); the 12-month window.
- `src/sim/flow.test.ts`: a textbook maximum flow and its minimum cut; conservation at inner nodes; Infinity as no
  limit behind a finite source; an unreachable sink.
- `src/sim/network.test.ts`: on a five-node network checked by hand (`src/test/simFixture.ts`): the A-split order,
  nobody losing more than it receives, rerouting up to the spare capacity and the bottleneck, a landing-point cut, no
  rerouting for a field or plant, a capacity raised to the nominations, an uprate's bottleneck and unknown pipes. On
  every modelled asset of the real network, cut and uprated: mass balance, no capacity exceeded (edges and nodes),
  every unknown capacity used is flagged.
- `src/sim/storage.test.ts`: the TWh arithmetic, one day's loss per shock day, the lag and a later start, LNG cover,
  an uprate adding gas, the spread shifted with it, the key dates, a shock past the end of the path, never below empty.
- `src/sim/price.test.ts`: the event study's numbers; β·L + γ·L·G and its band against a hand calculation; "no clear
  reaction" vs "moved about"; volume and duration outside the data flagged; the gap clamp and its note; the
  Price section's calculator uses the same words and outage.
- `src/sim/scenario.test.ts`: the `#sim=` URL round-trips every preset and every setting; defaults left out; unknown
  and unmodelled assets refused; values pulled into range; the presets' capacities are capacities.csv's.
- `src/sim/simulate.test.ts`: EU-only counting, the flags, an unmodelled asset refused with its reason, a start date
  moved into the path; every preset runs; which presets are extrapolations; never "will", for any asset.
- `src/ui/sim/sim.test.tsx`: the hash helpers and `writeHash` (push, replace, the event); today's nominations; the
  asset search; the map roles (cut, rerouted, bottleneck, changes; an uprate); the panel rendered to HTML for every
  preset in both views (sentence, table, storage, price or its absence, the extrapolation grey, every assumption id,
  GIE's credit, no "will"); loading and error; the working "Simulate an outage" button; the legend's simulation key.
- `src/ui/Tooltip.test.ts`: the plain-words text for pipelines (trunk and unknown-direction lines included), fields,
  landing points and rings (UTC and Oslo times, last update, UMM id, "Dismissed").
- `src/map/style.test.ts`: the North Sea view zooms out for smaller map areas, and keeps its zoom beside the panels.
- `src/ui/headlineText.test.ts`: the headline leads with Gassco's NCS sum, its gas day and the Oslo update time
  (summer time too); the measured line; the definition gives the like-for-like six-point figure.
- `src/ui/panels/panels.test.ts`: the outage freshness line (no warning while checks are recent; a warning after
  7 h or with no record); the per-exit table; the Sources & credits lines.
- `src/ui/panels/prices.test.ts`: the TTF day change in EUR/MWh and %, the roll-day flag, the sign, the 90-day window.
- `src/ui/panels/plain.test.ts`: the Simple view's sentences (Norway; no, one or several outages; storage below,
  above, level, no average; the price, without a % change across a roll).
- `src/ui/viewMode.test.ts`: Simple on a first visit; the choice remembered; an unknown value; no storage at all, a
  store that throws on read and write, no `window`: Simple, and no error.
- `src/ui/tour/tourSteps.test.ts`: four cards with every placeholder filled; each card's numbers and camera; card 3
  with nothing in force, and skipping an outage the map cannot place; card 4 without prices; Next, Back and the
  ends; auto-start on a first visit only, and every visit when storage throws.
- `src/content/glossary.test.ts`: the ten terms; lookup by id, term or alias in any case; unknown words; length and
  unique aliases; the gas-day and REMIT sources.
- `src/ui/mapSummary.test.ts`: every landing point, largest nomination first, with country and measured flow; the
  outages in force in the panel's order with their type in words; the screen-reader sentences; "none in force".

## How to debug

1. `npm run dev`, open http://localhost:5173, then the browser's DevTools (F12).
2. **Console tab:** errors from React, deck.gl or the loader. deck.gl prefixes its messages with "deck".
3. **Network tab:** filter by "data" or "geo". Each file should be status 200 with a JSON body. A 404, or an HTML
   body for a `.json` URL, means the file is not where the site looks.
4. **The error panel** names the file and the problem, e.g. `data/flows.json: points[0].flow_mcmd: missing`. It
   appears when a file is missing or its shape is wrong (load.ts), or when deck.gl cannot draw (`map (WebGL)`).

The three most likely failures:

| Symptom | Likely cause | Check |
|---------|--------------|-------|
| Error panel: `HTTP 404` or `is not valid JSON` for `data/...` | `web/public/data/` is missing or stale: Vite was started with `npx vite` instead of `npm run dev`, or a file is missing in `data/public/` | Run `npm run dev` (it runs copy-data first and prints the files it copied). Deployed: is `BASE_PATH` right? The Network tab shows the URL requested. |
| Error panel: `points[0].something: missing` (or another field) | The pipeline changed a JSON contract and the site was not updated | Compare `pipeline/models.py` with `src/types/contracts.ts` and the checks in `src/data/load.ts`; change them together (CLAUDE.md). |
| Error panel `map (WebGL)`, or a black page with a WebGL error in the console | The browser has no WebGL2: hardware acceleration is off, or the GPU driver is blocklisted | In Chrome open `chrome://gpu` ("WebGL2: Hardware accelerated"); turn on "Use graphics acceleration" in settings; try another browser. |

If a layer is missing but there is no error: check its `data` in a test (`layers.test.ts` builds every layer from
fixtures), and that it is in `buildLayers`' list.

**Rings and particles.**

| Symptom | Likely cause | Check |
|---------|--------------|-------|
| No rings, but the panel lists outages in force | The rings layer got an empty list, or the outages have no anchor | The panel shows "Not on the map (no place for): ..." if an id has no anchor; `npm run test` runs the real-file anchor test. |
| The panel says "None in force" but you expected some | "Now" is your computer's clock; or the outage is Dismissed/Inactive | The time next to "In force now"; the outage's `status`, `start`, `end` in `data/public/outages.json`. |
| A ring in the wrong place | The anchor rule for that geometry (a field's largest polygon, a line's middle vertex) | `anchorsById(network).get('<id>')` in a test, or read the feature in `network.geojson`. |
| No particles | Phone width, reduced motion, or zoomed out past 3.2 (all on purpose) | Zoom in; in DevTools → Rendering, set "prefers-reduced-motion" to "no-preference". |
| Particles on a line where you expect none (or none where you expect them) | The line's `direction` in `network.geojson` | `downstream` gets particles, `unknown` none; the pipeline sets it (`pipeline/transform/topology.py`). |
| Particles do not move, or jump | The animation clock is stopped (hidden tab) or `currentTime` is wrong | The pipeline tooltip says which stretch is a final trunk; the timing tests in `particles.test.ts`. |
| The page is slow | Software WebGL (no GPU): every animated frame redraws the whole globe | `chrome://gpu`. With hardware WebGL the page runs at 60 frames a second; with SwiftShader, about 1. |

To see the particle plan for the live data, run a test that prints `planParticles(realNetwork(), realFlows())`
(`src/test/realData.ts` reads the files).

## Dependencies

Runtime (shipped to the browser):

| Package | Why |
|---------|-----|
| `react`, `react-dom` | Components and rendering them into the page. |
| `@deck.gl/core` | The deck.gl engine: views (`_GlobeView`), camera transitions (`FlyToInterpolator`), picking. |
| `@deck.gl/layers` | The layer types used: `GeoJsonLayer`, `PathLayer`, `ScatterplotLayer`, `SolidPolygonLayer`, `TextLayer`. |
| `@deck.gl/extensions` | `PathStyleExtension`, for the dashed schematic lines. |
| `@deck.gl/react` | The `<DeckGL>` React component, so deck.gl is driven by props like any component. |
| `@deck.gl/geo-layers` | `TripsLayer`, the base of our `FlowLayer` for the particles. Only that layer is used; the rest of the package is tree-shaken away (+1 kB gzip). |

npm also installs what these need, e.g. `@luma.gl/*` (deck.gl's WebGL layer), `@loaders.gl/*`, and
`@deck.gl/widgets` (a peer of `@deck.gl/react`, unused here), and `@deck.gl/mesh-layers`, `h3-js` and more
`@loaders.gl/*` packages (needed by `@deck.gl/geo-layers`, unused here, not in the bundle). All are locked in
`package-lock.json`. The charts are plain SVG written by hand: no chart library (docs/design.md, "Panels").

Development only (not in the built site):

| Package | Why |
|---------|-----|
| `vite` | Dev server with instant reload, and the production bundler. |
| `@vitejs/plugin-react` | Lets Vite compile JSX and hot-reload React components. |
| `typescript` | `tsc --noEmit` for `npm run typecheck`. Version 7, the native compiler. |
| `@types/react`, `@types/react-dom` | Type definitions for React, which ships plain JavaScript. |
| `vitest` | Test runner; uses the same Vite config, so tests import code exactly as the site does. |

No UI framework, state library or CSS framework.

## Bundle size

`npm run build` (Phase 4.8): JavaScript 1,399 kB raw, 402.5 kB gzip (395.98 kB main chunk + 6.55 kB WebGL chunk);
CSS 37.2 kB (7.8 kB gzip). Before Phase 4.8: 396.9 kB gzip (390.37 + 6.55). The map cost 3.3 kB gzip, the motion
system and its components 2.3 kB, and the borders file 56 kB raw. The limit is 600 kB gzip.

`npm run build` (Phase 4.7): JavaScript 1,381 kB raw, 396.9 kB gzip (390.34 kB main chunk + 6.55 kB WebGL chunk);
CSS 29.0 kB (6.5 kB gzip). Before Phase 4.7: 393.4 kB gzip (386.83 + 6.55). The outlook block,
its fan, its methods section and the load check cost 3.5 kB gzip. The limit is 600 kB gzip.

`npm run build` (Phase 4.5): JavaScript 1,359 kB raw, 390.5 kB gzip (384.0 kB main chunk + 6.5 kB WebGL chunk);
CSS 28.1 kB (6.3 kB gzip). Before Phase 4.5: 385.5 kB gzip (378.95 + 6.55). The tabs, strip, router, search and
sheet cost 5 kB gzip. The limit is 600 kB gzip.

`npm run build` (Phase 3): JavaScript 1,291 kB raw, 369 kB gzip (362.6 kB main chunk + 6.6 kB WebGL chunk); CSS
17.2 kB (4.2 kB gzip). Phase 3 added 8 kB gzip over 2.5 (the event-study panel, its charts and the methods page,
all hand-written; no chart library). The limit is 600 kB gzip.

`npm run build` (Phase 2.5): JavaScript 1,261 kB raw, 361 kB gzip (354.2 kB main chunk + 6.6 kB WebGL chunk); CSS
13.4 kB (3.5 kB gzip). 2.5 added 9 kB gzip over 2.3: the nominations and price panels, Sources & credits, the
view toggle, the tour, the glossary and the map table. The limit is still 600 kB gzip.

Earlier:

`npm run build` (Phase 2.3): JavaScript 1,231 kB raw, 352 kB gzip (345.4 kB main chunk + 6.6 kB WebGL chunk),
almost all of it deck.gl and luma.gl; the limit is 600 kB gzip. Phase 2.2 was 336 kB: 2.3 added the panels, charts,
rings and TripsLayer for 16 kB gzip. CSS 7.4 kB (2.3 kB gzip). The land files add 1.59 MB raw (`public/geo/`,
fetched once at load); the data files about 0.6 MB.
