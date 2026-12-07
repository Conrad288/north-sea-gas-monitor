"""Probe: how long does a message stay in Gassco's Atom feed?

Why this exists: the feed only holds very recently published messages (0 entries on 2026-11-30, 1 on
2026-12-07). If a message can drop out in less than an hour, the hourly job misses it. This script polls
the feed every M minutes for H hours and records which entries each poll saw.

Run from the repo root, e.g. overnight:  python scripts/probe_gassco_atom_retention.py --hours 12 --every-min 5
(The laptop must stay awake: a sleeping machine pauses the polls and leaves gaps in the log.)

Outputs:
- data/raw/gassco/retention_log.csv   one row per entry per poll (gitignored; appended across runs,
                                       separate runs by run_started_utc). A poll that sees no entries or
                                       fails still gets one row, so gaps and errors are visible.
- data/raw/gassco/atom_<UTC>.xml       every raw response (via fetch_atom)
- stdout                               a line per poll, then per message: first seen, last seen, polls seen

The probe only observes: it does not write the committed store (that is the hourly job's work).
A failed poll is logged and the probe carries on; an overnight run should not die on one 503.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pipeline.models import format_utc
from pipeline.sources import gassco

LOG_PATH = gassco.RAW_DIR / "retention_log.csv"
LOG_COLUMNS = [
    "run_started_utc", "poll_utc", "poll_ok", "feed_updated", "n_entries",
    "entry_id", "entry_updated", "message_ids", "published_at_utc", "title", "error",
]


@dataclass
class Sighting:
    """What the probe knows about one feed entry (keyed by the Atom entry id)."""

    message_ids: str
    title: str
    published_at_utc: str
    first_seen: datetime
    last_seen: datetime
    polls_seen: int = 0
    poll_numbers: list[int] = field(default_factory=list)


def poll_once(run_started: datetime, poll_number: int, writer: csv.DictWriter,
              sightings: dict[str, Sighting]) -> tuple[bool, str]:
    """Fetch and parse the feed once, write log rows, update sightings; return (ok, one-line summary)."""
    poll_time = datetime.now(UTC).replace(microsecond=0)
    base = {"run_started_utc": format_utc(run_started), "poll_utc": format_utc(poll_time)}
    try:
        feed = gassco.parse_feed(gassco.fetch_atom())
    except Exception as exc:  # keep polling: one bad response should not end an overnight run
        writer.writerow({**base, "poll_ok": "False", "error": f"{type(exc).__name__}: {exc}"[:500]})
        return False, f"{base['poll_utc']} poll {poll_number}: ERROR {type(exc).__name__}: {str(exc)[:150]}"

    if not feed.entries:
        writer.writerow({**base, "poll_ok": "True", "feed_updated": feed.updated, "n_entries": 0})
    labels = []
    for entry in feed.entries:
        # Parse the embedded UMM for its messageId; a UMM the parser rejects is still logged by entry id.
        message_ids = published = error = ""
        try:
            messages = gassco.parse_umm_document(entry.summary, details_url=entry.link)
            message_ids = ";".join(m.message_id for m in messages)
            published = format_utc(min(m.published_at_utc for m in messages))
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:500]
        writer.writerow({
            **base, "poll_ok": "True", "feed_updated": feed.updated, "n_entries": len(feed.entries),
            "entry_id": entry.entry_id, "entry_updated": entry.updated, "message_ids": message_ids,
            "published_at_utc": published, "title": entry.title, "error": error,
        })
        seen = sightings.get(entry.entry_id)
        if seen is None:
            seen = sightings[entry.entry_id] = Sighting(
                message_ids=message_ids or "?", title=entry.title,
                published_at_utc=published or entry.updated, first_seen=poll_time, last_seen=poll_time,
            )
        seen.last_seen = poll_time
        seen.polls_seen += 1
        seen.poll_numbers.append(poll_number)
        labels.append(message_ids or entry.entry_id)
    return True, (f"{base['poll_utc']} poll {poll_number}: feed updated {feed.updated}, "
                  f"{len(feed.entries)} entr{'y' if len(feed.entries) == 1 else 'ies'} {labels}")


def print_summary(sightings: dict[str, Sighting], n_polls: int, n_failed: int,
                  last_poll_number: int) -> None:
    print(f"\n{n_polls} poll(s), {n_failed} failed. {len(sightings)} distinct message(s) seen.")
    if not sightings:
        return
    print("Retention per message (first/last seen are poll times; 'in feed at end' = still there at the "
          "last poll, so its retention is at least the time shown):")
    header = f"{'message_id':32} {'published_utc':25} {'first_seen':22} {'last_seen':22} " \
             f"{'polls':>5} {'pub->last seen':>14}  in feed at end"
    print(header)
    print("-" * len(header))
    for s in sorted(sightings.values(), key=lambda s: s.first_seen):
        try:
            visible = s.last_seen - datetime.fromisoformat(s.published_at_utc)
            visible_txt = f"{visible.total_seconds() / 3600:.2f} h"
        except ValueError:
            visible_txt = "?"
        at_end = "yes" if last_poll_number in s.poll_numbers else "no"
        print(f"{s.message_ids:32} {s.published_at_utc:25} {format_utc(s.first_seen):22} "
              f"{format_utc(s.last_seen):22} {s.polls_seen:>5} {visible_txt:>14}  {at_end}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--hours", type=float, required=True, help="how long to poll, e.g. 12 or 0.05")
    parser.add_argument("--every-min", type=float, required=True, help="minutes between polls, e.g. 5")
    args = parser.parse_args(argv)
    if args.hours <= 0 or args.every_min <= 0:
        parser.error("--hours and --every-min must be positive")

    run_started = datetime.now(UTC).replace(microsecond=0)
    deadline = run_started + timedelta(hours=args.hours)
    interval = timedelta(minutes=args.every_min)
    print(f"Polling {gassco.ATOM_URL} every {args.every_min:g} min until {format_utc(deadline)}; "
          f"log: {LOG_PATH}")

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    new_file = not LOG_PATH.exists()
    sightings: dict[str, Sighting] = {}
    n_polls = n_failed = 0
    with open(LOG_PATH, "a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_COLUMNS)
        if new_file:
            writer.writeheader()
        try:
            while True:
                n_polls += 1
                ok, line = poll_once(run_started, n_polls, writer, sightings)
                handle.flush()  # an interrupted overnight run keeps every poll so far
                n_failed += not ok
                print(line, flush=True)
                # Schedule from the start time, so slow polls don't make the interval drift.
                next_poll = run_started + n_polls * interval
                if next_poll > deadline:
                    break
                time.sleep(max(0.0, (next_poll - datetime.now(UTC)).total_seconds()))
        except KeyboardInterrupt:
            print("Interrupted: summarising the polls so far.")
    print_summary(sightings, n_polls, n_failed, last_poll_number=n_polls)
    return 0


if __name__ == "__main__":
    sys.exit(main())
