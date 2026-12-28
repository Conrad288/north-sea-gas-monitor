# Build plan

Six phases of roughly 8 hours a week, about 10 weeks in total. Phase 2 already gives a
showable product, so stopping early still leaves something for the CV. Target: phase 2 live
before leaving for Canada if exams allow, phases 3–5 during the exchange.

## Phase 0: setup and data check (week 1)

- [x] Repo, Python environment, Claude Code working on the laptop, CLAUDE.md in place
- [x] Keys: GIE (AGSI+ and ALSI), both return data in notebook 00 (2026-12-07); aisstream: moved to stretch
- [x] TTF price history source decided and the history downloaded: Yahoo `TTF=F` via yfinance,
      2021-06-01 to 2026-12-07, automated checks in notebook 00 pass. Caveats: Yahoo lists the contract
      on NYMEX, not ICE Endex; the spot-check closes still need comparing with published settlements by hand
- [x] `notebooks/00_data_check.ipynb` pulls a sample from every source. Notes: Gassco archive scrape
      blocked by bot protection (live Atom feed works; history comes from the ACER export); ACER page
      probe fails on the certificate check (data obtained by manual export); ENTSOG works with retries,
      and its 2021–2026 entry flows are snapshotted in `data/history/` before the rolling archive drops them

**Done when:** every source returns real data and the price question is settled.

- [x] **Phase 0 closed 2026-12-07.**

## Phase 1: pipeline skeleton (weeks 2–3)

- [x] Source modules for Gassco, ENTSOG and GIE, with caching and tests
- [x] pydantic models for the JSON contracts; `python -m pipeline.run` writes `data/public/`
- [x] GitHub Actions: hourly (outages) and daily (flows, storage)

**Done when:** the JSON updates on its own for 3 days in a row without failing.
Done 2026-12-21 (checked by Claude with `gh run list`): from 2026-12-14 to 2026-12-21 every daily run (16) and every
hourly run was green. Two red runs before that, both handled as designed: the 2026-12-11 hourly push race (two
triggers in one hour; fixed in Phase 4.6a) and the 2026-12-13 daily run, where ENTSOG answered HTTP 503 through all
five tries for point ITP-00126, so flows.json was left as it was, storage and prices were committed, and the run
failed loudly; the next night's run caught up. Two back-to-back hourly dispatches on 2026-12-21 (runs 50790582193,
50790585168) both ended green (no new data, so the re-run path stayed untouched; it is covered by
`pipeline/tests/test_commit_data.py`).

## Phase 2: map, outages and storage = MVP (weeks 3–5)

- [x] `topology.csv`: field → plant → pipeline → landing point, checked by hand (2026-12-09, evidence in `docs/topology-handcheck.md`)
- [x] `network.geojson` from Sodir geometry
- [x] 3D globe map (style: docs/design.md) with animated flows and outage markers
- [x] Storage tracker chart; source and as-of on every panel
- [x] Deployed at a public URL: https://conrad288.github.io/north-sea-gas-monitor/

**Done when:** a stranger can open the link and understand it in 30 seconds.

## Phase 2.5: live, and clear for everyone (2026-12-09)

Brief: `data/raw/prompts/phase-2.5-live-clear-for-everyone.md` (not committed). Report:
`data/raw/reports/phase-2.5-live-clear-for-everyone.md`.

- [x] Same-day Gassco exit nominations (`nominations.json`, hourly) and TTF front-month closes (`prices.json`,
      daily, labelled unofficial)
- [x] Live headline from today's nominations, with the measured ENTSOG figure shown separately (docs/design.md "Headline")
- [x] Outage freshness: "Gassco publishes only when something changes"; warn only when the pipeline stopped checking
      (`outages_checked_at`, docs/design.md "Freshness")
- [x] Map hierarchy: trunk and feeder tiers, quiet plant and hub labels; new palette and type scale, every text
      colour WCAG AA; a four-line legend; "Sources & credits"; TTF panel
