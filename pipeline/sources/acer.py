"""Gassco UMM history from the manual ACER export, loaded into the same UmmMessage record as the Atom feed.

Why: Gassco's own archive is behind bot protection and its Atom feed only holds the newest messages
(pipeline/sources/gassco.py), so history comes from ACER's Inside Information Access Point. ACER keeps a
rolling 5 years, so the loaded messages are committed as data/history/acer_gassco_umm_messages.csv by
scripts/build_acer_history.py. This module is a local one-off: CI never reads the XLSX files.

Input: data/raw/acer/gassco_umm_published_<from>_<to>.xlsx (gitignored), exported on 2026-12-06 (gas tab,
Market Participant = Gassco), one file per publication-date range because the export caps at 1,000 rows.
See data/raw/acer/MANIFEST.md.

What the 2026-12-06 export looks like (checked on all 10 files, 8,260 rows):
- One sheet, "UnavailabilityGas", with the same 23 columns in every file. Some headers end with a space
  ("Market Participant "), so columns are matched by name after stripping whitespace, never by position.
- Every cell is text except "#". Capacities are numbers as text ("-6.7"). Timestamps carry an offset;
  publication times have either no fraction or 9 fraction digits ("…54.870000000+02:00"), and the
  digits past microseconds are always zero.
- "Balancing Zone" is a comma-separated list of EIC codes; its order can differ between rows of one message.
- "Direction" and "Affected Asset or Unit EIC code" are empty in every row. They are loaded anyway, so a
  later export that fills them is not silently dropped.

Repeated Message IDs: 585 Message IDs appear on more than one row (584 twice, 1 three times). They are not
multi-interval messages: 584 of them are the same message listed once per event status ("Active" plus
"Dismissed" and/or "Inactive"), with every other field equal apart from the order of the balancing zones.
336 of the 585 were published after 2024-03-02. One Message ID ("2024-418__________________001") is used by two
different messages (Heidrun, and Troll, whose thread continues as 2024-418 version 2).
Rows are kept as published, so all 8,260 are stored; interval_index tells them apart (see
_assign_interval_index). Choosing one row per message is transform work.
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pipeline.models import UmmMessage, parse_utc, split_message_id

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "acer"  # gitignored, laptop only
HISTORY_PATH = REPO_ROOT / "data" / "history" / "acer_gassco_umm_messages.csv"  # committed
FILE_GLOB = "gassco_umm_published_*.xlsx"
SHEET = "UnavailabilityGas"

# ACER column (whitespace stripped) -> UmmMessage field. Every column of the export is listed in one of
# the three tables below; a column in none of them is logged as "not loaded".
COLUMN_TO_FIELD: dict[str, str] = {
    "Message ID": "message_id",
    "Publication date/time": "published_at_utc",
    "Event Status": "event_status",
    "Type of Unavailability": "unavailability_type",
    "Type of Event": "event_type",
    "Event Start": "event_start_utc",
    "Event Stop": "event_stop_utc",
    "Affected Asset or Unit": "asset_name",
    "Unit of measurement": "unit",
    "Unavailable Capacity": "unavailable_capacity",
    "Available Capacity": "available_capacity",
    "Technical Capacity": "technical_capacity",
    "Reason for the unavailability": "reason",
    "Balancing Zone": "balancing_zones",
    "Market Participant Code": "market_participant_eic",
    "Remarks": "remarks",
    "Direction": "direction",
    "Affected Asset or Unit EIC code": "asset_eic",
}
# Not stored, but compared with what split_message_id derives from the Message ID.
THREAD_COLUMN = "UMM Thread ID"  # e.g. "2021-107_________________": thread id padded with "_"
VERSION_COLUMN = "Version Number"  # e.g. "002"
# Not stored, and why.
IGNORED_COLUMNS: dict[str, str] = {
    "#": "row number inside the file",
    "Inside Information Platform": "publishing platform: 'Gassco AS', or empty in 24 rows",
    "Market Participant": "participant name ('Gassco AS'); its EIC code is stored instead",
}

# Values seen in the 2026-12-06 export. A value outside these sets is logged and kept, never dropped.
KNOWN_VALUES: dict[str, frozenset[str]] = {
    "event_status": frozenset({"Active", "Dismissed", "Inactive"}),
    "unavailability_type": frozenset({"Planned", "Unplanned"}),
    "event_type": frozenset({
        "Other unavailability",
        "Gas production field unavailability",
        "Gas treatment plant unavailability",
        "Injection unavailability",
        "Offshore pipeline unavailability",
    }),
    "unit": frozenset({"mcm/d"}),
}

_FRACTION_RE = re.compile(r"\.(\d+)")
_MAX_LOGGED = 20  # per kind of anomaly; the totals are always logged


class AcerExportError(RuntimeError):
    """The export does not have the shape this loader was written for. Nothing is loaded."""


@dataclass(frozen=True)
class AcerExport:
    """Everything read from the export folder: the messages, plus the checks the loader ran."""

    headers: dict[str, list[str]]  # file name -> headers exactly as in the file (trailing spaces kept)
    rows_per_file: dict[str, int]
    messages: list[UmmMessage]
    # (file, row, Message ID, value in the export) where the export disagrees with the Message ID.
    thread_id_mismatches: list[tuple[str, int, str, str]] = field(default_factory=list)
    version_mismatches: list[tuple[str, int, str, str]] = field(default_factory=list)
    unknown_values: dict[str, Counter[str]] = field(default_factory=dict)
    exact_duplicates: int = 0  # rows identical in every stored field to another row (counted, kept)


def load_acer_exports(folder: Path | None = None) -> list[UmmMessage]:
    """Load every ACER export file in `folder` into UmmMessage records with source "acer_export"."""
    return read_acer_exports(folder).messages


def read_acer_exports(folder: Path | None = None) -> AcerExport:
    """Read, check and convert all export files. Raises AcerExportError or ValueError on bad input.

    Checks that raise: headers differ between files, a needed column is missing, a row cannot be
    converted (the error names file and row). Checks that only count and log: "UMM Thread ID" or
    "Version Number" disagreeing with the Message ID, unknown categorical values, exact duplicate rows.
    """
    folder = folder or RAW_DIR
    headers = read_headers(folder)
    columns = _check_headers(headers)

    messages: list[UmmMessage] = []
    rows_per_file: dict[str, int] = {}
    thread_mismatches: list[tuple[str, int, str, str]] = []
    version_mismatches: list[tuple[str, int, str, str]] = []
    for path in _export_files(folder):
        n = 0
        for row_number, row in _iter_rows(path, columns):
            n += 1
            where = f"{path.name} row {row_number}"
            try:
                message = _to_message(row)
            except ValueError as exc:  # includes pydantic.ValidationError
                raise ValueError(f"{where}: {exc}") from exc
            published_thread = (row[THREAD_COLUMN] or "").rstrip("_")
            if published_thread != message.thread_id:
                thread_mismatches.append((path.name, row_number, message.message_id, row[THREAD_COLUMN]))
            published_version = row[VERSION_COLUMN] or ""
            if not published_version.isdigit() or int(published_version) != message.version:
                version_mismatches.append((path.name, row_number, message.message_id, published_version))
            messages.append(message)
        rows_per_file[path.name] = n

    messages, exact_duplicates = _assign_interval_index(messages)
    unknown = _unknown_values(messages)
    _log_checks(len(messages), thread_mismatches, version_mismatches, unknown, exact_duplicates)
    return AcerExport(
        headers=headers,
        rows_per_file=rows_per_file,
        messages=messages,
        thread_id_mismatches=thread_mismatches,
        version_mismatches=version_mismatches,
        unknown_values=unknown,
        exact_duplicates=exact_duplicates,
    )


def read_headers(folder: Path | None = None) -> dict[str, list[str]]:
    """Return each export file's header row exactly as published (file name -> headers)."""
    folder = folder or RAW_DIR
    return {path.name: _header_row(path) for path in _export_files(folder)}


