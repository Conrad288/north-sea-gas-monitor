"""Known facts of the committed ACER history, pinned through the transform's own rules.

Reads data/history/acer_gassco_umm_messages.csv (read-only; the one exception noted in conftest.py).
The file is a fixed snapshot rebuilt byte for byte from the 2026-12-06 export
(scripts/build_acer_history.py), so these counts only change if the history is rebuilt from a new
export. If that happens, re-check the counts by hand and update them here and in data/history/README.md.

The Atom store is replaced by an empty one so the counts are the ACER file's alone (the live store grows).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from pipeline.models import UmmMessage
from pipeline.sources import acer
from pipeline.transform import outages


@pytest.fixture(scope="module")
def rows() -> pd.DataFrame:
    return outages.load_store(acer.HISTORY_PATH, acer_extras=True)


@pytest.fixture(scope="module")
def messages(rows: pd.DataFrame) -> pd.DataFrame:
    return outages.collapse_status_rows(rows)


@pytest.fixture(scope="module")
def threads(tmp_path_factory: pytest.TempPathFactory) -> pd.DataFrame:
    empty_atom = tmp_path_factory.mktemp("atom") / "gassco_umm_messages.csv"
    empty_atom.write_text(",".join(UmmMessage.csv_columns()) + "\n", encoding="utf-8")
    return outages.build_threads(acer.HISTORY_PATH, empty_atom)


def test_snapshot_shape(rows: pd.DataFrame) -> None:
    assert len(rows) == 8260
    assert rows["message_id"].nunique() == 7674
    assert rows["published_at_utc"].min() == pd.Timestamp("2021-07-16T08:03:00Z")
    assert rows["published_at_utc"].max().date().isoformat() == "2026-12-04"


def test_rule_1_status_listings(messages: pd.DataFrame) -> None:
    # 7,674 Message IDs + 1 for the ID used by two messages.
    assert len(messages) == 7675
    repeated = messages.loc[messages["n_rows"] > 1, "statuses_seen"].value_counts().to_dict()
    assert repeated == {"Active;Dismissed": 518, "Active;Inactive": 65, "Active;Dismissed;Inactive": 1}


def test_rule_1_the_one_id_collision(messages: pd.DataFrame) -> None:
    collided = messages[messages["id_collision"]]
    assert collided["message_id"].unique().tolist() == ["2024-418__________________001"]
    assert dict(zip(collided["asset_name"], collided["unavailable_capacity"], strict=True)) == {
        "Heidrun": 6.5, "Troll": -5.0,
    }


def test_rule_3_patterns_per_row(rows: pd.DataFrame) -> None:
    """Rule 3 on the uncollapsed rows, to compare with the row-level pattern counts.

    226 negative rows, 127 Unplanned. The brief's split was A 171, B 51, C 4, from a screening at a
    0.05 tolerance. At the rule's 0.1, one row moves from C to B: Skarv 2022-36-A 001
    (-7.0 / 11.9 / 19.0: 7.0 + 11.9 = 18.9, exactly 0.1 short of 19.0), a Planned row.
    """
    checked = outages.check_capacity(rows)
    negative = checked["unavailable_capacity_raw"] < 0
    assert (int(negative.sum()), int((negative & (checked["unavailability_type"] == "Unplanned")).sum())) == (226, 127)
    table = pd.crosstab(outages.capacity_outcome(checked), checked["unavailability_type"])
    assert table.loc["capacity_increase"].to_dict() == {"Planned": 83, "Unplanned": 88}  # A: 171
    assert table.loc["sign_corrected"].to_dict() == {"Planned": 14, "Unplanned": 38}  # B: 52
    assert table.loc["negative_unexplained"].to_dict() == {"Planned": 2, "Unplanned": 1}  # C: 3
    unexplained = checked.loc[outages.capacity_outcome(checked) == "negative_unexplained"]
    assert sorted(unexplained["message_id"]) == [
        "2022-131__________________002", "2022-132__________________003", "2025-27-B_________________002",
    ]
    assert set(unexplained["event_status"]) == {"Dismissed"}
    skarv = checked[checked["message_id"] == "2022-36-A_________________001"]
    assert outages.capacity_outcome(skarv).tolist() == ["sign_corrected"]


def test_threads_with_negative_versions(threads: pd.DataFrame, messages: pd.DataFrame) -> None:
    negative_threads = messages.loc[messages["unavailable_capacity"] < 0, "thread_id"].nunique()
    assert negative_threads == 128
    # Latest version negative: 94. The brief's 93 came from a screening that sorted versions as text, so
    # thread 2024-27 took version 9 (0.1) as its latest instead of version 11 (-1.1).
    assert int((threads["unavailable_capacity_raw"] < 0).sum()) == 94
    assert threads.set_index("id").loc["2024-27", "unavailable_capacity_raw"] == -1.1


def test_collision_thread_is_troll(threads: pd.DataFrame) -> None:
    record = threads.set_index("id").loc["2024-418"]
    assert (record["asset_name"], record["latest_version"], record["id_collision"]) == ("Troll", 2, True)
