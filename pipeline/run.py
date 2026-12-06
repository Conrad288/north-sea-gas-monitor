"""Pipeline entry point.

Usage:
    python -m pipeline.run --job hourly   # outages (Gassco UMM feed)
    python -m pipeline.run --job daily    # flows (ENTSOG) and storage (GIE AGSI+)

The two jobs match the two GitHub Actions schedules described in docs/architecture.md.
For now each job only logs that it ran; source modules get wired in during phase 1.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence

logger = logging.getLogger("pipeline.run")


def run_hourly() -> None:
    """Hourly job: will refresh outages.json from the Gassco UMM feed (phase 1)."""
    logger.info("Hourly job: no sources wired in yet.")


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
    JOBS[args.job]()
    logger.info("Job finished: %s", args.job)
    return 0


if __name__ == "__main__":
    sys.exit(main())
