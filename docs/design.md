# Map design (Phase 2)

Direction for the Phase 2 map: a sleek, minimalist 3D globe in a dark "Bloomberg terminal" style, understood at a
glance and pleasant to look at. This file records the brief and the design decisions. Phase 2.2 built the globe in
`web/`, 2.3 the particles, outage rings, panels and legend; how the code works is in `docs/frontend.md`.

Phase 2.5 ("live, clear for everyone") made the headline live and the map readable by someone who knows nothing about
gas. Its decisions are in the sections after "The 30-second test": Headline, Hierarchy, Palette, Legend, Freshness,
Simple and Trader, Tour, Glossary, Accessibility, and Hooks for Phases 3 and 4. Where an older paragraph above them
describes 2.2 or 2.3, the 2.5 section is what the site does now.

## Look
- Dark, minimal, terminal-like: a near-black background, muted grey land with thin coastlines.
- One accent colour for gas flow. One warning colour for outages, in two tints: planned and unplanned.
  Built in 2.3: gas cyan `#4dd0e1` (particles a pale `#d6faff`, so they show on the cyan lines), outages in dim
  amber and bright orange, the storage chart's 5-year average and range in a neutral grey `#737b86`. 2.5 moved the
  outage tints to `#c08a4c` / `#ffa23a` and rechecked every colour: "Palette" below.
- Monospace for numbers, a clean sans-serif for UI text. 2.5: one type scale (20 / 14 / 12 / 11 px; Simple view one
  step bigger), system fonts only (nothing is downloaded), tabular numerals, one spacing scale ("Motion", 4.8), panel
  titles in small caps.
- No clutter: labels only for landing points, and on hover.

## Globe
- Opens as a 3D globe centred on Europe, then eases (fly-to) into the North Sea, where the network is.
- Smooth drag and zoom; an optional slow idle rotation.
- 4.8: a spotlight on Europe, country borders and names, and a soft rim ("Europe in the light" below). The globe still
  turns freely; when Europe leaves the view, "Back to Europe" appears and flies home.
- Respects `prefers-reduced-motion`: no animation (no fly-to, rotation or particles; since 4.8 still chevrons show the
  direction instead).

## Base layer
- Land and coastlines from a self-hosted static file committed in `web/public` (e.g. Natural Earth, public
  domain). Built in 2.2: Natural Earth v5.1.2 land, 1:50m for the world and 1:10m inside a North Sea box (lon -10 to
  30, lat 50 to 72), 1.59 MB together; the coastline is the outline of the land polygons. Source, sizes and why two
  scales: `web/public/geo/SOURCE.md`.
- No third-party map tiles: the project rule is that the browser never calls third-party APIs (CLAUDE.md).

## Europe in the light (Phase 4.8)
A first-time visitor should see at once what they are looking at, so northern and western Europe is lit and the rest
of the world fades to 8 % of its brightness (`src/map/spotlight.ts`).

- **The light is a band, not a circle.** Brightness depends on the great-circle distance to an arc from 57° N 4° E to
  68.5° N 17° E: full within 750 km, 8 % beyond 2,300 km, a smooth ease between. One circle round the North Sea
  cannot do the job: from 58° N 4° E, Melkøya (Hammerfest) is 1,745 km away and Riga 1,204 km, so a circle that lights
  the whole network also lights the Baltic states. From the arc, the furthest point of the network is 672 km
  (Dunkerque), so all of it is in full light, and Iberia, Italy and the Baltic states are in the soft edge. Tests
  check both on the real network.
- **Only the base map is dimmed** (ocean, land, coastline, borders), never the network, so no gas asset looks weaker
  because of where it is.
- **Per pixel, in the shader**, with a grain of noise finer than one colour step so the dark gradient shows no bands.
  The alternative, cutting the land into cells and colouring each, would have shown the cells or cost megabytes.
- **Borders** (Natural Earth 1:50m) are fainter than the coast and stop where the light does; eight **country names**
  (Norway, United Kingdom, Denmark, Germany, Netherlands, Belgium, France, Poland) sit under every network label, in
  the quietest grey on the map (`#7e8a9a`, 4.7:1 on land), from the same zoom as the other labels.
- **The rim** round the globe is one CSS gradient behind the canvas, moved with a transform: nothing is added to the
  WebGL frame. It is hidden when the globe's edge is off screen.
- The canvas is drawn at no more than 2 device pixels per CSS pixel; a 3x screen would cost 2.25 times the pixels.

## Network (`data/public/network.geojson`)
- Pipelines as thin lines; brightness and width scaled to flow only where the flow in that line is known (see
  "What the flow data can and cannot say" below). In 2.2 every pipeline has the same style.
- Animated particles along the pipelines, their density proportional to flow (same limit).
- Fields as faint polygons; plants, hubs and landing points as small dots.
- Routes outside Gassled (`gassled: false`: FLAGS, FUKA into SEGAL) visibly dimmer.
- Schematic lines (`geometry_quality: "schematic"`) may be styled apart (e.g. dashed), so drawn-in segments are
  not mistaken for surveyed tracks. (2.2: dashed.)
- 2.5: two tiers, trunks bright and wide, feeders thin and faint ("Hierarchy").

**What the flow data can and cannot say.** `flows.json` has one measured flow per LANDING POINT (ENTSOG's entry
points, converted to mcm/d), not per pipeline. So the map shows flow only where it is measured: in 2.2 each landing
point's dot is sized by `flow_mcmd` on `latest_gas_day` (radius ∝ √flow, so the dot's area is proportional to the
flow), labelled with its name and the flow in mcm/d, and grey with "no data" when `flow_mcmd` is null. (Since 2.5
the dots, labels and trunk particles use today's Gassco nomination at the point instead, and the tooltip adds the
latest measured flow with its gas day: "Headline". The limit is the same: one number per landing point.) Pipelines get
one uniform style, and no per-pipeline number is shown anywhere, because none is in the data. Step 2.3 could give a
flow to the **final trunk into a point**, and only where exactly one trunk ends there (checked against
network.geojson 2026-12-09): Dornum ← Europipe II, Zeebrugge ← Zeepipe I, Dunkerque ← Franpipe, Easington ← Langeled,
Nybro ← the Baltic Pipe branch. Even then the number holds only for that trunk's last segment: upstream, a trunk
can carry other gas (Europipe II also feeds Nybro through the Nybro tee). Emden cannot be split: two lines end there,
Norpipe and the Europipe I onshore line from Dornum, and flows.json has one Emden figure (points.yaml sums ENTSOG's
Emden series by German operator, not by pipeline), so a split needs a source that gives it. St. Fergus cannot either:
Vesterled, FLAGS and FUKA all end there, and its flow includes UK-sector gas.

