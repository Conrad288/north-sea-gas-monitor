# Architecture and tech stack

A Python pipeline on a GitHub Actions schedule writes static JSON, and a React + deck.gl
site reads only that JSON. The live demo can't break because an API is down, and no key
ever reaches the browser.

**Data flow:** sources → `pipeline/sources/*` (fetch + cache) → `pipeline/transform/*`
(units, topology join) → `pipeline/analysis/*` (event study, balance model) →
`data/public/*.json` → `web/` (static site) → hosting.

## Repo layout

```
north-sea-gas-monitor/
├── CLAUDE.md                 # rules Claude Code reads every session
├── README.md
├── pyproject.toml
├── pipeline/
│   ├── sources/              # gassco.py, gassco_nominations.py, entsog.py, gie.py, ais.py, prices.py, controls.py
│   ├── transform/            # units.py, topology.py, aggregate.py
│   ├── analysis/             # events.py, storage_gap.py, market.py, event_study.py (Phase 3); simulator_params.py (Phase 4); price_outlook.py (Phase 4.7)
│   ├── config/               # points.yaml, topology_nodes.csv, topology.csv, asset_aliases.csv, capacities.csv, sim_junctions.csv
│   ├── run.py                # python -m pipeline.run --job hourly|daily|topology|event_data|event_study|simulator_params|price_outlook
│   └── tests/
├── data/
│   ├── raw/                  # gitignored cache
│   └── public/               # JSON the site reads
├── notebooks/                # exploration, event-study write-up
├── web/                      # React + Vite + TypeScript + deck.gl (docs/frontend.md)
│   └── src/{data,map,sim,ui,types}
└── .github/workflows/        # ci.yml, hourly.yml, daily.yml, deploy.yml
```

## JSON contracts

`data/public/`; the pipeline and the site both follow these, and any change is agreed in
the project chat first. The pydantic models in `pipeline/models.py` are the definition; timestamps
are UTC, ISO 8601 with a `Z`.

