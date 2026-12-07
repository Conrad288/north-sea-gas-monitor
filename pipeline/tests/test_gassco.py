"""Tests for the Gassco Atom source (pipeline/sources/gassco.py) and the UmmMessage record.

No network: the real one-entry feed saved on 2026-12-07 plus synthetic fixtures (each says so in a comment).
"""

from __future__ import annotations

import csv
import io
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

import pipeline.run as run
from pipeline.models import UmmMessage, split_message_id
from pipeline.sources import gassco
from pipeline.sources.gassco import (
    GasscoFeedError,
    parse_atom,
    parse_atom_entries,
    parse_umm_document,
    quarantine_entries,
    update_store,
)

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def store_rows(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"), newline="")))


# --- messageId -> thread, incident, version -------------------------------------------------------


@pytest.mark.parametrize(
    ("message_id", "expected"),
    [
        ("2026-384__________________001", ("2026-384", "2026-384", 1)),
        ("2026-170-B________________002", ("2026-170-B", "2026-170", 2)),
        ("2024-448-A________________006", ("2024-448-A", "2024-448", 6)),
    ],
)
def test_split_message_id(message_id: str, expected: tuple[str, str, int]) -> None:
    assert split_message_id(message_id) == expected


@pytest.mark.parametrize("bad", ["2026-384", "2026-384__________________1", "UMM-1____001", ""])
def test_split_message_id_rejects_other_formats(bad: str) -> None:
    with pytest.raises(ValueError):
        split_message_id(bad)


# --- parsing ---------------------------------------------------------------------------------------


def test_parse_real_feed_one_entry() -> None:
    [m] = parse_atom(fixture("gassco_atom_1entry.xml"))

    assert m.source == "gassco_atom"
    assert (m.message_id, m.thread_id, m.incident_id, m.version, m.interval_index) == (
        "2026-384__________________001", "2026-384", "2026-384", 1, 0,
    )
    assert (m.event_status, m.event_type, m.unavailability_type) == (
        "Active", "Gas production field unavailability", "Planned",
    )
    # Published as 06:00+01:00 (CET), stored as 05:00 UTC.
    assert m.event_start_utc == datetime(2026, 12, 12, 5, 0, tzinfo=UTC)
    assert m.event_stop_utc == datetime(2026, 12, 13, 4, 59, tzinfo=UTC)
    assert m.published_at_utc == datetime(2026, 12, 7, 6, 52, 31, 3000, tzinfo=UTC)
    assert (m.unit, m.unavailable_capacity, m.available_capacity, m.technical_capacity) == (
        "mcm/d", 5.6, 18.0, 23.6,
    )
    assert m.reason == "Corrective maintenance"
    assert m.asset_name == "Gullfaks"
    assert m.balancing_zones == [
        "21Y000000000024I", "21Y0000000001278", "21YGB-UKGASGRIDW",
        "21YNL----TTF---1", "37Y701125MH0000I", "37Y701133MH0000P",
    ]
    assert m.market_participant_eic == "21X-NO-A-A0A0A-2"
    assert m.details_url == "https://umm.gassco.no/details?id=7e2b98b3-797c-4dde-9a61-9ca954d88c53"

    row = m.to_csv_row()
    assert row["event_start_utc"] == "2026-12-12T05:00:00Z"
    assert row["published_at_utc"] == "2026-12-07T06:52:31.003Z"
    assert row["balancing_zones"].split(";")[0] == "21Y000000000024I"


def test_parse_followup_thread_keeps_negative_capacity() -> None:
    [m] = parse_atom(fixture("gassco_atom_followup_negative.xml"))

    assert (m.thread_id, m.incident_id, m.version) == ("2026-170-B", "2026-170", 2)
    assert m.unavailable_capacity == -5.0  # sign error as published: not fixed here
    assert m.to_csv_row()["unavailable_capacity"] == "-5.0"
    assert m.event_start_utc == datetime(2026, 6, 1, 4, 0, tzinfo=UTC)  # 06:00+02:00 (CEST)
    assert m.asset_name == "Kårstø"


def test_empty_feed_returns_empty_list() -> None:
    assert parse_atom(fixture("gassco_atom_empty.xml")) == []


def test_html_page_raises() -> None:
    with pytest.raises(GasscoFeedError, match="not well-formed XML"):
        parse_atom(fixture("gassco_f5_block_page.html"))


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("", "Empty response body"),
        ("<html><body>Request Rejected</body></html>", "not an Atom feed"),
        # An Atom feed whose entries carry no UMM (like Gassco's realTimeAtom.xml nominations feed).
        (
            '<feed xmlns="http://www.w3.org/2005/Atom"><updated>2026-12-07T15:18:10Z</updated>'
            "<entry><id>urn:uuid:1</id><updated>2026-12-07T15:18:10Z</updated>"
            "<content>67.4</content></entry></feed>",
            "summary",
        ),
    ],
)
def test_responses_that_are_not_the_umm_feed_raise(text: str, match: str) -> None:
    with pytest.raises(GasscoFeedError, match=match):
        parse_atom(text)


