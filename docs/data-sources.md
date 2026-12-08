# Data sources and API notes

All inputs except TTF prices are free and official. Prices are the one open risk and get
settled in phase 0.

| Data | Source | Access | Refresh | Key quirks |
|------|--------|--------|---------|------------|
| Norwegian outages (live) | Gassco UMM | Public Atom web feed of UMMs (principles) | Hourly | Messages are updated and cancelled: keep one row per event id, latest version wins; keep `published_at` for the event study |
| Outage history (5 years) | ACER access point (Inside Information Access Point) | Manual XLSX export (1,000-row cap), unplanned from 2021-12; captcha-gated, beta. Exported 2026-12-06 to `data/raw/acer/` (gitignored) | One-off backfill | Messy free text. A Message ID can appear on several rows, but not as multiple intervals: in the 2026-12-06 export they are the same message listed once per event status (Active plus Dismissed/Inactive), published both before and after 2024-03-02, and one ID is used by two different messages (see `data/history/README.md`). Loaded to `data/history/acer_gassco_umm_messages.csv`; hand-check a sample |
| Pipeline flows | ENTSOG Transparency Platform | REST API, base `https://transparency.entsog.eu/api/v1/<endpoint>`; flows via `/operationaldata` (API manual v3.0); Python wrapper entsog-py | Daily | Energy units (kWh/d, GCV basis, 25 °C combustion; volumes in m3 at 0 °C: Regulation (EU) 2015/703 Art. 13). Older data is archived on a rolling basis ("more than 5 years old": TP Archives); on 2026-12-07 the API answered 404 for 2015 and 2018 but still served 2021-01. Intermittent HTTP 503s seen on 2026-12-07: retry with back-off. Several TSOs report the same Norwegian landing point: Dornum 3 times, part of Emden twice, while Emden's three TSO series are different shares; `pipeline/config/points.yaml` records which series are used and why (`scripts/entsog_point_evidence.py`). Operators publish the gas day in progress with a partial value, last updated before the day ended: left out. Probed 2026-12-08: per point the API also has Firm Technical (Interruptible Total is 0 at the German points), Allocation, Nomination and a daily GCV in kWh/Nm3 |
| EU storage | GIE AGSI+ | Free API, registration for a personal key (API docs); Python client gie-py | Daily (GIE stated 19:30 CET in 2016; **verify**) | Crediting GIE as the source is mandatory, or the key can be disabled. Checked 2026-12-08 (`pipeline/sources/gie.py`): every value is a string; `country=<ISO-2>` works (probe: DE); `total` counts the rows of one page, not the result; "no data" is status N with "-" values, and members without storage return LNG-style N rows; status E is not only recent days (1,672 of 2,532 EU days since 2020 were E). One request timed out at 30 s: timeouts are retried |
| LNG terminal send-out | GIE ALSI | Same key as AGSI+ if "both" is selected at registration | Daily | Per terminal and per country |
| Pipeline and field geometry | Norwegian Offshore Directorate open data | NLOD licence; main pipelines (TUF) as Shape/CSV, fields via FactMaps WFS/JSON | One-off, refresh rarely | Simplify geometry before shipping to the browser |
| LNG tankers (stretch) | aisstream.io | Free key, websocket `wss://stream.aisstream.io/v0/stream`; send the subscription within 3 seconds of connecting | Snapshot hourly | Beta, no uptime guarantee. Their docs say to consume it on the backend, never from the site. No LNG ship type in AIS, so a list of LNG carrier IMO numbers is needed |
| Weather (optional) | Open-Meteo | Free, no key (**verify** terms) | Daily | Heating degree days as a demand control |
| TTF front-month prices | Yahoo TTF=F via yfinance (unofficial; checked in notebook 00); fallback ICE Endex EOD history (paid) | No key, unofficial endpoint. Yahoo lists the contract on NYMEX (`NYM`), not ICE Endex | Daily (end of day) | Prefer settlement prices. No contract month per row: derive rolls from the expiry rule (2 business days before the delivery month; verify on ice.com). US trading calendar (US holidays have no row); many zero-volume flat bars in 2022; today's row is intraday |

## Rules for every source module

- Cache raw responses in `data/raw/` (gitignored), so reruns don't hit the APIs again.
- Retry with back-off, and fail loudly: a broken source must not overwrite good JSON
  with empty JSON.
- Write `as_of` and the source URL into `meta.json` for every dataset the site shows.