| File | Contents |
|------|----------|
| `meta.json` | `{generated_at, checked_at?, outages_checked_at?, datasets: {<dataset id>: {name, as_of, source_url, history_source_url?, credit?}}}` (`MetaFile`); each job replaces only its own entry. `generated_at` = last time a dataset entry was written. `checked_at` = last daily-job run in which at least one dataset succeeded, set even when no data changed (whole seconds); the hourly job keeps it as it is; absent until the first such run. `outages_checked_at` = last hourly run in which the outage step succeeded (whole seconds): written on every such run that changed a file anyway (it then rides on a commit the run makes regardless), otherwise only once the stored value is 6 h old less a 10-minute slack (the sixth hourly run, even one that starts a few seconds early), so a run that changes nothing else commits at most once every six hourly runs (`publish.mark_outages_checked`); the site warns when it is more than 7 h old; the daily job keeps it as it is. So `checked_at` and `outages_checked_at` say the pipeline is alive, each `as_of` how new that dataset's data is. `credit` is the attribution a source requires (storage: "Data: GIE (Gas Infrastructure Europe) AGSI+") |
| `network.geojson` | GeoJSON `FeatureCollection` with foreign members `{generated_at, as_of}` and `features: [{type: "Feature", geometry, properties: {id, type: field\|plant\|pipeline\|landing_point\|group\|hub, name, country, geometry_quality: sodir\|schematic\|none, source, source_url, members, part_of, gassled, status, direction: downstream\|unknown\|null, tier: trunk\|feeder\|null}}]` (`NetworkFile`, `NetworkFeatureProperties`); every key always present, `null` where it does not apply. `id` = the stable id of `pipeline/config/topology.csv` (landing points: the ids of `points.yaml`); outages join to it through `pipeline/config/asset_aliases.csv` (every UMM `asset_name` -> an id or `unmapped`). Geometry: WGS 84 [lon, lat]; fields Polygon/MultiPolygon, plants, hubs and landing points Point, pipelines MultiLineString (Sodir) or LineString (schematic), groups `null`. `geometry_quality`: `sodir` = Sodir FactMaps geometry, simplified (Douglas-Peucker 0.0005°, 4 decimals); `schematic` = a straight line where Sodir has no track (UK lines, onshore ends, T-connections); `none` = groups. `country` (ISO 3166-1, as `points.yaml`) only on landing points; `members` only on groups (the ids that are `member_of` it); `gassled` (bool) only on pipelines, links included, from topology.csv's `gassled` column (which every row has and all rows using a pipeline must agree on): true means the route exports through Gassled (Gassco's system), not that Gassled owns the line, so e.g. the Troll and Ormen Lange field lines are true because their gas exports through Gassled, and false marks routes outside Gassled (FLAGS, FUKA into SEGAL, the Snøhvit line to Melkøya LNG); `status` only on fields: Sodir's activity status as published (e.g. "Producing", "Shut down"); a `hub` is a platform where gas changes pipeline (Draupner S/E), named in a via chain where a source states the hop; `part_of` only on schematic link features `<pipeline>--<node>` that close a gap of more than 1 km between a pipeline's Sodir end and a node it reaches. `direction` only on pipelines (links included): `downstream` = every part's coordinates run the way the gas moves (first point upstream), read from topology.csv's via chains: in a row, each pipeline runs from the end nearer the previous node to the end nearer the next one; processing, gas_export and the one gas_import row (gas sent to Gina Krog) orient, member_of rows do not; a part whose two ends are within 1 km (a stub or small loop in Sodir's track) has no direction and is left as it is. `unknown` = rows disagree or a part is in no orienting row (today tampen-link and gjoea-gassror, used only in member_of rows); its coordinates are as Sodir has them. Orienting changes only the order of the coordinates, never their values. `tier` only on pipelines (links take their pipeline's; Phase 2.5): `trunk` = a member of `gassled-area-d`, the last pipeline of a row ending at a landing point, Polarled, Langeled North, or the rich-gas lines into Kårstø (Åsgard Transport, Statpipe rich gas; Phase 3a); `feeder` = every other pipeline (`pipeline/transform/topology.py`, `pipeline_tiers`). The site draws trunks bright and wide, feeders thin and faint. `as_of` = newest Sodir "date updated" among the records used. Compact JSON, at most 2,000,000 bytes. Written by the manual `--job topology`; rules: `pipeline/transform/topology.py` |
| `outages.json` | `{generated_at, as_of, records: [{id, asset_id, topology_id, asset_name, type: planned\|unplanned, start, end, volume_mcmd, published_at, updated_at, status, incident_id}]}` (`OutagesFile`). One record per UMM thread; `asset_id` = slug of the published name (one per spelling); `topology_id` = the network.geojson id of the asset, from `pipeline/config/asset_aliases.csv`, which is what the site joins on (e.g. "Gina Krog Import" -> `gina-krog-gassimport`, every Hammerfest spelling -> `hammerfest-lng`); an asset name missing from asset_aliases.csv, or an outage on an alias to `unmapped`, fails the hourly job; `published_at` = first version, the rest from the latest; threads ending or updated in the last 90 days, with `volume_mcmd` > 0. Rules: `pipeline/transform/outages.py` |
| `flows.json` | `{generated_at, as_of, source: "ENTSOG Transparency Platform", unit: "mcm/d", conversion: {kwh_per_m3, reference, source_url}, latest_gas_day, norway_total_mcmd, points: [{landing_point_id, name, country, flow_mcmd, status: Confirmed\|Provisional, in_norway_total, note}], history: [{gas_day, norway_total_mcmd, points: {<landing_point_id>: flow_mcmd}}]}` (`FlowsFile`). Norwegian pipeline exports per landing point (ids in `pipeline/config/points.yaml`, which also holds the series behind each point, the evidence for them and the conversion factor). `latest_gas_day` = newest gas day on which every `in_norway_total` point has a value; history = the 90 gas days ending with it, oldest first; `null` where a point has no value, and a null total on such a day; `as_of` = end of the latest gas day in UTC; `country` is ISO 3166-1 (GB, not ENTSOG's UK). St. Fergus is published but not in the total (it includes UK-sector gas). Rules: `pipeline/transform/flows.py` |
| `storage.json` | `{generated_at, as_of, source: "GIE AGSI+", series: [{date, eu_twh, eu_pct, avg5y_pct, min5y_pct, max5y_pct, status: E\|C\|N}], by_country: [{country, name, date, twh, pct, status}]}` (`StorageFile`). `date` is the gas day ("YYYY-MM-DD"); series from 1 January of the previous year to the latest gas day; bands = mean/min/max of EU % full on the same day in the 5 previous calendar years, null if one is missing; `as_of` = end of the latest gas day in UTC; `by_country` = each EU member's latest day with data. Rules: `pipeline/transform/storage.py` |
| `nominations.json` | `{generated_at, as_of, source: "Gassco", unit: "mcm/d", gas_day, updated_at, exits: [{id, kind: landing_point\|segal\|other, name, gassco_name, country, nomination_mcmd, in_norway_total, note}], ncs_total_mcmd, norway_total_mcmd}` (`NominationsFile`). Gassco's aggregated exit nominations for the gas day in progress (https://umm.gassco.no/realTimeAtom.xml, updated every 5 minutes), one row per exit in the feed's order, values as published (MSm3 per gas day = mcm/d). Landing points carry `points.yaml`'s id, name, country and `in_norway_total`; SEGAL and "other" keep their own rows. Two totals: `ncs_total_mcmd` = Gassco's "Sum Exit Nominations NCS" as published (all exits: the six points, St Fergus/Vesterled, SEGAL, other); `norway_total_mcmd` = our sum of the six `in_norway_total` points, the definition of `flows.json`'s `norway_total_mcmd`, so nominated and measured compare like for like. `updated_at` = `as_of` = the feed's `<updated>` in the run that first saw these values; a run with the same gas day and values writes nothing. Also kept, one row per gas day and exit, in `data/history/gassco_nominations_daily.csv`. Written by the hourly job; rules: `pipeline/sources/gassco_nominations.py`, `pipeline/transform/nominations.py` |
| `prices.json` | `{generated_at, as_of, source: "Yahoo Finance TTF=F", label, unit: "EUR/MWh", series: [{date, close, is_roll_day}]}` (`PricesFile`). TTF front-month end-of-day closes from 2021-01-04, unofficial (Yahoo `TTF=F` via yfinance); trading days on Yahoo's (US) calendar, oldest first; a close is published from 10:00 UTC the next day, when it is final (before that Yahoo still revises it), so the 22:41 UTC run publishes the previous trading day's; closes rounded to 3 decimals. `is_roll_day` = first row after a front-month expiry (ICE Endex: two business days before the delivery month), so that row's change compares two contracts. `as_of` = the last trading day at 00:00 UTC. meta.json's `credit` holds the label the site shows. Written by the daily job; rules: `pipeline/sources/prices.py` |
| `event_study.json` | `{generated_at, as_of, frozen_on, frozen_commit, spec, findings, sample, main, horizons, calculator, event_time, robustness, placebo, permutation, power, post_hoc}` (`EventStudyFile`; Phase 3). The TTF front-month's reaction on the day Gassco first announced an unplanned outage, from the specification frozen in `docs/analysis.md` on `frozen_on` (`frozen_commit`, 40-hex) before any estimate. `spec`: the frozen main specification in 3–8 plain lines, built from the constants the code uses; `findings`: 3–8 lines: what the result does and does not show (five lines), then the three main weaknesses (Phase 4a), written from the file's own numbers (the model rejects any line with "will"). `sample`: first and last day 0, `n_events`, `threshold_mcmd`, `overlap_window_days`, the day-0 `cutoff` ("17:05 Europe/Amsterdam") and `counts` (the funnel from UMM threads to the main sample, step by step). Each estimate (`main`, `horizons` h = 1/3/5, the `robustness` rows, `placebo`, `post_hoc`): `{id, label, h, n, beta, gamma, r2, se_type: hc3\|cluster, n_clusters, dropped: {roll, controls, other}, max_leverage, units: pct_per_10_mcmd\|pct_per_10_mcm, note, significant}`; `beta` and `gamma` are `{estimate, se, ci_low, ci_high, p}` in % of the price per 10 mcm/d (γ per percentage point of storage gap), 95% t-based bands; `significant` = β's band excludes 0. `calculator`: α, β, γ, their 3 × 3 covariance, `df_resid`, `t_critical`, the observed ranges of outage size and storage gap, the median outage and today's gap (`today_gap_pp`, `today_gap_day`) for the site's sliders. `event_time`: mean cumulative move days −5..+10 relative to the close of day −1 with a 2,000-draw bootstrap band, for the main sample and the planned placebo. `permutation`: random-date βs (2,000 draws). `power`: the smallest effect found 80% of the time. `as_of` = the last close used. Written by the manual `--job event_study`; rules: `pipeline/analysis/event_study.py` |
| `simulator_params.json` | `{generated_at, as_of, nodes, edges, exits, assets, capacities, nominations, baseline, conversion, price, assumptions}` (`SimulatorParamsFile`; Phase 4). The shock simulator's inputs, built by `--job simulator_params` and refreshed by the daily job; `as_of` = storage.json's. `nodes`: the routing graph's nodes `{id, name, kind: field\|plant\|group\|hub\|landing_point\|junction, capacity_mcmd, capacity_id, on_map, sole_supply_of, note}` (topology nodes, the junctions of `pipeline/config/sim_junctions.csv`, and `segal`, the St Fergus terminal FLAGS and FUKA land at). `edges`: `{id, kind: pipeline\|inlet\|link, from_node, to_node, asset_id, capacity_mcmd, capacity_id, sole_supply_of}`, the union of topology.csv's routes (every flow row walks through them; every edge is used). `sole_supply_of`: the exits every route to which passes this node or edge. `exits`: `{id, name, country, eu, nomination_mcmd}` (the landing points of points.yaml, then SEGAL; nominations from nominations.json on `nominations.gas_day`). `assets`: what the simulator can pick, `{id, name, kind, modelled, reason, nodes, edges, capacity_mcmd, capacity_text, capacity_ids, reaches, sole_supply_of, can_uprate}`; an unknown capacity means not modelled (`reason` says why). `capacities`: `pipeline/config/capacities.csv` row by row (`CapacityRecord`: every number with its basis, source, source_url, page_line and as_of; unknown = null with a note starting "unknown"). `nominations`: `{gas_day, as_of, source_url, other_mcmd, ncs_total_mcmd}`. `baseline`: `{start_day, start_twh, start_pct, capacity_twh, capacity_day, key_dates: [{date, label}], variants: [{id: all\|ex2022, label, gas_years, spread_years, band_note, days: [{date, twh, pct, low_pct, high_pct, avg5y_pct, min5y_pct, max5y_pct}]}], source_url, credit}`: today's EU level plus the mean net injection per calendar day over the last 5 complete gas years (or without 2022), to the 1 Nov after the next 1 Apr; `low_pct`/`high_pct` = the lowest and highest path from each gas year's own profile; the 5-year band as in storage.json. `conversion`: `{kwh_per_sm3: 11.111, twh_per_mcm: 0.011111, source_url, source_quote}`. `price`: event_study.json's calculator (α, β, γ, 3 × 3 covariance, `t_critical`, ranges of outage size and storage gap) plus `duration_range_days` (expected durations in the main sample, without the event that is not news), `first_day0`, `last_day0`, `n_events`. `assumptions`: `[{id: A-..., label, value, detail, source, source_url}]`, the simulator's Assumptions panel (no line with "will"). Loaded by the site only when the simulator opens (`loadSimulatorParams`). |
| `price_outlook.json` | `{generated_at, as_of, title, frozen_on, frozen_spec_commit, spec, not_claimed, close_date, close, contract, volatility, horizons, fan, backtest, challenger, forward_curve, forward_curve_reason}` (`PriceOutlookFile`; Phase 4.7). How far the current TTF front-month contract has typically moved, as ranges around the last close, from the specification frozen in `docs/analysis.md` (`frozen_spec_commit`, 40-hex) before any number. `as_of` = the last close's day. `contract`: `{started_on, delivery_month, label, expected_last_trading_day, trading_days_left}`. `volatility`: EWMA (`lam` 0.94), daily and annualized %, the realized 3-month figure, and the standardized-return `quantiles`. `horizons`: `5d` then `expiry`, each `{h, target_date, bands: [{level: 50\|80\|95, low, high}]}` in EUR/MWh, or no bands and an `unavailable_reason`. `fan`: the same bands for every trading day up to expiry. `backtest.rows`: coverage, mean width, Kupiec test and coverage by year per horizon and level. `challenger`: the storage model against the random walk, the pre-set `rule`, `shown`, `verdict`, and `forecasts` only when shown. `forward_curve` is always null, with the reason. The model rejects any text with "will". |
| `lng_vessels.json` (stretch) | `[{imo, name, lat, lon, speed, draught, destination, seen_at}]` |

## Stack

| Layer | Choice | Why |
|-------|--------|-----|
| Pipeline | Python 3.12, pandas, httpx, feedparser, websockets, pydantic | My strongest language; pydantic enforces the JSON contracts |
| Analysis | statsmodels, notebooks | Robust standard errors and readable output |
| Scheduling | GitHub Actions cron | Free; secrets stored in Actions |
| Frontend | React + Vite + TypeScript | TypeScript catches generated-code mistakes before I do |
| 3D map | deck.gl GlobeView, no MapLibre (the 2.2 spike in docs/design.md says why): 3D globe, self-hosted Natural Earth land (`web/public/geo/`, no third-party tiles) | PathLayer / TripsLayer for animated pipeline flow, ColumnLayer for storage, ScatterplotLayer / IconLayer for fields, outages and tankers |
| Charts | Hand-written SVG (2.3; ECharts tree-shaken was 186 kB gzip for two small charts, docs/design.md "Panels"). Kept for the event-study small multiples (Phase 3). Revisit for the simulator output | Norway sparkline, storage band, event-time curves |
| Hosting | GitHub Pages (2.4), https://conrad288.github.io/north-sea-gas-monitor/, built and published by `deploy.yml` | Free static hosting, deployed by the same Actions that write the data |

## Automation

GitHub Actions runs the pipeline on a schedule and commits what it writes to `main`. The site reads
the committed JSON.

| Workflow | When (cron in UTC) | Oslo time | Runs | Secret |
|----------|--------------------|-----------|------|--------|
| `ci.yml` | every push and pull request to `main` | | job `test`: `pip install -e ".[dev]"`, `pytest`; job `web` (in `web/`): `npm ci`, `npm run typecheck`, `npm run test`, `npm run build`; job `e2e` (only when the push touched `web/`, decided by job `changes`): `npm ci`, Chromium from the cache or `npx playwright install --with-deps chromium`, `npm run e2e` (docs/frontend.md "Browser tests") | none |
| `hourly.yml` | `23 * * * *`, minute 23 of every hour | hh:23 all year | `python -m pipeline.run --job hourly` (outages, then same-day nominations; each runs if the other fails) | none |
| `daily.yml` | `41 22 * * *` | 23:41 in winter (CET), 00:41 in summer (CEST) | `python -m pipeline.run --job daily` (storage, flows, TTF prices, simulator inputs, price outlook) | `GIE_API_KEY`, in the job step's env only |
| `deploy.yml` | a push to `main` touching `web/**`; by hand; when "Hourly outages" or "Daily storage and flows" completes successfully (`workflow_run`) | | in `web/`: `npm ci`, `npm run build` with `BASE_PATH=/north-sea-gas-monitor/`; `upload-pages-artifact` + `deploy-pages` | none (permissions `contents: read`, `pages: write`, `id-token: write`) |

**The trigger chain:** cron-job.org → `hourly.yml` / `daily.yml` → `workflow_run` → `deploy.yml`.
1. Two triggers start each data workflow. An external scheduler (cron-job.org) starts `hourly.yml` at hh:23 and
   `daily.yml` at 22:41 UTC through GitHub's `workflow_dispatch` API (the Actions log shows the hourly ones at
   hh:23:11 since 2026-12-09 09:23 UTC, the daily ones at 22:41 every day since 2026-12-09). GitHub's own
   `schedule` fires too, but late and irregularly: from 2026-12-09 to 12-14 the hourly cron ran 1-2 times a day
   (out of 24), and the 22:41 daily one started between 07:04 and 11:57 UTC the next morning. When it does fire
   in the same minute as cron-job.org, the shared `data-writer` group keeps the two runs from overlapping, and
   "Two runs, one tip" below keeps the second from failing. The schedule and the token live in cron-job.org, not
   in this repository.
