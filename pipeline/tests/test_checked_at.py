"""Tests for meta.json's checked_at: the daily job's "pipeline is alive" time (pipeline/run.py run_daily,
pipeline/transform/publish.py mark_checked). No network: the offline_* fixtures (conftest.py) stand in for
Gassco, GIE and ENTSOG, and run.utc_now is pinned to CHECKED_NOW unless a test moves it on.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

import pipeline.run as run
from pipeline.models import MetaFile
from pipeline.tests.conftest import CHECKED_NOW
from pipeline.transform import publish

CHECKED_NOW_JSON = "2026-12-08T22:41:07Z"  # CHECKED_NOW without its microseconds
LATER = CHECKED_NOW + timedelta(days=1)
LATER_JSON = "2026-12-09T22:41:07Z"


def public_files(tmp_path: Path) -> dict[str, bytes]:
    folder = tmp_path / "public"
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())} if folder.exists() else {}


def read_meta(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "public" / "meta.json").read_text(encoding="utf-8"))


# --- the contract ------------------------------------------------------------------------------------


def test_checked_at_is_optional_and_left_out_when_unset() -> None:
    meta = MetaFile(generated_at=datetime(2026, 12, 8, tzinfo=UTC), datasets={})
    assert meta.checked_at is None
    assert "checked_at" not in json.loads(meta.model_dump_json(exclude_none=True))


def test_checked_at_is_stored_in_utc_and_written_with_z() -> None:
    oslo_winter = timezone(timedelta(hours=1))
    meta = MetaFile(generated_at=datetime(2026, 12, 8, tzinfo=UTC),
                    checked_at=datetime(2026, 12, 8, 23, 41, 7, tzinfo=oslo_winter), datasets={})
    assert json.loads(meta.model_dump_json())["checked_at"] == "2026-12-08T22:41:07Z"


def test_checked_at_without_an_offset_is_refused() -> None:
    with pytest.raises(ValidationError, match="no UTC offset"):
        MetaFile(generated_at=datetime(2026, 12, 8, tzinfo=UTC), checked_at=datetime(2026, 12, 8, 22, 41), datasets={})


# --- the daily job sets it ---------------------------------------------------------------------------


def test_daily_job_sets_checked_at_in_whole_seconds(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    meta = read_meta(tmp_path)
    assert meta["checked_at"] == CHECKED_NOW_JSON
    assert list(meta) == ["generated_at", "checked_at", "datasets"]
    # generated_at stays the time the data was built (the storage and flows clocks), not the check time.
    assert meta["generated_at"] == "2026-12-08T12:00:00Z"


def test_a_later_run_with_unchanged_data_moves_only_checked_at(
    offline_gie, offline_entsog, offline_prices, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run.main(["--job", "daily"]) == 0
    before = public_files(tmp_path)
    monkeypatch.setattr(run, "utc_now", lambda: LATER)
    assert run.main(["--job", "daily"]) == 0
    after = public_files(tmp_path)
    assert after["storage.json"] == before["storage.json"]
    assert after["flows.json"] == before["flows.json"]
    old, new = json.loads(before["meta.json"]), json.loads(after["meta.json"])
    assert new["checked_at"] == LATER_JSON
    assert {**new, "checked_at": None} == {**old, "checked_at": None}  # nothing else in meta.json moved


def test_checked_at_moves_when_one_step_fails(
    offline_gie, offline_entsog, offline_prices, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run.main(["--job", "daily"]) == 0
    flows_before = public_files(tmp_path)["flows.json"]
    monkeypatch.setattr(run, "utc_now", lambda: LATER)
    offline_entsog.status_override = 500  # flows fails, storage still succeeds
    assert run.main(["--job", "daily"]) == 1
    assert read_meta(tmp_path)["checked_at"] == LATER_JSON
    assert public_files(tmp_path)["flows.json"] == flows_before


def test_checked_at_is_left_alone_when_every_step_fails(
    offline_gie, offline_entsog, offline_prices, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run.main(["--job", "daily"]) == 0
    before = public_files(tmp_path)
    monkeypatch.setattr(run, "utc_now", lambda: LATER)
    offline_gie.override = {"error": "access denied", "message": "Invalid or missing API key"}
    offline_entsog.status_override = 500
    offline_prices.fail = True
    assert run.main(["--job", "daily"]) == 1
    assert public_files(tmp_path) == before  # still CHECKED_NOW: a stale checked_at points at a broken job


def test_a_first_run_that_fails_everywhere_writes_nothing(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    offline_gie.override = {"error": "access denied", "message": "Invalid or missing API key"}
    offline_entsog.status_override = 500
    offline_prices.fail = True
    assert run.main(["--job", "daily"]) == 1
    assert public_files(tmp_path) == {}


def test_mark_checked_refuses_a_missing_meta_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no dataset to mark as checked"):
        publish.mark_checked(CHECKED_NOW, tmp_path)
    assert not (tmp_path / "meta.json").exists()


# --- the hourly job never sets it and keeps it ------------------------------------------------------


def test_hourly_job_keeps_checked_at_and_never_sets_it(
    offline_gassco, offline_gie, offline_entsog, offline_prices, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run.main(["--job", "hourly"]) == 0
    assert "checked_at" not in read_meta(tmp_path)  # the hourly job does not add it

    assert run.main(["--job", "daily"]) == 0
    assert read_meta(tmp_path)["checked_at"] == CHECKED_NOW_JSON

    # Force the hourly job to rewrite outages.json and meta.json, on a later clock.
    (tmp_path / "public" / "outages.json").unlink()
    monkeypatch.setattr(run, "utc_now", lambda: LATER)
    assert run.main(["--job", "hourly"]) == 0
    meta = read_meta(tmp_path)
    assert (tmp_path / "public" / "outages.json").exists()
    assert meta["checked_at"] == CHECKED_NOW_JSON  # kept as the daily job left it
    assert sorted(meta["datasets"]) == ["flows", "nominations", "outages", "prices", "storage"]


# --- outages_checked_at: the hourly job's own "still checking" time ---------------------------------------
# Rule (publish.mark_outages_checked): set after every hourly run whose outage step succeeded if that run changed a
# file anyway; otherwise only once the stored time is OUTAGES_CHECK_REFRESH (6 h) less OUTAGES_CHECK_SLACK (10 min) old.


def outages_checked(tmp_path: Path) -> str | None:
    return read_meta(tmp_path).get("outages_checked_at")


def test_hourly_job_sets_outages_checked_at_and_a_quiet_hour_leaves_it(
    offline_gassco, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run.main(["--job", "hourly"]) == 0
    assert outages_checked(tmp_path) == CHECKED_NOW_JSON  # first run: files changed, so it is written
    before = public_files(tmp_path)
    monkeypatch.setattr(run, "utc_now", lambda: CHECKED_NOW + timedelta(hours=1))
    assert run.main(["--job", "hourly"]) == 0
    assert public_files(tmp_path) == before  # nothing changed and it is 1 h old: no write, no commit


def test_a_quiet_run_refreshes_it_once_it_is_6_hours_old_less_the_slack(
    offline_gassco, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert publish.OUTAGES_CHECK_REFRESH - publish.OUTAGES_CHECK_SLACK == timedelta(hours=5, minutes=50)
    assert run.main(["--job", "hourly"]) == 0
    monkeypatch.setattr(run, "utc_now", lambda: CHECKED_NOW + timedelta(hours=5, minutes=49, seconds=59))
    assert run.main(["--job", "hourly"]) == 0
    assert outages_checked(tmp_path) == CHECKED_NOW_JSON  # the fifth hourly run, early as it may be: kept
    monkeypatch.setattr(run, "utc_now", lambda: CHECKED_NOW + timedelta(hours=5, minutes=50))
    assert run.main(["--job", "hourly"]) == 0
    assert outages_checked(tmp_path) == "2026-12-09T04:31:07Z"  # 5 h 50 min: written


def test_a_sixth_run_that_starts_a_few_seconds_early_still_refreshes(
    offline_gassco, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As on 2026-12-09: a check stored at 15:23:47, the next hourly run's at 16:23:42 (5 s early). The sixth run
    # after it, 5 s short of 6 h, must refresh: otherwise the time stays put until the seventh run and the site's
    # 7 h warning (web/src/map/outages.ts) shows while that run deploys.
    assert run.main(["--job", "hourly"]) == 0
    monkeypatch.setattr(run, "utc_now", lambda: CHECKED_NOW + timedelta(hours=6) - timedelta(seconds=5))
    assert run.main(["--job", "hourly"]) == 0
    assert outages_checked(tmp_path) == "2026-12-09T04:41:02Z"


def test_a_run_that_changes_nominations_also_moves_outages_checked_at(
    offline_gassco, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pipeline.sources import gassco_nominations
    from pipeline.tests.conftest import NOMINATIONS_FIXTURE, read_fixture

    assert run.main(["--job", "hourly"]) == 0
    changed = read_fixture(NOMINATIONS_FIXTURE).replace("<content>3.8</content>", "<content>4.0</content>")
    changed = changed.replace("<content>328.8</content>", "<content>329.0</content>")
    monkeypatch.setattr(gassco_nominations, "fetch_feed", lambda *a, **k: changed)
    monkeypatch.setattr(run, "utc_now", lambda: CHECKED_NOW + timedelta(hours=1))
    assert run.main(["--job", "hourly"]) == 0
    assert outages_checked(tmp_path) == "2026-12-08T23:41:07Z"  # rides on the commit the run makes anyway


def test_outages_checked_at_does_not_move_when_the_outage_step_fails(
    offline_gassco, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run.main(["--job", "hourly"]) == 0
    offline_gassco("gassco_f5_block_page.html")
    monkeypatch.setattr(run, "utc_now", lambda: CHECKED_NOW + timedelta(hours=8))
    assert run.main(["--job", "hourly"]) == 1
    assert outages_checked(tmp_path) == CHECKED_NOW_JSON  # 8 h old now: past 7 h, the site warns, as it should


def test_the_daily_job_keeps_outages_checked_at(
    offline_gassco, offline_gie, offline_entsog, offline_prices, tmp_path: Path
) -> None:
    assert run.main(["--job", "hourly"]) == 0
    assert run.main(["--job", "daily"]) == 0
    assert outages_checked(tmp_path) == CHECKED_NOW_JSON


def test_mark_outages_checked_refuses_a_missing_meta_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no outages entry"):
        publish.mark_outages_checked(CHECKED_NOW, other_changes=True, public_dir=tmp_path)