# ---------------------------------------------------------------------------------------------------
# Reading the XLSX files
# ---------------------------------------------------------------------------------------------------


def _export_files(folder: Path) -> list[Path]:
    files = sorted(folder.glob(FILE_GLOB))
    if not files:
        raise AcerExportError(f"No {FILE_GLOB} files in {folder}")
    return files


def _open_sheet(path: Path) -> Any:
    # openpyxl is a dev-only dependency (pyproject.toml): imported here so the hourly job never needs it.
    # It parses the XLSX XML with defusedxml when that is installed, which it is (runtime dependency).
    import openpyxl

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if SHEET not in workbook.sheetnames:
        workbook.close()
        raise AcerExportError(f"{path.name}: no sheet {SHEET!r} (sheets: {workbook.sheetnames})")
    others = [name for name in workbook.sheetnames if name != SHEET]
    if others:
        logger.warning("%s: sheet(s) not loaded: %s", path.name, ", ".join(others))
    return workbook


def _header_row(path: Path) -> list[str]:
    workbook = _open_sheet(path)
    try:
        first = next(workbook[SHEET].iter_rows(max_row=1, values_only=True), None)
    finally:
        workbook.close()
    if first is None:
        raise AcerExportError(f"{path.name}: sheet {SHEET!r} is empty")
    return ["" if value is None else str(value) for value in first]


