# Map design (Phase 2)

Direction for the Phase 2 map (step 2.2): a sleek, minimalist 3D globe in a dark "Bloomberg terminal" style,
understood at a glance and pleasant to look at. This file records the brief. Phase 2.2 built the first globe in
`web/`; how it works is in `docs/frontend.md`.

## Look
- Dark, minimal, terminal-like: a near-black background, muted grey land with thin coastlines.
- One accent colour for gas flow. One warning colour for outages, in two tints: planned and unplanned.
- Monospace for numbers, a clean sans-serif for UI text.
- No clutter: labels only for landing points, and on hover.

## Globe
- Opens as a 3D globe centred on Europe, then eases (fly-to) into the North Sea, where the network is.
- Smooth drag and zoom; an optional slow idle rotation.
- Respects `prefers-reduced-motion`: no animation (no fly-to, rotation or particles).

## Base layer
- Land and coastlines from a self-hosted static file committed in `web/public` (e.g. Natural Earth, public
  domain). Built in 2.2: Natural Earth v5.1.2 land, 1:50m for the world and 1:10m inside a North Sea box (lon -10 to
  30, lat 50 to 72), 1.59 MB together; the coastline is the outline of the land polygons. Source, sizes and why two
  scales: `web/public/geo/SOURCE.md`.
- No third-party map tiles: the project rule is that the browser never calls third-party APIs (CLAUDE.md).

## Network (`data/public/network.geojson`)
- Pipelines as thin lines; brightness and width scaled to flow only where the flow in that line is known (see
  "What the flow data can and cannot say" below). In 2.2 every pipeline has the same style.
- Animated particles along the pipelines, their density proportional to flow (same limit).
- Fields as faint polygons; plants, hubs and landing points as small dots.
- Routes outside Gassled (`gassled: false`: FLAGS, FUKA into SEGAL) visibly dimmer.
- Schematic lines (`geometry_quality: "schematic"`) may be styled apart (e.g. dashed), so drawn-in segments are
  not mistaken for surveyed tracks. (2.2: dashed.)

**What the flow data can and cannot say.** `flows.json` has one measured flow per LANDING POINT (ENTSOG's entry
points, converted to mcm/d), not per pipeline. So the map shows flow only where it is measured: in 2.2 each landing
point's dot is sized by `flow_mcmd` on `latest_gas_day` (radius ∝ √flow, so the dot's area is proportional to the
flow), labelled with its name and the flow in mcm/d, and grey with "no data" when `flow_mcmd` is null. Pipelines get
one uniform style, and no per-pipeline number is shown anywhere, because none is in the data. Step 2.3 could give a
flow to the **final trunk into a point**, and only where exactly one trunk ends there (checked against
network.geojson 2026-12-09): Dornum ← Europipe II, Zeebrugge ← Zeepipe I, Dunkerque ← Franpipe, Easington ← Langeled,
Nybro ← the Baltic Pipe branch. Even then the number holds only for that trunk's last segment: upstream, a trunk
can carry other gas (Europipe II also feeds Nybro through the Nybro tee). Emden cannot be split: two lines end there,
Norpipe and the Europipe I onshore line from Dornum, and flows.json has one Emden figure (points.yaml sums ENTSOG's
Emden series by German operator, not by pipeline), so a split needs a source that gives it. St. Fergus cannot either:
Vesterled, FLAGS and FUKA all end there, and its flow includes UK-sector gas.

## Outages (`data/public/outages.json`)
- Pulsing rings at the affected asset (joined through `pipeline/config/asset_aliases.csv`), radius scaled to
  `volume_mcmd`; unplanned brighter than planned.
- Dismissed outages hidden by default, with a toggle to show them.

## Panels
Few, flat or subtle glass overlays:
- Norway exports today (mcm/d) with a 90-day sparkline (`flows.json`).
- EU storage % full against the 5-year band (`storage.json`).
- Latest outages list (`outages.json`).

Every panel shows its source and as-of time (`meta.json`); GIE is credited wherever AGSI+ data appears, and
Sodir's NLOD credit (`meta.json` → `network.credit`) is shown with the map.

## The 30-second test
A stranger must understand it in 30 seconds:
- a one-line headline;
- a tiny legend for line width and ring size;
- tooltips in plain words.

## Performance
Smooth on a laptop; a simple fallback on mobile.

