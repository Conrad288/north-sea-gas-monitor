# North Sea Gas Monitor

**Live site: https://conrad288.github.io/north-sea-gas-monitor/**

The site shows the Norwegian gas network on a 3D globe: every pipeline and field, how much gas reached each
landing point in Europe on the latest gas day (mcm/d, from ENTSOG), and flow particles that show which way the
gas moves. Orange rings mark the outages in force right now, sized by the capacity they take away (Gassco's
urgent market messages); three panels give Norway's total exports over the last 90 days, EU storage against its
5-year range, and the list of outages in force and starting in the next week. Every figure names its source and
as-of time. The site is static: a scheduled pipeline writes JSON, and the site is rebuilt after each data run.

A live, interactive model of Norwegian gas exports to Europe. A Python pipeline pulls
Gassco outage messages (UMMs), ENTSOG pipeline flows and GIE AGSI+ storage data on a
schedule and writes static JSON; a React + deck.gl site reads only that JSON to show a 3D
map of the Norwegian network, a live outage feed, EU storage against its 5-year range, an
event study of how front-month TTF has reacted to unplanned outages, and a shock simulator
that turns a hypothetical outage into a storage path and a price band. Every number on the
site shows its source and as-of time.

**Status:** Phase 2 (map, outages and storage) is live; next, Phase 3 (event study). See [docs/plan.md](docs/plan.md).

## Folder overview

| Path | What lives there |
|------|------------------|
| `CLAUDE.md` | Rules Claude Code reads at the start of every session |
| `docs/` | Project brief, domain primer, data sources, architecture, analysis spec, build plan |
| `pipeline/sources/` | One module per data source: fetch + cache raw responses |
| `pipeline/transform/` | Unit conversion, topology join, aggregation |
| `pipeline/analysis/` | Event study and storage balance model |
| `pipeline/config/` | Hand-maintained config (`topology.csv`, `points.yaml`) |
| `pipeline/run.py` | CLI entry point: `python -m pipeline.run --job hourly\|daily` |
| `pipeline/tests/` | pytest suite (no network calls in tests) |
| `data/raw/` | Raw API cache (gitignored) |
| `data/public/` | JSON contracts the website reads |
| `notebooks/` | Exploration and the event-study write-up |
| `web/` | Static site (React + Vite + TypeScript + deck.gl); how it works in [docs/frontend.md](docs/frontend.md) |
| `.github/workflows/` | Scheduled pipeline runs and deploy |

## Setup (Windows, PowerShell)

Requires Python 3.12 and Git.

```powershell
git clone https://github.com/Conrad288/north-sea-gas-monitor.git
cd north-sea-gas-monitor
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
Copy-Item .env.example .env   # then add your API keys to .env
```

On macOS/Linux, activate with `source .venv/bin/activate` instead.

## Run

```powershell
python -m pipeline.run --job daily    # flows (ENTSOG) + storage (GIE AGSI+, needs GIE_API_KEY in .env)
python -m pipeline.run --job hourly   # outages: new Gassco UMMs -> data/history/gassco_umm_messages.csv
pytest                                # run the test suite
```

## Data sources

- **Network:** contains data under the Norwegian licence for Open Government data (NLOD),
  https://data.norge.no/nlod/en/2.0, distributed by the Norwegian Offshore Directorate (Sodir). Source: Sodir
  FactMaps, https://factmaps.sodir.no. Changed by North Sea Gas Monitor: geometry simplified and schematic lines
  added where Sodir has none.
- **EU storage:** Data: GIE (Gas Infrastructure Europe) AGSI+, https://agsi.gie.eu.
- **Pipeline flows:** ENTSOG Transparency Platform, https://transparency.entsog.eu.
- **Outages:** Gassco urgent market messages (https://umm.gassco.no), published under ACER's REMIT rules.
- **Land:** Natural Earth (public domain), https://www.naturalearthdata.com.

Details and licences in [docs/data-sources.md](docs/data-sources.md).
