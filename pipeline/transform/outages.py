"""Turn the two UMM message stores into one outage record per thread (Phase 1.3).

Inputs, both holding UmmMessage rows (pipeline/models.py), values as published:
- data/history/acer_gassco_umm_messages.csv: ACER export, published 2021-07-16 to 2026-12-04, one row
  per message version and event status.
- data/history/gassco_umm_messages.csv: the live Atom store, from 2026-12-07, one row per version.

Each rule is one function and its docstring says why:
  rule 1  collapse_status_rows  one row per (message_id, asset_name)
  rule 2  merge_sources         a message in both stores: the Atom row is kept and differences are logged
  rule 3  check_capacity        sign check; the published value stays in unavailable_capacity_raw
  rule 4  build_thread_table    one record per thread: news time from the first version, the rest from the latest
  rule 5  map_topology_ids      every thread's asset -> its network.geojson id (pipeline/config/asset_aliases.csv)
  rule 6  select_outages        what outages.json holds: the last 90 days, without threads that are not outages

build_threads() runs rules 1-4 on the committed files and returns the full thread table, every thread
with every flag, for analysis (Phase 3). build_outages_file() applies rule 6 and returns the public
contract (models.OutagesFile); pipeline/transform/publish.py writes it.

Nothing here decides which threads the event study uses, and Dismissed threads are kept: both are
Phase 3 decisions, and the site filters by status itself.
"""

from __future__ import annotations

import csv
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.models import Outage, OutagesFile, UmmMessage, format_utc
from pipeline.sources import acer, gassco
from pipeline.transform import topology

logger = logging.getLogger(__name__)

# Rule 1: the status a message ends up with when it is listed under several. First match wins.
STATUS_PRECEDENCE: tuple[str, ...] = ("Dismissed", "Inactive", "Active")
MESSAGE_KEY: list[str] = ["message_id", "asset_name"]

# Rule 3. Capacities are published with one decimal; 0.1 mcm/d allows for rounding in either field.
CAPACITY_TOLERANCE_MCMD = 0.1
EXPECTED_UNIT = "mcm/d"  # every row so far; there is no stated conversion for any other unit
CAPACITY_OUTCOMES: tuple[str, ...] = (
    "ok", "inconsistent", "capacity_increase", "sign_corrected", "negative_unexplained",
)

# Rule 4.
TYPE_NAMES: dict[str, str] = {"Planned": "planned", "Unplanned": "unplanned"}

# Rule 6.
OUTAGE_WINDOW = pd.Timedelta(days=90)
NOT_OUTAGE_FLAGS: frozenset[str] = frozenset({"capacity_increase", "negative_unexplained"})


def utc_now() -> datetime:
    """The run's clock, kept in one place so tests can fix it: the 90-day window depends on it."""
    return datetime.now(UTC).replace(microsecond=0)


# ---------------------------------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------------------------------


def build_threads(
    acer_path: Path | None = None, atom_path: Path | None = None, aliases_path: Path | None = None
) -> pd.DataFrame:
    """Rules 1-5 on both stores: one row per UMM thread, with every flag. Not filtered by date or flag.

    Columns: id, incident_id, asset_name, asset_id, topology_id, type, start, end, volume_mcmd,
    unavailable_capacity_raw, capacity_flag, sign_corrected, status, statuses_seen, published_at,
    updated_at, first_version, latest_version, n_messages, id_collision, event_type, reason, source.
    The first fields match models.Outage; the others are kept for analysis. first_version > 1 means the
    thread began before the ACER export window, so its published_at is the earliest version on file,
    not the market's first news.

    Paths default to the committed files, read when called (tests point them elsewhere); aliases_path is
    pipeline/config/asset_aliases.csv by default.
    """
    acer_rows = load_store(acer_path or acer.HISTORY_PATH, acer_extras=True)
    atom_rows = load_store(atom_path or gassco.STORE_PATH, acer_extras=False)
    acer_messages = collapse_status_rows(acer_rows)
    atom_messages = collapse_status_rows(atom_rows)
    logger.info(
        "UMM rows -> messages (rule 1): ACER %d -> %d, Atom %d -> %d",
        len(acer_rows), len(acer_messages), len(atom_rows), len(atom_messages),
    )
    messages = check_capacity(merge_sources(acer_messages, atom_messages))
    threads = build_thread_table(messages)
    logger.info("Messages -> threads (rule 4): %d -> %d", len(messages), len(threads))
    return map_topology_ids(threads, load_topology_ids(aliases_path))


