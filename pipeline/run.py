"""Pipeline entry point.

Usage:
    python -m pipeline.run --job hourly   # outages (Gassco UMM feed)
    python -m pipeline.run --job daily    # storage (GIE AGSI+) and flows (ENTSOG), independently

The two jobs match the two GitHub Actions schedules described in docs/architecture.md.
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
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

from pipeline.sources import acer, entsog, gassco, gie
from pipeline.transform import flows, outages, publish, storage

logger = logging.getLogger("pipeline.run")

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_hourly() -> None:
    """Hourly job: capture new Gassco UMMs, then rebuild outages.json and meta.json.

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
    publish.publish_outages(outages_file, publish.PUBLIC_DIR)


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


# The daily job's steps. Each runs even if an earlier one failed: one broken source must not block the other.
DAILY_STEPS: dict[str, Callable[[], None]] = {
    "storage": run_storage,
    "flows": run_flows,
}


def utc_now() -> datetime:
    """The clock for meta.json's checked_at; tests replace it (pipeline/tests/conftest.py)."""
    return datetime.now(UTC)


def run_daily() -> None:
    """Daily job: storage (GIE AGSI+) and flows (ENTSOG), each written if it succeeds.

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


# One entry per schedule. Adding a job means adding it here and to the workflow files.
JOBS: dict[str, Callable[[], None]] = {
    "hourly": run_hourly,
    "daily": run_daily,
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
        help="Which scheduled job to run.",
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