def test_second_capacity_block_raises_instead_of_keeping_the_first() -> None:
    text = fixture("gassco_atom_1entry.xml")
    start, end = text.index("<capacity>"), text.index("</capacity>") + len("</capacity>")
    doubled = text[:end] + text[start:end] + text[end:]
    with pytest.raises(GasscoFeedError, match="exactly one <capacity>, found 2"):
        parse_atom(doubled)


def test_timestamp_without_offset_raises() -> None:
    text = fixture("gassco_atom_1entry.xml").replace(
        "2026-12-12T06:00:00.000+01:00", "2026-12-12T06:00:00.000"
    )
    with pytest.raises(GasscoFeedError, match="no UTC offset"):
        parse_atom(text)


def test_unknown_element_is_logged_not_guessed(caplog: pytest.LogCaptureFixture) -> None:
    text = fixture("gassco_atom_1entry.xml").replace(
        "<unavailabilityReason>", "<someNewElement>x</someNewElement><unavailabilityReason>"
    )
    with caplog.at_level(logging.WARNING, logger="pipeline.sources.gassco"):
        [m] = parse_atom(text)
    assert m.message_id == "2026-384__________________001"
    assert "someNewElement" in caplog.text


# --- quarantine ------------------------------------------------------------------------------------

BAD_ENTRY_ID = "urn:uuid:00000000-0000-0000-0000-000000000385"  # the synthetic entry in the fixture


def test_bad_entry_is_set_aside_and_the_good_one_parsed() -> None:
    parsed = parse_atom_entries(fixture("gassco_atom_2entries_1bad.xml"))

    assert [m.message_id for m in parsed.messages] == ["2026-384__________________001"]
    [bad] = parsed.quarantined
    assert bad.entry.entry_id == BAD_ENTRY_ID
    assert "<unavailableCapacity> is not a number: 'n/a'" in bad.error
    assert "2026-385__________________001" in bad.entry.summary


def test_strict_parse_still_raises_on_the_bad_entry() -> None:
    with pytest.raises(GasscoFeedError, match=f"Atom entry {BAD_ENTRY_ID}: .*not a number"):
        parse_atom(fixture("gassco_atom_2entries_1bad.xml"))


@pytest.mark.parametrize(
    "name_or_text",
    [
        "gassco_f5_block_page.html",
        # An entry without <summary>: not the UMM feed (like realTimeAtom.xml), so still fatal.
        '<feed xmlns="http://www.w3.org/2005/Atom"><updated>2026-12-07T15:18:10Z</updated>'
        "<entry><id>urn:uuid:1</id><updated>2026-12-07T15:18:10Z</updated>"
        "<content>67.4</content></entry></feed>",
    ],
)
def test_a_response_that_is_not_the_feed_is_not_quarantined(name_or_text: str) -> None:
    text = fixture(name_or_text) if name_or_text.endswith(".html") else name_or_text
    with pytest.raises(GasscoFeedError):
        parse_atom_entries(text)


