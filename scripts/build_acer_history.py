"""One-off: load the manual ACER export of Gassco UMMs and commit it as data/history/acer_gassco_umm_messages.csv.

Why this exists: ACER's Inside Information Access Point only keeps a rolling 5 years, so the export of
2026-12-06 (data/raw/acer/, gitignored, laptop only) is turned into a tidy committed file before the oldest
messages drop out. CI never runs this; it only reads the committed CSV. Needs the dev extra (openpyxl):
`pip install -e ".[dev]"`.

Run from the repo root: `python scripts/build_acer_history.py`

What it prints, so the run can be checked against the independent screening of 2026-12-06:
- the headers of every export file (repr, so trailing spaces show); loading stops if they differ
- rows per file, the screening counts next to the expected ones, the repeated Message IDs
- the "UMM Thread ID" / "Version Number" checks against the Message ID (counted, never fixed)

Output: data/history/acer_gassco_umm_messages.csv: the columns of data/history/gassco_umm_messages.csv plus
remarks, direction and asset_eic; one row per (message_id, interval_index). Written to a temp file in the
same folder that then replaces the old file in one step.
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from pipeline.models import UmmMessage
from pipeline.sources import acer

REPO_ROOT = acer.REPO_ROOT

# Independent screening of the same export on 2026-12-06 (from the Phase 1.2 brief, not counted by this code).
EXPECTED = {
    "rows": 8260,
    "unique Message IDs": 7674,
    "Planned rows": 5920,
    "Unplanned rows": 2340,
    "rows with unit mcm/d": 8260,
    "earliest Unplanned publication (UTC date)": "2021-12-01",
    "Unplanned rows with negative unavailable capacity": 127,
    "first publication (UTC date)": "2021-07-16",
    "last publication (UTC date)": "2026-12-04",
}


def screening_counts(messages: list[UmmMessage]) -> dict[str, object]:
    """The same counts as EXPECTED, from the loaded messages."""
    unplanned = [m for m in messages if m.unavailability_type == "Unplanned"]
    published = [m.published_at_utc for m in messages]
    return {
        "rows": len(messages),
        "unique Message IDs": len({m.message_id for m in messages}),
        "Planned rows": sum(m.unavailability_type == "Planned" for m in messages),
        "Unplanned rows": len(unplanned),
        "rows with unit mcm/d": sum(m.unit == "mcm/d" for m in messages),
        "earliest Unplanned publication (UTC date)": min(m.published_at_utc for m in unplanned).date().isoformat(),
        "Unplanned rows with negative unavailable capacity": sum(m.unavailable_capacity < 0 for m in unplanned),
        "first publication (UTC date)": min(published).date().isoformat(),
        "last publication (UTC date)": max(published).date().isoformat(),
    }


def describe_repeats(messages: list[UmmMessage]) -> None:
    """Print how rows that share a Message ID differ (see the pipeline/sources/acer.py docstring)."""
    by_id: dict[str, list[UmmMessage]] = defaultdict(list)
    for m in messages:
        by_id[m.message_id].append(m)
    repeated = {k: v for k, v in by_id.items() if len(v) > 1}
    print(f"\nMessage IDs on more than one row: {len(repeated)} "
          f"(rows per ID: {dict(sorted(Counter(len(v) for v in repeated.values()).items()))})")
    statuses = Counter(" + ".join(m.event_status for m in v) for v in repeated.values())
    print(f"  event statuses, in interval_index order: {dict(statuses.most_common())}")

    def same_except_status(rows: list[UmmMessage]) -> bool:
        ignore = {"event_status", "interval_index", "balancing_zones"}
        firsts = [m.model_dump(exclude=ignore) | {"zones": sorted(m.balancing_zones)} for m in rows]
        return all(f == firsts[0] for f in firsts)

    status_only = [k for k, v in repeated.items() if same_except_status(v)]
    print(f"  identical apart from event status and zone order: {len(status_only)}")
    for k, v in repeated.items():
        if k not in status_only:
            print(f"  differ in other fields: {k}")
            for m in v:
                print(f"    [{m.interval_index}] {m.asset_name}, published {m.published_at_utc:%Y-%m-%d %H:%M} UTC, "
                      f"{m.event_status}, {m.unavailable_capacity} {m.unit}")
    after = sum(v[0].published_at_utc.date().isoformat() >= "2024-03-02" for v in repeated.values())
    print(f"  published on or after 2024-03-02: {after}")


def atomic_write(path: Path, data: bytes) -> None:
    """Temp file in the same folder, then os.replace: a crash leaves the old file or the new one.

    Same pattern (and temp-file name, which .gitignore covers) as pipeline/sources/gassco.py.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stdout)

    headers = acer.read_headers()
    print(f"Export files in {acer.RAW_DIR.relative_to(REPO_ROOT)}: {len(headers)}")
    first_name, first = next(iter(headers.items()))
    print(f"Headers of {first_name} ({len(first)} columns):")
    for i, header in enumerate(first):
        print(f"  {i:2d} {header!r}")
    for name, row in headers.items():
        print(f"  {name}: {'same as above' if row == first else f'DIFFERENT: {row!r}'}")

    export = acer.read_acer_exports()  # raises if the headers differ after stripping whitespace
    messages = export.messages

    print("\nRows per file:")
    for name, n in export.rows_per_file.items():
        print(f"  {name}: {n}")

    print("\nScreening counts (loaded vs expected from 2026-12-06):")
    loaded = screening_counts(messages)
    for key, expected in EXPECTED.items():
        mark = "ok" if loaded[key] == expected else "DIFFERENT"
        print(f"  {key}: {loaded[key]} (expected {expected}) {mark}")
    negative_all = sum(m.unavailable_capacity < 0 for m in messages)
    print(f"  all rows with negative unavailable capacity (kept as published): {negative_all}")

    print(f"\n{acer.THREAD_COLUMN!r} mismatches: {len(export.thread_id_mismatches)}")
    print(f"{acer.VERSION_COLUMN!r} mismatches: {len(export.version_mismatches)}")
    print(f"Unknown categorical values: {export.unknown_values or 'none'}")
    print(f"Exact duplicate rows: {export.exact_duplicates}")
    print(f"Rows with remarks: {sum(m.remarks is not None for m in messages)}, "
          f"with direction: {sum(m.direction is not None for m in messages)}, "
          f"with asset EIC: {sum(m.asset_eic is not None for m in messages)}")
    describe_repeats(messages)

    data = acer.to_history_csv(messages)
    atomic_write(acer.HISTORY_PATH, data)
    print(f"\nWrote {acer.HISTORY_PATH.relative_to(REPO_ROOT)}: {len(messages)} rows, "
          f"{len(acer.history_csv_columns())} columns, {len(data) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
