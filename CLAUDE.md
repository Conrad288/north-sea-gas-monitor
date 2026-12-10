# North Sea Gas Monitor

Live interactive model of Norwegian gas supply to Europe: 3D network map, outage feed,
EU storage tracker, event study of TTF reactions to unplanned outages, shock simulator.
Portfolio project for commodity-trading interviews: correctness and clarity beat features.

## Current phase
Phase 4.5 done (navigation, 2026-12-10: key-numbers strip, section tabs, one hash router in web/src/ui/nav/,
asset search, phone bottom sheet; docs/design.md "Navigation"); next Phase 5 (polish & publish). Phase 4 (shock simulator, 2026-12-10): "Simulate an outage" on the site
(`#sim=` links; model in web/src/sim/, inputs in data/public/simulator_params.json, docs/design.md "Simulate an
outage"); near-term price candidates in docs/data-sources.md. Phase 3 (event study) done except the events hand-check
(docs/events-review.md, Conrad ticks it). Live at https://conrad288.github.io/north-sea-gas-monitor/ with the "What
happens to the price?" panel and its methods page (#methods). Spec, results, deviations and weaknesses:
docs/analysis.md (the main specification is frozen: changes go under "Deviations from the frozen spec"). Phase 2 (map,
outages, storage) done; site: docs/frontend.md; deploy: docs/architecture.md; topology.csv hand-checked 2026-12-09.

## Architecture
- pipeline/ (Python 3.12): sources/ fetch + cache -> transform/ -> analysis/ -> writes data/public/*.json
- web/ (React + Vite + TypeScript + deck.gl GlobeView, no MapLibre: see docs/design.md "Technical spike"; charts are
  hand-written SVG, see docs/design.md "Panels"): reads ONLY data/public/*.json (copied in by web/scripts/copy-data.mjs)
  and its own web/public/geo/
- .github/workflows/: hourly.yml (outages), daily.yml (flows, storage), deploy.yml

## Commands
- Run pipeline: python -m pipeline.run --job hourly|daily|topology
- Event study (by hand, Phase 3): python -m pipeline.run --job event_data (GIE history + data/history/events.csv,
  needs GIE_API_KEY), then python -m pipeline.run --job event_study (-> data/public/event_study.json)
- Tests: pytest pipeline/tests
- Frontend dev: cd web && npm run dev
- Frontend build: cd web && npm run build
- Frontend checks: cd web && npm run typecheck && npm run test (Node LTS, version in web/.nvmrc)

## Rules
- Never hardcode or commit API keys. Read them from env vars: GIE_API_KEY, AISSTREAM_API_KEY.
- The frontend never calls third-party APIs. Only static JSON from data/public/.
- JSON shapes are defined by pydantic models in pipeline/models.py. Do not change a contract
  without updating the model, the tests and the frontend types together.
- Units: flows mcm/d, storage TWh and % full, prices EUR/MWh. Store timestamps in UTC.
  Gas day = 06:00-06:00 CET. State every unit conversion factor in code with a comment and source.
- A failing source must not overwrite good JSON with empty or partial data. Fail loudly.
- Cache raw API responses in data/raw/ (gitignored).
- data/history/ holds committed snapshots of data the source will delete (e.g. ENTSOG's rolling archive): the one exception to raw data staying in data/raw/.
- Every dataset shown on the site has an entry in meta.json: name, as_of, source_url.
  Credit GIE (AGSI+/ALSI) wherever their data appears.
- Never invent endpoints, field names or data. If unsure, write a small probe script and show me the output.
- Python: readable pandas, type hints, docstrings that explain why. Add a test for every parser.
- Keep changes scoped to the task. Don't refactor unrelated code.
- Finish each task with: what changed, how to verify it, and any assumptions or open questions.