- [x] Simple / Trader views, a four-card guided tour, a ten-term glossary (docs/frontend.md "Changing the words")
- [x] Accessibility: landmarks, keyboard, map summary and "View as table", colour never the only signal; Lighthouse
      accessibility 100
- [x] Hooks for Phases 3 and 4: an empty "What happens to the price?" panel (only with `event_study.json`), a
      disabled "Simulate an outage" button
- [x] Outage warning past 7 h instead of 3 h, and a 10-minute slack on the 6 h refresh, so a healthy quiet pipeline
      never trips it (docs/design.md "Freshness")
- [ ] Open: Yahoo's redistribution terms for the TTF series (in the report)

**Done when:** a trader can check every number in 30 seconds, and a student leaves having learned three things.

## Phase 3: event study (weeks 5–7)

- [x] Historical outages parsed (`data/history/events.csv`, Phase 3b)
- [ ] Historical outages hand-checked (`docs/events-review.md`: Conrad ticks the boxes)
- [x] Regression, robustness and placebo as in section 7 (see `docs/analysis.md`; frozen 2026-12-10, Phase 3c)
- [x] Methods page on the site (`#methods`, with the "What happens to the price?" panel, Phase 3d)

**Done when:** I can state the result, its uncertainty and its main weakness in five
sentences.

## Phase 4: shock simulator (weeks 7–9; done 2026-12-10)

Brief: `data/raw/prompts/phase-4-simulator.md` (not committed). Report: `data/raw/reports/phase-4-simulator.md`.

- [x] Balance model and `simulator_params.json`: Gassco's published pipeline capacities
      (`pipeline/config/capacities.csv`), the baseline storage path, the routing graph and the assumptions (Phase 4b);
      the model in `web/src/sim/`: rerouting by maximum flow with its bottleneck, storage via 11.111 kWh/Sm³, the event
      study's price range, every unknown flagged (Phase 4c)
- [x] Simulator panel: pick asset (map or list), size and duration; storage path and price band;
      assumptions panel; Simple/Trader words, `#sim=` links, keyboard and mobile; "How the simulator works" on the
      methods page; Lighthouse accessibility 100 (Phase 4d, docs/design.md "Simulate an outage")
- [x] Preset scenario: Troll offline in September (with Troll/Kollsnes 3 days, Nyhamna 2 weeks, Europipe II 1 week,
      Kårstø 5 days and Troll +10 mcm/d; extrapolations named)
- [x] Probe for a free near-term gas price (Phase 4e, docs/data-sources.md "Candidates"; nothing used yet)

**Done when:** every output can be traced back to an input and an assumption.

## Phase 4.5: navigation (done 2026-12-10)

Brief: `data/raw/prompts/phase-4.5-navigation.md` (not committed). Report: `data/raw/reports/phase-4.5-navigation.md`.
Why: docs/design.md "Navigation".

- [x] Key-numbers strip: Norway exports, outages in force, EU storage, TTF front-month; each opens its section, source
      and as-of on hover and focus (Phase 4.5a)
- [x] Sections as tabs: Today, Storage, Price, Simulate, About; WAI-ARIA tabs, keys 1-5 (Phase 4.5a)
- [x] Above the fold at 1366×768: each section's lead, main number and main chart; "More detail" for the rest (4.5a)
- [x] One hash router: `#today` ... `#about`, `#methods`, `#sim=...`; Back, Forward and reload (Phase 4.5a)
- [x] The map follows the section (Phase 4.5b)
- [x] Find an asset: search, fly-to, asset card, "Simulate this" (Phase 4.5b)
- [x] Phone: bottom tab bar, sideways strip, bottom sheet at three heights (Phase 4.5b)
- [x] Tour cards point at their tile and tab (Phase 4.5b)

**Done when:** the four key numbers are seen at once, any section is one click or key away, nothing is found by
scrolling.

## Phase 4.6: review fixes

