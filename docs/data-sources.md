# Data sources and API notes

All inputs except TTF prices are free and official. Prices are the one open risk and get
settled in phase 0.

| Data | Source | Access | Refresh | Key quirks |
|------|--------|--------|---------|------------|
| Norwegian outages (live) | Gassco UMM | Public Atom web feed of UMMs (principles) | Hourly | Messages are updated and cancelled: keep one row per event id, latest version wins; keep `published_at` for the event study |
| Outage history (5 years) | ACER Inside Information Access Point | Public, ACER-collected UMMs from the past five years | One-off backfill | Messy free text; parse, then hand-check a sample |
| Pipeline flows | ENTSOG Transparency Platform | REST API, base `https://transparency.entsog.eu/api/v1/<endpoint>`; flows via `/operationaldata` (API manual v3.0); Python wrapper entsog-py | Daily | Energy units (kWh/d); identify the Norwegian entry points into each country by point and operator key |
| EU storage | GIE AGSI+ | Free API, registration for a personal key (API docs); Python client gie-py | Daily (GIE stated 19:30 CET in 2016; **verify**) | Crediting GIE as the source is mandatory, or the key can be disabled |
| LNG terminal send-out | GIE ALSI | Same key as AGSI+ if "both" is selected at registration | Daily | Per terminal and per country |
| Pipeline and field geometry | Norwegian Offshore Directorate open data | NLOD licence; main pipelines (TUF) as Shape/CSV, fields via FactMaps WFS/JSON | One-off, refresh rarely | Simplify geometry before shipping to the browser |
| LNG tankers (stretch) | aisstream.io | Free key, websocket `wss://stream.aisstream.io/v0/stream`; send the subscription within 3 seconds of connecting | Snapshot hourly | Beta, no uptime guarantee. Their docs say to consume it on the backend, never from the site. No LNG ship type in AIS, so a list of LNG carrier IMO numbers is needed |
| Weather (optional) | Open-Meteo | Free, no key (**verify** terms) | Daily | Heating degree days as a demand control |
| TTF front-month prices | Open: decide in phase 0 | Options: (a) NHH library Bloomberg/LSEG terminal, download history once and commit to the repo; (b) Yahoo Finance TTF ticker via yfinance (unofficial, check for gaps and roll dates); (c) paid vendor | Daily (end of day) | Prefer settlement prices; record how the front month rolls |

## Rules for every source module

- Cache raw responses in `data/raw/` (gitignored), so reruns don't hit the APIs again.
- Retry with back-off, and fail loudly: a broken source must not overwrite good JSON
  with empty JSON.
- Write `as_of` and the source URL into `meta.json` for every dataset the site shows.
