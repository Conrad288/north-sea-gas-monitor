# Map design (Phase 2)

Direction for the Phase 2 map (step 2.2): a sleek, minimalist 3D globe in a dark "Bloomberg terminal" style,
understood at a glance and pleasant to look at. This file records the brief; no code in `web/` yet.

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
  domain).
- No third-party map tiles: the project rule is that the browser never calls third-party APIs (CLAUDE.md).

## Network (`data/public/network.geojson`)
- Pipelines as thin lines, brightness and width scaled to the current flow (mcm/d, from `flows.json`).
- Animated particles along the pipelines, their density proportional to flow.
- Fields as faint polygons; plants, hubs and landing points as small dots.
- Routes outside Gassled (`gassled: false`: FLAGS, FUKA into SEGAL) visibly dimmer.
- Schematic lines (`geometry_quality: "schematic"`) may be styled apart (e.g. dashed), so drawn-in segments are
  not mistaken for surveyed tracks.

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

**Choice:** _to be filled in by the 2.2 spike._