def build_outages_file(threads: pd.DataFrame, now: datetime) -> OutagesFile:
    """Rule 6 plus the contract: the outages.json content for a run at `now`.

    Raises if no thread qualifies. An empty outages.json would tell the site that Norway has no outages,
    so the run fails instead and the existing file stays (CLAUDE.md: never overwrite good JSON with empty).
    as_of is the newest publication time in the whole thread table, i.e. how fresh the data is.
    """
    selected = select_outages(threads, now)
    if selected.empty:
        raise ValueError(
            f"No outage records for a run at {format_utc(now)} ({len(threads)} threads in total); "
            "outages.json and meta.json are left as they are"
        )
    unplaced = selected.loc[selected["topology_id"] == topology.UNMAPPED, "asset_name"]
    if not unplaced.empty:
        # An outage the map cannot place would be silently missing from it. asset_aliases.csv allows "unmapped"
        # for names no source places; none is used today, and an outage on one must stop the run until it is.
        raise ValueError(
            f"Outage(s) on assets mapped to {topology.UNMAPPED!r} in asset_aliases.csv: "
            f"{sorted(set(unplaced))}; map them to a network.geojson id. outages.json is left as it is"
        )
    records = [_to_outage(row) for row in selected.to_dict("records")]
    return OutagesFile(generated_at=now, as_of=_py(threads["updated_at"].max()), records=records)


# ---------------------------------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------------------------------


def load_store(path: Path, *, acer_extras: bool) -> pd.DataFrame:
    """Read a UMM store into a DataFrame with one column per UmmMessage field.

    Every row goes through UmmMessage.from_csv_row, so the model's checks (offsets on timestamps,
    messageId format, thread ids that match it) hold for what the transform works on. A file whose
    columns are not exactly the expected layout raises: reading it by position would mix up fields.
    """
    expected = UmmMessage.csv_columns(acer_extras=acer_extras)
    messages: list[UmmMessage] = []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != expected:
            raise ValueError(f"{path} has columns {reader.fieldnames}, expected {expected}")
        for row in reader:
            try:
                messages.append(UmmMessage.from_csv_row(row))
            except ValueError as exc:  # includes pydantic.ValidationError
                raise ValueError(f"{path.name}, record ending on line {reader.line_num}: {exc}") from exc
    return pd.DataFrame([m.model_dump() for m in messages], columns=list(UmmMessage.model_fields))


# ---------------------------------------------------------------------------------------------------
# Rule 1: one row per message
# ---------------------------------------------------------------------------------------------------