2. The data job runs the pipeline and commits `data/public/` (above).
3. When "Hourly outages" or "Daily storage and flows" completes successfully, `workflow_run` starts
   `deploy.yml`. It checks out `main`, rebuilds the site with the new JSON and publishes it. If the data job
   committed nothing, `main` is still at the commit the job ran on (`github.event.workflow_run.head_sha`), and
   the deploy skips the build. A data job that ends red (failed, or the quarantine grew) starts no deploy; the
   next green one publishes whatever was committed meanwhile.
4. Deploys share `concurrency: {group: pages, cancel-in-progress: true}`, so a newer one replaces one still
   running.

- **Why these times:** minute 23 instead of :00 because GitHub delays top-of-hour runs under load. The
  daily run comes after GIE's 23:00 CET update. Any run can still start late (see Gotchas).
- **What gets committed:** after the job, `scripts/commit_data.sh` (shared by both workflows) runs
  `git add data/public data/history` and nothing else (the `data/raw/` cache stays on the runner). No changes
  means no commit. Otherwise the bot commits as `github-actions[bot]` with "data: hourly update <UTC timestamp>"
  or "data: daily update <UTC date>", then fetches, rebases on the branch and pushes, up to 3 tries, never
  `--force`. The daily job moves `meta.json`'s `checked_at` on every run in which a dataset succeeded, so there
  is at least one commit a day.