def _check_headers(headers: dict[str, list[str]]) -> list[str]:
    """Return the stripped column names, after checking every file has the same ones."""
    stripped = {name: [h.strip() for h in row] for name, row in headers.items()}
    first_name, first = next(iter(stripped.items()))
    differing = [name for name, row in stripped.items() if row != first]
    if differing:
        raise AcerExportError(
            f"Headers differ between export files: {differing} vs {first_name}. "
            "Columns are mapped by name; check what changed before loading."
        )
    if len(set(first)) != len(first):
        raise AcerExportError(f"Duplicate column names after stripping whitespace: {first}")
    needed = set(COLUMN_TO_FIELD) | {THREAD_COLUMN, VERSION_COLUMN}
    missing = sorted(needed - set(first))
    if missing:
        raise AcerExportError(f"Export has no column(s) {missing}. Columns found: {first}")
    unknown = [c for c in first if c not in needed and c not in IGNORED_COLUMNS]
    if unknown:
        logger.warning("Column(s) not loaded (not seen before): %s", ", ".join(unknown))
    return first


def _iter_rows(path: Path, columns: list[str]) -> Iterator[tuple[int, dict[str, str | None]]]:
    """Yield (row number as Excel shows it, {stripped column name: cell text or None}) per data row."""
    workbook = _open_sheet(path)
    try:
        for row_number, values in enumerate(
            workbook[SHEET].iter_rows(min_row=2, values_only=True), start=2
        ):
            cells = list(values)
            if all(value is None for value in cells):
                continue  # trailing blank rows that read-only mode can report
            if any(value is not None for value in cells[len(columns):]):
                raise AcerExportError(f"{path.name} row {row_number}: a value past the last header")
            cells += [None] * (len(columns) - len(cells))  # short rows: the missing cells are empty
            yield row_number, {column: _text(value) for column, value in zip(columns, cells, strict=False)}
    finally:
        workbook.close()


def _text(value: object) -> str | None:
    """Cell value as stripped text; None for an empty cell. Every loaded column is text in the export."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


# ---------------------------------------------------------------------------------------------------
# Converting a row
# ---------------------------------------------------------------------------------------------------


def _to_message(row: dict[str, str | None]) -> UmmMessage:
    """One export row -> UmmMessage with interval_index 0 (set later, once all rows are read)."""
    value = {name: row[column] for column, name in COLUMN_TO_FIELD.items()}
    message_id = _required(value, "message_id")
    thread_id, incident_id, version = split_message_id(message_id)
    return UmmMessage(
        source="acer_export",
        message_id=message_id,
        thread_id=thread_id,
        incident_id=incident_id,
        version=version,
        interval_index=0,
        published_at_utc=_timestamp(_required(value, "published_at_utc")),
        event_status=_required(value, "event_status"),
        unavailability_type=_required(value, "unavailability_type"),
        event_type=_required(value, "event_type"),
        event_start_utc=_timestamp(_required(value, "event_start_utc")),
        event_stop_utc=_timestamp(_required(value, "event_stop_utc")),
        asset_name=_required(value, "asset_name"),
        unit=_required(value, "unit"),
        unavailable_capacity=_number(_required(value, "unavailable_capacity")),
        available_capacity=_number(_required(value, "available_capacity")),
        technical_capacity=_number(_required(value, "technical_capacity")),
        reason=value["reason"],
        balancing_zones=[z.strip() for z in (value["balancing_zones"] or "").split(",") if z.strip()],
        market_participant_eic=value["market_participant_eic"],
        details_url=None,  # the export has no link to the message on umm.gassco.no
        remarks=value["remarks"],
        direction=value["direction"],
        asset_eic=value["asset_eic"],
    )


def _required(value: dict[str, str | None], name: str) -> str:
    text = value[name]
    if text is None:
        column = next(c for c, f in COLUMN_TO_FIELD.items() if f == name)
        raise ValueError(f"empty {column!r}")
    return text


def _timestamp(text: str) -> datetime:
    """Parse an export timestamp to UTC; refuse one whose sub-microsecond digits would be lost.

    Python's datetime keeps microseconds. The export pads publication times to nanoseconds with zeros,
    so cutting the extra digits loses nothing; if a non-zero digit ever appears there, stop instead.
    """
    match = _FRACTION_RE.search(text)
    if match and match.group(1)[6:].strip("0"):
        raise ValueError(f"timestamp {text!r} has non-zero digits past microseconds")
    return parse_utc(text)


def _number(text: str) -> float:
    """Capacity as published: sign kept, nothing rounded or converted."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"capacity {text!r} is not finite")
    return value


# ---------------------------------------------------------------------------------------------------
# Repeated Message IDs and checks
# ---------------------------------------------------------------------------------------------------