**The particles (2.3) follow exactly that.** Particles run only on lines with `direction: "downstream"` (the
pipeline oriented them from topology.csv; `unknown` lines get none). They move at one speed (42 km/s; 60 until Phase 4.8) and, by
default, one density (one per 120 km): that says direction, nothing else. On a final trunk the density is
proportional to the landing point's flow on the latest gas day (spacing = 120 km × 50 mcm/d ÷ flow), and only on
the stretch below the last place where gas can join or leave it. The code finds the five trunks from
network.geojson alone (a line's last vertex within 1 km of the point; a schematic link counts as its pipeline) and
cuts each at the most downstream other line end within 1 km of it, ignoring the trunk's head and pass-throughs
(Europipe I comes ashore at the Dornum landfall and continues to Emden; Zeepipe I's two Sodir segments meet where it
crosses Franpipe). Result on today's data: Dornum 262.7 km from the Nybro tee (67.4 mcm/d, a particle every 89 km),
Zeebrugge 810.2 km (43.5, every 138 km), Dunkerque 848.5 km (45.2, every 133 km), Easington 545.3 km (73.4, every
82 km), Nybro 109.1 km (22.7, every 264 km). The legend says it in one line: "particle density on final trunks =
landing-point flow; elsewhere direction only", and a trunk's tooltip names its stretch and flow.

**How the particles look (4.8).** The claims above did not change: one speed, the same spacing rule, the same lines.
- A particle is a comet: a round head and a 70 km tail that thins and fades. On trunks it has a faint glow (additive);
  feeders stay thinner and dimmer, without one.
- No seam: a particle fades in over a line's first 45 km and out over its last, so none pops up or vanishes.
- Each line starts at its own fixed offset (from its id, so screenshots repeat), and lines no longer march in step.
  Within one line the spacing stays exact, because on a final trunk the spacing IS the flow: jittering single
  particles would draw a flow the data does not have.
- In a simulation, a cut line's particles slow to a stop and fade over 0.6 s, then the rerouted lines brighten once
  (1.2 s) and settle. The pass says which lines take the gas, not how much.
- Reduced motion: still chevrons on the same lines, pointing with the gas. They are evenly spaced everywhere, trunks
  included, because they say direction only.

## Outages (`data/public/outages.json`)
- Pulsing rings at the affected asset (joined through `pipeline/config/asset_aliases.csv`), radius scaled to
  `volume_mcmd`; unplanned brighter than planned (2.5: and twice as thick, "Palette").
- Dismissed outages hidden by default, with a toggle to show them.

Built in 2.3:
- **In force now** = status Active and start ≤ now < end, with "now" the reader's clock. The panel shows that time
  ("your clock") and the feed's own as-of; if the newest message is more than 48 h old it says so. (2.5 replaced
  that warning: "Freshness".)
- **Where**: each outage's `topology_id` gets one anchor: a point itself; a field the centroid of its largest
  polygon; a pipeline the vertex nearest the middle of its longest part (on the line, away from its end plants); a
  group the mean of its members.
- **Size**: one ring per asset, radius 3 px × √(sum of mcm/d) (area ∝ volume, like the landing-point dots). Several
  outages at one asset make one ring; its tooltip lists each (planned/unplanned, mcm/d, start → end in UTC and Oslo
  time, last update, UMM id).
- **Pulse**: the ring's copy grows to 1.8× and fades every 2.8 s: slow, and none under reduced motion.
- **Dismissed** (with the toggle): only those whose window covers now, as faint rings and dimmed rows, "Dismissed"
  in the tooltip.

## Panels
Few, flat or subtle glass overlays:
- Norway exports today (mcm/d) with a 90-day sparkline (`flows.json`).
- EU storage % full against the 5-year band (`storage.json`).
- Latest outages list (`outages.json`).

Every panel shows its source and as-of time (`meta.json`); GIE is credited wherever AGSI+ data appears, and
Sodir's NLOD credit (`meta.json` → `network.credit`) is shown with the map.