def collapse_status_rows(rows: pd.DataFrame) -> pd.DataFrame:
    """Rule 1: collapse rows with the same (message_id, asset_name) into one message.

    Why: the ACER export lists a message once per event status it has had ("Active", then "Dismissed"
    or "Inactive"), with every other field equal apart from balancing-zone order
    (data/history/README.md). Counting rows would count those messages twice. statuses_seen keeps every
    status (sorted, ";"-joined), so nothing is lost. final_status is the one the message ended in:
    Dismissed > Inactive > Active, because a message that was dismissed stays dismissed even though its
    "Active" listing is still in the export.

    asset_name is part of the key because one Message ID, 2024-418__________________001, was used for
    two different messages (Heidrun and Troll). They stay two rows and both get id_collision=True.

    The kept row is the first by interval_index (the Active one of a status pair, pipeline/sources/acer.py).
    If rows of one message differ in anything except event_status, interval_index and balancing-zone
    order (not seen in the 2026-12-06 export), each difference is logged rather than resolved quietly.
    An event status outside STATUS_PRECEDENCE raises: its rank would be a guess.
    """
    unknown = sorted(set(rows["event_status"]) - set(STATUS_PRECEDENCE))
    if unknown:
        raise ValueError(f"Event status(es) {unknown} have no rank in STATUS_PRECEDENCE {STATUS_PRECEDENCE}")
    if rows.empty:
        return rows.drop(columns=["event_status", "interval_index"]).assign(
            statuses_seen=pd.Series(dtype=object), final_status=pd.Series(dtype=object),
            n_rows=pd.Series(dtype=int), id_collision=pd.Series(dtype=bool),
        )

    rows = rows.sort_values([*MESSAGE_KEY, "interval_index"], kind="stable")
    _log_rows_that_differ(rows)
    summary = rows.groupby(MESSAGE_KEY, as_index=False).agg(
        statuses_seen=("event_status", lambda s: ";".join(sorted(set(s)))),
        n_rows=("event_status", "size"),
    )
    messages = (
        rows.drop_duplicates(MESSAGE_KEY, keep="first")
        .drop(columns=["event_status", "interval_index"])
        .merge(summary, on=MESSAGE_KEY, how="left", validate="one_to_one")
    )
    messages["final_status"] = messages["statuses_seen"].map(_final_status)
    messages["id_collision"] = messages.groupby("message_id")["asset_name"].transform("nunique") > 1
    for message_id in sorted(messages.loc[messages["id_collision"], "message_id"].unique()):
        assets = messages.loc[messages["message_id"] == message_id, "asset_name"].tolist()
        logger.info("Message ID %s is used by %d messages (%s): kept apart, id_collision=True",
                    message_id, len(assets), ", ".join(assets))
    return messages


def _final_status(statuses_seen: str) -> str:
    seen = set(statuses_seen.split(";"))
    return next(status for status in STATUS_PRECEDENCE if status in seen)


def _log_rows_that_differ(rows: pd.DataFrame) -> None:
    repeated = rows[rows.duplicated(MESSAGE_KEY, keep=False)]
    if repeated.empty:
        return
    compared = [c for c in rows.columns if c not in ("event_status", "interval_index", "balancing_zones")]
    keyed = repeated[compared].assign(zones=repeated["balancing_zones"].map(lambda z: ";".join(sorted(z))))
    distinct = keyed.groupby(MESSAGE_KEY).nunique(dropna=False)
    for (message_id, asset_name), counts in distinct[(distinct > 1).any(axis=1)].iterrows():
        fields = ", ".join(counts.index[counts > 1])
        logger.warning("%s (%s): its rows differ in %s; kept the first row by interval_index",
                       message_id, asset_name, fields)


# ---------------------------------------------------------------------------------------------------
# Rule 2: merge the two stores
# ---------------------------------------------------------------------------------------------------

# Fields both stores fill. details_url is left out (the ACER export never has it), as are the ACER-only
# fields and source, which differ by definition.
COMPARED_FIELDS: list[str] = [
    c for c in UmmMessage.csv_columns()
    if c not in ("source", "message_id", "interval_index", "event_status", "details_url")
] + ["statuses_seen", "final_status"]


