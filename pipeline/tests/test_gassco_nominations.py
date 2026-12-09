"""Tests for Gassco's same-day exit nominations: the feed parser (pipeline/sources/gassco_nominations.py), the
nominations.json contract and transform (pipeline/models.py, pipeline/transform/nominations.py), the daily history
CSV, publishing only on a value change, and the hourly job's nominations step. No network: the parser reads the
saved real feed (fixtures/gassco_realtime_atom.xml, fetched 2026-12-09 15:03 UTC) or variants of it.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

import pipeline.run as run
from pipeline.models import ExitNomination, MetaFile, NominationsFile
from pipeline.sources import gassco_nominations as gn
from pipeline.tests.conftest import NOMINATIONS_FIXTURE, NOMINATIONS_NOW, read_fixture
from pipeline.transform import flows, nominations, publish

FEED_UPDATED = datetime(2026, 12, 9, 15, 3, 10, tzinfo=UTC)
EXPECTED = [  # the saved feed, in its order
    ("dornum", 67.59), ("emden", 66.9), ("nybro", 21.3), ("dunkerque", 48.2), ("zeebrugge", 44.9),
    ("easington", 64.7), ("st-fergus", 3.8), ("segal", 10.7), ("other", 0.7), ("ncs-total", 328.8),
]


def feed(**replace: str) -> str:
    """The saved feed with exact text replacements (old=new pairs given as a dict through **)."""
    text = read_fixture(NOMINATIONS_FIXTURE)
    for old, new in replace.items():
        assert old in text, old
        text = text.replace(old, new)
    return text


def snapshot(text: str | None = None, now: datetime = NOMINATIONS_NOW) -> gn.NominationsSnapshot:
    return gn.parse_feed(text if text is not None else read_fixture(NOMINATIONS_FIXTURE), now)


def nominations_file(snap: gn.NominationsSnapshot | None = None) -> NominationsFile:
    return nominations.build_nominations_file(snap or snapshot(), flows.load_points(), NOMINATIONS_NOW)


# --- parser --------------------------------------------------------------------------------------------


def test_parses_every_entry_of_the_real_feed_in_order() -> None:
    snap = snapshot()
    assert [(v.id, v.mcmd) for v in snap.values] == EXPECTED
    assert snap.updated_at == FEED_UPDATED
    assert snap.gas_day == date(2026, 12, 9)
    assert snap.by_id()["dornum"].gassco_name == "Exit Nomination Dornum (MSm3)"


@pytest.mark.parametrize(
    ("moment", "gas_day"),
    [
        (datetime(2026, 12, 9, 4, 59, 59, tzinfo=UTC), date(2026, 12, 8)),  # 05:59:59 CET: still the 8th
        (datetime(2026, 12, 9, 5, 0, tzinfo=UTC), date(2026, 12, 9)),  # 06:00 CET: the 9th begins
        (datetime(2026, 7, 1, 3, 59, 59, tzinfo=UTC), date(2026, 6, 30)),  # 05:59:59 CEST
        (datetime(2026, 7, 1, 4, 0, tzinfo=UTC), date(2026, 7, 1)),  # 06:00 CEST
        (datetime(2026, 12, 9, 23, 30, tzinfo=UTC), date(2026, 12, 9)),  # 00:30 CET on the 10th: still the 9th
    ],
    ids=["before-6-winter", "at-6-winter", "before-6-summer", "at-6-summer", "after-midnight-cet"],
)
def test_gas_day_is_the_one_in_progress(moment: datetime, gas_day: date) -> None:
    assert gn.gas_day_at(moment) == gas_day


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "Empty response"),
        (read_fixture("gassco_f5_block_page.html"), "not well-formed XML|not an Atom feed"),
        (read_fixture("gassco_atom_empty.xml"), "Feed title"),  # the outage feed is not this feed
    ],
    ids=["empty", "f5-page", "outage-feed"],
)
def test_a_response_that_is_not_the_feed_fails(text: str, message: str) -> None:
    with pytest.raises(gn.NominationsFeedError, match=message):
        snapshot(text)


def test_an_unknown_title_fails() -> None:
    with pytest.raises(gn.NominationsFeedError, match="unknown title"):
        snapshot(feed(**{"Exit Nomination Nybro (MSm3)": "Exit Nomination Nybro Baltic (MSm3)"}))


def test_a_missing_entry_fails() -> None:
    text = read_fixture(NOMINATIONS_FIXTURE)
    start = text.index("<entry>", text.index("Exit Nomination Emden") - 200)
    end = text.index("</entry>", start) + len("</entry>")
    with pytest.raises(gn.NominationsFeedError, match="missing: \\['Exit Nomination Emden"):
        snapshot(text[:start] + text[end:])


def test_a_repeated_entry_fails() -> None:
    with pytest.raises(gn.NominationsFeedError, match="repeated"):
        snapshot(feed(**{"Exit Nomination Nybro (MSm3)": "Exit Nomination Dornum (MSm3)"}))


@pytest.mark.parametrize("content", ["about 67", "-1.0", "nan", "inf", ""])
def test_a_value_that_is_not_a_finite_number_at_least_zero_fails(content: str) -> None:
    with pytest.raises(gn.NominationsFeedError, match="content"):
        snapshot(feed(**{"<content>67.59</content>": f"<content>{content}</content>"}))


def test_entries_with_different_times_fail() -> None:
    text = read_fixture(NOMINATIONS_FIXTURE)
    i = text.index("<updated>", text.index("Exit Nomination Zeebrugge"))
    text = text[:i] + text[i:].replace("2026-12-09T15:03:10Z", "2026-12-09T14:58:10Z", 1)
    with pytest.raises(gn.NominationsFeedError, match="different gas days"):
        snapshot(text)


def test_a_stuck_feed_fails() -> None:
    with pytest.raises(gn.NominationsFeedError, match="stuck"):
        snapshot(now=FEED_UPDATED + gn.MAX_FEED_AGE + timedelta(seconds=1))
    assert snapshot(now=FEED_UPDATED + gn.MAX_FEED_AGE).gas_day == date(2026, 12, 9)  # exactly 3 h: accepted


def test_a_feed_from_the_future_fails() -> None:
    with pytest.raises(gn.NominationsFeedError, match="after the run's clock"):
        snapshot(now=FEED_UPDATED - gn.MAX_CLOCK_SKEW - timedelta(seconds=1))


# --- transform and contract ----------------------------------------------------------------------------


def test_nominations_file_maps_exits_to_landing_points_and_keeps_segal_and_other() -> None:
    nf = nominations_file()
    assert [e.id for e in nf.exits] == [i for i, _ in EXPECTED[:-1]]
    by_id = {e.id: e for e in nf.exits}
    assert by_id["dornum"].kind == "landing_point" and by_id["dornum"].country == "DE"
    assert by_id["nybro"].name == "Nybro (Baltic Pipe)"  # points.yaml's name
    assert by_id["segal"].kind == "segal" and by_id["segal"].country is None
    assert by_id["other"].kind == "other" and not by_id["other"].in_norway_total
    assert not by_id["st-fergus"].in_norway_total  # as in flows.json
    assert "Vesterled" in by_id["st-fergus"].note
    assert [e.id for e in nf.exits if e.in_norway_total] == ["dornum", "emden", "nybro", "dunkerque", "zeebrugge",
                                                               "easington"]


def test_the_two_totals_are_gasscos_sum_and_our_six_points() -> None:
    nf = nominations_file()
    assert nf.ncs_total_mcmd == 328.8  # as published
    assert nf.norway_total_mcmd == 313.59  # 67.59 + 66.9 + 21.3 + 48.2 + 44.9 + 64.7: flows.json's six points
    assert nf.gas_day == date(2026, 12, 9)
    assert nf.updated_at == nf.as_of == FEED_UPDATED
    assert nf.unit == "mcm/d" and nf.source == "Gassco"


def test_nominations_json_round_trips_with_z_times() -> None:
    nf = nominations_file()
    data = json.loads(nf.model_dump_json())
    assert data["updated_at"] == "2026-12-09T15:03:10Z" and data["gas_day"] == "2026-12-09"
    assert NominationsFile.model_validate_json(nf.model_dump_json()) == nf


def test_exits_that_do_not_add_up_to_gasscos_sum_are_refused() -> None:
    with pytest.raises(ValidationError, match="more than rounding"):
        nominations_file(snapshot(feed(**{"<content>328.8</content>": "<content>330.0</content>"})))
    nominations_file(snapshot(feed(**{"<content>328.8</content>": "<content>329.7</content>"})))  # 0.91: rounding


def test_a_wrong_six_point_total_is_refused() -> None:
    data = json.loads(nominations_file().model_dump_json())
    data["norway_total_mcmd"] = 316.75
    with pytest.raises(ValidationError, match="not the sum"):
        NominationsFile.model_validate(data)


def test_exit_fields_must_match_their_kind() -> None:
    base = dict(id="segal", kind="segal", name="x", gassco_name="x", country=None, nomination_mcmd=1.0,
                in_norway_total=False)
    ExitNomination(**base)
    with pytest.raises(ValidationError, match="country"):
        ExitNomination(**{**base, "country": "GB"})
    with pytest.raises(ValidationError, match="Norway total"):
        ExitNomination(**{**base, "in_norway_total": True})
    with pytest.raises(ValidationError, match="has the id"):
        ExitNomination(**{**base, "id": "fuka"})


def test_a_landing_point_missing_from_points_yaml_fails(tmp_path: Path) -> None:
    config = flows.load_points()
    fewer = config.model_copy(update={"landing_points": [p for p in config.landing_points if p.id != "nybro"]})
    with pytest.raises(nominations.NominationsCheckError, match="differ from points.yaml"):
        nominations.build_nominations_file(snapshot(), fewer, NOMINATIONS_NOW)


# --- history CSV ---------------------------------------------------------------------------------------


def history_rows(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))


def test_history_gets_one_row_per_exit_and_a_repeat_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "hist.csv"
    assert gn.update_history(snapshot(), path) is True
    rows = history_rows(path)
    assert [(r["exit_id"], float(r["nomination_mcmd"])) for r in rows] == EXPECTED
    assert {r["gas_day"] for r in rows} == {"2026-12-09"} and rows[0]["updated_at"] == "2026-12-09T15:03:10Z"
    before = path.read_bytes()
    later = gn.parse_feed(feed(**{"2026-12-09T15:03:10Z": "2026-12-09T16:23:10Z"}), NOMINATIONS_NOW + timedelta(hours=1))
    assert gn.update_history(later, path) is False  # same values, later feed time: no write, no commit
    assert path.read_bytes() == before


def test_history_keeps_the_last_value_seen_for_a_day(tmp_path: Path) -> None:
    path = tmp_path / "hist.csv"
    gn.update_history(snapshot(), path)
    changed = feed(**{"2026-12-09T15:03:10Z": "2026-12-09T16:23:10Z", "<content>67.59</content>": "<content>68.1</content>",
                      "<content>328.8</content>": "<content>329.3</content>"})
    assert gn.update_history(gn.parse_feed(changed, NOMINATIONS_NOW + timedelta(hours=1)), path) is True
    rows = history_rows(path)
    assert len(rows) == 10  # replaced, not appended
    assert rows[0]["nomination_mcmd"] == "68.1" and rows[0]["updated_at"] == "2026-12-09T16:23:10Z"


def test_history_adds_a_new_gas_day_and_keeps_the_old_one(tmp_path: Path) -> None:
    path = tmp_path / "hist.csv"
    gn.update_history(snapshot(), path)
    next_day = feed(**{"2026-12-09T15:03:10Z": "2026-12-10T06:03:10Z"})
    assert gn.update_history(gn.parse_feed(next_day, datetime(2026, 12, 10, 6, 23, tzinfo=UTC)), path)
    rows = history_rows(path)
    assert [r["gas_day"] for r in rows] == ["2026-12-09"] * 10 + ["2026-12-10"] * 10


def test_history_refuses_an_older_gas_day(tmp_path: Path) -> None:
    path = tmp_path / "hist.csv"
    next_day = feed(**{"2026-12-09T15:03:10Z": "2026-12-10T06:03:10Z"})
    gn.update_history(gn.parse_feed(next_day, datetime(2026, 12, 10, 6, 23, tzinfo=UTC)), path)
    with pytest.raises(gn.NominationsFeedError, match="older than the newest stored"):
        gn.update_history(snapshot(), path)


def test_history_refuses_a_file_with_other_columns(tmp_path: Path) -> None:
    path = tmp_path / "hist.csv"
    path.write_text("gas_day,exit,value\n", encoding="utf-8")
    with pytest.raises(gn.NominationsFeedError, match="columns"):
        gn.update_history(snapshot(), path)


# --- publish -------------------------------------------------------------------------------------------


def test_publish_writes_only_when_a_value_changes(tmp_path: Path) -> None:
    first = nominations_file()
    assert publish.publish_nominations(first, tmp_path) == publish.PublishResult(True, True)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    later_same = nominations_file(gn.parse_feed(feed(**{"2026-12-09T15:03:10Z": "2026-12-09T16:23:10Z"}),
                                                NOMINATIONS_NOW + timedelta(hours=1)))
    assert publish.publish_nominations(later_same, tmp_path) == publish.PublishResult(False, False)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before  # updated_at stays 15:03:10
    changed = nominations_file(gn.parse_feed(
        feed(**{"2026-12-09T15:03:10Z": "2026-12-09T16:23:10Z", "<content>3.8</content>": "<content>4.2</content>",
                "<content>328.8</content>": "<content>329.2</content>"}), NOMINATIONS_NOW + timedelta(hours=1)))
    assert publish.publish_nominations(changed, tmp_path).data_written
    meta = MetaFile.model_validate_json((tmp_path / "meta.json").read_bytes())
    assert meta.datasets["nominations"].as_of == datetime(2026, 12, 9, 16, 23, 10, tzinfo=UTC)
    assert meta.datasets["nominations"].source_url == "https://umm.gassco.no/realTimeAtom.xml"


def test_publish_restores_a_lost_meta_entry_without_rewriting_the_file(tmp_path: Path) -> None:
    publish.publish_nominations(nominations_file(), tmp_path)
    data_before = (tmp_path / "nominations.json").read_bytes()
    (tmp_path / "meta.json").unlink()
    later_same = nominations_file(gn.parse_feed(feed(**{"2026-12-09T15:03:10Z": "2026-12-09T16:23:10Z"}),
                                                NOMINATIONS_NOW + timedelta(hours=1)))
    result = publish.publish_nominations(later_same, tmp_path)
    assert result == publish.PublishResult(False, True)
    assert (tmp_path / "nominations.json").read_bytes() == data_before
    meta = MetaFile.model_validate_json((tmp_path / "meta.json").read_bytes())
    assert meta.datasets["nominations"].as_of == FEED_UPDATED  # the file's time, not the later run's


# --- the hourly job ------------------------------------------------------------------------------------


def test_hourly_job_writes_nominations_and_history(offline_gassco, tmp_path: Path) -> None:
    assert run.main(["--job", "hourly"]) == 0
    nf = NominationsFile.model_validate_json((tmp_path / "public" / "nominations.json").read_bytes())
    assert nf.ncs_total_mcmd == 328.8 and nf.gas_day == date(2026, 12, 9)
    assert len(history_rows(tmp_path / "gassco_nominations_daily.csv")) == 10
    meta = MetaFile.model_validate_json((tmp_path / "public" / "meta.json").read_bytes())
    assert sorted(meta.datasets) == ["nominations", "outages"]


def test_a_broken_nominations_feed_fails_the_job_but_outages_are_written(offline_gassco, tmp_path: Path,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gn, "fetch_feed", lambda *a, **k: read_fixture("gassco_f5_block_page.html"))
    assert run.main(["--job", "hourly"]) == 1
    public = tmp_path / "public"
    assert (public / "outages.json").exists() and not (public / "nominations.json").exists()
    assert not (tmp_path / "gassco_nominations_daily.csv").exists()
    meta = MetaFile.model_validate_json((public / "meta.json").read_bytes())
    assert meta.outages_checked_at is not None  # the outage step succeeded, so the check is recorded