Built in 2.3: a column on the right (320 px), each panel a `<details>` box that folds to its one-line summary; the
source line stays visible when folded, so GIE's credit is always next to its figure. Norway exports: the total and
a 90-day sparkline, a null day a gap (never zero). EU storage: one sentence ("60.1% full, 19.8 pts below the 5-year
average."), TWh, "provisional" when GIE's status is E, and the last 12 months against the 5-year range (shaded) and
average (line) on a fixed 0–100 % scale. Outages: in force now (unplanned first, then by volume) and planned starts
in the next 7 days; each row flies the map to its asset. A "Pipeline checked" line (meta.json `checked_at`) closes
the column. The camera centres the network in the part of the map the panels leave free.

**Charts: hand-written SVG, not ECharts.** Two small charts (a 90-point line and a 365-point line with a band)
need only a scale, a path and a crosshair: `src/ui/charts/` is about 240 lines of code and 55 of tests. ECharts,
even tree-shaken to a line chart (line series, grid, tooltip, legend, SVG renderer), is 537 kB raw and 186 kB gzip
(measured 2026-12-09: echarts 6.1.0 bundled and minified with esbuild): more than half again on top of the whole
site's 352 kB gzip, for two charts, plus its own styling and tooltip system to bend to the site's look. Hand-written
SVG also makes the "null is a gap, not zero" rule a tested pure function (`paths.ts`) instead of a library option.
If later phases need many chart types (the event study, the shock simulator), ECharts is worth another look then.

2.5 added a fourth panel, **TTF gas price**: the last close in EUR/MWh with its date and day change (flagged "across
a contract roll" when the two closes are different front-month contracts; the Simple view then leaves the change
out), a 90-day sparkline with roll days marked by a small tick, one plain sentence ("Europe's benchmark wholesale gas price, euros per megawatt-hour"), and the source
label meta.json gives (Yahoo Finance TTF=F, unofficial). The Norway exports panel now leads with today's
nominations, then the 90-day measured sparkline; the Trader view adds the per-exit table (nominated today, latest
measured). The outage panel's top line is in "Freshness". The column order: Norway exports, outages, EU storage,
TTF.

Phase 4.5 replaced the column with one section at a time beside the map: see "Navigation".

## Mobile (below 768 px)
Panels stack under the map (the map takes the top 62 % of the screen), legend and credits follow, the page
scrolls. No particles (they would cost battery for little at that size); rings still pulse; a tap shows a tooltip;
an outage row still flies the map to its asset (and scrolls back up to it).

2.5: the Simple / Trader toggle and "Take the tour" sit in a row above the map instead of floating on it; the tour
card is a sheet along the bottom of the screen, so the map above it stays visible while the camera moves; "View as
table" stays at the map's bottom left. Screenshots: `data/raw/reports/phase-2.5/c-mobile-*.png`.

Phase 4.5 replaced the scrolling page with a bottom sheet: see "Navigation".

## The 30-second test
A stranger must understand it in 30 seconds:
- a one-line headline;
- a tiny legend for line width and ring size;
- tooltips in plain words.

The legend (2.3, top left under the headline) had five lines: dot size = landing-point flow; ring size =
unavailable mcm/d (planned dim, unplanned bright); particle density on final trunks = landing-point flow, elsewhere
direction only; dashed = drawn, not surveyed; dim lines = outside Gassled. 2.5 cut it to four plain lines
("Legend") and added the Simple view, a guided tour and a glossary for the reader who has never seen a gas map.

## Headline
One live number, and one measured number said apart from it (`src/ui/headlineText.ts`):

- **Today:** "Norway → Europe gas today: 328.9 mcm/d", then "(Gassco nominations, gas day 2026-12-09, updated 16:13
  Oslo)". The number is Gassco's "Sum Exit Nominations NCS" as published (`nominations.json` `ncs_total_mcmd`): what
  shippers have scheduled to leave the Norwegian shelf on the gas day in progress, at every exit (the six landing
  points of the Norway total, St Fergus/Vesterled, SEGAL and "other"). Gassco updates it every 5 minutes; the hourly
  job copies it at hh:23.
- **Measured:** under it, smaller: "Measured (ENTSOG): 320.9 mcm/d on gas day 2026-12-08": the physical flow at the
  six landing points of the Norway total (`flows.json`), a day or two behind.

Why both: a number that says "today" can only be a nomination, because ENTSOG's measured flow for a gas day comes
after the day ends. A nomination is a schedule, not metered gas, so the measured figure stays on screen with its own
gas day. The two cover different exits, so the headline's definition (the "Gassco nominations" button) says what
each counts and gives the like-for-like figure: today's nominations at the same six points (`norway_total_mcmd`).
The Simple view says the same in words: "(million cubic metres a day, scheduled by shippers; updated 16:13 Oslo
time)", and leaves the measured flow to the Norway panel's chart ("What actually flowed, last 90 days").

The landing-point dots, labels and trunk particles use today's nomination at each point; the tooltip gives the
nomination and the latest measured flow with its gas day.