def merge_sources(acer_messages: pd.DataFrame, atom_messages: pd.DataFrame) -> pd.DataFrame:
    """Rule 2: one table of messages; a message_id in both stores keeps the Atom row.

    Why Atom: it is Gassco's own publication, parsed from the REMIT XML, while the ACER export is a copy
    re-published through a portal (and spreadsheet) a step further from the source. Why log: the two
    should agree, so any difference is a data problem worth seeing, not something to pick silently.
    Every differing shared field is logged as a warning (balancing zones compared as sets, because their
    order already varies between rows of one message in the ACER export). No overlap exists yet
    (ACER ends 2026-12-04, Atom starts 2026-12-07); a later ACER export will create some.
    """
    overlap = sorted(set(acer_messages["message_id"]) & set(atom_messages["message_id"]))
    differences = 0
    for message_id in overlap:
        differences += _log_differences(
            message_id,
            atom_messages[atom_messages["message_id"] == message_id],
            acer_messages[acer_messages["message_id"] == message_id],
        )
    if overlap:
        logger.info("%d message(s) in both stores: kept the Atom row; %d field difference(s) logged",
                    len(overlap), differences)
    kept_acer = acer_messages[~acer_messages["message_id"].isin(overlap)]
    parts = [frame for frame in (kept_acer, atom_messages) if not frame.empty]
    if not parts:
        return acer_messages.iloc[0:0]
    return pd.concat(parts, ignore_index=True)


def _log_differences(message_id: str, atom_rows: pd.DataFrame, acer_rows: pd.DataFrame) -> int:
    """Log each shared field that differs between the Atom and ACER version of one message."""
    if len(atom_rows) == 1 and len(acer_rows) == 1:
        pairs = [(atom_rows.iloc[0], acer_rows.iloc[0])]  # asset_name is compared too
    else:  # a Message ID used by several messages: pair them by asset
        atom_by_asset = {row["asset_name"]: row for _, row in atom_rows.iterrows()}
        acer_by_asset = {row["asset_name"]: row for _, row in acer_rows.iterrows()}
        pairs = [(atom_by_asset[a], acer_by_asset[a]) for a in sorted(atom_by_asset.keys() & acer_by_asset.keys())]
        for asset in sorted(acer_by_asset.keys() - atom_by_asset.keys()):
            logger.warning("%s: ACER has a message for %s that the Atom store does not; dropped with the "
                           "rest of the ACER rows of this Message ID", message_id, asset)
    differences = 0
    for atom_row, acer_row in pairs:
        for name in COMPARED_FIELDS:
            if not _same_value(name, atom_row[name], acer_row[name]):
                differences += 1
                logger.warning("%s: %s differs between stores (Atom %s, ACER %s); kept the Atom value",
                               message_id, name, _show(atom_row[name]), _show(acer_row[name]))
    return differences


def _same_value(name: str, a: object, b: object) -> bool:
    if name == "balancing_zones":
        return set(a) == set(b)  # type: ignore[arg-type]
    if pd.isna(a) and pd.isna(b):  # type: ignore[arg-type]
        return True
    return bool(a == b)


def _show(value: object) -> str:
    if isinstance(value, datetime):
        return format_utc(value)
    if isinstance(value, list):
        return ";".join(value)
    return "None" if pd.isna(value) else repr(value)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------------------------------
# Rule 3: capacity check
# ---------------------------------------------------------------------------------------------------


