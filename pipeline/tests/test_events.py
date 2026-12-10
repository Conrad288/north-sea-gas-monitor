"""Tests for the event data set (Phase 3, part B): pipeline/analysis/events.py, market.py and storage_gap.py.

Messages are built here (made up; every reason starts with "SYNTHETIC:") and run through the same rules 1-3 of
pipeline/transform/outages.py that the real build uses. Asset names are ones asset_aliases.csv has. The last tests
read the committed data/history/events.csv (read-only) and check that the main sample obeys its own rules.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pipeline.analysis import events, market, storage_gap
from pipeline.models import UmmMessage
from pipeline.transform import outages

T0 = datetime(2024, 1, 15, 9, 0, tzinfo=UTC)  # a Monday


def msg(thread: str, version: int, published: datetime, *, asset: str = "Troll", kind: str = "Unplanned",
        unavailable: float = 20.0, technical: float = 100.0, status: str = "Active",
        start: datetime | None = None, hours: float = 24.0) -> dict[str, object]:
    """One UMM version as a load_store row: available = technical - unavailable unless told otherwise."""
    start = start or published
    message = UmmMessage(
        source="acer_export",
        message_id=f"{thread}{'_' * (27 - len(thread))}{version:03d}",
        thread_id=thread,
        incident_id=thread.split("-")[0] + "-" + thread.split("-")[1],
        version=version,
        interval_index=0,
        published_at_utc=published,
        event_status=status,
        unavailability_type=kind,
        event_type="Production unavailability",
        event_start_utc=start,
        event_stop_utc=start + timedelta(hours=hours),
        asset_name=asset,
        unit="mcm/d",
        unavailable_capacity=unavailable,
        available_capacity=technical - abs(unavailable) if unavailable >= 0 else technical - unavailable,
        technical_capacity=technical,
        reason="SYNTHETIC: test",
        balancing_zones=["21YNL----TTF---1"],
        market_participant_eic="21X-NO-A-A0A0A-2",
    )
    return message.model_dump()


def to_messages(rows: list[dict[str, object]]) -> pd.DataFrame:
    """Rules 1 and 3 of the outage transform (one store, so rule 2 has nothing to merge)."""
    frame = pd.DataFrame(rows, columns=list(UmmMessage.model_fields))
    return outages.check_capacity(outages.collapse_status_rows(frame))


def event_table(rows: list[dict[str, object]]) -> pd.DataFrame:
    return events.build_events(to_messages(rows), outages.load_topology_ids(), events.landing_points_by_asset())


def one(table: pd.DataFrame, event_id: str) -> pd.Series:
    return table.set_index("event_id").loc[event_id]


# --- E1-E5: merging, first publication, status, plausibility ---------------------------------------------------


def test_updates_merge_into_one_event_with_the_first_message_and_the_max() -> None:
    table = event_table([
        msg("2024-801", 1, T0, unavailable=12.0),
        msg("2024-801", 2, T0 + timedelta(hours=2), unavailable=30.0),
        msg("2024-801", 3, T0 + timedelta(hours=5), unavailable=5.0),
    ])
    assert len(table) == 1
    row = one(table, "2024-801-unplanned")
    assert row["first_volume_mcmd"] == 12.0
    assert row["max_volume_mcmd"] == 30.0
    assert row["n_messages"] == 3
    assert row["first_published_at"] == pd.Timestamp(T0)
    assert row["has_version_1"]
    assert row["expected_duration_days"] == 1.0


def test_follow_up_threads_of_the_same_type_are_one_event_published_at_the_earliest() -> None:
    table = event_table([
        msg("2024-802-A", 1, T0 + timedelta(hours=3), unavailable=50.0),  # listed first, published later
        msg("2024-802", 1, T0, unavailable=15.0),
    ])
    row = one(table, "2024-802-unplanned")
    assert row["n_threads"] == 2
    assert row["thread_ids"] == "2024-802;2024-802-A"
    assert row["first_published_at"] == pd.Timestamp(T0)
    assert (row["first_volume_mcmd"], row["max_volume_mcmd"]) == (15.0, 50.0)


def test_an_unplanned_follow_up_under_a_planned_incident_is_its_own_event() -> None:
    table = event_table([
        msg("2024-803", 1, T0, kind="Planned", start=T0 + timedelta(days=30)),
        msg("2024-803-A", 1, T0 + timedelta(days=31), unavailable=40.0),
    ])
    assert sorted(table["event_id"]) == ["2024-803-planned", "2024-803-unplanned"]
    planned = one(table, "2024-803-planned")
    assert planned["lead_time_days"] == 30.0
    assert math.isnan(one(table, "2024-803-unplanned")["lead_time_days"])


def test_an_event_is_dismissed_only_if_every_thread_was() -> None:
    table = event_table([
        msg("2024-804", 1, T0, status="Dismissed"), msg("2024-804-A", 1, T0 + timedelta(minutes=20)),
        msg("2024-805", 1, T0, status="Dismissed"), msg("2024-805-A", 1, T0 + timedelta(minutes=20), status="Dismissed"),
    ])
    assert one(table, "2024-804-unplanned")["status"] == "Active"
    assert one(table, "2024-805-unplanned")["status"] == "Dismissed"
    assert events.event_status(["Inactive", "Inactive"]) == "Inactive"


def test_a_thread_without_version_1_has_no_known_first_publication() -> None:
    table = event_table([msg("2024-806", 3, T0)])
    assert not one(table, "2024-806-unplanned")["has_version_1"]


def test_m3_per_day_under_an_mcmd_label_is_implausible() -> None:
    table = event_table([msg("2024-807", 1, T0, unavailable=5_000_000.0, technical=28_300_000.0)])
    assert one(table, "2024-807-unplanned")["_implausible"]


def test_a_capacity_increase_first_message_is_flagged() -> None:
    # Pattern A: available (25.8) + unavailable (-1.8) = technical (24.0)
    row = msg("2024-808", 1, T0, asset="Oseberg", unavailable=-1.8, technical=24.0)
    row["available_capacity"] = 25.8
    assert one(event_table([row]), "2024-808-unplanned")["first_capacity_flag"] == "capacity_increase"


def test_landing_points_follow_the_topology_routes() -> None:
    reach = events.landing_points_by_asset()
    assert "zeebrugge" in reach["troll"] and "easington" in reach["nyhamna"]
    assert reach["dornum"] == ["dornum"]  # a landing point reaches itself
    assert set(reach["gassled-area-d"]) >= set(reach["europipe-ii"])  # a group reaches what its members reach


# --- E6-E8: exclusions and overlap -----------------------------------------------------------------------------


def ttf_frame(days: list[date], rolls: tuple[date, ...] = ()) -> pd.DataFrame:
    return pd.DataFrame({"date": days, "close": [50.0 + i for i in range(len(days))],
                         "is_roll_day": [d in rolls for d in days]})


WEEKDAYS = [d for d in (date(2024, 1, 1) + timedelta(days=i) for i in range(90)) if d.weekday() < 5]


def built(rows: list[dict[str, object]]) -> pd.DataFrame:
    table = events.add_timing(event_table(rows), ttf_frame(WEEKDAYS))
    table = table.assign(storage_gap_day=None, storage_gap_pp=math.nan)
    return events.apply_main_rules(table)


def test_excluded_reason_is_the_first_rule_that_fails() -> None:
    table = built([
        msg("2024-811", 1, T0, kind="Planned", status="Dismissed"),  # planned comes before dismissed
        msg("2024-812", 1, T0 + timedelta(days=10), status="Dismissed"),
        msg("2024-813", 2, T0 + timedelta(days=20)),  # no version 1
        msg("2024-814", 1, T0 + timedelta(days=30), unavailable=9.9),  # below 10 mcm/d
        msg("2024-815", 1, T0 + timedelta(days=40), unavailable=10.0),  # exactly 10: in
    ])
    reasons = dict(zip(table["event_id"], table["excluded_reason"], strict=True))
    assert reasons == {
        "2024-811-planned": "planned", "2024-812-unplanned": "dismissed", "2024-813-unplanned": "no_version_1",
        "2024-814-unplanned": "below_threshold", "2024-815-unplanned": "",
    }


def test_overlapping_events_keep_the_first() -> None:
    table = built([
        msg("2024-821", 1, T0, unavailable=15.0),
        msg("2024-822", 1, T0 + timedelta(days=2), unavailable=80.0),  # Wednesday: 2 trading days later
        msg("2024-823", 1, T0 + timedelta(days=7), unavailable=20.0),  # next Monday: 5 trading days later
    ])
    reasons = dict(zip(table["event_id"], table["excluded_reason"], strict=True))
    assert reasons == {"2024-821-unplanned": "", "2024-822-unplanned": "overlapping", "2024-823-unplanned": ""}
    assert table["overlapping"].tolist() == [False, True, False]


def test_mark_overlaps_is_greedy_against_the_last_kept_event() -> None:
    index = pd.Series([10, 12, 15, 16, 30, 30])
    assert events.mark_overlaps(index).tolist() == [False, True, False, True, False, True]
    assert events.overlap_clusters(index).tolist() == [0, 0, 0, 0, 1, 1]


def test_robustness_variants_change_the_rules_not_the_data() -> None:
    table = built([msg("2024-831", 1, T0, unavailable=6.0, status="Dismissed")])
    row = table.iloc[0]
    assert events.failed_rules(row) == ["dismissed", "below_threshold"]
    assert events.failed_rules(row, threshold=5.0, allow_dismissed=True) == []


def test_csv_round_trip(tmp_path: Path) -> None:
    table = built([msg("2024-841", 1, T0), msg("2024-842", 1, T0 + timedelta(days=1), kind="Planned")])
    path = events.write_csv(table, tmp_path / "events.csv")
    back = events.read_csv(path)
    assert back["event_id"].tolist() == table["event_id"].tolist()
    assert back["overlapping"].tolist() == table["overlapping"].tolist()
    assert back["day0"].tolist() == table["day0"].tolist()
    assert back["first_published_at"].tolist() == table["first_published_at"].tolist()


# --- B2: timing rule -------------------------------------------------------------------------------------------

DAYS = [date(2024, 1, 12), date(2024, 1, 15), date(2024, 1, 16), date(2024, 1, 18),  # 1-17 a holiday (no row)
        date(2024, 7, 1), date(2024, 7, 2)]


@pytest.mark.parametrize(("published", "expected"), [
    (datetime(2024, 1, 15, 10, 0, tzinfo=UTC), date(2024, 1, 15)),  # 11:00 CET: same day
    (datetime(2024, 1, 15, 16, 4, 59, tzinfo=UTC), date(2024, 1, 15)),  # 17:04:59 CET: before the window
    (datetime(2024, 1, 15, 16, 5, tzinfo=UTC), date(2024, 1, 16)),  # 17:05 CET: the window has started
    (datetime(2024, 1, 15, 23, 30, tzinfo=UTC), date(2024, 1, 16)),  # 00:30 CET on the 16th: that day
    (datetime(2024, 1, 13, 9, 0, tzinfo=UTC), date(2024, 1, 15)),  # Saturday -> Monday
    (datetime(2024, 1, 17, 9, 0, tzinfo=UTC), date(2024, 1, 18)),  # a day with no row -> the next row
    (datetime(2024, 7, 1, 15, 4, tzinfo=UTC), date(2024, 7, 1)),  # summer: 17:04 CEST
    (datetime(2024, 7, 1, 15, 5, tzinfo=UTC), date(2024, 7, 2)),  # summer: 17:05 CEST
])
def test_day0_follows_the_1705_amsterdam_cutoff(published: datetime, expected: date) -> None:
    assert market.day0(published, DAYS) == expected


def test_day0_is_none_after_the_last_close_and_refuses_naive_times() -> None:
    assert market.day0(datetime(2024, 7, 2, 18, 0, tzinfo=UTC), DAYS) is None
    with pytest.raises(ValueError, match="UTC offset"):
        market.day0(datetime(2024, 7, 1, 9, 0), DAYS)
    assert market.published_after_window_start(datetime(2024, 7, 1, 15, 5, tzinfo=UTC))


# --- B2: return windows across a roll --------------------------------------------------------------------------

CLOSES = np.array([100.0, 110.0, 121.0, 133.1, 146.41, 161.051])
ROLLS = np.array([False, False, False, True, False, False])  # row 3 is the first row of a new contract


def test_window_return_from_day_minus_1_to_day_h_minus_1() -> None:
    assert market.window_return(CLOSES, ROLLS, 1, 1) == pytest.approx(math.log(110 / 100))
    assert market.window_return(CLOSES, ROLLS, 1, 2) == pytest.approx(math.log(121 / 100))
    # Day 0 on the roll day itself, or a later day of the window on it: two contracts, dropped.
    assert math.isnan(market.window_return(CLOSES, ROLLS, 1, 3))
    assert math.isnan(market.window_return(CLOSES, ROLLS, 3, 1))
    assert market.window_crosses_roll(ROLLS, 1, 3) and not market.window_crosses_roll(ROLLS, 1, 2)
    # From the roll day's close on, both sides are the new contract.
    assert market.window_return(CLOSES, ROLLS, 4, 2) == pytest.approx(math.log(161.051 / 133.1))
    # Outside the series.
    assert math.isnan(market.window_return(CLOSES, ROLLS, 0, 1))
    assert math.isnan(market.window_return(CLOSES, ROLLS, 5, 2))


def test_daily_returns_are_missing_on_roll_days() -> None:
    daily = market.daily_log_returns(CLOSES, ROLLS)
    assert math.isnan(daily[0]) and math.isnan(daily[3])
    assert daily[1] == pytest.approx(math.log(1.1))


def test_control_returns_use_the_last_close_on_or_before_each_date() -> None:
    brent = pd.Series([80.0, 88.0], index=pd.to_datetime(["2024-01-12", "2024-01-16"]))
    assert market.asof_window_return(brent, date(2024, 1, 15), date(2024, 1, 16)) == pytest.approx(math.log(1.1))
    assert math.isnan(market.asof_window_return(brent, date(2024, 1, 12), date(2024, 1, 15)))  # same row both sides
    assert math.isnan(market.asof_window_return(brent, date(2024, 1, 1), date(2024, 1, 16)))  # nothing before


# --- B2: storage gap --------------------------------------------------------------------------------------------


def storage_history(values: dict[date, float]) -> pd.DataFrame:
    days = sorted(values)
    return pd.DataFrame({"gas_day": days, "status": "C", "full_pct": [values[d] for d in days],
                         "gas_in_storage_twh": 1.0, "working_gas_volume_twh": 1.0})


def test_storage_gap_is_full_minus_the_mean_of_the_five_years_before() -> None:
    values = {date(y, 3, 1): float(v) for y, v in zip(range(2016, 2022), [50, 52, 54, 56, 58, 40], strict=True)}
    gap = storage_gap.gap_by_day(storage_history(values), [date(2021, 3, 1)])
    assert gap[date(2021, 3, 1)] == pytest.approx(40 - 54)


def test_storage_gap_on_29_february_uses_28_february_in_other_years_and_is_nan_without_five_years() -> None:
    values = {date(y, 2, 28): 50.0 for y in range(2019, 2024)} | {date(2020, 2, 29): 51.0, date(2024, 2, 29): 45.0}
    gap = storage_gap.gap_by_day(storage_history(values), [date(2024, 2, 29), date(2023, 2, 28)])
    assert gap[date(2024, 2, 29)] == pytest.approx(45 - (50 + 51 + 50 + 50 + 50) / 5, abs=0.01)
    assert math.isnan(gap[date(2023, 2, 28)])  # 2018 is missing
    assert storage_gap.event_gap_day(date(2024, 3, 1)) == date(2024, 2, 29)


def test_tidy_history_refuses_gaps_and_repeats() -> None:
    days = pd.DataFrame({"gas_day": pd.to_datetime(["2016-01-01", "2016-01-03"]), "code": "eu", "name": "EU",
                         "status": "C", "gas_in_storage_twh": 1.0, "working_gas_volume_twh": 2.0, "full_pct": 50.0,
                         "injection_gwh_d": 0.0, "withdrawal_gwh_d": 0.0})
    with pytest.raises(ValueError, match="misses 1 gas day"):
        storage_gap.tidy_history(days)
    with pytest.raises(ValueError, match="repeats"):
        storage_gap.tidy_history(pd.concat([days.iloc[:1], days.iloc[:1]]))


# --- the committed events.csv ----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def committed() -> pd.DataFrame:
    return events.read_csv()


def test_committed_main_sample_obeys_its_rules(committed: pd.DataFrame) -> None:
    main = committed[committed["excluded_reason"] == ""]
    assert len(main) > 0
    assert (main["type"] == "unplanned").all()
    assert (main["status"] != "Dismissed").all()
    assert main["has_version_1"].all()
    assert (main["first_volume_mcmd"] >= events.MAIN_THRESHOLD_MCMD).all()
    assert not main["first_capacity_flag"].isin(events.NOT_OUTAGE_FLAGS).any()  # "inconsistent" stays an outage
    assert not main["overlapping"].any()
    index = {d: i for i, d in enumerate(sorted(set(committed["day0"].dropna())))}
    # Kept events are at least 5 trading days apart (checked on Yahoo's rows via prices.json).
    ttf_days = {d: i for i, d in enumerate(market.load_ttf()["date"])}
    positions = sorted(ttf_days[d] for d in main["day0"])
    assert all(b - a >= events.OVERLAP_WINDOW_DAYS for a, b in zip(positions, positions[1:], strict=False))
    assert index  # day 0 is set for the sample


def test_committed_counts_match_the_known_data_facts(committed: pd.DataFrame) -> None:
    """Project facts: 2,647 threads in the stores; every thread is in exactly one event; ids are unique."""
    threads = [t for ids in committed["thread_ids"] for t in ids.split(";")]
    assert len(threads) == len(set(threads)) >= 2647  # 2,647 in the snapshot of 2026-12-10; the Atom store grows
    assert committed["event_id"].is_unique
    assert set(committed["excluded_reason"]) <= {"", *events.EXCLUSION_ORDER}