## Hierarchy
At the default North Sea view 2.3 drew every pipeline with the same weight: a tangle. 2.5 gives every pipeline a `tier`
(`network.geojson`, written by the topology job): **trunk** = a member of `gassled-area-d` (Lovdata Area D, the
dry-gas export system), a line ending at a landing point, Polarled or Langeled North; **feeder** = everything else
(field tie-ins, the smaller rich-gas lines). The list: `data/raw/reports/phase-2.5/topology-tier.txt` (17 trunks, 17
feeders). Phase 3a (Conrad's decision): Åsgard Transport and Statpipe rich gas are trunks too, the big rich-gas lines
into Kårstø, like Polarled into Nyhamna; named in `TRUNK_NAMED` with the reason (`pipeline/transform/topology.py`). 19
trunks, 15 feeders since then.

| | Trunk | Feeder |
|---|---|---|
| Line | cyan at alpha 235, 2.4 px | cyan at alpha 95, 1.1 px |
| Particles | as in 2.3 (density on final trunks, direction elsewhere) | 2.5× further apart, 1.6 px, dimmer |

Labels: landing points (name and today's mcm/d, from zoom 3.2) in the primary text colour; the six plants and hubs
a stranger needs in a quieter grey and without a number: Kårstø, Kollsnes, Nyhamna, Draupner, Sleipner, Melkøya
(Hammerfest LNG). Sleipner and Draupner, 38 km apart, take opposite sides; St Fergus's label goes left of its dot so
it misses them (checked on `b-desktop-northsea.png`). Fields have no label; their name is on hover.

## Palette
One near-black blue for the background, one cyan for gas, one amber for outages in two tints, one grey ramp for
text (`src/styles.css` `:root`, `src/map/style.ts` COLORS):

| Role | Colour |
|---|---|
| Space, page background | `#060a11` |
| Ocean / land | `#0a1019` / `#18202c` |
| Panels | `#080c13` at 90 % |
| Text: primary / secondary / tertiary | `#e6ebf1` / `#b3bcc8` / `#8f99a7` |
| Gas (lines, dots, headline number, links) | `#4dd0e1`; particles `#d6faff` |
| Planned outage / unplanned outage | `#c08a4c` / `#ffa23a` |
| Reference lines (5-year average and range) | `#737b86` |

**Contrast** (WCAG 2.x, the background alpha-composited as drawn; AA is 4.5:1 for body text, 3:1 for large text;
script and full table: `data/raw/reports/phase-2.5/contrast.txt`):

| Text | On | Ratio |
|---|---|---|
| Primary `#e6ebf1` | panel over land / land / space | 16.1 / 13.7 / 16.5 |
| Secondary `#b3bcc8` | panel over land / land | 10.1 / 8.5 |
| Tertiary `#8f99a7` | panel over land / land | 6.7 / 5.7 |
| Cyan `#4dd0e1` | panel over land / land | 10.5 / 8.9 |
| Landing-point label `#e6ebf1` | its label background, over land / over a trunk | 16.0 / 11.2 |
| No-data label `#8f99a7` | label background over land / over a trunk | 6.7 / 4.7 |
| Plant label `#aab4c1` | label background over land / over a trunk | 9.2 / 6.4 |
| Primary on the unplanned warning tint | panel over land | 13.9 |
| Tour "Next" `#061018` | cyan button | 10.4 |
| Pressed view toggle `#e6ebf1` | cyan 14 % over the panel | 12.6 |

Every text colour passes AA; the lowest is a no-data map label where it crosses a bright trunk (4.7:1).

**Colour blindness** (Machado et al. 2009 simulation at full severity, CIE76 ΔE, where about 2.3 is just noticeable;
`data/raw/reports/phase-2.5/c-colour-blindness.txt`, screenshots `c-cvd-*.png`): gas against either outage tint
stays ΔE 58 or more under deuteranopia and protanopia (cyan turns lavender-grey, amber turns yellow); the storage
line against its 5-year average ΔE 28 or more; planned against unplanned ΔE 26.7 to 30.1, but only 1.4 to 1.5:1 in
luminance, so colour is never the only signal: an unplanned ring is twice as thick (3 px against 1.5) and filled, and
every list row and tooltip says "Planned" or "Unplanned" in words. The pressed Simple / Trader button has an
outline as well as its tint (an underline bar until 4.8).

## Legend
Four lines in plain words, top left under the headline (`src/ui/Legend.tsx`):
- "Bright lines: main export pipelines"
- "Faint lines: field pipelines"
- "Dot size: gas flowing in today"
- "Orange ring: capacity offline (bigger = more; thick = unplanned)"

The finer points of 2.3's legend moved to where they apply: a pipeline's tooltip says when its line is drawn
(schematic, dashed) rather than surveyed, when the route is outside Gassled, and what its particles mean (flow on a
final trunk, direction elsewhere).

## Freshness
Gassco publishes an outage message only when something changes, and about a quarter of 2026's days had none, so an
old newest message is normal and says nothing about the site. 2.3's warning ("Newest message is 55 h old … the feed
may be behind") fired on quiet days. The outage panel now says "Last Gassco message: 7 Dec 06:52 UTC. Gassco
publishes only when something changes." and warns only when the pipeline itself stopped checking:

- The hourly job records its last successful outage check in `meta.json` `outages_checked_at`.
- **6 h:** a run that changes no other file writes it only when the stored time is 6 hours old
  (`publish.OUTAGES_CHECK_REFRESH`), less a 10-minute slack (`OUTAGES_CHECK_SLACK`); a run that commits anyway (a
  new message, new nominations) writes it every time. Without that, every hourly run would commit a new timestamp: 24
  commits a day of nothing, and 24 deploys. With it, a quiet stretch costs at most 4 commits a day.
- **7 h:** the panel warns when `outages_checked_at` is more than 7 hours old (`src/map/outages.ts`
  CHECK_OVERDUE_HOURS), or missing: "Outage check overdue: last successful check 8 h ago (…). The list may be out of
  date."

**Why 7 h, and why the slack.** In a quiet stretch nothing else commits, so the time on the site is up to 6 h old
plus the few minutes the refreshing run takes to deploy. The warning has to sit above that. Quiet stretches are
common: on 2026-12-09 the Gassco nominations feed, sampled every 5 minutes from 14:58 to 16:58 UTC, changed a value in 2 of 24
intervals (by 0.1 mcm/d each), and in none after 15:33. The brief first set the warning at 3 h, which would have
shown "overdue" for up to 3 hours of every quiet stretch while the job was healthy; Conrad chose 7 h instead
(2026-12-09): the 6 h refresh plus one hourly run, so the warning means at least one check was missed.

The slack exists because hourly runs do not start to the second: the stored times 15:23:47 and 16:23:42 UTC are
5 s short of an hour. With a strict 6 h rule, the sixth run after a refresh would often be a few seconds short, the
refresh would slip to the seventh run, and the 7 h warning would show for the minutes that run takes to deploy. With
10 minutes of slack the sixth hourly run always refreshes (`test_checked_at.py`), and no quiet refresh comes sooner
than 5 h 50 min after the last. The warning is about the check, not the figures: it says the list may be out of date.

## Simple and Trader
A toggle at the top right, "Simple | Trader", remembered in `localStorage` (`nsgm.view-mode`; every read and write
inside try/catch, so a browser that blocks storage gets Simple on every visit and no error). Simple is the default.
The data is the same in both; only wording and density change.

| | Simple | Trader |
|---|---|---|
| Type | one step bigger: 24 / 16 / 14 / 12 px | 20 / 14 / 12 / 11 px |
| Headline | the number, "million cubic metres a day, scheduled by shippers", the update time | adds the gas day and the measured line, with glossary terms |
| Each panel | leads with one plain sentence (`src/ui/panels/plain.ts`), e.g. "Europe's gas stores are 60.1% full, below the 5-year average for the date." | the dense figures: TWh, percentage points against the 5-year band, gas days, per-exit table, day change |
| Outages | name, type, mcm/d | adds the until / from dates, your clock, the dismissed toggle |
| Units | in words where they appear | symbols, with glossary terms |

A "homes heated" comparison for mcm/d was left out: the brief allowed it only with a citable source for the
conversion, and none was found that fits a per-day figure without assumptions of our own.

## Tour
Four short cards that move the camera, shown on a first visit and afterwards from "Take the tour" (top right). Text
in `src/content/tour.ts`, logic in `src/ui/tour/tourSteps.ts` (pure, tested), the card in `src/ui/tour/Tour.tsx`:

1. "Norway was the EU's top gas supplier in 2025": the North Sea view; a sourced line ("Almost one third of all EU gas
   imports came from Norway, and 52.1% (by value) of the EU's imports of gas not shipped as LNG"), then today's
   nominations total. A "Source" line links the two pages: Council of the EU, "Where does the EU's gas come from?"
   (last review 2 March 2026) and Eurostat, "EU imports of energy products decreased again in 2025" (25 March 2026).
   Phase 3a replaced the unsourced 2.5 title ("Norway is Europe's largest gas supplier by pipeline"). Eurostat's
   52.1% is a share of trade value of "natural gas in the gaseous state" (CN 27112100, not LNG); the card says "by
   value" and "not shipped as LNG" rather than "pipeline gas", which Eurostat does not write.
2. "Gas flows to 7 landing points": the camera fits the landing points; today's nominations summed by country.
3. "When a field or plant goes offline": the camera flies to the first outage in force in the panel's order
   (unplanned first, then by volume) that the map can place; one line on planned against unplanned. With nothing in
   force the card says so and the camera stays.
4. "Why traders care": the Europe view; EU storage against its 5-year average, the last TTF close with its date, and
   "Less gas than usual going into storage ahead of winter usually means higher prices." It closes with "This site
   shows what has been published. It makes no forecast."

It waits for the opening fly-in to finish (3 s; at once under reduced motion, where every camera move is a cut).
Skip, Back, Next and Done are buttons; Right and Left arrows step, Escape skips; the card is a non-modal dialog that
takes focus and announces each step, and closing it returns focus to "Take the tour". Seen once, it is remembered
(`nsgm.tour-seen`); with storage blocked it starts on every visit, which is better than never.

## Glossary
Ten terms in `src/content/glossary.ts`: mcm/d, TWh, gas day, TTF, UMM / outage message, planned vs unplanned,
Gassled, landing point, nomination vs measured flow, storage 5-year band. Where a term appears in a panel it has a
dotted underline (`src/ui/Term.tsx`); hovering, focusing or clicking it shows the definition under it, and Escape
closes it. The "Glossary" button at the bottom right lists all ten. A definition taken from a regulation or an
operator names it: the gas day (Regulation (EU) 2017/459, Article 3), outage messages (REMIT, Regulation (EU)
1227/2011, Article 4), TWh as GIE AGSI+ publishes it. Definitions are one to three sentences.

## Accessibility
- Landmarks: a skip link, the header (headline and legend), `main` (the map section and the panels), and a footer
  (Glossary, Sources & credits). Every panel title is a heading.
- Keyboard: every control is a button with a visible focus ring (2 px cyan outline); outage rows are buttons that fly
  the map to the asset, named by their visible text plus "Show on the map".
- The map has a visually hidden summary (`src/ui/mapSummary.ts`: today's nomination at each landing point, the
  outages in force), tied to the map by `aria-describedby`, and a "View as table" button that opens the same data
  as two tables.
- Colour is never the only signal ("Palette"). Reduced motion: camera moves are cuts, still chevrons replace the
  particles (4.8), and there is no pulse.
- Lighthouse accessibility (12.8.2, headless): 100 on desktop and on mobile, no failing audit; its ten manual checks
  are listed in the Phase 2.5 report.

## Hooks for Phases 3 and 4
- "What happens to the price?" (Phase 3, filled): shown only when `meta.json` lists `event_study`. Described under
  "What happens to the price? (Phase 3)" below.
- "Simulate an outage" (Phase 4, filled): a button in the outage panel that opens the simulator. Described under
  "Simulate an outage (Phase 4)" below.

## What happens to the price? (Phase 3)
How the TTF front-month moved, historically, on the day Gassco first announced an unplanned outage. Every number
comes from `event_study.json`; the panel computes only the fitted move and its band from the published α, β, γ and
their covariance (`src/ui/panels/eventStudy.ts`).
- **Words.** Always "historically, on average", never "will", and no number without its 95% band. When β's band
  includes 0 the lead says "No clear effect: …" with the band. The title line's summary is the sample ("87
  outages, 2021–2026"), not the estimate, because a number in a title line would have no band.
- **Two sliders.** Outage size (5–160 mcm/d, starting at the sample's median first-message volume) and EU storage
  against its 5-year average (−40 to +40 pp, starting at today's gap from the file). Each shows its value in words
  for screen readers (`aria-valuetext`). A "Back to today's storage" link returns to today's gap.
- **The result.** The fitted average move at the first close after the news (day 0) in %, its 95% band, and the same in EUR/MWh at the last TTF
  close, labelled "an illustration". It is a live region, so a screen reader hears the new number.
- **Outside the data (Phase 4.7).** The simulator's rule (below): if either slider is outside the range the sample
  covers, there is no number, no band and no EUR line, not even greyed. For the size: "Outside the data: the largest
  outage in the sample was 86 mcm/d (Kårstø, 23 Sep 2024). The model can't say what a 120 mcm/d outage would do." For
  the storage gap, the same with the sample's lowest and highest gap. The three closest real outages by size are
  listed under it, and under the number inside the data. Until 4.7 the number was greyed and called an extrapolation;
  two rules on one site for the same model was one too many.
- **Today's gap.** Since Phase 4a (Conrad's decision) the panel opens at the **closest observed gap** when today's is
  outside the sample, with a visible note: "Today's storage gap (−20.1 pts) is lower than anything in 2021–2026;
  showing the closest observed case (−18.4 pts)." "Use today's gap anyway (−20.1 pp: no estimate)" moves the slider
  there, and the panel says why there is no number. The clamp rounds into the range (−18.42 → −18.4, never −18.5),
  so the opening number is always inside the data (`closestObservedGap`, `clampNote` in
  `src/ui/panels/eventStudy.ts`).
- **Simple and Trader.** Simple: the plain lead, the sliders, the result, the two charts. Trader adds β in the lead,
  a table of β over 1, 3 and 5 trading days, and one line with γ, R², the smallest detectable effect, the placebo β
  and the random-date p.
- **Event-time small multiples.** Two charts side by side on one shared y scale: unplanned outages (orange, the
  outage colour) and the planned placebo (the planned brown). Each draws the mean cumulative move since the close
  before the news with its 95% bootstrap band, days −5 to +10, a zero line and a dashed day-0 line. The crosshair
  moves on both at once (mouse or arrow keys) and the readout gives both values with their bands. Colour is never
  the only signal: each chart has its title and n above it.
- **Methods page (`#methods`).** A page of its own in place of the map (hash routing, so the back button works; the map
  is unmounted while it is open and set up again on the way back). Focus moves to its heading. It shows the funnel, the
  frozen rules in brief, the model, every estimate table (horizons, the robustness grid, placebo, post-hoc), the
  event-time numbers as a table, the permutation, the power, what the result does and doesn't show, the weaknesses, the freeze date with a link to the freezing commit, and the credits.
  Every number on it is read from the JSON. The grid is introduced as a stability check, not a search.

## Simulate an outage (Phase 4)
Take a field, plant, pipeline or landing point offline (or run a field or plant harder) and see what would follow:
which landing points receive less and how much could go round, EU storage over the coming year, and what the event
study saw in past outages of that size. Every number comes from `simulator_params.json` and `web/src/sim/` (pure,
tested); every assumption is listed under it with its id, value and source.
- **Where it lives.** `#sim` opens it with no asset chosen; `#sim=kollsnes&d=3` is a scenario, so a scenario can be
  shared (defaults are left out of the URL; values out of range are pulled into range; an unknown or unmodelled asset
  is named, not run). Opening and closing make a history entry (the Back button works); every change of an input
  replaces the current one, so Back does not step through slider moves. `simulator_params.json` (310 kB) is fetched
  the first time the simulator opens, not with the page.
- **The panel.** It replaces the outage panel and moves to the top of the column, with "← Back to live". Top to
  bottom: presets; the asset (a search box over every asset, grouped by kind, accents ignored, arrow keys between
  results; unmodelled assets listed with their reason) or a click on the map; offline / run harder; size, duration,
  start date; Settings (extra LNG cover 0–100 %, transport lag 0–3 days with why 0 is the default, EU landing points
  only, the storage baseline with or without 2022). Then the result: one sentence (Simple: plain; Trader: the
  numbers), the landing-point table (Simple: today, change, after; Trader: today, lost, rerouted ≤, after), what stops
  more gas, the storage chart and key-date table (1 Feb, 1 Apr, 1 Nov; Trader adds the range), the arithmetic, the
  price range, the flags, and the assumptions.
- **Words.** "would", never "will" (tested on every asset and every flag); rerouted and extra gas are "up to"; the
  price range is the event study's ("In past outages of this size, the front-month price showed no clear reaction
  (range a% to b%)"), never a forecast. A storage gap outside the data uses the closest observed one, with the same
  note as Phase 4a. An uprate gets no price range (the event study looked at outages).
- **No band outside the data (Phase 4.6).** Out of the event study's range (size 10–86 mcm/d, duration 0.3–15 days)
  the price block shows no number and no band, not even a greyed one: "Outside the data: the largest outage in the
  sample was 86 mcm/d (Kårstø, 23 Sep 2024). The model can't say what a 158.3 mcm/d outage would do." (or the
  smallest, longest or shortest, by the same rule; Trader: "Outside the sample: max first-message volume 86 mcm/d
  …"). Why: β·L + γ·L·G is a straight line fitted to 10–86 mcm/d, and a 158 mcm/d outage (Troll or Kollsnes whole)
  is a different event, one the market has not had in the sample; a greyed band still reads as an answer, and a
  reader who skips the grey takes the number home. The flag list says the same with the range (A-sample). The
  outage named is the one at that end of the range (`range_events` in `simulator_params.json`).
- **Real outages beside the model (Phase 4.6).** Under the range, or in its place outside the data, "Closest real
  outages by size": up to three outages of the event study's main sample, nearest in first-message volume (ties: the
  more recent), each with its date, asset, size and what the front-month did by the first close after the news
  ("+5.0% (+1.77 EUR/MWh)"; "no clean price move" when the contract rolled that day). Every number comes from
  `event_study.json`'s `events` (copied unchanged into `simulator_params.json`): the main specification's own h = 1
  return, computed by the regression's code, and the closes in `prices.json`. Three real outcomes next to a band
  show how wide the spread of reactions is, which the band alone hides.
- **Planned and unplanned presets (Phase 4.6).** A planned outage is not a preset: the baseline is today's storage
  plus the average net injection of past gas years, which already include each year's maintenance season, so
  simulating planned work counts it twice; and the event study looked at unplanned outages only (A-planned). What
  is not planned is work that overruns, so the September preset is "Troll's September maintenance overruns by a
  week": Troll offline for 7 days from 19 September 2027, the day after its planned works end (2–18 September 2027,
  docs/domain.md).
- **When UK gas counts (Phase 4.6).** By default the UK's landing points count, and the storage sentence says so:
  "EU storage, counting gas meant for the UK (assuming the UK replaces it from the continent), would be …" (Trader:
  "pp EU storage, counting UK-bound gas"). With "EU landing points only" it says "EU storage" (A-eu).
- **Baseline without 2022 (Phase 4.6).** The ex2022 variant uses the complete gas years with no day in 2022
  (2023/24–2025/26) for its profile, its spread and its 5-year band alike. Its band used to take calendar years, so
  the set of years changed on 1 January and the gap jumped 7.5 points; now no variant jumps there (tested). The
  default ("all") is unchanged.
- **The map.** The live outage rings are hidden (the legend's ring line becomes the simulation key) and a banner
  says "Simulation: … Not live data." The cut asset is vermilion (#f06040): a dashed line for a pipeline, a ring for
  a node. Landing points that lose gas get a vermilion ring sized by the loss and a "−46.5" label on the side away
  from their own label; those that gain get a near-white ring and "+12.0". Lines rerouted or extra gas would use are
  near-white (#ebf5ff); where more cannot get through is yellow (#f0e442) and dotted. The three differ in lightness
  and dash as well as hue, so colour is never the only signal, and the panel lists the same things in words. The
  camera shows the whole North Sea, so the asset and the landing points it reaches are both in view.
- **Accessibility.** Opening moves focus to the panel's first line (without scrolling when opened from a link, so a
  phone shows the map first); "Back to live" returns focus to the button. The sentence is a live region. Inputs have
  labels; sliders say their value in words. The tour does not start over a shared simulation link. Reduced motion:
  camera moves are cuts, as everywhere. Lighthouse accessibility 100 (desktop and mobile; the simulator, the asset
  list and the methods page).
- **Methods page.** "How the simulator works" closes `#methods`, generated from the same file: how many capacities
  have a source, which assets cannot be modelled and why, every assumption in full, and the presets with their
  sizes, capacity sources and whether the event study's data covers them.

## Price outlook (Phase 4.7)

A block under the TTF chart: how far the current front-month contract has typically moved, from the last close to its
last trading day. Every number comes from `price_outlook.json` (docs/analysis.md, "Price outlook").

- **A range, not a line.** Nobody can call TTF's direction from public data, and the one fundamental model tried
  (storage) lost to "the price stays where it is" out of sample. A line would claim a direction the numbers do not
  have, and readers remember the line and forget the band. So the fan has no line through its middle: only the last
  close as a dot and the 50, 80 and 95% ranges opening from it.
- **Only to expiry.** The next contract is a different product (January gas is not February gas), and the step between
  them is the forward curve's to say. No source found lets the site show that curve, so the outlook stops at the
  current contract's last trading day. Just after a roll it covers about a month; on the last day there is no range,
  and the block says so.
- **The label** "Price outlook: a range, not a prediction or advice" is the block's title line, shown even when the
  block is folded. Never "will"; no number without its range.
- **"An 80% chance"** is used only while the 80% to-expiry range passes its backtest (Kupiec, 5%). If it stops passing,
  the sentence states the share of past ranges that held instead. The sentence says "closing between ... on" a date,
  not "by" it, because the range is about that day's close; the price can be outside it on the way.
- **Simple:** the sentence, the fan, the 80 and 95% ranges for 1 week and to expiry, and how often the 80% ranges held.
  **Trader:** the 50% range too, EWMA volatility with λ, and under "More detail" the backtest table, the challenger's
  verdict and why there is no forward curve.
- **The fan.** One hue (the site's gas cyan), denser where the ranges overlap, each edge drawn so the bands do not
  depend on shade alone. The x axis counts trading days. The crosshair gives a day's 80 and 95% range; the chart's
  label for screen readers gives all three at the last day.
- **Above the fold.** The lead (which holds the main range) and the fan end above 768 px at 1366×768 in both views,
  under the TTF chart. That is why this lead is one step smaller than the others and the table comes after the fan.
- **Methods page.** "Price outlook" is generated from the JSON: the freeze, the specification in brief, the backtest by
  year, the challenger and what the outlook does not claim.

## Navigation (Phase 4.5)

**The problem.** By Phase 4 every panel sat in one 320 px column: at 1366×768 the reader saw 696 px of a 2,485 px
column; storage started 905 px down, "What happens to the price?" 1,580 px down, and the simulator pushed the rest
further. On a phone the page was 3,199 px tall. The four numbers a trader asks for first were never on screen
together, and finding a section meant scrolling past the others (before: `data/raw/reports/phase-4.5/before-*.png`).

**Why a strip and tabs, not a better scroll.** The strip answers the 30-second question (how much is Norway sending,
what is offline, how full is storage, where is the price) without a click: four tiles, each the same number its
section shows (computed by the same helpers, tested equal on today's data), with its source and as-of on hover and
focus so no number travels without them. Tabs then make every section one click or one key (1-5) away, and showing
one section at a time lets it be wider (400 px instead of 320) and fit its lead sentence, main number and main chart
on one 1366×768 screen. The cost is that two sections are never side by side; the strip carries the cross-section
view instead. The long parts (Trader exit table, the event study's small multiples and estimates) sit under "More
detail", a native `<details>`. The tabs follow the WAI-ARIA tabs pattern (arrows, Home, End; one tab in the Tab
order), the shortcuts are ignored while typing, and About lists them. A single hash router keeps every old link
working (`#methods`, `#sim=...`) and makes Back, Forward and reload behave.

**The map follows the section**: the North Sea for Today, Europe for Storage and Price (storage and prices are
European), nothing for About, and Simulate keeps its own moves. Clicking an outage still flies to it. Opening a
section by its link does the same from the start (Phase 4.6): `#storage` and `#price` fly from the globe straight to
Europe, with no stop over the North Sea (reduced motion: a jump there).

**Find an asset** answers "what about Troll?" without knowing which section holds it: a search over the map's own
features (schematic links lead to their pipeline), a fly-to, and a small card with only what the site already has:
today's nomination at a landing point, the simulator's sourced capacity or "not modelled", the outages in force on
it, and "Simulate this".

**The phone: a bottom sheet.** The old phone page put the map on top and the panels under it, so reading a panel
hid the map and the tour scrolled the page back up. Now the map fills the screen under the top bar and the section
is a sheet over its bottom at three heights: peek (the section's title line and lead sentence, at most 184 px),
half, and full. Peek ends on a clean line (Phase 4.6): it stops under the last block that fits whole, so a chart is
shown whole or not at all, never cut through its labels. The camera centres its target in the map above the sheet
and the tab bar, and re-centres it when the sheet changes height between peek and half; at half every landing point
of the Today, Storage, Price and Simulate views stays above the sheet (tested on three phone sizes). "View as table" stays 8 px above the
sheet and is hidden with the map at full height. The simulation banner sits in the column
under the headline (Phase 4.7; it used to be drawn over it). The handle is a button ("Section panel: lead only. Show more"): a tap or Enter cycles the heights, a drag
snaps to the nearest. The tabs are a bar along the bottom with icons over their labels, the strip a row that scrolls
sideways, and the legend folds behind "Map key" so the map keeps its space. Picking an outage or an asset lowers the
sheet to peek so the map shows it. Reduced motion: the sheet changes height at once.

4.8: the search is an icon that opens into the box; the tabs' marker is a sliding pill ("Motion").

**The tour** keeps its four claims; each card now ends with one line naming the tile and tab it is about, and those
are outlined (amber, dashed) while it shows.

Look: unchanged palette, type scale and Simple/Trader views; hand-written CSS and components, no UI library.
Screenshots: `data/raw/reports/phase-4.5/after-*.png`.

## Motion (Phase 4.8)
A trader's tool should feel crisp, not playful. Something moves here only if the movement tells the reader something:
where a box came from, which tab is open now, that a click landed, that a number is new.

**The system.** Three durations and two curves, as CSS custom properties in `src/styles.css` `:root`; nothing on the
site writes a duration of its own (`src/ui/motion.test.tsx` checks).

| Token | Value | For |
|---|---|---|
| `--motion-fast` | 120 ms | press, hover, tooltips, anything closing |
| `--motion-base` | 200 ms | the pill, things opening, a number changing |
| `--motion-slow` | 320 ms | the loading shapes' slow breathing (three times this) |
| `--ease-out` | `cubic-bezier(0.2, 0, 0, 1)` | everything |
| `--ease-spring` | `cubic-bezier(0.34, 1.4, 0.64, 1)` | only the switch's knob: a little past the end and back |

Only `transform`, `scale`, `opacity` and colours move, so the browser does not lay the page out again on each frame.
Two exceptions: the search box's width (the tiles beside it have to make room) and the height of the phone's sheet (its
content is laid out for the height). No animation library: CSS transitions and keyframes only.

**Reduced motion** (`prefers-reduced-motion: reduce`): the last rule of the stylesheet switches every transition and
animation off, so each change is instant. React does not wait for exits, and the map has its own rules ("Globe").

**What moves, and why**
- **The pill** behind the open tab, in the phone's bar and behind Simple / Trader slides to the new item, so the eye
  follows it there. It has an outline as well as a tint, so the open tab is not marked by colour alone.
- **Switches** ("EU landing points only", "Show dismissed"): the knob stretches while pressed and settles across. A real
  checkbox underneath. Simple / Trader is a choice between two named views, not on/off, so it is not a switch.
- **Press**: buttons, tiles, tabs and presets shrink to 97 % while pressed. Text links and list rows do not. The focus
  ring is never removed.
- **Skeletons**: while the data loads the page shows its own layout with grey bars, then the content fades in over it.
  No spinner, and nothing jumps.
- **Boxes open from what opened them** and close back into it: the asset card from the search, a term's definition from
  the term, a tile's source from the tile, the map key and "More detail" from their own line, the simulator's asset list
  from "Change" (that one closes at once: the result takes its place).
- **The search** is an icon until it is wanted (a click or `/`), which leaves the key numbers more room. It closes
  when it is left empty, or on Escape (the first Escape closes the results, the next the box).
- **"Copy link"** beside the simulated asset (new: a scenario was always a link, but nothing said so) turns into "Link
  copied ✓" for 1.5 s, and says so to screen readers. Both labels share one cell, so nothing moves.
- **Numbers that change** (the key-number tiles, the simulator's sentence and price range): the old one slides out as
  the new one slides in. They never count up: the values in between are not in the data.

**Considered and left out**
- **Hold to confirm**: the site has no destructive action; every scenario is a URL and can be undone, so holding would
  only add friction.
- **Magnetic buttons**: they move targets away from where the eye and the pointer expect them, hurt precision and
  accessibility, and read as gimmicky in a trading tool.
- **Button-to-progress**: the simulator computes at once in the browser; a progress animation would fake work that is
  not happening.
- **Velocity tilt**: tilting cards draws the eye away from the numbers and can trigger motion sickness.
- **Liquid heart**: there is nothing to like or save on the site, and favourites are out of scope.
- **A pop-up for the presets**: the presets are always in view, so there is nothing to open. Folding them away to
  animate them would cost a click.

**One set of sizes.** The same pass put all spacing on one scale (2 / 4 / 8 / 12 / 16 / 24 / 48 px), corners on two radii
(4 px for controls, 8 px for panels, cards and dialogs; round things are fully round) and icons on 16 px (20 px in the
phone's tab bar). A test fails on a value off the scales. Dismissed outages were faded to 60 %, which took their small
text under 4.5:1; they are now in the tertiary grey instead (6.7:1).

## Performance
Smooth on a laptop; a simple fallback on mobile.

2.3: 60 frames a second with hardware WebGL (measured in headless Chromium on the D3D11 backend). Each animated
frame changes only uniforms (particle time, pulse size and opacity), no buffers. The animation stops when the tab
is hidden and never runs under reduced motion. Without a GPU (software WebGL) every frame redraws the whole globe
and the page manages about 1 frame a second; that is the price of animating at all, and such machines are rare.

4.8: still 60 frames a second with the spotlight, borders, comets and glow (median 16.7 ms, 95th percentile at most
16.8 ms, before and after, at 1x, 2x and 3x device pixels on an AMD Radeon laptop GPU). The main thread works 5 to 14 %
more per second than before (single runs), well inside the frame. The price is on a first visit: the browser compiles
two more shader programs before it can draw, so the page is busy for about 4.2 s instead of 3.5 s in total (three runs
each, an empty shader cache, wide spread). The browser keeps them for the next visit.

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
