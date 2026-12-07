"""Tests for the ACER export loader (pipeline/sources/acer.py) and the ACER-only UmmMessage fields.

No real export is read: the XLSX files are written to tmp_path by the tests. Row values are copied from
the real export of 2026-12-06 (data/raw/acer/, rows named in each comment); the headers are the real
ones, trailing spaces included. Tests that write XLSX need openpyxl (dev extra) and skip without it.
"""

from __future__ import annotations

import csv
import io
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pipeline.models import ACER_ONLY_FIELDS, UmmMessage
from pipeline.sources import acer
from pipeline.sources.acer import AcerExportError, read_acer_exports, to_history_csv
from pipeline.sources.gassco import parse_atom

FIXTURES = Path(__file__).parent / "fixtures"

# Header row of every file of the 2026-12-06 export, exactly (note the trailing spaces).
REAL_HEADERS = [
    "#", "Inside Information Platform", "Market Participant ", "Market Participant Code", "Message ID",
    "UMM Thread ID", "Version Number", "Publication date/time", "Event Status", "Balancing Zone",
    "Type of Event", "Event Start", "Event Stop", "Affected Asset or Unit ",
    "Affected Asset or Unit EIC code ", "Unit of measurement", "Unavailable Capacity", "Available Capacity",
    "Technical Capacity", "Type of Unavailability", "Reason for the unavailability", "Remarks", "Direction",
]

# gassco_umm_published_2021-07-01_2022-06-30.xlsx row 2 (# 1): negative unavailable capacity, remarks.
GULLFAKS = {
    "#": 1, "Inside Information Platform": "Gassco AS", "Market Participant": "Gassco AS",
    "Market Participant Code": "21X-NO-A-A0A0A-2", "Message ID": "2022-220__________________002",
    "UMM Thread ID": "2022-220_________________", "Version Number": "002",
    "Publication date/time": "2022-06-30T13:13:00+02:00", "Event Status": "Active",
    "Balancing Zone": "21Y000000000024I, 21YGB-UKGASGRIDW, 21Y0000000001278, 21YNL----TTF---1, "
                      "37Y701133MH0000P, 37Y701125MH0000I",
    "Type of Event": "Other unavailability", "Event Start": "2022-07-01T06:00:00+02:00",
    "Event Stop": "2022-07-11T06:00:00+02:00", "Affected Asset or Unit": "Gullfaks",
    "Affected Asset or Unit EIC code": None, "Unit of measurement": "mcm/d", "Unavailable Capacity": "-6.7",
    "Available Capacity": "19.5", "Technical Capacity": "12.8", "Type of Unavailability": "Planned",
    "Reason for the unavailability": "Yearly maintenance", "Remarks": "Increased production, uncertain duration",
    "Direction": None,
}

# Same file, rows 65 and 66 (# 64, 65): one Message ID listed twice, "Dismissed" then "Active",
# nanosecond publication time.
ST_FERGUS = {
    **GULLFAKS, "Message ID": "2022-215__________________001", "UMM Thread ID": "2022-215_________________",
    "Version Number": "001", "Publication date/time": "2022-06-15T14:52:46.033000000+02:00",
    "Balancing Zone": "21YGB-UKGASGRIDW", "Event Start": "2022-06-15T14:51:00+02:00",
    "Event Stop": "2022-06-16T06:00:00+02:00", "Affected Asset or Unit": "St.Fergus",
    "Unavailable Capacity": "28.8", "Available Capacity": "0", "Technical Capacity": "28.8",
    "Type of Unavailability": "Unplanned", "Reason for the unavailability": "Corrective maintenance",
    "Remarks": "Uncertain duration. ",
}
ST_FERGUS_DISMISSED = {**ST_FERGUS, "#": 64, "Event Status": "Dismissed"}
ST_FERGUS_ACTIVE = {**ST_FERGUS, "#": 65, "Event Status": "Active"}


def write_export(folder: Path, name: str, rows: list[dict], headers: list[str] = REAL_HEADERS) -> Path:
    """Write one export file the way ACER lays it out: sheet "UnavailabilityGas", header row, data rows."""
    openpyxl = pytest.importorskip("openpyxl")
    folder.mkdir(parents=True, exist_ok=True)
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "UnavailabilityGas"
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(header.strip()) for header in headers])
    path = folder / f"gassco_umm_published_{name}.xlsx"
    workbook.save(path)
    return path


# --- loading ---------------------------------------------------------------------------------------


