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
│   ├── sources/              # gassco.py, entsog.py, gie.py, ais.py, prices.py
│   ├── transform/            # units.py, topology.py, aggregate.py
│   ├── analysis/             # event_study.py, balance_model.py
│   ├── config/               # topology.csv, points.yaml
│   ├── run.py                # python -m pipeline.run --job hourly|daily
│   └── tests/
├── data/
│   ├── raw/                  # gitignored cache
│   └── public/               # JSON the site reads
├── notebooks/                # exploration, event-study write-up
├── web/                      # React + Vite + TypeScript + deck.gl
│   └── src/{components,layers,lib}
└── .github/workflows/        # hourly.yml, daily.yml, deploy.yml
```

## JSON contracts

`data/public/`; the pipeline and the site both follow these, and any change is agreed in
the project chat first. The pydantic models in `pipeline/models.py` are the definition; timestamps
are UTC, ISO 8601 with a `Z`.

| File | Contents |
|------|----------|
| `meta.json` | `{generated_at, datasets: {<dataset id>: {name, as_of, source_url, history_source_url?, credit?}}}` (`MetaFile`); each job replaces only its own entry. `credit` is the attribution a source requires (storage: "Data: GIE (Gas Infrastructure Europe) AGSI+") |
| `network.geojson` | Fields, plants, pipelines, landing points, each with a stable id used across files |
| `outages.json` | `{generated_at, as_of, records: [{id, asset_id, asset_name, type: planned\|unplanned, start, end, volume_mcmd, published_at, updated_at, status, incident_id}]}` (`OutagesFile`). One record per UMM thread; `published_at` = first version, the rest from the latest; threads ending or updated in the last 90 days, with `volume_mcmd` > 0. Rules: `pipeline/transform/outages.py` |
| `flows.json` | `{generated_at, as_of, source: "ENTSOG Transparency Platform", unit: "mcm/d", conversion: {kwh_per_m3, reference, source_url}, latest_gas_day, norway_total_mcmd, points: [{landing_point_id, name, country, flow_mcmd, status: Confirmed\|Provisional, in_norway_total, note}], history: [{gas_day, norway_total_mcmd, points: {<landing_point_id>: flow_mcmd}}]}` (`FlowsFile`). Norwegian pipeline exports per landing point (ids in `pipeline/config/points.yaml`, which also holds the series behind each point, the evidence for them and the conversion factor). `latest_gas_day` = newest gas day on which every `in_norway_total` point has a value; history = the 90 gas days ending with it, oldest first; `null` where a point has no value, and a null total on such a day; `as_of` = end of the latest gas day in UTC; `country` is ISO 3166-1 (GB, not ENTSOG's UK). St. Fergus is published but not in the total (it includes UK-sector gas). Rules: `pipeline/transform/flows.py` |
| `storage.json` | `{generated_at, as_of, source: "GIE AGSI+", series: [{date, eu_twh, eu_pct, avg5y_pct, min5y_pct, max5y_pct, status: E\|C\|N}], by_country: [{country, name, date, twh, pct, status}]}` (`StorageFile`). `date` is the gas day ("YYYY-MM-DD"); series from 1 January of the previous year to the latest gas day; bands = mean/min/max of EU % full on the same day in the 5 previous calendar years, null if one is missing; `as_of` = end of the latest gas day in UTC; `by_country` = each EU member's latest day with data. Rules: `pipeline/transform/storage.py` |
| `event_study.json` | Coefficients, confidence intervals, n events, sample period, plot data |
| `simulator_params.json` | Price-impact coefficients, baseline storage path, demand profile, stated assumptions |
| `lng_vessels.json` (stretch) | `[{imo, name, lat, lon, speed, draught, destination, seen_at}]` |

## Stack

| Layer | Choice | Why |
|-------|--------|-----|
| Pipeline | Python 3.12, pandas, httpx, feedparser, websockets, pydantic | My strongest language; pydantic enforces the JSON contracts |
| Analysis | statsmodels, notebooks | Robust standard errors and readable output |
| Scheduling | GitHub Actions cron | Free; secrets stored in Actions |
| Frontend | React + Vite + TypeScript | TypeScript catches generated-code mistakes before I do |
| 3D map | deck.gl on MapLibre GL (free base map tiles) | PathLayer / TripsLayer for animated pipeline flow, ColumnLayer for storage, ScatterplotLayer / IconLayer for fields, outages and tankers |
| Charts | ECharts | Storage band, event-study plot, simulator output |
| Hosting | GitHub Pages or Vercel | Free static hosting |

## Gotchas

- GitHub disables scheduled workflows in public repos after about 60 days without
  repo activity (**verify**). Data could go stale while I'm in Canada, so plan a monthly
  commit or a keep-alive.
- Cron jobs can run late under load. Show `as_of` on the site, not "live".
- AIS: the job keeps the websocket open for a few minutes inside a NW Europe
  bounding box, then writes a snapshot.
