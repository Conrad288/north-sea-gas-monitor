# The site (`web/`): how it works

A React + TypeScript page that draws the Norwegian gas network on a 3D globe with deck.gl, and shows the latest
measured flow at each landing point. It reads only static files: the pipeline's JSON (copied in at build time) and a
Natural Earth land layer committed in `web/public/geo/`. No API is called from the browser.

Phase 2.2 scope: the globe, the network, flows at landing points, a headline, tooltips, credits. Not yet: flow
particles, outage rings, panels (2.3), deployment (2.4).

## Run it

From `web/` (Node LTS; the version CI uses is in `web/.nvmrc`):

```
npm ci              # install the exact versions in package-lock.json
npm run dev         # copies data/public/ into web/public/data/, then serves http://localhost:5173
npm run typecheck   # tsc --noEmit: type errors, no output files
npm run test        # vitest: the unit tests in src/**/*.test.ts
npm run build       # copies the data, then writes the production site to web/dist/
npm run preview     # serves web/dist/ at http://localhost:4173
```

## Data flow

```
pipeline/ (Python, GitHub Actions)
   │ writes, validated by pydantic (pipeline/models.py)
   ▼
data/public/flows.json, meta.json, network.geojson, ...      committed: the source of truth
   │ npm run dev | build  →  "predev" / "prebuild"  →  scripts/copy-data.mjs
   ▼
web/public/data/*.json                                        gitignored build copy
web/public/geo/land-*.geojson                                 Natural Earth, committed (geo/SOURCE.md)
   │ served by Vite at <base>data/... and <base>geo/...
   ▼
src/data/load.ts      fetch every file → check its shape → SiteData
   │                  (a missing or malformed file → DataLoadError → <ErrorPanel/>)
   ▼
src/App.tsx           state {status: 'ready', data}
   │ props
   ▼
src/map/GlobeMap.tsx  prepareMapData(data) once → buildLayers(mapData, zoomedIn)   (src/map/layers.ts)
   │ layers prop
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
| `scripts/copy-data.mjs` | Copies `data/public/*.json` and `network.geojson` into `web/public/data/`; fails if a needed file is missing. |
| `scripts/build-geo.mjs` | One-off: builds `public/geo/` from Natural Earth downloads. Not part of the build. |
| `public/geo/` | The land files and `SOURCE.md` (URLs, version, checksums, what was changed and why). |
| `src/main.tsx` | Mounts `<App/>` into the page. |
| `src/App.tsx` | Loads the data once; shows "Loading", the error panel, or the globe with headline and credits. |
| `src/data/load.ts` | Fetches each file and checks the fields the site reads; lists every problem it finds. |
| `src/types/contracts.ts` | TypeScript copies of the pydantic models (FlowsFile, MetaFile, NetworkFile...). Compile-time only. |
| `src/format.ts` | Number and time formats: `67.4` mcm/d, `2026-12-08 05:00 UTC`. |
| `src/map/style.ts` | Every colour, width, radius and camera position, and `northSeaView()` (fits the view to the window). |
| `src/map/layers.ts` | Pure functions: data → deck.gl layers. Sorts the network, joins flows, traces coastlines. |
| `src/map/GlobeMap.tsx` | The deck.gl component: GlobeView, the fly-to, zoom switch, hover → tooltip. |
| `src/ui/Headline.tsx` | "Norway → Europe gas: 316.8 mcm/d on gas day ..." with source and as-of. |
| `src/ui/Tooltip.tsx` | `tooltipContent()` (plain-words text for what is under the mouse) and the floating box. |
| `src/ui/Attribution.tsx` | Sodir's licence credit (from meta.json), "Land: Natural Earth", "Flows: ENTSOG". |
| `src/ui/ErrorPanel.tsx` | Lists which file failed and why, instead of a blank globe. |
| `src/styles.css` | The one stylesheet: dark theme, system fonts, panel positions. |
| `src/test/fixtures.ts` | Small hand-made data for the tests. |
| `src/**/*.test.ts` | The unit tests (below). |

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
| `App` | `state`: loading / error / ready | once, when `loadSiteData()` finishes (or fails) | swaps "Loading" for the globe or the error panel |
| `GlobeMap` | `initialViewState` | once, 0.5 s after the globe appears | deck.gl starts the fly-to |
| `GlobeMap` | `zoomedIn` | when the zoom crosses 3.2 (either way) | labels on/off, dot size |
| `GlobeMap` | `hover` | when the mouse moves over the map | the tooltip moves or changes |
| `GlobeMap` | `reducedMotion` | never (read once) | no fly-to if the user asked for less motion |

What does NOT re-render React: dragging and zooming the globe, and every frame of the fly-to. deck.gl owns the camera
after `initialViewState` and redraws the canvas itself. `onViewStateChange` runs on every camera move, but it only
calls `setZoomedIn(true/false)`, and React skips the re-render when the new value equals the old one.

`useMemo` keeps work from repeating: `prepareMapData(data)` (sorting 86 features, tracing thousands of coastline
paths) runs once per data load, and `buildLayers(mapData, zoomedIn)` only when `zoomedIn` flips. A hover re-renders
`GlobeMap`, but it hands deck.gl the very same `layers` array, so deck.gl has nothing to update.

`useEffect` runs code after a render: in `App` the fetch (once, `[]`), in `GlobeMap` the fly-to timer. Both return a
cleanup function. In development, React's StrictMode mounts each component twice on purpose to catch missing cleanups;
the cleanups make that harmless (the first timer is cancelled, the first fetch result is ignored).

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
`updateTriggers` yet: every accessor reads only its own feature and constants. They will be needed in 2.3: if, say,
`getLineColor` depended on a selected outage, deck.gl would not notice the selection changing unless the layer said
`updateTriggers: {getLineColor: selectedOutageId}`.

On the globe, positions are `[longitude, latitude]` as in the GeoJSON; `GlobeView` projects them onto a sphere and
splits polygons along a 10° grid so they curve with it (the faint seams noted in docs/design.md come from that).

## What is drawn, bottom to top

`buildLayers` in `layers.ts`: ocean sphere → land (1:50m world, 1:10m North Sea) → coastline → fields (faint;
"Shut down" dimmer) → pipelines (dimmer outside Gassled, dashed where schematic) → plants and hubs (small grey
dots) → landing points (dot area ∝ flow; grey with "no data" if null) → landing-point labels (from zoom 3.2).
Flow is shown only at landing points, where ENTSOG measures it; see docs/design.md, "What the flow data can and
cannot say".

## Tests (`npm run test`)

On fixtures (`src/test/fixtures.ts`), never the live files:

- `src/data/load.test.ts`: the shape checks accept good files, name a missing field, accept a null flow, reject a
  wrong type, a non-object, an unknown feature type, a malformed geometry, a missing licence credit, bad cut lines,
  and cap the list of problems.
- `src/map/layers.test.ts`: features go to the right layer and groups to none; layer order; the same data arrays on
  every rebuild; labels hidden and dots halved on the whole globe; dashing turned on; `gassled: false` dimmer;
  schematic dashed; shut-down fields dimmer; dot radius grows with √flow, has a floor and a no-data size; flows join
  by id, null stays "no data"; coastlines skip cut edges.
- `src/ui/Tooltip.test.ts`: the plain-words tooltip text for pipelines, fields and landing points.
- `src/map/style.test.ts`: the North Sea view zooms out for smaller windows.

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

## Dependencies

Runtime (shipped to the browser):

| Package | Why |
|---------|-----|
| `react`, `react-dom` | Components and rendering them into the page. |
| `@deck.gl/core` | The deck.gl engine: views (`_GlobeView`), camera transitions (`FlyToInterpolator`), picking. |
| `@deck.gl/layers` | The layer types used: `GeoJsonLayer`, `PathLayer`, `ScatterplotLayer`, `SolidPolygonLayer`, `TextLayer`. |
| `@deck.gl/extensions` | `PathStyleExtension`, for the dashed schematic lines. |
| `@deck.gl/react` | The `<DeckGL>` React component, so deck.gl is driven by props like any component. |

npm also installs what these need, e.g. `@luma.gl/*` (deck.gl's WebGL layer), `@loaders.gl/*`, and
`@deck.gl/widgets` (a peer of `@deck.gl/react`, unused here). All are locked in `package-lock.json`.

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

`npm run build` (Phase 2.2): JavaScript 1,182 kB raw, 336 kB gzip, almost all of it deck.gl and luma.gl. The land
files add 1.59 MB raw (`public/geo/`, fetched once at load); the data files about 0.5 MB.
