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


def test_daily_job_sets_checked_at_in_whole_seconds(offline_gie, offline_entsog, tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    meta = read_meta(tmp_path)
    assert meta["checked_at"] == CHECKED_NOW_JSON
    assert list(meta) == ["generated_at", "checked_at", "datasets"]
    # generated_at stays the time the data was built (the storage and flows clocks), not the check time.
    assert meta["generated_at"] == "2026-12-08T12:00:00Z"


def test_a_later_run_with_unchanged_data_moves_only_checked_at(
    offline_gie, offline_entsog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
    offline_gie, offline_entsog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run.main(["--job", "daily"]) == 0
    flows_before = public_files(tmp_path)["flows.json"]
    monkeypatch.setattr(run, "utc_now", lambda: LATER)
    offline_entsog.status_override = 500  # flows fails, storage still succeeds
    assert run.main(["--job", "daily"]) == 1
    assert read_meta(tmp_path)["checked_at"] == LATER_JSON
    assert public_files(tmp_path)["flows.json"] == flows_before


def test_checked_at_is_left_alone_when_every_step_fails(
    offline_gie, offline_entsog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert run.main(["--job", "daily"]) == 0
    before = public_files(tmp_path)
    monkeypatch.setattr(run, "utc_now", lambda: LATER)
    offline_gie.override = {"error": "access denied", "message": "Invalid or missing API key"}
    offline_entsog.status_override = 500
    assert run.main(["--job", "daily"]) == 1
    assert public_files(tmp_path) == before  # still CHECKED_NOW: a stale checked_at points at a broken job


def test_a_first_run_that_fails_everywhere_writes_nothing(offline_gie, offline_entsog, tmp_path: Path) -> None:
    offline_gie.override = {"error": "access denied", "message": "Invalid or missing API key"}
    offline_entsog.status_override = 500
    assert run.main(["--job", "daily"]) == 1
    assert public_files(tmp_path) == {}


def test_mark_checked_refuses_a_missing_meta_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no dataset to mark as checked"):
        publish.mark_checked(CHECKED_NOW, tmp_path)
    assert not (tmp_path / "meta.json").exists()


# --- the hourly job never sets it and keeps it ------------------------------------------------------


def test_hourly_job_keeps_checked_at_and_never_sets_it(
    offline_gassco, offline_gie, offline_entsog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
    assert sorted(meta["datasets"]) == ["flows", "outages", "storage"]