def test_quarantine_writes_one_recoverable_file_per_entry_once(tmp_path: Path) -> None:
    parsed = parse_atom_entries(fixture("gassco_atom_2entries_1bad.xml"))

    assert quarantine_entries(parsed.quarantined, tmp_path) == 1
    [path] = tmp_path.glob("*.json")
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["entry"]["id"] == BAD_ENTRY_ID
    assert record["entry"]["link"] == "https://umm.gassco.no/details?id=00000000-0000-0000-0000-000000000385"
    assert "not a number" in record["error"]
    assert record["quarantined_at_utc"].endswith("Z")
    # The saved UMM text is what the parser received: re-parsing it reproduces the same failure.
    with pytest.raises(GasscoFeedError, match="not a number"):
        parse_umm_document(record["entry"]["summary"])

    before = path.read_bytes()
    assert quarantine_entries(parsed.quarantined, tmp_path) == 0  # same entry next hour
    assert path.read_bytes() == before  # keeps the first quarantine time
    assert not list(tmp_path.glob(".*.tmp"))


# --- store -----------------------------------------------------------------------------------------


def test_update_store_is_idempotent(tmp_path: Path) -> None:
    store = tmp_path / "store.csv"
    messages = parse_atom(fixture("gassco_atom_1entry.xml"))

    assert update_store(messages, store) == (1, 1)
    first_bytes, first_mtime = store.read_bytes(), store.stat().st_mtime_ns
    assert update_store(messages, store) == (0, 1)
    assert store.read_bytes() == first_bytes
    assert store.stat().st_mtime_ns == first_mtime  # not even rewritten


def test_update_store_appends_only_new_rows(tmp_path: Path) -> None:
    store = tmp_path / "store.csv"
    real = parse_atom(fixture("gassco_atom_1entry.xml"))
    followup = parse_atom(fixture("gassco_atom_followup_negative.xml"))
    update_store(real, store)
    before = store.read_bytes()

    assert update_store(real + followup, store) == (1, 2)
    assert store.read_bytes().startswith(before)  # existing rows untouched
    rows = store_rows(store)
    assert [r["message_id"] for r in rows] == [
        "2026-384__________________001", "2026-170-B________________002",
    ]
    assert list(rows[0]) == UmmMessage.csv_columns()
    assert rows[0]["balancing_zones"].count(";") == 5
    assert rows[1]["unavailable_capacity"] == "-5.0"
    assert rows[1]["asset_name"] == "Kårstø"  # UTF-8 round trip
    assert rows[1]["source"] == "gassco_atom"
    assert not list(tmp_path.glob("*.tmp"))  # temp file replaced, not left behind


def test_update_store_with_empty_feed_writes_header_once(tmp_path: Path) -> None:
    store = tmp_path / "store.csv"
    assert update_store([], store) == (0, 0)
    assert store.read_text(encoding="utf-8") == ",".join(UmmMessage.csv_columns()) + "\n"
    mtime = store.stat().st_mtime_ns
    assert update_store([], store) == (0, 0)
    assert store.stat().st_mtime_ns == mtime


def test_update_store_keeps_stored_row_when_feed_differs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = tmp_path / "store.csv"
    [m] = parse_atom(fixture("gassco_atom_1entry.xml"))
    update_store([m], store)
    before = store.read_bytes()
    with caplog.at_level(logging.WARNING, logger="pipeline.sources.gassco"):
        assert update_store([m.model_copy(update={"reason": "Changed text"})], store) == (0, 1)
    assert store.read_bytes() == before
    assert "differs in reason" in caplog.text


def test_update_store_matches_crlf_line_endings(tmp_path: Path) -> None:
    # git's autocrlf can check the store out with CRLF on Windows; appended rows must not mix endings.
    store = tmp_path / "store.csv"
    update_store(parse_atom(fixture("gassco_atom_1entry.xml")), store)
    store.write_bytes(store.read_bytes().replace(b"\n", b"\r\n"))
    update_store(parse_atom(fixture("gassco_atom_followup_negative.xml")), store)
    data = store.read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n") == 3


