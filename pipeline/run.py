"""Pipeline entry point.

Usage:
    python -m pipeline.run --job hourly   # outages (Gassco UMM feed) and same-day nominations (Gassco), independently
    python -m pipeline.run --job daily    # storage (GIE AGSI+), flows (ENTSOG), TTF prices (Yahoo), simulator inputs,
                                          # price outlook
    python -m pipeline.run --job topology # network.geojson from Sodir + pipeline/config (by hand only)
    python -m pipeline.run --job event_data  # Phase 3: GIE EU history + events.csv in data/history/ (by hand only)
    python -m pipeline.run --job event_study # Phase 3: the estimates -> data/public/event_study.json (by hand only)
    python -m pipeline.run --job simulator_params  # Phase 4: the shock simulator's inputs (also a daily step)
    python -m pipeline.run --job price_outlook  # Phase 4.7: the TTF price outlook (also the daily job's last step)

hourly and daily match the two GitHub Actions schedules described in docs/architecture.md. topology is not
scheduled: the network changes rarely, and its config is checked by hand, so it runs when that config changes.
A job that fails (fetch error, a response that is not the expected data) logs the error and the
process exits with code 1, so the scheduler shows the run as failed.

API keys (GIE_API_KEY) are read from the environment. Run as a script, the entry point first loads the
repo's .env file into it (local runs); in CI the secrets are already there. main() itself never loads
.env, so tests that call it cannot pick up a real key.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

from pipeline.sources import acer, entsog, gassco, gassco_nominations, gie, prices, sodir
from pipeline.transform import flows, nominations, outages, publish, storage, topology

logger = logging.getLogger("pipeline.run")

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_outages() -> bool:
    """Hourly step: capture new Gassco UMMs, then rebuild outages.json and meta.json; True if a file changed.

    Fetch and parse both finish before the store is opened, so a failed fetch or a response that is not
    the feed raises here and the store is left exactly as it was. An entry whose UMM cannot be parsed is
    quarantined and logged as an error, and the job still stores the other entries and succeeds
    (pipeline/sources/gassco.py explains why).

    The transform runs after the store update, so a new message is captured even if the transform then
    fails. If it raises or yields no records, the job fails and data/public/ is left as it was
    (pipeline/transform/outages.py, publish.py).
    """
    feed_xml = gassco.fetch_atom()
    parsed = gassco.parse_atom_entries(feed_xml)
    new_quarantined = gassco.quarantine_entries(parsed.quarantined)
    result = gassco.update_store(parsed.messages)
    logger.info(
        "Gassco Atom: %d message(s) parsed, %d new; %s now has %d row(s)",
        len(parsed.messages), result.new_rows, gassco.STORE_PATH.name, result.total_rows,
    )
    if parsed.quarantined:
        logger.error(
            "Gassco Atom: %d entr%s could not be parsed (%d newly quarantined in %s)",
            len(parsed.quarantined), "y" if len(parsed.quarantined) == 1 else "ies",
            new_quarantined, gassco.QUARANTINE_DIR.relative_to(gassco.REPO_ROOT),
        )

    threads = outages.build_threads(acer_path=acer.HISTORY_PATH, atom_path=gassco.STORE_PATH)
    outages_file = outages.build_outages_file(threads, now=outages.utc_now())
    published = publish.publish_outages(outages_file, publish.PUBLIC_DIR)
    return bool(result.new_rows or new_quarantined or published.data_written or published.meta_written)


def run_nominations() -> bool:
    """Hourly step: Gassco's same-day exit nominations -> nominations.json, its meta.json entry and the daily
    history (data/history/gassco_nominations_daily.csv); True if a file changed.

    The feed is fetched, parsed (pipeline/sources/gassco_nominations.py) and turned into a validated
    NominationsFile before anything is written, so a bad response leaves every file as it was. The history and
    the JSON are written only when the gas day or a value changed: the feed's time moves every 5 minutes, the
    values much less often, and a quiet hour must not commit.
    """
    now = nominations.utc_now()
    snapshot = gassco_nominations.parse_feed(gassco_nominations.fetch_feed(), now)
    nominations_file = nominations.build_nominations_file(snapshot, flows.load_points(), now)
    history_changed = gassco_nominations.update_history(snapshot)
    published = publish.publish_nominations(nominations_file, publish.PUBLIC_DIR)
    return bool(history_changed or published.data_written or published.meta_written)


class HourlyJobError(RuntimeError):
    """One or more steps of the hourly job failed (each one's traceback is logged where it failed)."""


# The hourly job's steps. Each runs even if the other failed: a broken nominations feed must not stop outages.
HOURLY_STEPS: dict[str, Callable[[], bool]] = {
    "outages": run_outages,
    "nominations": run_nominations,
}


def run_hourly() -> None:
    """Hourly job: outages and nominations, each written if it succeeds, then meta.json's outages_checked_at.

    A step that fails is logged with its traceback and the other still runs; the job then raises (exit 1, a red
    run), with the files of the step that succeeded already written.

    outages_checked_at records the last run in which the outage step succeeded, so the site can tell "Gassco
    published nothing" from "the pipeline stopped checking". It is written whenever this run changed a file anyway
    (it then rides on a commit the run makes regardless), and otherwise only when it is 6 hours old, less a
    10-minute slack for runs that start a few seconds early (publish.OUTAGES_CHECK_REFRESH, OUTAGES_CHECK_SLACK), so
    a run that changes nothing else commits at most once every six hourly runs. The site warns past 7 h.
    """
    failed = []
    changed = False
    for name, step in HOURLY_STEPS.items():
        try:
            changed |= step()
        except Exception:
            logger.exception("Hourly step failed: %s (its public JSON is left as it was)", name)
            failed.append(name)
    if "outages" not in failed:
        publish.mark_outages_checked(utc_now(), other_changes=changed)
    if failed:
        raise HourlyJobError(f"hourly step(s) failed: {', '.join(failed)}; the others were written")


class DailyJobError(RuntimeError):
    """One or more steps of the daily job failed (each one's traceback is logged where it failed)."""


def run_storage() -> None:
    """EU gas storage from GIE AGSI+ -> storage.json and its meta.json entry.

    Everything is fetched, parsed and checked before data/public/ is touched. A failed request, an
    unexpected response or a failed check (pipeline/transform/storage.py) raises and storage.json stays as
    it was. The whole EU history the bands need is fetched again on every run, because GIE revises
    estimated (E) days.
    """
    now = storage.utc_now()
    today = now.date()
    with gie.AgsiClient(gie.api_key()) as api:
        eu_rows = gie.fetch_eu_history(api, storage.history_start(today), today)
        country_rows = gie.fetch_countries(api)
        logger.info("GIE AGSI+: %d request(s) sent", api.requests)
    storage_file = storage.build_storage_file(gie.parse_days(eu_rows), gie.parse_days(country_rows), now)
    publish.publish_storage(storage_file, publish.PUBLIC_DIR)


def run_flows() -> None:
    """Norwegian pipeline exports from ENTSOG -> flows.json and its meta.json entry.

    The series per landing point come from pipeline/config/points.yaml. The last entsog.FETCH_DAYS gas days
    are fetched on every run, so late values and revisions (Provisional -> Confirmed) are picked up. A failed
    request, an unexpected response or a failed check (pipeline/transform/flows.py) raises and flows.json
    stays as it was.
    """
    config = flows.load_points()
    now = flows.utc_now()
    start, end = entsog.fetch_window(now.date())
    with entsog.EntsogClient() as api:
        rows = entsog.fetch_physical_flows(api, config.point_keys(), start, end)
        logger.info("ENTSOG: %d request(s) sent", api.requests)
    flows_file = flows.build_flows_file(entsog.parse_flows(rows), config, now)
    publish.publish_flows(flows_file, publish.PUBLIC_DIR)


def run_prices() -> None:
    """TTF front-month daily closes from Yahoo Finance (TTF=F) -> prices.json and its meta.json entry.

    The whole series from 2021-01-01 is downloaded on every run (one request), cached raw in data/raw/prices/,
    then checked and built (pipeline/sources/prices.py) before data/public/ is touched; a failure leaves
    prices.json as it was. A close is published only once it is final, from 10:00 UTC the next day (rule 2 there).
    """
    now = prices.utc_now()
    csv_text = prices.fetch_ttf(today=now.date())
    prices_file = prices.build_prices_file(prices.parse_closes(csv_text), now)
    publish.publish_prices(prices_file, publish.PUBLIC_DIR)


def run_simulator_params() -> None:
    """The shock simulator's inputs -> simulator_params.json (pipeline/analysis/simulator_params.py).

    Reads committed files only (pipeline/config/, data/history/, and storage.json, nominations.json and
    event_study.json in data/public/), so it needs no key and sends no request. In the daily job it runs after the
    storage step: the baseline starts from the storage level just written.
    """
    from pipeline.analysis import simulator_params

    content = simulator_params.build_file(utc_now().replace(microsecond=0))
    logger.info("Simulator parameters:\n%s", simulator_params.describe(content))
    publish.publish_simulator_params(content)


def run_price_outlook() -> None:
    """The TTF price outlook -> price_outlook.json (pipeline/analysis/price_outlook.py; docs/analysis.md, frozen spec).

    Reads committed files only (prices.json, storage.json, data/history/gie_eu_daily.csv): no key, no request. The
    whole file is built and validated by its pydantic contract before anything is written, so a failure (too little
    history, a contract that should have rolled, a check in the model) raises and leaves the old file as it was. In
    the daily job it runs last, after prices: the range starts from the close just written.
    """
    from pipeline.analysis import price_outlook

    prices_file, history, storage_file = price_outlook.load_inputs()
    content = price_outlook.build_file(prices_file, history, storage_file, generated_at=utc_now().replace(microsecond=0))
    logger.info("Price outlook:\n%s", price_outlook.describe(content))
    publish.publish_price_outlook(content)


# The daily job's steps. Each runs even if an earlier one failed: one broken source must not block the others.
# simulator_params reads storage.json as the storage step left it; price_outlook comes last and reads the prices
# (and storage) just written.
DAILY_STEPS: dict[str, Callable[[], None]] = {
    "storage": run_storage,
    "flows": run_flows,
    "prices": run_prices,
    "simulator_params": run_simulator_params,
    "price_outlook": run_price_outlook,
}


def utc_now() -> datetime:
    """The clock for meta.json's checked_at and outages_checked_at; tests replace it (pipeline/tests/conftest.py)."""
    return datetime.now(UTC)


def run_daily() -> None:
    """Daily job: storage (GIE AGSI+), flows (ENTSOG), prices (Yahoo TTF=F), the simulator's inputs and the price
    outlook (both from the files just written), each written if it succeeds.

    A step that fails is logged with its traceback and the next step still runs; the job then raises, so
    the process exits 1 and the scheduler shows the run as failed, while the files of the steps that
    succeeded are already written.

    If at least one step succeeded, meta.json's checked_at is set to now even when no data changed: it tells
    the site the pipeline is alive, and gives the repo a commit a day (publish.mark_checked). If every step
    failed it is left alone, so a stale checked_at points at a broken job.
    """
    failed = []
    for name, step in DAILY_STEPS.items():
        try:
            step()
        except Exception:
            logger.exception("Daily step failed: %s (its public JSON is left as it was)", name)
            failed.append(name)
    if len(failed) < len(DAILY_STEPS):
        publish.mark_checked(utc_now())
    if failed:
        raise DailyJobError(f"daily step(s) failed: {', '.join(failed)}; the others were written")


def run_topology() -> None:
    """Manual job: Sodir layers -> data/raw/sodir/ -> network.geojson and its meta.json entry.

    All Sodir layers are fetched before the cache is written (pipeline/sources/sodir.py). The config in
    pipeline/config/ (topology_nodes.csv, topology.csv, asset_aliases.csv) is then validated against
    points.yaml, the committed UMM stores and the Sodir records; every violation is listed and nothing is
    written if there is one (pipeline/transform/topology.py). A file over the size limit is not written either.
    """
    sodir.fetch_all()
    layers = sodir.load_cached()
    model, network = topology.build(layers)
    size = len(publish.network_bytes(network))
    logger.info("Topology summary:\n%s", topology.describe(model, network, size, layers))
    publish.publish_network(network, publish.PUBLIC_DIR)


def run_event_data() -> None:
    """Manual job (Phase 3): the event study's data set in data/history/.

    1. GIE AGSI+ EU aggregate from 2016-01-01 to yesterday -> data/history/gie_eu_daily.csv (the storage gap needs
       the five years before the first event). Every response body is cached in data/raw/gie/ first.
    2. The committed UMM stores + prices.json + that file -> data/history/events.csv (pipeline/analysis/events.py),
       and the counts (threads -> events -> main sample, per exclusion reason) in the log.
    3. docs/events-review.md, the hand-check sheet (boxes unticked: Conrad ticks them).
    Nothing is estimated here: the main specification is frozen before any regression runs (docs/analysis.md).
    """
    from pipeline.analysis import events, storage_gap

    today = utc_now().date()
    history = storage_gap.fetch_history(end=today - timedelta(days=1))
    path = storage_gap.write_history(history)
    logger.info("Wrote %s: %d gas days, %s to %s", path.name, len(history), history["gas_day"].iloc[0],
                history["gas_day"].iloc[-1])
    messages = events.load_messages()
    table = events.build(storage_history=storage_gap.load_history(), messages=messages)
    events.write_csv(table)
    events.REVIEW_PATH.write_text(events.review_sheet(table, f"{today}"), encoding="utf-8")
    logger.info("Wrote %s: %d events\n%s", events.EVENTS_PATH.name, len(table),
                events.describe(table, events.n_threads(messages)))


def run_event_study() -> None:
    """Manual job (Phase 3): the frozen event study on the committed data -> data/public/event_study.json.

    Reads data/history/events.csv, gie_eu_daily.csv, data/public/prices.json and the Brent and EUA closes cached in
    data/raw/prices/ (fetched from Yahoo only if there is no cache: pipeline/sources/controls.py). Fixed seeds, so
    the same inputs give the same file. The JSON is validated by its pydantic contract before anything is written.
    """
    from pipeline.analysis import event_study

    results = event_study.run()
    content = event_study.build_file(results, generated_at=utc_now().replace(microsecond=0))
    publish.publish_event_study(content)


# One entry per job. hourly and daily are scheduled: adding one of those means adding it to the workflow files
# too. topology, event_data and event_study are run by hand only; simulator_params and price_outlook are also daily
# steps.
JOBS: dict[str, Callable[[], None]] = {
    "hourly": run_hourly,
    "daily": run_daily,
    "topology": run_topology,
    "event_data": run_event_data,
    "event_study": run_event_study,
    "simulator_params": run_simulator_params,
    "price_outlook": run_price_outlook,
}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline.run",
        description="Run one North Sea Gas Monitor pipeline job.",
    )
    parser.add_argument(
        "--job",
        required=True,
        choices=sorted(JOBS),
        help="Which job to run: hourly and daily are scheduled; topology, event_data and event_study are run by hand.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the requested job and return a process exit code (0 = success)."""
    args = parse_args(argv)
    # Log to stdout so GitHub Actions shows the lines in order with any print output.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    logger.info("Running job: %s", args.job)
    try:
        JOBS[args.job]()
    except Exception:
        # Fail loudly: full traceback in the log, non-zero exit code for the scheduler.
        logger.exception("Job failed: %s", args.job)
        return 1
    logger.info("Job finished: %s", args.job)
    return 0


if __name__ == "__main__":
    load_dotenv(REPO_ROOT / ".env")  # does not override variables already set (CI secrets)
    sys.exit(main())