- **Two runs, one tip:** the group queues the second of two runs started together, but a queued run used to
  check out `github.sha`, the commit when it was *triggered*, not the branch tip when it *starts*. If the first
  run pushed while the second waited, the second rebuilt the same files (meta.json, nominations.json, the
  nominations history) from stale data and its rebase conflicted three times: run 48763147290 on 2026-12-11
  10:23 UTC, after the cron-job.org run had pushed e4f452e at 10:23:49. Nothing was lost (the other run had
  written that hour), but it recurs whenever both triggers fire together. Two fixes (Phase 4.6a): both workflows check
  out `ref: ${{ github.ref_name }}`, the tip when the job starts; and if a rebase still conflicts (the other run
  pushed during this one), `scripts/commit_data.sh` aborts it, resets to `origin/main`, runs the same job again
  there (its command is the script's argument; daily.yml gives that step `GIE_API_KEY` for it) and commits what
  that run changes. A re-run that changes nothing ends green with "another run already wrote this data"; a re-run
  that fails still commits what it wrote and turns the run red. Regenerating beats merging: the files are the
  job's output, and a hand-merged JSON would match no source. `pipeline/tests/test_commit_data.py` plays the race
  with a bare remote, two clones and a stub job.
- **No overlap:** both data workflows use `concurrency: {group: data-writer, cancel-in-progress: false}`,
  so they never run or push at the same time. GitHub keeps at most one run pending per group: a run
  queued behind a running one replaces an older pending run, which shows as cancelled.
- **Bot commits don't trigger CI:** pushes made with the workflow's `GITHUB_TOKEN` start no other
  workflow, so `ci.yml` runs only on human pushes. That is why the bot commits only data files, and why
  `deploy.yml` listens for the data workflows' completion (`workflow_run`) instead of their pushes.
- **How failures surface:** the job step may fail without stopping the workflow. The commit step always
  runs, so whatever succeeded is still committed: the pipeline never writes partial JSON, and the daily
  job writes each dataset that succeeded. Then a last step fails the run, which turns it red, and
  GitHub notifies the workflow's creator (scheduled runs: whoever last changed the cron line). The
  hourly run also fails if `data/history/gassco_atom_quarantine/` gained files: it names them in a
  `::warning::` (the files are committed, ready for a parser fix). The traceback is in the "Run ... job"
  step's log. On the site, a stale `checked_at` means the daily job is failing as a whole. A fresh
  `checked_at` with an old `as_of` means that source is quiet or its step is failing.
- **Topology is not scheduled:** `python -m pipeline.run --job topology` is run by hand when the config in
  `pipeline/config/` (topology_nodes.csv, topology.csv, asset_aliases.csv) changes. It fetches the Sodir layers
  into `data/raw/sodir/`, validates the config against `points.yaml`, the committed UMM stores and the Sodir
  records (every violation is listed, nothing is written if there is one), then writes `network.geojson` and its
  `meta.json` entry (with Sodir's NLOD credit). `scripts/build_topology_review.py` rebuilds the hand-check sheet
  `docs/topology-review.md`. If a new UMM `asset_name` appears, the job fails until the name is in
  `asset_aliases.csv`; the scheduled jobs are not affected.
- **The event study is not scheduled (Phase 3):** `python -m pipeline.run --job event_data` (needs `GIE_API_KEY`)
  refreshes `data/history/gie_eu_daily.csv` and `data/history/events.csv` and the hand-check sheet
  `docs/events-review.md`; `python -m pipeline.run --job event_study` estimates from those, `prices.json` and the
  cached Brent and EUA closes (`pipeline/sources/controls.py`, Yahoo `BZ=F` and `CO2.L`, fetched into
  `data/raw/prices/` when no cache exists) and writes `event_study.json` and its `meta.json` entry (credit:
  Gassco UMM / ACER REMIT, Yahoo Finance unofficial, and GIE AGSI+ for the storage gap). Same results for the same
  inputs: every random draw uses one fixed seed. The site shows the panel and `#methods` only while meta.json
  lists `event_study`.
- **The simulator's inputs (Phase 4):** `python -m pipeline.run --job simulator_params` builds
  `simulator_params.json` from committed files only (`pipeline/config/capacities.csv`, `sim_junctions.csv`, the
  topology, `data/history/gie_eu_daily.csv` and `events.csv`, and storage.json, nominations.json and
  event_study.json): no key, no request. The daily job runs it after storage, so the baseline
  starts from the level just written; it fails, and leaves the file as it was, if a route in topology.csv cannot be
  walked through the graph. `pipeline/config/capacities.csv` is written by `scripts/build_capacities.py` (one-off,
  from Gassco's 2024 capacity table PDF and the UMM history; the PDF is cached in `data/raw/gassco_capacity/`).
- **The price outlook (Phase 4.7):** `python -m pipeline.run --job price_outlook` builds `price_outlook.json` from
  committed files only (prices.json, `data/history/gie_eu_daily.csv`, storage.json): no key, no request, about 10
  seconds. It is the daily job's last step, after prices and storage. If it fails, the old file stays and the run
  turns red. The contract boundaries are prices.json's roll days; the backtest is redone in full every day.
- **Run manually:** github.com → Actions → "Hourly outages", "Daily storage and flows" or "Deploy site" → Run
  workflow (branch `main`), or `gh workflow run hourly.yml` / `daily.yml` / `deploy.yml`. Locally:
  `python -m pipeline.run --job hourly|daily`, which reads `.env`. Pull before committing anything
  under `data/` from a laptop: the bot commits there every hour.

## Gotchas

- In a public repo GitHub disables scheduled workflows after 60 days without repository activity
  (verified 2026-12-08 in GitHub's docs, "Disabling and enabling a workflow"). The daily job's
  `checked_at` commit keeps the repo active every day, so this only matters if the daily job fails
  completely for 60 days.
- Cron jobs can run late under load. Show `as_of` on the site, not "live".
- AIS: the job keeps the websocket open for a few minutes inside a NW Europe
  bounding box, then writes a snapshot.