def test_loads_a_real_row_as_published(tmp_path: Path) -> None:
    write_export(tmp_path, "2022-06-01_2022-06-30", [GULLFAKS])
    [m] = acer.load_acer_exports(tmp_path)

    assert m.source == "acer_export"
    assert (m.message_id, m.thread_id, m.incident_id, m.version, m.interval_index) == (
        "2022-220__________________002", "2022-220", "2022-220", 2, 0,
    )
    assert m.published_at_utc == datetime(2022, 6, 30, 11, 13, tzinfo=UTC)  # 13:13+02:00
    assert m.event_start_utc == datetime(2022, 7, 1, 4, 0, tzinfo=UTC)
    # Negative unavailable capacity and available > technical, exactly as published.
    assert (m.unit, m.unavailable_capacity, m.available_capacity, m.technical_capacity) == (
        "mcm/d", -6.7, 19.5, 12.8,
    )
    assert m.balancing_zones == [
        "21Y000000000024I", "21YGB-UKGASGRIDW", "21Y0000000001278",
        "21YNL----TTF---1", "37Y701133MH0000P", "37Y701125MH0000I",
    ]  # comma-separated in the export, published order kept
    assert (m.asset_name, m.reason, m.event_type, m.event_status) == (
        "Gullfaks", "Yearly maintenance", "Other unavailability", "Active",
    )
    assert m.market_participant_eic == "21X-NO-A-A0A0A-2"
    assert (m.remarks, m.direction, m.asset_eic, m.details_url) == (
        "Increased production, uncertain duration", None, None, None,
    )


def test_columns_are_mapped_by_name_not_position(tmp_path: Path) -> None:
    write_export(tmp_path / "real", "a", [GULLFAKS])
    write_export(tmp_path / "reordered", "a", [GULLFAKS], headers=list(reversed(REAL_HEADERS)))
    assert acer.load_acer_exports(tmp_path / "real") == acer.load_acer_exports(tmp_path / "reordered")


def test_nanosecond_publication_time_is_kept_to_the_millisecond(tmp_path: Path) -> None:
    write_export(tmp_path, "a", [ST_FERGUS_ACTIVE])
    [m] = acer.load_acer_exports(tmp_path)
    assert m.published_at_utc == datetime(2022, 6, 15, 12, 52, 46, 33000, tzinfo=UTC)
    assert m.remarks == "Uncertain duration."  # surrounding spaces stripped, as the Atom parser does


def test_non_zero_digits_past_microseconds_raise(tmp_path: Path) -> None:
    row = {**ST_FERGUS_ACTIVE, "Publication date/time": "2022-06-15T14:52:46.033000001+02:00"}
    write_export(tmp_path, "a", [row])
    with pytest.raises(ValueError, match="row 2: .*past microseconds"):
        acer.load_acer_exports(tmp_path)


def test_headers_that_differ_between_files_stop_the_load(tmp_path: Path) -> None:
    write_export(tmp_path, "a", [GULLFAKS])
    write_export(tmp_path, "b", [ST_FERGUS_ACTIVE], headers=REAL_HEADERS[:-1] + ["Flow Direction"])
    with pytest.raises(AcerExportError, match="Headers differ"):
        acer.load_acer_exports(tmp_path)


def test_missing_column_raises(tmp_path: Path) -> None:
    headers = [h for h in REAL_HEADERS if h != "Technical Capacity"]
    write_export(tmp_path, "a", [GULLFAKS], headers=headers)
    with pytest.raises(AcerExportError, match="Technical Capacity"):
        acer.load_acer_exports(tmp_path)


def test_empty_folder_raises(tmp_path: Path) -> None:
    with pytest.raises(AcerExportError, match="No gassco_umm_published"):
        acer.load_acer_exports(tmp_path)


