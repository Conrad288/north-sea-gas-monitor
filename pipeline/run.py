"""Pipeline entry point.

Usage:
    python -m pipeline.run --job hourly   # outages (Gassco UMM feed)
    python -m pipeline.run --job daily    # flows (ENTSOG) and storage (GIE AGSI+)

The two jobs match the two GitHub Actions schedules described in docs/architecture.md.
A job that fails (fetch error, a response that is not the expected data) logs the error and the
process exits with code 1, so the scheduler shows the run as failed.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence

from pipeline.sources import acer, gassco
from pipeline.transform import outages, publish

logger = logging.getLogger("pipeline.run")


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


def run_daily() -> None:
    """Daily job: will refresh flows.json and storage.json (phase 1)."""
    logger.info("Daily job: no sources wired in yet.")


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
    sys.exit(main())