def check_capacity(messages: pd.DataFrame) -> pd.DataFrame:
    """Rule 3: sign check per message. The published value is kept in unavailable_capacity_raw.

    The published `unavailable_capacity` column is renamed, not changed, and the value after the check
    goes in a new column, volume_mcmd. Tolerance 0.1 mcm/d (CAPACITY_TOLERANCE_MCMD):
    - unavailable >= 0: kept. If available + unavailable differs from technical by more than the
      tolerance, capacity_flag="inconsistent": the numbers don't add up, but nothing says which is wrong.
    - unavailable < 0 and available + unavailable = technical (pattern A, e.g. Oseberg -1.8 / 25.8 / 24.0):
      available is above technical, so the message announces extra capacity. It is neither an outage
      nor a sign error, so the negative value is kept and capacity_flag="capacity_increase".
    - unavailable < 0 and available + |unavailable| = technical (pattern B, e.g. Troll -17.5 / 108.5 /
      126.0): the numbers only add up with the sign flipped, so it is a sign error. volume_mcmd = abs(),
      sign_corrected=True. Early revisions carry such errors (pipeline/models.py).
    - any other negative (pattern C): no explanation fits, so nothing is corrected:
      capacity_flag="negative_unexplained".
    Gaps are rounded to 6 decimals before the comparison. Inputs have one decimal, so this only removes
    float noise: 7.0 + 11.9 - 19.0 is -0.10000000000000142 in floats, and a gap of exactly 0.1 must
    count as within the tolerance.

    Counts per outcome and type are logged. A unit other than mcm/d raises: capacities in another unit
    would need a conversion factor nobody has stated.
    """
    units = sorted(set(messages["unit"]) - {EXPECTED_UNIT})
    if units:
        raise ValueError(f"Capacity unit(s) {units} found; only {EXPECTED_UNIT!r} is handled (no stated conversion)")

    raw = messages["unavailable_capacity"]
    available = messages["available_capacity"]
    technical = messages["technical_capacity"]
    gap_as_published = (available + raw - technical).abs().round(6)
    gap_sign_flipped = (available + raw.abs() - technical).abs().round(6)

    negative = raw < 0
    increase = negative & (gap_as_published <= CAPACITY_TOLERANCE_MCMD)  # pattern A
    sign_error = negative & ~increase & (gap_sign_flipped <= CAPACITY_TOLERANCE_MCMD)  # pattern B
    unexplained = negative & ~increase & ~sign_error  # pattern C
    inconsistent = ~negative & (gap_as_published > CAPACITY_TOLERANCE_MCMD)

    flag = np.select(
        [inconsistent, increase, unexplained],
        ["inconsistent", "capacity_increase", "negative_unexplained"],
        default="",
    )
    checked = messages.rename(columns={"unavailable_capacity": "unavailable_capacity_raw"}).assign(
        volume_mcmd=raw.where(~sign_error, raw.abs()),
        capacity_flag=pd.Series(flag, index=messages.index, dtype=object).replace("", None),
        sign_corrected=sign_error,
    )
    _log_capacity_outcomes(checked)
    return checked


def capacity_outcome(checked: pd.DataFrame) -> pd.Series:
    """One label per message: CAPACITY_OUTCOMES ("ok" when nothing was flagged or corrected)."""
    outcome = checked["capacity_flag"].astype(object).where(checked["capacity_flag"].notna(), "ok")
    return outcome.where(~checked["sign_corrected"], "sign_corrected")


def _log_capacity_outcomes(checked: pd.DataFrame) -> None:
    table = pd.crosstab(capacity_outcome(checked), checked["unavailability_type"])
    table = table.reindex(index=list(CAPACITY_OUTCOMES), fill_value=0)
    logger.info("Capacity check (rule 3) per message, by type: %s",
                "; ".join(f"{outcome} {_counts(table.loc[outcome])}" for outcome in table.index))


def _counts(series: pd.Series) -> dict[str, int]:
    """A count Series as a plain dict for log lines (no numpy scalar reprs)."""
    return {str(key): int(value) for key, value in series.items()}


# ---------------------------------------------------------------------------------------------------
# Rule 4: one record per thread
# ---------------------------------------------------------------------------------------------------