def test_update_store_refuses_a_store_with_other_columns(tmp_path: Path) -> None:
    store = tmp_path / "store.csv"
    store.write_text("message_id,something_else\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Migrate the store"):
        update_store(parse_atom(fixture("gassco_atom_1entry.xml")), store)


# --- hourly job ------------------------------------------------------------------------------------


def test_hourly_job_stores_feed_and_second_run_adds_nothing(offline_gassco) -> None:
    store = offline_gassco("gassco_atom_1entry.xml")
    assert run.main(["--job", "hourly"]) == 0
    assert len(store_rows(store)) == 1
    before = store.read_bytes()
    assert run.main(["--job", "hourly"]) == 0
    assert store.read_bytes() == before


def test_store_unchanged_when_parsing_fails(offline_gassco) -> None:
    store = offline_gassco("gassco_atom_1entry.xml")
    assert run.main(["--job", "hourly"]) == 0
    before = store.read_bytes()

    offline_gassco("gassco_f5_block_page.html")
    assert run.main(["--job", "hourly"]) == 1  # fails loudly
    assert store.read_bytes() == before


def test_hourly_job_stores_good_entries_and_quarantines_a_bad_one(
    offline_gassco, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = offline_gassco("gassco_atom_2entries_1bad.xml")
    quarantine = tmp_path / "quarantine"

    with caplog.at_level(logging.ERROR):
        assert run.main(["--job", "hourly"]) == 0  # one bad entry does not fail the job
    assert [r["message_id"] for r in store_rows(store)] == ["2026-384__________________001"]
    assert len(list(quarantine.glob("*.json"))) == 1
    assert BAD_ENTRY_ID in caplog.text
    assert "1 entry could not be parsed (1 newly quarantined" in caplog.text

    store_before = store.read_bytes()
    quarantined_before = {p.name: p.read_bytes() for p in quarantine.iterdir()}
    assert run.main(["--job", "hourly"]) == 0
    assert store.read_bytes() == store_before
    assert {p.name: p.read_bytes() for p in quarantine.iterdir()} == quarantined_before


def test_store_not_created_when_first_fetch_fails(offline_gassco, monkeypatch) -> None:
    store = offline_gassco("gassco_atom_1entry.xml")

    def failing_fetch(*args, **kwargs):
        request = httpx.Request("GET", gassco.ATOM_URL)
        raise httpx.HTTPStatusError("503", request=request, response=httpx.Response(503, request=request))

    monkeypatch.setattr(gassco, "fetch_atom", failing_fetch)
    assert run.main(["--job", "hourly"]) == 1
    assert not store.exists()


# --- fetch (mocked transport, no network) ----------------------------------------------------------


def _mock_client(statuses: list[int], body: str) -> httpx.Client:
    remaining = iter(statuses)

    def handler(request: httpx.Request) -> httpx.Response:
        status = next(remaining)
        return httpx.Response(status, text=body if status == 200 else "busy")

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_retries_5xx_with_backoff_and_caches_every_response(tmp_path: Path, monkeypatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(gassco.time, "sleep", waits.append)
    body = fixture("gassco_atom_1entry.xml")

    text = gassco.fetch_atom(_mock_client([503, 429, 200], body), raw_dir=tmp_path)

    assert text == body
    assert waits == [2.0, 4.0]
    assert len(list(tmp_path.glob("atom_*.xml"))) == 3


def test_fetch_raises_after_last_retry(tmp_path: Path, monkeypatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(gassco.time, "sleep", waits.append)
    with pytest.raises(httpx.HTTPStatusError):
        gassco.fetch_atom(_mock_client([503, 503, 503], ""), raw_dir=tmp_path, retries=2)
    assert waits == [2.0, 4.0]
    assert len(list(tmp_path.glob("atom_*.xml"))) == 3
