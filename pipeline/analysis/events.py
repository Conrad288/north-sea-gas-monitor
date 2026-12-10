"""Phase 3, B1: UMM messages -> one event per incident and type -> data/history/events.csv.

Inputs are the committed UMM stores (ACER export from December 2021 on for unplanned messages, plus the live Gassco
Atom store), read with rules 1-3 of pipeline/transform/outages.py (one row per message, sign-checked), so the event
study and the site agree on every message.

Rules, each one function with its reason:
  E1 event_key          threads are grouped by incident_id AND type. Follow-up threads ("2021-327-A") belong to the
                        incident of their parent, but Gassco sometimes opens an unplanned follow-up under a planned
                        incident (Nyhamna 2023-29-A: planned maintenance, then 64.8 mcm/d unplanned on 2023-07-14).
                        That is unplanned news at its own time, so it is its own event, not hidden under "planned".
                        The type never changes within a thread (0 of 2,647 threads in the 2026-12-06 export).
  E2 first message      the first message of the event's earliest thread (lowest version) is what the market saw
                        first: its publication time, volume, start, stop and capacity flag describe day 0.
  E3 max volume         the largest plausible volume over every message of the event (robustness).
  E4 status             an event is Dismissed only if every thread of it ended Dismissed: a first thread withdrawn
                        and re-published as a follow-up is still an outage the market heard about.
  E5 plausibility       a first message whose technical capacity or volume is above 1,000 mcm/d is in m3/d under an
                        "mcm/d" label (seen: Sleipner 2022-171-B, Ormen Lange 2025-299, technical 13.6-28.3 million;
                        no Norwegian asset is above 160 mcm/d). Excluded as implausible_volume, never converted.
  E6 exclusions         the main sample's rules in a fixed order; the first that applies is excluded_reason.
  E7 day 0              pipeline/analysis/market.py (17:05 Amsterdam cut-off, Yahoo trading days).
  E8 overlap            within the otherwise-included events, sorted by day 0: an event whose day 0 is inside the
                        5-trading-day window (days 0..4) of the last kept event is "overlapping"; the first is kept.
  E9 shock windows      day 0 in February-March 2022 (invasion) or March 2026: flagged, kept in the main sample.

Main sample (docs/analysis.md, "Main specification"): unplanned, not Dismissed, version 1 present, first-message
volume >= 10 mcm/d, not a capacity increase / unexplained negative / implausible volume, a price on day -1 and
day 0, not overlapping.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from datetime import date
from pathlib import Path

import pandas as pd

from pipeline.analysis import market, storage_gap
from pipeline.models import format_utc
from pipeline.sources import acer, gassco
from pipeline.transform import outages, topology

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
EVENTS_PATH = REPO_ROOT / "data" / "history" / "events.csv"

MAIN_THRESHOLD_MCMD = 10.0
OVERLAP_WINDOW_DAYS = 5  # trading days: the longest return window (h = 5)
IMPLAUSIBLE_MCMD = 1000.0  # E5: no Norwegian asset's technical capacity is above ~160 mcm/d (Kollsnes 158.3)
NOT_OUTAGE_FLAGS = ("capacity_increase", "negative_unexplained")  # pipeline/transform/outages.py, rule 3
PLACEBO_MIN_LEAD_DAYS = 7.0  # planned events announced at least a week before they start

# E9, from the project doc: the two big non-Norwegian shock windows in the sample. Inclusive dates of day 0.
SHOCK_WINDOWS: tuple[tuple[str, date, date], ...] = (
    ("invasion-2022", date(2022, 2, 1), date(2022, 3, 31)),
    ("march-2026", date(2026, 3, 1), date(2026, 3, 31)),
)

# E6: the order in which the main sample's rules are applied; excluded_reason is the first that fails.
EXCLUSION_ORDER: tuple[str, ...] = (
    "implausible_volume", "capacity_increase", "negative_unexplained", "planned", "dismissed", "no_version_1",
    "below_threshold", "no_price_data", "overlapping",
)

COLUMNS: list[str] = [
    "event_id", "incident_id", "type", "asset_name", "topology_id", "landing_points", "first_published_at",
    "has_version_1", "first_message_id", "first_volume_mcmd", "max_volume_mcmd", "first_capacity_flag",
    "first_technical_mcmd", "event_start", "event_stop", "expected_duration_days", "lead_time_days", "status",
    "thread_statuses", "thread_ids", "n_threads", "n_messages", "day0", "published_after_cutoff", "shock_window",
    "storage_gap_day", "storage_gap_pp", "crosses_roll_h1", "crosses_roll_h3", "crosses_roll_h5", "excluded_reason",
    "overlapping", "reason", "remarks",
]

BOOL_COLUMNS: tuple[str, ...] = (
    "has_version_1", "published_after_cutoff", "crosses_roll_h1", "crosses_roll_h3", "crosses_roll_h5", "overlapping",
)
TEXT_COLUMNS: tuple[str, ...] = (
    "event_id", "incident_id", "type", "asset_name", "topology_id", "landing_points", "first_message_id",
    "first_capacity_flag", "status", "thread_statuses", "thread_ids", "shock_window", "excluded_reason", "reason",
    "remarks",
)


# ---------------------------------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------------------------------


def load_messages(acer_path: Path | None = None, atom_path: Path | None = None) -> pd.DataFrame:
    """Rules 1-3 of pipeline/transform/outages.py on both committed stores: one sign-checked row per message."""
    acer_rows = outages.load_store(acer_path or acer.HISTORY_PATH, acer_extras=True)
    atom_rows = outages.load_store(atom_path or gassco.STORE_PATH, acer_extras=False)
    merged = outages.merge_sources(outages.collapse_status_rows(acer_rows), outages.collapse_status_rows(atom_rows))
    return outages.check_capacity(merged)


def landing_points_by_asset(model: topology.Topology | None = None) -> dict[str, list[str]]:
    """Every topology id -> the landing points some stated route from it reaches (topology.landing_paths).

    An id is on a route if it is a row's from/to node or one of its via pipelines. A group (gassled-area-d) reaches
    what its members reach. Landing points reach themselves.
    """
    model = model or topology.load_topology()
    reach: dict[str, set[str]] = defaultdict(set)
    for landing, paths in topology.landing_paths(model).items():
        for path in paths:
            for link in path:
                for node_id in (link.from_id, *link.via, link.to_id):
                    reach[node_id].add(landing)
    for node in model.nodes.values():
        if node.type == "landing_point":
            reach[node.id].add(node.id)
    members: dict[str, set[str]] = defaultdict(set)
    for link in model.links:
        if link.relation == "member_of":
            members[link.to_id].add(link.from_id)
    for group, ids in members.items():
        for member in ids:
            reach[group] |= reach.get(member, set())
    return {node_id: sorted(points) for node_id, points in reach.items()}


# ---------------------------------------------------------------------------------------------------
# E1-E5: one row per event
# ---------------------------------------------------------------------------------------------------


def build_events(messages: pd.DataFrame, topology_ids: dict[str, str], landing: dict[str, list[str]]) -> pd.DataFrame:
    """E1-E5: one row per (incident_id, type), with the first message's fields and the event-level flags.

    `messages` is load_messages() output; `topology_ids` maps UMM asset names to network ids (asset_aliases.csv).
    Rows are sorted by first publication time, then event_id.
    """
    threads = outages.map_topology_ids(outages.build_thread_table(messages), topology_ids)
    ordered = messages.sort_values(["thread_id", "version", "published_at_utc", "asset_name"], kind="stable")
    first_msg = ordered.groupby("thread_id", sort=False).head(1).set_index("thread_id")
    threads = threads.assign(
        first_published=threads["id"].map(first_msg["published_at_utc"]),
        event_id=threads["incident_id"] + "-" + threads["type"],
    )
    plausible = ~implausible(ordered)
    outage_like = ~ordered["capacity_flag"].isin(NOT_OUTAGE_FLAGS)
    max_by_thread = ordered[plausible & outage_like].groupby("thread_id")["volume_mcmd"].max()

    records = []
    for event_id, group in threads.groupby("event_id", sort=False):
        group = group.sort_values(["first_published", "id"], kind="stable")
        head = group.iloc[0]
        first = first_msg.loc[head["id"]]
        maxima = max_by_thread.reindex(group["id"]).dropna()
        start, stop = first["event_start_utc"], first["event_stop_utc"]
        published = head["first_published"]
        records.append({
            "event_id": event_id,
            "incident_id": head["incident_id"],
            "type": head["type"],
            "asset_name": head["asset_name"],
            "topology_id": head["topology_id"],
            "landing_points": ";".join(landing.get(head["topology_id"], [])),
            "first_published_at": published,
            "has_version_1": int(first["version"]) == 1,
            "first_message_id": first["message_id"],
            "first_volume_mcmd": float(first["volume_mcmd"]),
            "max_volume_mcmd": float(maxima.max()) if not maxima.empty else math.nan,
            "first_capacity_flag": first["capacity_flag"] if isinstance(first["capacity_flag"], str) else "",
            "first_technical_mcmd": float(first["technical_capacity"]),
            "event_start": start,
            "event_stop": stop,
            "expected_duration_days": round((stop - start).total_seconds() / 86400, 3),
            "lead_time_days": round((start - published).total_seconds() / 86400, 3) if head["type"] == "planned" else math.nan,
            "status": event_status(group["status"].tolist()),
            "thread_statuses": ";".join(group["status"]),
            "thread_ids": ";".join(group["id"]),
            "n_threads": len(group),
            "n_messages": int(group["n_messages"].sum()),
            "reason": first["reason"] if isinstance(first["reason"], str) else "",
            "remarks": first["remarks"] if isinstance(first.get("remarks"), str) else "",
            "_implausible": bool(implausible(first.to_frame().T).iloc[0]),
        })
    events = pd.DataFrame(records)
    return events.sort_values(["first_published_at", "event_id"], kind="stable").reset_index(drop=True)


def implausible(messages: pd.DataFrame) -> pd.Series:
    """E5: True where the technical capacity or the volume is above IMPLAUSIBLE_MCMD (values in m3/d, not mcm/d)."""
    return (messages["technical_capacity"].astype(float) > IMPLAUSIBLE_MCMD) | (
        messages["volume_mcmd"].astype(float).abs() > IMPLAUSIBLE_MCMD
    )


def event_status(thread_statuses: list[str]) -> str:
    """E4: Dismissed only if every thread was; otherwise Active if any thread is, else Inactive."""
    if all(s == "Dismissed" for s in thread_statuses):
        return "Dismissed"
    return "Active" if "Active" in thread_statuses else "Inactive"


# ---------------------------------------------------------------------------------------------------
# E6-E9: timing, flags, exclusions, overlap
# ---------------------------------------------------------------------------------------------------


def add_timing(events: pd.DataFrame, ttf: pd.DataFrame) -> pd.DataFrame:
    """E7 and E9, and the roll flags: day 0, whether it was published after the cut-off, the shock window, and
    whether each return window (h = 1, 3, 5) contains a roll day (it is then dropped for that h)."""
    days = list(ttf["date"])
    index = {d: i for i, d in enumerate(days)}
    rolls = ttf["is_roll_day"].to_numpy(bool)
    out = events.copy()
    out["day0"] = [market.day0(t.to_pydatetime(), days) for t in out["first_published_at"]]
    out["published_after_cutoff"] = [market.published_after_window_start(t.to_pydatetime()) for t in out["first_published_at"]]
    out["shock_window"] = [shock_window(d) for d in out["day0"]]
    for h in market.HORIZONS:
        out[f"crosses_roll_h{h}"] = [
            bool(d is not None and market.window_crosses_roll(rolls, index[d], h)) for d in out["day0"]
        ]
    out["_day0_index"] = [index[d] if d is not None else -1 for d in out["day0"]]
    return out


def shock_window(day: date | None) -> str:
    """E9: the name of the shock window day 0 falls in, or ""."""
    if day is None:
        return ""
    return next((name for name, first, last in SHOCK_WINDOWS if first <= day <= last), "")


def add_storage_gap(events: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """StorageGap (pp) on the gas day before day 0 (pipeline/analysis/storage_gap.py)."""
    out = events.copy()
    gap_days = [storage_gap.event_gap_day(d) if d is not None else None for d in out["day0"]]
    gaps = storage_gap.gap_by_day(history, [d for d in gap_days if d is not None])
    out["storage_gap_day"] = gap_days
    out["storage_gap_pp"] = [gaps.get(d, math.nan) if d is not None else math.nan for d in gap_days]
    return out


def failed_rules(row: pd.Series, threshold: float = MAIN_THRESHOLD_MCMD, volume: str = "first_volume_mcmd",
                 allow_dismissed: bool = False, event_type: str = "unplanned") -> list[str]:
    """Every rule of EXCLUSION_ORDER (but overlap) the event fails, in order; [] means it is in the sample.

    The parameters are the robustness variants: another threshold, the max volume, Dismissed included, or the
    planned type (the placebo, which uses the same rules with type planned).
    """
    failed = []
    if row["_implausible"]:
        failed.append("implausible_volume")
    if row["first_capacity_flag"] == "capacity_increase":
        failed.append("capacity_increase")
    if row["first_capacity_flag"] == "negative_unexplained":
        failed.append("negative_unexplained")
    if row["type"] != event_type:
        failed.append("planned" if row["type"] == "planned" else "unplanned")
    if row["status"] == "Dismissed" and not allow_dismissed:
        failed.append("dismissed")
    if not row["has_version_1"]:
        failed.append("no_version_1")
    value = row[volume]
    if not (isinstance(value, float) and not math.isnan(value) and value >= threshold):
        failed.append("below_threshold")
    if row["_day0_index"] < 1:  # no day 0 in the price series yet, or no close before it
        failed.append("no_price_data")
    return failed


def mark_overlaps(day0_index: pd.Series, window: int = OVERLAP_WINDOW_DAYS) -> pd.Series:
    """E8: True for each event whose day 0 is within `window` trading days (days 0..window-1) of the last kept one.

    Input: the trading-day index of day 0 of the included events, in publication order. Sorted by day 0 (stable,
    so on the same day the first published is kept). Greedy: comparing with the last KEPT event means kept events
    never share a return window with each other.
    """
    order = day0_index.sort_values(kind="stable")
    overlapping = pd.Series(False, index=day0_index.index)
    last_kept: int | None = None
    for idx, d in order.items():
        if last_kept is not None and d - last_kept < window:
            overlapping[idx] = True
        else:
            last_kept = d
    return overlapping


def overlap_clusters(day0_index: pd.Series, window: int = OVERLAP_WINDOW_DAYS) -> pd.Series:
    """Cluster ids for the robustness run that keeps overlapping events: consecutive day 0s (sorted) less than
    `window` trading days apart share a cluster, so events whose windows chain together are one cluster."""
    order = day0_index.sort_values(kind="stable")
    cluster = pd.Series(0, index=day0_index.index, dtype=int)
    current, previous = 0, None
    for idx, d in order.items():
        if previous is not None and d - previous >= window:
            current += 1
        cluster[idx] = current
        previous = d
    return cluster


def apply_main_rules(events: pd.DataFrame) -> pd.DataFrame:
    """E6 and E8: excluded_reason (the first failed rule, "" if included) and overlapping."""
    out = events.copy()
    reasons = [failed_rules(row) for _, row in out.iterrows()]
    out["excluded_reason"] = [r[0] if r else "" for r in reasons]
    candidates = out["excluded_reason"] == ""
    overlapping = mark_overlaps(out.loc[candidates, "_day0_index"])
    out["overlapping"] = False
    out.loc[overlapping.index, "overlapping"] = overlapping
    out.loc[out["overlapping"], "excluded_reason"] = "overlapping"
    return out


# ---------------------------------------------------------------------------------------------------
# Whole build, counts, CSV
# ---------------------------------------------------------------------------------------------------


def build(ttf: pd.DataFrame | None = None, storage_history: pd.DataFrame | None = None,
          messages: pd.DataFrame | None = None) -> pd.DataFrame:
    """E1-E9 on the committed data: the events table with every column of COLUMNS (plus internal _ columns)."""
    messages = messages if messages is not None else load_messages()
    events = build_events(messages, outages.load_topology_ids(), landing_points_by_asset())
    events = add_timing(events, ttf if ttf is not None else market.load_ttf())
    events = add_storage_gap(events, storage_history if storage_history is not None else storage_gap.load_history())
    return apply_main_rules(events)


def funnel(events: pd.DataFrame, n_threads: int) -> list[tuple[str, int]]:
    """The counts table: threads -> events -> each exclusion in EXCLUSION_ORDER -> main sample."""
    rows: list[tuple[str, int]] = [("UMM threads", n_threads), ("events (incident x type)", len(events))]
    left = len(events)
    for reason in EXCLUSION_ORDER:
        n = int((events["excluded_reason"] == reason).sum())
        left -= n
        rows.append((f"excluded: {reason}", n))
        rows.append((f"  left after {reason}", left))
    rows.append(("main sample", int((events["excluded_reason"] == "").sum())))
    return rows


def write_csv(events: pd.DataFrame, path: Path | None = None) -> Path:
    """events.csv: COLUMNS, timestamps as UTC ISO 8601 with Z, dates as YYYY-MM-DD, booleans as true/false."""
    path = path or EVENTS_PATH
    out = events[COLUMNS].copy()
    for column in ("first_published_at", "event_start", "event_stop"):
        out[column] = [format_utc(t.to_pydatetime()) for t in out[column]]
    for column in ("day0", "storage_gap_day"):
        out[column] = [d.isoformat() if isinstance(d, date) else "" for d in out[column]]
    for column in BOOL_COLUMNS:
        out[column] = ["true" if bool(v) else "false" for v in out[column]]
    out.to_csv(path, index=False, lineterminator="\n", float_format="%.6g")
    return path


def read_csv(path: Path | None = None) -> pd.DataFrame:
    """events.csv back into typed columns (the estimation reads this, never the UMM stores)."""
    # Booleans and text are read as text, so the explicit true/false mapping below is the only rule (pandas would
    # otherwise turn "true" into a bool itself); empty numbers are NaN.
    frame = pd.read_csv(path or EVENTS_PATH, keep_default_na=False, dtype={c: str for c in (*BOOL_COLUMNS, *TEXT_COLUMNS)},
                        na_values={"max_volume_mcmd": [""], "lead_time_days": [""], "storage_gap_pp": [""]})
    for column in ("first_published_at", "event_start", "event_stop"):
        frame[column] = pd.to_datetime(frame[column], utc=True, format="ISO8601")
    for column in ("day0", "storage_gap_day"):
        frame[column] = [date.fromisoformat(d) if d else None for d in frame[column]]
    for column in BOOL_COLUMNS:
        values = frame[column].map({"true": True, "false": False})
        if values.isna().any():
            raise ValueError(f"events.csv column {column} has values other than true/false")
        frame[column] = values.astype(bool)
    return frame


def describe(events: pd.DataFrame, n_threads: int) -> str:
    """The printed counts (threads -> events -> sample, per exclusion reason) and a few data facts."""
    lines = [f"{label:40s} {n:6d}" for label, n in funnel(events, n_threads)]
    main = events[events["excluded_reason"] == ""]
    shocks = {name: int(n) for name, n in main["shock_window"][main["shock_window"] != ""].value_counts().items()}
    lines.append("")
    lines.append(f"main sample: day 0 from {min(main['day0'])} to {max(main['day0'])}; "
                 f"in shock windows {shocks}; "
                 f"published at/after 17:05 Amsterdam {int(main['published_after_cutoff'].sum())}; "
                 f"storage gap missing {int(main['storage_gap_pp'].isna().sum())}")
    for h in market.HORIZONS:
        lines.append(f"main sample, h={h}: window contains a roll day (dropped for this h): "
                     f"{int(main[f'crosses_roll_h{h}'].sum())}")
    lines.append(f"overlapping (kept out of the main sample): {int(events['overlapping'].sum())}")
    return "\n".join(lines)


def n_threads(messages: pd.DataFrame) -> int:
    return int(messages["thread_id"].nunique())



# ---------------------------------------------------------------------------------------------------
# The hand-check sheet (docs/events-review.md)
# ---------------------------------------------------------------------------------------------------

REVIEW_PATH = REPO_ROOT / "docs" / "events-review.md"
REVIEW_MAIN, REVIEW_EXCLUDED = 40, 10


def review_sheet(events_table: pd.DataFrame, generated: str) -> str:
    """docs/events-review.md: the largest main-sample events and the largest excluded unplanned ones, with a box
    each for Conrad to tick after checking the UMM (Gassco's page or ACER's export). Written by the event_data job;
    the boxes are never ticked by code."""
    main = events_table[events_table["excluded_reason"] == ""].sort_values(
        ["first_volume_mcmd", "first_published_at"], ascending=[False, True]).head(REVIEW_MAIN)
    excluded = events_table[(events_table["excluded_reason"] != "") & (events_table["type"] == "unplanned")]
    excluded = excluded.sort_values(["first_volume_mcmd", "first_published_at"], ascending=[False, True]).head(
        REVIEW_EXCLUDED)
    lines = [
        "# Events hand-check (Phase 3)",
        "",
        f"Generated by `python -m pipeline.run --job event_data` ({generated}) from `data/history/events.csv`. Rules:",
        "`pipeline/analysis/events.py`; the main specification: docs/analysis.md. Tick a box after checking the event",
        "against the UMM itself (umm.gassco.no or the ACER export): asset, first publication time (UTC), first-message",
        "volume, type and status, and for an excluded event that its reason is right. Regenerating this file resets the",
        "boxes, so tick them only once the data set is final.",
        "",
        "Volume = unavailable capacity in the event's first message, mcm/d (max = the largest over the whole event).",
        "Day 0 = the trading day the event counts from (published at or after 17:05 Amsterdam time -> next trading day).",
        "",
        f"## The {len(main)} largest main-sample events (by first-message volume)",
        "",
        "| ✓ | Event | Asset | First published (UTC) | Day 0 | Volume | Max | Status | Threads | UMM reason / remarks |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    lines += [_review_row(row) for _, row in main.iterrows()]
    lines += [
        "",
        f"## The {len(excluded)} largest excluded unplanned events (by first-message volume)",
        "",
        "| ✓ | Event | Asset | First published (UTC) | Day 0 | Volume | Max | Status | Excluded because | UMM reason / remarks |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    lines += [_review_row(row, reason=True) for _, row in excluded.iterrows()]
    return "\n".join(lines) + "\n"


def _review_row(row: pd.Series, reason: bool = False) -> str:
    text = "; ".join(t for t in (row["reason"], row["remarks"]) if isinstance(t, str) and t).replace("|", "/")
    published = format_utc(pd.Timestamp(row["first_published_at"]).to_pydatetime())[:16].replace("T", " ")
    max_volume = "" if pd.isna(row["max_volume_mcmd"]) else f"{row['max_volume_mcmd']:g}"
    middle = row["excluded_reason"] if reason else f"{row['n_threads']} ({row['thread_ids']})"
    return (f"| [ ] | {row['event_id']} | {row['asset_name']} | {published} | {row['day0'] or ''} | "
            f"{row['first_volume_mcmd']:g} | {max_volume} | {row['status']} | {middle} | {text} |")