def _row_order_key(message: UmmMessage) -> tuple:
    """Sort key for rows that share a Message ID, built only from the row's own fields.

    The export has no interval start column, so: publication time, event start, event stop, event status
    (alphabetical: "Active" < "Dismissed" < "Inactive"), then every other stored field. The result does
    not depend on file or row order, so rebuilding from the same export gives the same interval_index.
    """
    return (
        message.published_at_utc,
        message.event_start_utc,
        message.event_stop_utc,
        message.event_status,
        message.asset_name,
        message.unavailable_capacity,
        message.available_capacity,
        message.technical_capacity,
        message.unavailability_type,
        message.event_type,
        message.unit,
        message.reason or "",
        message.remarks or "",
        ";".join(message.balancing_zones),
        message.market_participant_eic or "",
        message.direction or "",
        message.asset_eic or "",
    )


def _assign_interval_index(messages: list[UmmMessage]) -> tuple[list[UmmMessage], int]:
    """Number the rows of each Message ID 0, 1, ... in _row_order_key order.

    With the rule above, the "Active" row of a status pair gets 0 and the "Dismissed"/"Inactive" row 1.
    Returns the messages sorted like the Atom store (publication time, Message ID, interval_index) and
    the number of rows that are exact copies of another row (kept, but counted: they would double-count).
    """
    by_id: dict[str, list[UmmMessage]] = defaultdict(list)
    for message in messages:
        by_id[message.message_id].append(message)

    numbered: list[UmmMessage] = []
    exact_duplicates = 0
    for rows in by_id.values():
        rows.sort(key=_row_order_key)
        keys = [_row_order_key(m) for m in rows]
        exact_duplicates += len(keys) - len(set(keys))
        numbered.extend(m.model_copy(update={"interval_index": i}) for i, m in enumerate(rows))
    numbered.sort(key=lambda m: (m.published_at_utc, m.message_id, m.interval_index))
    return numbered, exact_duplicates


def _unknown_values(messages: list[UmmMessage]) -> dict[str, Counter[str]]:
    unknown: dict[str, Counter[str]] = {}
    for name, known in KNOWN_VALUES.items():
        counts = Counter(getattr(m, name) for m in messages if getattr(m, name) not in known)
        if counts:
            unknown[name] = counts
    return unknown


def _log_checks(
    n_rows: int,
    thread_mismatches: list[tuple[str, int, str, str]],
    version_mismatches: list[tuple[str, int, str, str]],
    unknown: dict[str, Counter[str]],
    exact_duplicates: int,
) -> None:
    for label, mismatches in (
        (f"{THREAD_COLUMN!r} vs thread id from Message ID", thread_mismatches),
        (f"{VERSION_COLUMN!r} vs version from Message ID", version_mismatches),
    ):
        level = logging.WARNING if mismatches else logging.INFO
        logger.log(level, "%s: %d mismatch(es) in %d rows (not fixed)", label, len(mismatches), n_rows)
        for file_name, row_number, message_id, published in mismatches[:_MAX_LOGGED]:
            logger.warning("  %s row %d: %s has %r", file_name, row_number, message_id, published)
    for name, counts in unknown.items():
        logger.warning("%s: value(s) not seen before, kept: %s", name, dict(counts))
    if exact_duplicates:
        logger.warning("%d row(s) are exact copies of another row with the same Message ID (kept)",
                       exact_duplicates)


# ---------------------------------------------------------------------------------------------------
# History file
# ---------------------------------------------------------------------------------------------------


def history_csv_columns() -> list[str]:
    """The Atom store's columns plus the ACER-only ones at the end."""
    return UmmMessage.csv_columns(acer_extras=True)


def to_history_csv(messages: list[UmmMessage]) -> bytes:
    """Serialise ACER messages for data/history/acer_gassco_umm_messages.csv (UTF-8, '\\n' line ends).

    Raises if (message_id, interval_index) is not unique or a message is not from the ACER export.
    Rows are written in publication order, so rebuilding from the same export gives identical bytes.
    """
    keys = Counter((m.message_id, m.interval_index) for m in messages)
    repeated = [key for key, n in keys.items() if n > 1]
    if repeated:
        raise ValueError(f"(message_id, interval_index) is not unique: {repeated[:5]}")
    other_sources = {m.source for m in messages} - {"acer_export"}
    if other_sources:
        raise ValueError(f"Not ACER export messages: sources {sorted(other_sources)}")

    columns = history_csv_columns()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    ordered = sorted(messages, key=lambda m: (m.published_at_utc, m.message_id, m.interval_index))
    writer.writerows(m.to_csv_row(columns) for m in ordered)
    return buffer.getvalue().encode("utf-8")
