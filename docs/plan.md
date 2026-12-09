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

- [ ] Source modules for Gassco, ENTSOG and GIE, with caching and tests
- [ ] pydantic models for the JSON contracts; `python -m pipeline.run` writes `data/public/`
- [ ] GitHub Actions: hourly (outages) and daily (flows, storage)

**Done when:** the JSON updates on its own for 3 days in a row without failing.

## Phase 2: map, outages and storage = MVP (weeks 3–5)

- [x] `topology.csv`: field → plant → pipeline → landing point, checked by hand (2026-12-09, evidence in `docs/topology-handcheck.md`)
- [x] `network.geojson` from Sodir geometry
- [x] 3D globe map (style: docs/design.md) with animated flows and outage markers
- [x] Storage tracker chart; source and as-of on every panel
- [x] Deployed at a public URL: https://conrad288.github.io/north-sea-gas-monitor/

**Done when:** a stranger can open the link and understand it in 30 seconds.

## Phase 3: event study (weeks 5–7)

- [ ] Historical outages parsed and hand-checked
- [ ] Regression, robustness and placebo as in section 7 (see `docs/analysis.md`)
- [ ] Methods page on the site

**Done when:** I can state the result, its uncertainty and its main weakness in five
sentences.

## Phase 4: shock simulator (weeks 7–9)

- [ ] Balance model and `simulator_params.json`
- [ ] Simulator panel: pick asset, size and duration; storage path and price band;
      assumptions panel
- [ ] Preset scenario: Troll offline in September

**Done when:** every output can be traced back to an input and an assumption.

## Phase 5: polish and interview pack (week 10)

- [ ] README with architecture diagram, data sources, how to run
- [ ] 60-second screen recording or GIF for applications and LinkedIn
- [ ] Performance and mobile pass
- [ ] Talking points: the finding, the hardest problem, what I'd do with paid data

**Done when:** I've practised the 2-minute demo out loud.

## Stretch (only after phase 5)

LNG tanker layer with terminal send-out, UK/NBP view, weather-adjusted demand, alerts
when a large unplanned outage is published.