def build_thread_table(messages: pd.DataFrame) -> pd.DataFrame:
    """Rule 4: one record per thread_id, the unit of outages.json.

    Why threads: REMIT publishes every update of a message as a new version of the same thread, so a
    thread is one event as it was revised. Its fields come from two ends of it:
    - published_at = publication time of the earliest version: when the market first heard of the event,
      which is the time the event study needs.
    - everything else (start, end, volume_mcmd, type, asset_name, status = final_status, capacity_flag,
      sign_corrected) from the latest version, the operator's current word; updated_at is its time.
    Versions are ordered by version number, then publication time (they agree in every thread of the
    2026-12-06 export). The 2024-418 collision follows the same rule: version 002 is Troll, so the
    thread is Troll, and its published_at is the earliest version 001 (the Heidrun message).
    Follow-up threads ("-A", "-B") stay separate records that share incident_id; merging an incident is
    an analysis choice (Phase 3), not done here.
    asset_id is asset_slug(asset_name); topology_id is added by rule 5 (map_topology_ids).
    """
    unknown = sorted(set(messages["unavailability_type"]) - set(TYPE_NAMES))
    if unknown:
        raise ValueError(f"Unavailability type(s) {unknown} have no outage type in TYPE_NAMES")

    ordered = messages.sort_values(["thread_id", "version", "published_at_utc", "asset_name"], kind="stable")
    groups = ordered.groupby("thread_id", sort=True)
    latest = groups.tail(1).set_index("thread_id")
    first = groups.head(1).set_index("thread_id").reindex(latest.index)
    tied = ordered.merge(latest["version"].rename("latest_version").reset_index(), on="thread_id")
    tied = tied[tied["version"] == tied["latest_version"]].groupby("thread_id").size()
    for thread_id in tied[tied > 1].index:
        logger.warning("Thread %s has %d messages at its latest version; took the last published",
                       thread_id, tied[thread_id])

    threads = pd.DataFrame({
        "id": latest.index,
        "incident_id": latest["incident_id"],
        "asset_name": latest["asset_name"],
        "asset_id": latest["asset_name"].map(asset_slug),
        "type": latest["unavailability_type"].map(TYPE_NAMES),
        "start": latest["event_start_utc"],
        "end": latest["event_stop_utc"],
        "volume_mcmd": latest["volume_mcmd"],
        "unavailable_capacity_raw": latest["unavailable_capacity_raw"],
        "capacity_flag": latest["capacity_flag"],
        "sign_corrected": latest["sign_corrected"],
        "status": latest["final_status"],
        "statuses_seen": latest["statuses_seen"],
        "published_at": first["published_at_utc"],
        "updated_at": latest["published_at_utc"],
        "first_version": first["version"],
        "latest_version": latest["version"],
        "n_messages": groups.size(),
        "id_collision": groups["id_collision"].any(),
        "event_type": latest["event_type"],
        "reason": latest["reason"],
        "source": latest["source"],
    })
    return threads.reset_index(drop=True)


# ---------------------------------------------------------------------------------------------------
# Rule 5: the network id of each thread's asset
# ---------------------------------------------------------------------------------------------------


def load_topology_ids(path: Path | None = None) -> dict[str, str]:
    """asset_aliases.csv as {umm_asset_name: topology_id} (pipeline/transform/topology.py reads and checks it)."""
    return {alias.umm_asset_name: alias.topology_id for alias in topology.load_aliases(path)}


def map_topology_ids(threads: pd.DataFrame, topology_ids: dict[str, str]) -> pd.DataFrame:
    """Rule 5: topology_id = the network.geojson id of the thread's asset, from asset_aliases.csv.

    Why not asset_id: the slug of a published name matches a network id only by luck. "Gina Krog Import" slugs
    to gina-krog-import, but the line is gina-krog-gassimport; "Hammerfest LNG - Melkoeya" slugs to
    hammerfest-lng-melkoeya, but the plant is hammerfest-lng (and Gassco has used four spellings of it). The
    hand-checked alias table is the join, and the site cannot read it (it reads only data/public/), so the
    id travels in outages.json.

    A thread whose asset name has no row in asset_aliases.csv raises, listing every such name: the hourly job
    then fails loudly instead of publishing an outage the map cannot place. Add the name to asset_aliases.csv
    (and run the topology job, which checks it) to fix it. An alias to "unmapped" is kept here (the thread
    table is for analysis too); build_outages_file refuses it in outages.json.
    """
    missing = sorted(set(threads["asset_name"]) - set(topology_ids))
    if missing:
        raise ValueError(
            f"UMM asset name(s) {missing} have no row in pipeline/config/asset_aliases.csv, so their outages "
            "cannot be placed on the map; add them (then run python -m pipeline.run --job topology to check)"
        )
    mapped = threads.assign(topology_id=threads["asset_name"].map(topology_ids))
    columns = list(threads.columns)
    columns.insert(columns.index("asset_id") + 1, "topology_id")
    return mapped[columns]