## Reference style
An "Atlas" globe site Conrad will link (TBD), plus the Bloomberg-terminal look.

## Technical spike: do this first in 2.2 (verify, don't assume)
Compare:
1. deck.gl's `GlobeView` (deck.gl marks it experimental);
2. MapLibre GL's globe projection with a deck.gl overlay.

Pick the option that renders `PathLayer` / `TripsLayer` and polygons correctly on the globe with no API keys
and no third-party tiles. Record the choice and why here.

**Choice: deck.gl `_GlobeView` alone, no MapLibre** (spike 2026-12-09; `@deck.gl/core`, `@deck.gl/layers`,
`@deck.gl/extensions` 9.4.2). Both options were built as throwaway pages with the same layers (Natural Earth
1:50m land as the only base layer, `network.geojson` on top, `PathStyleExtension` dashes, a `TextLayer`) and
screenshotted headless (Chromium with SwiftShader WebGL) at a Europe globe, a North Sea close-up, a "horizon"
view with the network on the globe's edge, and after a fly-to.

1. **It renders everything right with no workaround.** Pipelines (LineString and MultiLineString), field polygons,
   dashed schematic lines, dots and labels sit in the right place at all four views, also at the horizon, and lines
   are drawn over the land, not under it. The fly-to (`FlyToInterpolator`) works on the globe.
2. **MapLibre 6 does not work with deck.gl's overlay today.** With maplibre-gl 6.21.0 (current) and
   `@deck.gl/mapbox` 9.4.2 `MapboxOverlay({interleaved: true})`, every frame throws "Cannot read properties of
   undefined (reading 'height')" and no deck.gl layer is drawn. The overlay reads MapLibre's internal transform
   (`@deck.gl/mapbox/src/deck-utils.ts:301`: `viewState.nearZ = nearZ / map.transform.height;`), and MapLibre 6
   no longer exposes it (`typeof map.transform` is `"undefined"` on 6.21.0; maplibre-gl 5.24.1's `.d.ts` still
   has `transform: ITransform;`). So option 2 would pin us to the 5.x line.
3. **On MapLibre 5.24.1 the network sinks into the globe.** The overlay draws, but at the North Sea zoom the lines
   and dots are broken into fragments: they lose the depth test against MapLibre's globe surface. Turning deck.gl's
   depth test off fixes the close-up, but then features on the far side of the globe would show through it.
4. **Half the JavaScript.** Built with Vite 8.4.2: GlobeView page 967 kB raw / 271 kB gzip of JS; MapLibre 5.24.1
   + overlay 2,003 kB / 543 kB; MapLibre 6.21.0 + overlay 2,570 kB / 717 kB (its worker is a separate file).
5. **One renderer to explain.** One view state, one picking system for tooltips, no worker URL to set, no style
   document. Labels come from `TextLayer`, which builds its font atlas locally, so the "MapLibre glyphs need a
   third-party URL" trap does not arise.

Costs we accept: GlobeView is experimental. deck.gl exports it with an underscore
(`@deck.gl/core/src/index.ts:63`: `export {default as _GlobeView} from './views/globe-view';`), so its API can
change in a minor release: the exact version is locked in `package-lock.json` and an upgrade gets checked against
the screenshots. Above zoom 12 it switches to a flat Web Mercator viewport (`globe-view.ts`:
`return viewState.zoom > 12 ? WebMercatorViewport : GlobeViewport;`), far closer than this map needs. Its polygon
fill shows a faint 1 px seam where it cuts polygons along its tessellation grid (seen at 10°E across Germany at the
North Sea zoom; the ocean colour shows through). It is cosmetic and was left as it is. MapLibre's own fill had no
seam.

What MapLibre's globe does support (checked in maplibre-gl 6.21.0's `dist/maplibre-gl.d.ts`:
`setProjection(projection: ProjectionSpecification): this;`, `type CameraProjectionKind = "mercator" |
"vertical-perspective" | "globe";`), and `@deck.gl/mapbox` 9.4.2 does follow it (`deck-utils.ts`: `if (type ===
'globe') { return 'globe'; }` then `return new GlobeView({id: MAPBOX_VIEW_ID});`). If a later `@deck.gl/mapbox`
supports MapLibre 6, option 2 is worth a second look for its seam-free fills; until then GlobeView is the simpler,
working choice. Screenshots: `data/raw/reports/phase-2.2/spike-*.png` (not committed).