Brief: `data/raw/prompts/phase-4.6-review-fixes.md` (not committed). Report:
`data/raw/reports/phase-4.6-review-fixes.md`. From Claude's review of Phases 4 and 4.5 (2026-12-13).

- [x] Queued data runs start from the branch tip; on a rebase conflict `scripts/commit_data.sh` re-runs the job on
      the new tip instead of failing (docs/architecture.md "Two runs, one tip"; Phase 4.6a). Phase 1 stays open: the
      daily run of 2026-12-13 22:41 UTC also failed (report)
- [x] Simulator honesty (Phase 4.6b; docs/design.md "Simulate an outage"): real outages beside the model
      (`events` in event_study.json, estimates unchanged); no number and no band outside the data, the sample's
      largest outage named instead; "Troll's September maintenance overruns by a week" replaces "Troll offline in
      September" (A-planned); the storage sentence says when UK gas is counted (A-eu); the ex2022 baseline on gas
      years, no jump on 1 January
- [x] Navigation follow-ups (Phase 4.6c; docs/design.md "Navigation"): `#storage` and `#price` open on Europe; on a
      phone the camera centres above the sheet and re-centres when it changes height; peek ends on a clean line
- [x] The Phase 4.5 browser checks as a Playwright suite in `web/e2e/` (`npm run e2e`), with the simulator's checks
      added, and a CI job on pushes touching `web/` (Phase 4.6d; docs/frontend.md "Browser tests")

## Phase 4.7: price outlook

Brief: `data/raw/prompts/phase-4.7-price-outlook.md` (not committed). Report:
`data/raw/reports/phase-4.7-price-outlook.md`.

- [x] Forward curve: five candidates probed, none may be shown on the site, so the outlook stops at the current
      contract's last trading day (Phase 4.7a; docs/data-sources.md "Candidates: TTF forward curve")
- [x] Specification frozen in docs/analysis.md before any number (Phase 4.7b)
- [x] `price_outlook.json`: the ranges, a rolling backtest with the Kupiec test, and a storage challenger against
      "the price stays where it is"; last step of the daily job (Phase 4.7c)
- [x] "Price outlook" on the Price tab and the methods page (Phase 4.7d; docs/design.md "Price outlook")
- [x] Left over from 4.6: no number and no band outside the data in the Price section's calculator; the phone's
      simulation banner no longer overlaps the headline (Phase 4.7d)

**Done when:** the Price tab says how far the price has typically moved, how often such ranges held, and never which
way the price goes.

## Phase 4.8: UI polish

Brief: `data/raw/prompts/phase-4.8-ui-polish.md` (not committed). Report: `data/raw/reports/phase-4.8-ui-polish.md`.

- [x] Europe in the light: spotlight, borders, country names, rim, "Back to Europe" (Phase 4.8a; docs/design.md "Europe
      in the light")
- [x] Smoother flow particles, same claims: comets, no loop seam, 42 km/s, cut and reroute transitions, chevrons under
      reduced motion (Phase 4.8a; docs/design.md "How the particles look")
- [x] Motion system and micro-interactions: pill tabs, toggles, press feedback, skeletons, popovers, search expand,
      copy confirmation, number roll (Phase 4.8b; docs/design.md "Motion")
- [x] CSS clean-up: one spacing scale, one radius scale, icon sizes, contrast (Phase 4.8b)

**Done when:** a first-time visitor sees at once that this is Norway and the North Sea, and nothing moves without a reason.

## Phase 5: polish and interview pack (week 10)

- [ ] README with architecture diagram, data sources, how to run
- [ ] 60-second screen recording or GIF for applications and LinkedIn
- [ ] Performance and mobile pass
- [ ] Talking points: the finding, the hardest problem, what I'd do with paid data

**Done when:** I've practised the 2-minute demo out loud.

## Stretch (only after phase 5)

LNG tanker layer with terminal send-out, UK/NBP view, weather-adjusted demand, alerts
when a large unplanned outage is published.
