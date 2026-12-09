"""Tests for the UMM -> outage transform (pipeline/transform/outages.py) and the public JSON writer
(pipeline/transform/publish.py), including the hourly job end to end.

Inputs are the synthetic stores fixtures/synthetic_acer_umm_messages.csv and
fixtures/synthetic_gassco_umm_messages.csv (made up for these tests; every row's reason starts with
"SYNTHETIC:"). Their threads, and what each one is for:
  2026-901     latest version listed as Active + Dismissed; published_at from version 1
  2026-902/-A  a follow-up thread sharing incident 2026-902
  2026-903     pattern A (capacity increase): flagged, not in outages.json
  2026-904     pattern B (sign error): abs(), sign_corrected
  2026-905     pattern C (unexplained negative, Dismissed): flagged, not in outages.json
  2026-906     positive but inconsistent: flagged, still an outage
  2026-907     one Message ID used by Heidrun and Troll; version 2 is Troll at 0 mcm/d, so it is in
               build_threads() but not in outages.json (volume <= 0)
  2026-908     Active + Inactive; 2026-909 Active + Dismissed + Inactive
  2025-910     outside the 90-day window
  2026-911     ended long ago, updated recently: in the window
  2026-912     ends in 2027, published long ago: in the window
  2026-913     version 1 in both stores (reason differs), version 2 only in the Atom store
The clock is conftest.TEST_NOW (2026-12-08), so the window starts 2026-09-09.
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

import pipeline.run as run
from pipeline.models import MetaFile, OutagesFile, UmmMessage
from pipeline.sources.gassco import parse_atom
from pipeline.tests.conftest import SYNTHETIC_ACER, SYNTHETIC_ATOM, TEST_NOW, read_fixture
from pipeline.transform import outages, publish, topology

IN_OUTAGES_JSON = [
    "2026-901", "2026-902", "2026-902-A", "2026-904", "2026-906",
    "2026-908", "2026-909", "2026-911", "2026-912", "2026-913",
]


@pytest.fixture(scope="module")
def threads() -> pd.DataFrame:
    return outages.build_threads(SYNTHETIC_ACER, SYNTHETIC_ATOM)


def thread(threads: pd.DataFrame, thread_id: str) -> dict[str, object]:
    return threads.set_index("id").loc[thread_id].to_dict()


def acer_rows() -> pd.DataFrame:
    return outages.load_store(SYNTHETIC_ACER, acer_extras=True)


def ts(text: str) -> pd.Timestamp:
    return pd.Timestamp(text)


# --- reading the stores ----------------------------------------------------------------------------


@pytest.mark.parametrize(("path", "acer_extras"), [(SYNTHETIC_ACER, True), (SYNTHETIC_ATOM, False)])
def test_from_csv_row_reads_back_what_to_csv_row_wrote(path: Path, acer_extras: bool) -> None:
    columns = UmmMessage.csv_columns(acer_extras=acer_extras)
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows
    for row in rows:
        assert UmmMessage.from_csv_row(row).to_csv_row(columns) == row


def test_from_csv_row_round_trips_a_real_atom_message() -> None:
    (message,) = parse_atom(read_fixture("gassco_atom_1entry.xml"))
    assert UmmMessage.from_csv_row(message.to_csv_row()) == message


def test_load_store_refuses_other_columns(tmp_path: Path) -> None:
    store = tmp_path / "store.csv"
    store.write_text("message_id,something_else\n", encoding="utf-8")
    with pytest.raises(ValueError, match="has columns"):
        outages.load_store(store, acer_extras=False)


# --- rule 1: one row per message -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message_id", "statuses_seen", "final_status", "n_rows"),
    [
        ("2026-901__________________001", "Active", "Active", 1),
        ("2026-901__________________002", "Active;Dismissed", "Dismissed", 2),
        ("2026-908__________________001", "Active;Inactive", "Inactive", 2),
        ("2026-909__________________001", "Active;Dismissed;Inactive", "Dismissed", 3),
        ("2026-905__________________001", "Dismissed", "Dismissed", 1),
    ],
)
def test_status_rows_collapse_with_final_status(
    message_id: str, statuses_seen: str, final_status: str, n_rows: int
) -> None:
    messages = outages.collapse_status_rows(acer_rows())
    (row,) = messages[messages["message_id"] == message_id].to_dict("records")
    assert (row["statuses_seen"], row["final_status"], row["n_rows"]) == (statuses_seen, final_status, n_rows)


def test_collapse_counts_and_keeps_the_first_rows_zone_order() -> None:
    rows = acer_rows()
    messages = outages.collapse_status_rows(rows)
    assert (len(rows), len(messages)) == (22, 18)
    (row,) = messages[messages["message_id"] == "2026-901__________________002"].to_dict("records")
    assert row["balancing_zones"] == ["21YGB-UKGASGRIDW", "21YNL----TTF---1"]  # interval 0's order
    assert "event_status" not in messages.columns and "interval_index" not in messages.columns


def test_rows_of_one_message_that_differ_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    rows = acer_rows()
    pair = (rows["message_id"] == "2026-908__________________001") & (rows["event_status"] == "Inactive")
    rows.loc[pair, "available_capacity"] = 8.0
    with caplog.at_level(logging.WARNING):
        messages = outages.collapse_status_rows(rows)
    assert "2026-908__________________001 (Visund): its rows differ in available_capacity" in caplog.text
    (row,) = messages[messages["message_id"] == "2026-908__________________001"].to_dict("records")
    assert row["available_capacity"] == 9.0  # the first row (Active) is kept


def test_unknown_event_status_raises() -> None:
    rows = acer_rows()
    rows.loc[0, "event_status"] = "Cancelled"
    with pytest.raises(ValueError, match="Cancelled"):
        outages.collapse_status_rows(rows)


def test_message_id_collision_is_kept_as_two_flagged_rows() -> None:
    messages = outages.collapse_status_rows(acer_rows())
    collided = messages[messages["message_id"] == "2026-907__________________001"]
    assert sorted(collided["asset_name"]) == ["Heidrun", "Troll"]
    assert collided["id_collision"].all()
    assert messages.loc[messages["id_collision"], "message_id"].unique().tolist() == ["2026-907__________________001"]


# --- rule 2: merge the stores ----------------------------------------------------------------------


def test_atom_row_wins_on_overlap_and_each_difference_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    acer_messages = outages.collapse_status_rows(acer_rows())
    atom_messages = outages.collapse_status_rows(outages.load_store(SYNTHETIC_ATOM, acer_extras=False))
    with caplog.at_level(logging.WARNING):
        merged = outages.merge_sources(acer_messages, atom_messages)

    (row,) = merged[merged["message_id"] == "2026-913__________________001"].to_dict("records")
    assert row["source"] == "gassco_atom"
    assert row["reason"] == "SYNTHETIC: Atom copy, reason differs from ACER"
    assert len(merged) == 18 - 1 + 2
    differences = [r.getMessage() for r in caplog.records if "differs between stores" in r.getMessage()]
    assert differences == [
        "2026-913__________________001: reason differs between stores "
        "(Atom 'SYNTHETIC: Atom copy, reason differs from ACER', "
        "ACER 'SYNTHETIC: ACER copy of a message also in the Atom store'); kept the Atom value"
    ]


def test_merge_compares_zones_as_sets_and_logs_timestamps_readably(caplog: pytest.LogCaptureFixture) -> None:
    acer_messages = outages.collapse_status_rows(acer_rows())
    atom_messages = outages.collapse_status_rows(outages.load_store(SYNTHETIC_ATOM, acer_extras=False))
    first = atom_messages["message_id"] == "2026-913__________________001"
    atom_messages.loc[first, "balancing_zones"] = pd.Series([["21YNL----TTF---1", "21YGB-UKGASGRIDW"]],
                                                            index=atom_messages.index[first])
    atom_messages.loc[first, "event_stop_utc"] = ts("2026-12-06T07:00:00Z")
    with caplog.at_level(logging.WARNING):
        outages.merge_sources(acer_messages, atom_messages)
    assert "balancing_zones" not in caplog.text  # same zones, other order: not a difference
    assert "event_stop_utc differs between stores (Atom 2026-12-06T07:00:00Z, ACER 2026-12-06T05:00:00Z)" in caplog.text


# --- rule 3: capacity check ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("thread_id", "volume", "raw", "flag", "sign_corrected"),
    [
        ("2026-903", -1.8, -1.8, "capacity_increase", False),  # A: -1.8 + 25.8 = 24.0
        ("2026-904", 17.5, -17.5, None, True),  # B: 17.5 + 108.5 = 126.0
        ("2026-905", -5.0, -5.0, "negative_unexplained", False),  # C: neither adds up to 80.0
        ("2026-906", 10.0, 10.0, "inconsistent", False),  # 10 + 80 = 90, not 97.6
        ("2026-902", 10.0, 10.0, None, False),  # 10 + 15 = 25
    ],
)
def test_capacity_outcomes(
    threads: pd.DataFrame, thread_id: str, volume: float, raw: float, flag: str | None, sign_corrected: bool
) -> None:
    record = thread(threads, thread_id)
    assert record["volume_mcmd"] == volume
    assert record["unavailable_capacity_raw"] == raw
    assert record["capacity_flag"] == flag
    assert record["sign_corrected"] is sign_corrected


@pytest.mark.parametrize(
    ("unavailable", "available", "technical", "outcome"),
    [
        (-7.0, 11.9, 19.0, "sign_corrected"),  # real Skarv 2022-36-A 001: gap exactly 0.1 is within
        (5.0, 18.9, 24.0, "ok"),  # positive, gap exactly 0.1
        (5.0, 18.8, 24.0, "inconsistent"),  # positive, gap 0.2
        (0.0, 126.0, 126.0, "ok"),
        (-0.0, 126.0, 126.0, "ok"),  # -0.0 is not negative
    ],
)
def test_capacity_tolerance_edges(unavailable: float, available: float, technical: float, outcome: str) -> None:
    frame = pd.DataFrame({
        "unit": ["mcm/d"], "unavailability_type": ["Planned"], "unavailable_capacity": [unavailable],
        "available_capacity": [available], "technical_capacity": [technical],
    })
    checked = outages.check_capacity(frame)
    assert outages.capacity_outcome(checked).tolist() == [outcome]
    assert checked["unavailable_capacity_raw"].tolist() == [unavailable]  # never overwritten


def test_capacity_in_another_unit_raises() -> None:
    frame = pd.DataFrame({
        "unit": ["GWh/d"], "unavailability_type": ["Planned"], "unavailable_capacity": [1.0],
        "available_capacity": [1.0], "technical_capacity": [2.0],
    })
    with pytest.raises(ValueError, match="GWh/d"):
        outages.check_capacity(frame)


def test_capacity_outcomes_are_logged_by_type(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        outages.build_threads(SYNTHETIC_ACER, SYNTHETIC_ATOM)
    assert "capacity_increase {'Planned': 1, 'Unplanned': 0}" in caplog.text
    assert "sign_corrected {'Planned': 0, 'Unplanned': 1}" in caplog.text


# --- rule 4: one record per thread -----------------------------------------------------------------


def test_published_at_is_the_earliest_version_and_the_rest_the_latest(threads: pd.DataFrame) -> None:
    record = thread(threads, "2026-901")
    assert record["published_at"] == ts("2026-11-01T08:00:00Z")  # version 1
    assert record["updated_at"] == ts("2026-11-02T09:30:00Z")  # version 2
    assert record["start"] == ts("2026-11-01T06:00:00Z")
    assert record["end"] == ts("2026-11-05T06:00:00Z")  # version 1 said 11-03
    assert record["volume_mcmd"] == 30.0  # version 1 said 20.0
    assert record["status"] == "Dismissed"
    assert (record["first_version"], record["latest_version"], record["n_messages"]) == (1, 2, 2)


def test_collision_thread_follows_its_latest_version(threads: pd.DataFrame) -> None:
    record = thread(threads, "2026-907")
    assert (record["asset_name"], record["asset_id"], record["volume_mcmd"]) == ("Troll", "troll", 0.0)
    assert record["published_at"] == ts("2026-11-15T11:37:00Z")  # earliest version 001 (the Heidrun message)
    assert record["id_collision"] is True
    assert record["n_messages"] == 3


def test_follow_up_threads_share_incident_id_but_stay_apart(threads: pd.DataFrame) -> None:
    main, follow_up = thread(threads, "2026-902"), thread(threads, "2026-902-A")
    assert main["incident_id"] == follow_up["incident_id"] == "2026-902"
    assert (main["type"], follow_up["type"]) == ("planned", "unplanned")


def test_thread_spanning_both_stores(threads: pd.DataFrame) -> None:
    record = thread(threads, "2026-913")
    assert record["source"] == "gassco_atom"
    assert record["published_at"] == ts("2026-12-04T09:00:00Z")
    assert record["updated_at"] == ts("2026-12-07T10:00:00Z")
    assert record["volume_mcmd"] == 8.0
    assert record["asset_id"] == "st-fergus"
    assert record["topology_id"] == "st-fergus"


def test_one_row_per_thread(threads: pd.DataFrame) -> None:
    assert threads["id"].is_unique
    assert len(threads) == 14


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Aasta Hansteen", "aasta-hansteen"),
        ("AAsgard", "aasgard"),
        ("St.Fergus", "st-fergus"),
        ("Fields Delivering into SEGAL", "fields-delivering-into-segal"),
        ("Hammerfest LNG - Melkoeya", "hammerfest-lng-melkoeya"),
        ("Hammerfest LNG-Melkoeya", "hammerfest-lng-melkoeya"),  # same id: spacing only
        ("Hammerfest LNG - Melkeoeya", "hammerfest-lng-melkeoeya"),  # other spelling, other id
    ],
)
def test_asset_slug(name: str, slug: str) -> None:
    assert outages.asset_slug(name) == slug


@pytest.mark.parametrize("name", ["Kårstø", "---"])
def test_asset_slug_refuses_names_it_cannot_slug(name: str) -> None:
    with pytest.raises(ValueError):
        outages.asset_slug(name)


# --- rule 5: the network id of each thread's asset (asset_aliases.csv) -----------------------------

ALIASES_HEADER = "umm_asset_name,topology_id,note,confidence,source_url\n"


def test_load_topology_ids_reads_the_alias_table(tmp_path: Path) -> None:
    path = tmp_path / "asset_aliases.csv"
    path.write_text(ALIASES_HEADER + "Troll,troll,SYNTHETIC,data,https://example.invalid/a\n"
                    "Gina Krog Import,gina-krog-gassimport,SYNTHETIC,documented,https://example.invalid/b\n"
                    "Mystery,unmapped,SYNTHETIC,inferred,\n", encoding="utf-8")
    assert outages.load_topology_ids(path) == {
        "Troll": "troll", "Gina Krog Import": "gina-krog-gassimport", "Mystery": "unmapped"}


def test_load_topology_ids_refuses_a_changed_header(tmp_path: Path) -> None:
    path = tmp_path / "asset_aliases.csv"
    path.write_text("umm_asset_name,id\nTroll,troll\n", encoding="utf-8")
    with pytest.raises(ValueError, match="has columns"):
        outages.load_topology_ids(path)


def test_every_thread_gets_the_topology_id_of_its_asset(threads: pd.DataFrame) -> None:
    aliases = outages.load_topology_ids()  # the committed pipeline/config/asset_aliases.csv (read-only)
    assert (threads["topology_id"] == threads["asset_name"].map(aliases)).all()
    assert list(threads.columns[:6]) == ["id", "incident_id", "asset_name", "asset_id", "topology_id", "type"]
    assert thread(threads, "2026-901")["topology_id"] == "troll"


@pytest.mark.parametrize(
    ("asset_name", "asset_id", "topology_id"),
    [
        ("Troll", "troll", "troll"),  # slug and network id agree
        ("Gina Krog Import", "gina-krog-import", "gina-krog-gassimport"),  # they don't: the alias table joins
        ("Hammerfest LNG - Melkoeya", "hammerfest-lng-melkoeya", "hammerfest-lng"),
        ("Hammerfest LNG - Melkeoeya", "hammerfest-lng-melkeoeya", "hammerfest-lng"),
    ],
)
def test_topology_id_comes_from_the_alias_table_not_the_slug(asset_name: str, asset_id: str, topology_id: str) -> None:
    rows = pd.DataFrame({"id": ["x"], "asset_name": [asset_name], "asset_id": [outages.asset_slug(asset_name)]})
    mapped = outages.map_topology_ids(rows, outages.load_topology_ids())
    assert (mapped.loc[0, "asset_id"], mapped.loc[0, "topology_id"]) == (asset_id, topology_id)


def test_an_asset_without_an_alias_fails_loudly(threads: pd.DataFrame) -> None:
    aliases = outages.load_topology_ids()
    del aliases["Troll"], aliases["Visund"]
    with pytest.raises(ValueError, match=r"\['Troll', 'Visund'\] have no row in pipeline/config/asset_aliases.csv"):
        outages.map_topology_ids(threads.drop(columns="topology_id"), aliases)


def test_the_hourly_job_fails_on_an_asset_without_an_alias(offline_gassco, tmp_path: Path, monkeypatch) -> None:
    offline_gassco("gassco_atom_1entry.xml")  # Gullfaks
    aliases = tmp_path / "asset_aliases.csv"
    rows = [line for line in topology.ALIASES_PATH.read_text(encoding="utf-8").splitlines(keepends=True)
            if not line.startswith("Gullfaks,")]
    aliases.write_text("".join(rows), encoding="utf-8")
    monkeypatch.setattr(topology, "ALIASES_PATH", aliases)
    assert run.main(["--job", "hourly"]) == 1
    assert_outage_step_wrote_nothing(tmp_path)


def test_an_outage_on_an_unmapped_asset_is_refused(threads: pd.DataFrame) -> None:
    unmapped = threads.assign(topology_id=threads["topology_id"].where(threads["id"] != "2026-904", "unmapped"))
    with pytest.raises(ValueError, match="mapped to 'unmapped'"):
        outages.build_outages_file(unmapped, TEST_NOW)


# --- rule 6: what outages.json holds ---------------------------------------------------------------


def test_outages_file_window_and_exclusions(threads: pd.DataFrame, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        result = outages.build_outages_file(threads, TEST_NOW)
    ids = [r.id for r in result.records]
    assert sorted(ids) == sorted(IN_OUTAGES_JSON)
    assert "2025-910" not in ids  # outside the window
    assert "2026-903" not in ids and "2026-905" not in ids  # capacity_increase, negative_unexplained
    assert "2026-907" not in ids  # latest version 0 mcm/d
    assert [r.start for r in result.records] == sorted(r.start for r in result.records)
    assert {r.id: r.status for r in result.records}["2026-901"] == "Dismissed"  # kept, with its status
    assert result.as_of == datetime(2026, 12, 7, 10, tzinfo=UTC)
    assert result.generated_at == TEST_NOW
    assert "excluded as not outages: 2 {'capacity_increase': 1, 'negative_unexplained': 1}" in caplog.text
    assert "excluded with volume <= 0: 1 ['2026-907']" in caplog.text


def test_volume_at_or_below_zero_is_left_out_of_outages_json_only(threads: pd.DataFrame) -> None:
    zero = thread(threads, "2026-907")
    assert zero["volume_mcmd"] == 0.0 and zero["capacity_flag"] is None  # an ordinary thread at 0 mcm/d
    cases = pd.DataFrame([
        {**zero, "id": "zero", "volume_mcmd": 0.0},
        {**zero, "id": "negative", "volume_mcmd": -0.5},  # not reachable without a flag; guarded anyway
        {**zero, "id": "tiny", "volume_mcmd": 0.1},
    ])
    assert outages.select_outages(cases, TEST_NOW)["id"].tolist() == ["tiny"]
    assert "2026-907" in set(threads["id"])  # build_threads() keeps it


def test_window_edges_are_inclusive(threads: pd.DataFrame) -> None:
    cutoff = pd.Timestamp(TEST_NOW) - outages.OUTAGE_WINDOW
    old = thread(threads, "2025-910")
    cases = pd.DataFrame([
        {**old, "id": "end-at-cutoff", "end": cutoff},
        {**old, "id": "updated-at-cutoff", "updated_at": cutoff},
        {**old, "id": "both-just-before", "end": cutoff - timedelta(microseconds=1),
         "updated_at": cutoff - timedelta(microseconds=1)},
    ])
    assert sorted(outages.select_outages(cases, TEST_NOW)["id"]) == ["end-at-cutoff", "updated-at-cutoff"]


def test_no_records_raises(threads: pd.DataFrame) -> None:
    with pytest.raises(ValueError, match="No outage records"):
        outages.build_outages_file(threads, datetime(2030, 1, 1, tzinfo=UTC))


def test_outages_json_timestamps_are_utc_with_z(threads: pd.DataFrame) -> None:
    data = json.loads(outages.build_outages_file(threads, TEST_NOW).model_dump_json())
    (record,) = [r for r in data["records"] if r["id"] == "2026-901"]
    assert record == {
        "id": "2026-901", "asset_id": "troll", "topology_id": "troll", "asset_name": "Troll", "type": "unplanned",
        "start": "2026-11-01T06:00:00Z", "end": "2026-11-05T06:00:00Z", "volume_mcmd": 30.0,
        "published_at": "2026-11-01T08:00:00Z", "updated_at": "2026-11-02T09:30:00Z",
        "status": "Dismissed", "incident_id": "2026-901",
    }
    assert data["generated_at"] == "2026-12-08T00:00:00Z" and data["as_of"] == "2026-12-07T10:00:00Z"


# --- publish: outages.json and meta.json -----------------------------------------------------------


@pytest.fixture
def outages_file(threads: pd.DataFrame) -> OutagesFile:
    return outages.build_outages_file(threads, TEST_NOW)


def test_publish_writes_both_contracts(tmp_path: Path, outages_file: OutagesFile) -> None:
    assert publish.publish_outages(outages_file, tmp_path) == (True, True)
    assert OutagesFile.model_validate_json((tmp_path / "outages.json").read_bytes()) == outages_file
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    assert meta == {
        "generated_at": "2026-12-08T00:00:00Z",
        "datasets": {
            "outages": {
                "name": "Norwegian gas outages (UMM)",
                "as_of": "2026-12-07T10:00:00Z",
                "source_url": "https://umm.gassco.no",
                "history_source_url": "https://remitportal.acer.europa.eu/portal/inside-information-access",
            }
        },
    }
    assert not list(tmp_path.glob(".*.tmp"))


def test_publish_with_unchanged_content_writes_nothing(tmp_path: Path, outages_file: OutagesFile) -> None:
    publish.publish_outages(outages_file, tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    later = outages_file.model_copy(update={"generated_at": TEST_NOW + timedelta(hours=1)})
    assert publish.publish_outages(later, tmp_path) == (False, False)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_publish_rewrites_when_records_change(tmp_path: Path, outages_file: OutagesFile) -> None:
    publish.publish_outages(outages_file, tmp_path)
    fewer = outages_file.model_copy(update={"records": outages_file.records[1:],
                                            "generated_at": TEST_NOW + timedelta(hours=1)})
    assert publish.publish_outages(fewer, tmp_path) == (True, True)
    meta = MetaFile.model_validate_json((tmp_path / "meta.json").read_bytes())
    assert meta.generated_at == TEST_NOW + timedelta(hours=1)


def test_publish_keeps_other_datasets_in_meta(tmp_path: Path, outages_file: OutagesFile) -> None:
    storage = {"name": "EU gas storage (GIE AGSI+)", "as_of": "2026-12-06T00:00:00Z",
               "source_url": "https://agsi.gie.eu"}
    (tmp_path / "meta.json").write_text(
        json.dumps({"generated_at": "2026-12-07T19:30:00Z", "datasets": {"storage": storage}}), encoding="utf-8"
    )
    publish.publish_outages(outages_file, tmp_path)
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    assert meta["datasets"]["storage"] == storage
    assert sorted(meta["datasets"]) == ["outages", "storage"]


def test_publish_refuses_a_meta_file_it_cannot_read(tmp_path: Path, outages_file: OutagesFile) -> None:
    (tmp_path / "meta.json").write_text('{"datasets": {}}', encoding="utf-8")  # no generated_at
    with pytest.raises(ValueError, match="does not match the MetaFile contract"):
        publish.publish_outages(outages_file, tmp_path)
    assert not (tmp_path / "outages.json").exists()
    assert (tmp_path / "meta.json").read_text(encoding="utf-8") == '{"datasets": {}}'


# --- hourly job end to end -------------------------------------------------------------------------


def test_hourly_job_writes_outages_and_meta(offline_gassco, tmp_path: Path) -> None:
    offline_gassco("gassco_atom_1entry.xml")
    assert run.main(["--job", "hourly"]) == 0
    written = OutagesFile.model_validate_json((tmp_path / "public" / "outages.json").read_bytes())
    # The synthetic ACER outages (2026-913 from its ACER version alone here) plus the real Atom fixture's
    # Gullfaks message (2026-12-12 to 12-13).
    assert sorted(r.id for r in written.records) == sorted([*IN_OUTAGES_JSON, "2026-384"])
    meta = MetaFile.model_validate_json((tmp_path / "public" / "meta.json").read_bytes())
    assert meta.datasets["outages"].as_of == written.as_of


def test_hourly_second_run_reports_no_change(offline_gassco, tmp_path: Path, caplog) -> None:
    offline_gassco("gassco_atom_1entry.xml")
    assert run.main(["--job", "hourly"]) == 0
    public = tmp_path / "public"
    before = {p.name: p.read_bytes() for p in public.iterdir()}
    with caplog.at_level(logging.INFO):
        assert run.main(["--job", "hourly"]) == 0
    assert "1 message(s) parsed, 0 new" in caplog.text
    assert "outages.json unchanged" in caplog.text
    assert {p.name: p.read_bytes() for p in public.iterdir()} == before


def test_zero_records_fail_the_job_and_leave_the_json(offline_gassco, tmp_path: Path, monkeypatch) -> None:
    offline_gassco("gassco_atom_1entry.xml")
    assert run.main(["--job", "hourly"]) == 0
    public = tmp_path / "public"
    before = {p.name: p.read_bytes() for p in public.iterdir()}

    monkeypatch.setattr(outages, "utc_now", lambda: datetime(2030, 1, 1, tzinfo=UTC))  # nothing in window
    assert run.main(["--job", "hourly"]) == 1
    assert {p.name: p.read_bytes() for p in public.iterdir()} == before


def test_transform_error_fails_the_job_and_leaves_the_json(offline_gassco, tmp_path: Path, monkeypatch) -> None:
    store = offline_gassco("gassco_atom_1entry.xml")

    def broken(*args, **kwargs):
        raise ValueError("synthetic transform failure")

    monkeypatch.setattr(outages, "build_threads", broken)
    assert run.main(["--job", "hourly"]) == 1
    assert store.exists()  # the message was still captured
    assert_outage_step_wrote_nothing(tmp_path)


def assert_outage_step_wrote_nothing(tmp_path: Path) -> None:
    """The outage step failed: no outages.json, no outages entry, no outages_checked_at. The hourly job's other
    step (nominations) still ran and wrote its own file and meta.json entry."""
    public = tmp_path / "public"
    assert not (public / "outages.json").exists()
    meta = MetaFile.model_validate_json((public / "meta.json").read_bytes())
    assert sorted(meta.datasets) == ["nominations"]
    assert meta.outages_checked_at is None