def test_unknown_categorical_values_are_logged_and_kept(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    write_export(tmp_path, "a", [{**GULLFAKS, "Event Status": "Withdrawn", "Type of Unavailability": "Forced"}])
    with caplog.at_level(logging.WARNING, logger="pipeline.sources.acer"):
        export = read_acer_exports(tmp_path)
    assert [m.event_status for m in export.messages] == ["Withdrawn"]
    assert export.unknown_values == {"event_status": {"Withdrawn": 1}, "unavailability_type": {"Forced": 1}}
    assert "Withdrawn" in caplog.text


def test_thread_and_version_mismatches_are_counted_not_fixed(tmp_path: Path) -> None:
    row = {**GULLFAKS, "UMM Thread ID": "2022-221_________________", "Version Number": "003"}
    write_export(tmp_path, "a", [row, ST_FERGUS_ACTIVE])
    export = read_acer_exports(tmp_path)

    assert export.thread_id_mismatches == [
        ("gassco_umm_published_a.xlsx", 2, "2022-220__________________002", "2022-221_________________"),
    ]
    assert export.version_mismatches == [
        ("gassco_umm_published_a.xlsx", 2, "2022-220__________________002", "003"),
    ]
    gullfaks = next(m for m in export.messages if m.asset_name == "Gullfaks")
    assert (gullfaks.thread_id, gullfaks.version) == ("2022-220", 2)  # from the Message ID, not "fixed"


# --- repeated Message IDs --------------------------------------------------------------------------


@pytest.mark.parametrize("file_order", [[ST_FERGUS_DISMISSED, ST_FERGUS_ACTIVE],
                                        [ST_FERGUS_ACTIVE, ST_FERGUS_DISMISSED]])
def test_repeated_message_id_gets_interval_index_from_its_own_fields(tmp_path: Path, file_order) -> None:
    write_export(tmp_path, "a", [GULLFAKS, *file_order])
    export = read_acer_exports(tmp_path)

    rows = [(m.message_id, m.interval_index, m.event_status) for m in export.messages
            if m.message_id == "2022-215__________________001"]
    assert rows == [
        ("2022-215__________________001", 0, "Active"),
        ("2022-215__________________001", 1, "Dismissed"),
    ]  # same answer whatever the row order in the file
    assert export.exact_duplicates == 0


def test_rows_spread_over_files_are_numbered_together(tmp_path: Path) -> None:
    write_export(tmp_path, "a", [ST_FERGUS_DISMISSED])
    write_export(tmp_path, "b", [ST_FERGUS_ACTIVE])
    messages = acer.load_acer_exports(tmp_path)
    assert [(m.interval_index, m.event_status) for m in messages] == [(0, "Active"), (1, "Dismissed")]


def test_exact_duplicate_rows_are_counted(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    write_export(tmp_path, "a", [ST_FERGUS_ACTIVE, ST_FERGUS_ACTIVE])
    with caplog.at_level(logging.WARNING, logger="pipeline.sources.acer"):
        export = read_acer_exports(tmp_path)
    assert export.exact_duplicates == 1
    assert len(export.messages) == 2  # kept, with indexes 0 and 1
    assert "exact copies" in caplog.text


# --- history CSV -----------------------------------------------------------------------------------


def test_history_csv_is_the_store_layout_plus_acer_columns(tmp_path: Path) -> None:
    write_export(tmp_path, "a", [GULLFAKS, ST_FERGUS_DISMISSED, ST_FERGUS_ACTIVE])
    messages = acer.load_acer_exports(tmp_path)
    data = to_history_csv(messages)

    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"), newline="")))
    assert list(rows[0]) == UmmMessage.csv_columns() + list(ACER_ONLY_FIELDS)
    assert [(r["message_id"], r["interval_index"]) for r in rows] == [
        ("2022-215__________________001", "0"),
        ("2022-215__________________001", "1"),
        ("2022-220__________________002", "0"),
    ]  # publication order
    assert rows[2]["unavailable_capacity"] == "-6.7"
    assert rows[2]["balancing_zones"].count(";") == 5
    assert rows[2]["remarks"] == "Increased production, uncertain duration"
    assert rows[2]["direction"] == rows[2]["asset_eic"] == rows[2]["details_url"] == ""
    assert b"\r" not in data
    assert to_history_csv(list(reversed(messages))) == data  # same bytes whatever the input order


def test_history_csv_refuses_a_repeated_key(tmp_path: Path) -> None:
    write_export(tmp_path, "a", [GULLFAKS])
    [m] = acer.load_acer_exports(tmp_path)
    with pytest.raises(ValueError, match="not unique"):
        to_history_csv([m, m.model_copy(update={"event_status": "Dismissed"})])


def test_history_csv_refuses_atom_messages() -> None:
    atom = parse_atom((FIXTURES / "gassco_atom_1entry.xml").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="gassco_atom"):
        to_history_csv(atom)


# --- UmmMessage: ACER-only fields and the two CSV layouts ------------------------------------------


def test_atom_store_columns_are_unchanged() -> None:
    # The committed data/history/gassco_umm_messages.csv has exactly these columns; adding ACER fields
    # must not change them, or the hourly job refuses to append ("Migrate the store").
    assert UmmMessage.csv_columns() == [
        "source", "message_id", "thread_id", "incident_id", "version", "interval_index",
        "published_at_utc", "event_status", "unavailability_type", "event_type", "event_start_utc",
        "event_stop_utc", "asset_name", "unit", "unavailable_capacity", "available_capacity",
        "technical_capacity", "reason", "balancing_zones", "market_participant_eic", "details_url",
    ]


def test_atom_messages_leave_acer_fields_empty() -> None:
    [m] = parse_atom((FIXTURES / "gassco_atom_1entry.xml").read_text(encoding="utf-8"))
    assert (m.remarks, m.direction, m.asset_eic) == (None, None, None)
    with pytest.raises(ValueError, match="ACER-only field"):
        UmmMessage(**(m.model_dump() | {"remarks": "x"}))


def test_to_csv_row_never_drops_a_value(tmp_path: Path) -> None:
    write_export(tmp_path, "a", [GULLFAKS])
    [m] = acer.load_acer_exports(tmp_path)
    with pytest.raises(ValueError, match="would drop the values of \\['remarks'\\]"):
        m.to_csv_row()  # default columns are the Atom store's, which have no remarks column
    assert m.to_csv_row(UmmMessage.csv_columns(acer_extras=True))["remarks"].startswith("Increased")
