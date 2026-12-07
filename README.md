# North Sea Gas Monitor

A live, interactive model of Norwegian gas exports to Europe. A Python pipeline pulls
Gassco outage messages (UMMs), ENTSOG pipeline flows and GIE AGSI+ storage data on a
schedule and writes static JSON; a React + deck.gl site reads only that JSON to show a 3D
map of the Norwegian network, a live outage feed, EU storage against its 5-year range, an
event study of how front-month TTF has reacted to unplanned outages, and a shock simulator
that turns a hypothetical outage into a storage path and a price band. Every number on the
site shows its source and as-of time.

**Status:** Phase 1 (pipeline skeleton). See [docs/plan.md](docs/plan.md).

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
| `web/` | Static site (React + Vite + TypeScript + deck.gl), not built yet |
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
python -m pipeline.run --job daily    # flows + storage (currently only logs)
python -m pipeline.run --job hourly   # outages: new Gassco UMMs -> data/history/gassco_umm_messages.csv
pytest                                # run the test suite
```

## Data sources

Gassco UMM, ACER, ENTSOG Transparency Platform, GIE AGSI+/ALSI (data courtesy of
Gas Infrastructure Europe), Norwegian Offshore Directorate. Details and licences in
[docs/data-sources.md](docs/data-sources.md).