def asset_slug(asset_name: str) -> str:
    """asset_id for rule 4: the published name in lowercase ASCII, runs of anything else as one hyphen.

    Why: the site needs an id that is stable across messages and safe in URLs and keys, and Phase 2 joins
    it to network.geojson. Names are used exactly as published, so "Hammerfest LNG - Melkoeya" and
    "Hammerfest LNG-Melkoeya" get the same id but "Hammerfest LNG - Melkeoeya" does not: deciding that
    two spellings are one asset belongs in the topology table, not here.

    Gassco writes Norwegian letters in ASCII ("AAsgard", "Kaarstoe"). A name with any other character
    raises, because no transliteration rule has been stated and a guess ("Kårstø" -> "karst") would give
    an id that silently fails to join.
    """
    if not asset_name.isascii():
        raise ValueError(f"Asset name {asset_name!r} is not ASCII; the slug rule has no transliteration for it")
    slug = re.sub(r"[^a-z0-9]+", "-", asset_name.lower()).strip("-")
    if not slug:
        raise ValueError(f"Asset name {asset_name!r} has no letters or digits to make an id from")
    return slug


# ---------------------------------------------------------------------------------------------------
# Rule 6: what outages.json holds
# ---------------------------------------------------------------------------------------------------


def select_outages(threads: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Rule 6: threads for outages.json, sorted by start then id.

    Kept: threads whose end or updated_at is within 90 days of `now`. Why: the site shows what is on,
    coming up or recently changed; the full history stays in build_threads() for analysis.
    Dropped: threads whose latest version is a capacity_increase or negative_unexplained (rule 3). They
    announce extra capacity or carry numbers nothing explains, so showing them as outages would be wrong.
    Dropped too (Phase 1.4): threads whose latest volume_mcmd is <= 0. Nothing is unavailable, so they are
    not outages either (e.g. a 0 mcm/d "Increased Capacity" message, or an outage revised down to 0).
    build_threads() still has them.
    Kept with their status: Dismissed and Inactive threads. The site filters; this file keeps the record.
    """
    if now.tzinfo is None:
        raise ValueError("now must carry a UTC offset")
    cutoff = pd.Timestamp(now) - OUTAGE_WINDOW
    recent = (threads["end"] >= cutoff) | (threads["updated_at"] >= cutoff)
    not_outage = threads["capacity_flag"].isin(NOT_OUTAGE_FLAGS)
    no_volume = ~not_outage & (threads["volume_mcmd"] <= 0)
    excluded = threads.loc[recent & not_outage, "capacity_flag"].value_counts()
    selected = threads[recent & ~not_outage & ~no_volume].sort_values(["start", "id"], kind="stable")
    logger.info(
        "outages.json window (end or updated_at since %s): %d of %d threads; excluded as not outages: %d %s; "
        "excluded with volume <= 0: %d %s; records: %d",
        format_utc(_py(cutoff)), int(recent.sum()), len(threads), int(excluded.sum()), _counts(excluded),
        int((recent & no_volume).sum()), sorted(threads.loc[recent & no_volume, "id"]), len(selected),
    )
    return selected


def _to_outage(row: dict[str, object]) -> Outage:
    return Outage(
        id=row["id"],
        asset_id=row["asset_id"],
        topology_id=row["topology_id"],
        asset_name=row["asset_name"],
        type=row["type"],
        start=_py(row["start"]),
        end=_py(row["end"]),
        volume_mcmd=float(row["volume_mcmd"]),  # type: ignore[arg-type]
        published_at=_py(row["published_at"]),
        updated_at=_py(row["updated_at"]),
        status=row["status"],
        incident_id=row["incident_id"],
    )


def _py(value: object) -> datetime:
    """A pandas Timestamp as a plain datetime (pydantic and format_utc expect one)."""
    return pd.Timestamp(value).to_pydatetime()  # type: ignore[arg-type]
