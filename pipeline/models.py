"""Pydantic models for pipeline records.

`UmmMessage` is an internal record, not a public JSON contract: it is what the committed outage store
(`data/history/gassco_umm_messages.csv`) holds, one row per published UMM version. The public contracts
(`data/public/*.json`, docs/architecture.md) get their own models when the transform step is built.

Two sources fill the same record, so history and live data line up without a mapping step later:
- `gassco_atom`: Gassco's live Atom feed (pipeline/sources/gassco.py), REMIT UMM XML.
- `acer_export`: the ACER Inside Information Platform XLSX export (pipeline/sources/acer.py), committed
  as `data/history/acer_gassco_umm_messages.csv`.

The ACER export has three columns the Atom XML lacks (remarks, direction, asset EIC; ACER_ONLY_FIELDS).
They are the last fields of the model, so the ACER history file has the Atom store's columns plus these
three at the end, and the Atom store keeps its layout (`csv_columns()` leaves them out by default).

Values are stored as published. No abs(), no sign fixes, no unit conversion: early revisions can carry
sign errors (negative unavailable capacity), and fixing them is transform work, where the rule can be
tested and stated. The only change made here is converting timestamps to UTC.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

# messageId = thread id, right-padded with "_", then a 3-digit version. Both seen in Gassco data:
#   "2026-384__________________001"  -> thread "2026-384",   incident "2026-384", version 1
#   "2026-170-B________________002"  -> thread "2026-170-B", incident "2026-170", version 2
# A letter suffix ("-A", "-B") marks a follow-up thread of the same incident. Only single letters have
# been seen; [A-Z]+ is allowed so an unseen "-AA" is still stored instead of failing the hourly job.
_MESSAGE_ID_RE = re.compile(r"^(?P<incident>\d{4}-\d+)(?P<suffix>-[A-Z]+)?_+(?P<version>\d{3})$")


def split_message_id(message_id: str) -> tuple[str, str, int]:
    """Return (thread_id, incident_id, version) for a REMIT UMM messageId.

    Raises ValueError for any other format: an id we cannot split would silently break the
    "latest version per thread" logic downstream, so it must stop the run instead.
    """
    match = _MESSAGE_ID_RE.match(message_id)
    if match is None:
        raise ValueError(
            f"messageId {message_id!r} does not match '<year>-<n>[-<letter>]_..._<3-digit version>'"
        )
    incident_id = match["incident"]
    thread_id = incident_id + (match["suffix"] or "")
    return thread_id, incident_id, int(match["version"])


def parse_utc(value: str) -> datetime:
    """Parse an ISO 8601 timestamp that carries an offset and return it in UTC.

    Gassco publishes local times with an offset (e.g. "2026-12-12T06:00:00.000+01:00"). A timestamp
    without an offset is rejected: guessing CET vs CEST would shift events by an hour.
    """
    parsed = datetime.fromisoformat(value.strip())
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp {value!r} has no UTC offset")
    return parsed.astimezone(UTC)


def format_utc(value: datetime) -> str:
    """Format a UTC datetime as ISO 8601 with a 'Z' suffix, keeping only the precision it has.

    "2026-12-12T05:00:00Z", "2026-12-07T06:52:31.003Z". Deterministic per value, so re-serialising the
    same message always yields the same text (the store relies on that to detect changed messages).
    """
    micro = value.microsecond
    timespec = "seconds" if micro == 0 else "milliseconds" if micro % 1000 == 0 else "microseconds"
    return value.astimezone(UTC).isoformat(timespec=timespec).replace("+00:00", "Z")


# Fields only the ACER export fills. The Atom parser leaves them None, and the Atom store has no columns
# for them, so adding them did not change data/history/gassco_umm_messages.csv.
ACER_ONLY_FIELDS: tuple[str, ...] = ("remarks", "direction", "asset_eic")


class UmmMessage(BaseModel):
    """One published version of a gas REMIT Urgent Market Message (UMM).

    Identity: `message_id` is unique per version; `thread_id` groups the versions of one message;
    `incident_id` groups a thread with its follow-up threads ("2026-170" and "2026-170-B").
    Threads are not merged into incidents here; that is transform work.

    `interval_index` (0-based) tells apart records that share a message_id, so the key of a record is
    (message_id, interval_index). The Atom feed has only been seen with one interval per message, so
    the Gassco parser always writes 0 and raises if it meets a second capacity block. The ACER export
    lists some messageIds on several rows. In the Gassco export of 2026-12-06 these rows are almost all
    the same message listed once per event status (e.g. "Active" and "Dismissed"), not separate
    intervals. pipeline/sources/acer.py documents the ordering rule and the counts.

    Field names are ours; the comment on each gives the REMIT element it comes from (Gas schema V2),
    or the ACER export column for the fields only that export has.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: Literal["gassco_atom", "acer_export"]
    message_id: str  # <messageId>
    thread_id: str  # derived from message_id
    incident_id: str  # derived from message_id
    version: int  # derived from message_id (the 3-digit suffix)
    interval_index: int = 0
    published_at_utc: datetime  # <publicationDateTime>, specific to this version
    event_status: str  # <event><eventStatus>, e.g. "Active", "Dismissed" (both seen)
    unavailability_type: str  # <unavailabilityType>: "Planned" / "Unplanned"
    event_type: str  # <event><eventType>
    event_start_utc: datetime  # <event><eventStart>
    event_stop_utc: datetime  # <event><eventStop>
    asset_name: str  # <affectedAsset><name> (common schema)
    unit: str  # <capacity><unitMeasure>, e.g. "mcm/d"; values below are in this unit, unconverted
    unavailable_capacity: float  # <capacity><unavailableCapacity>, sign as published
    available_capacity: float  # <capacity><availableCapacity>
    technical_capacity: float  # <capacity><technicalCapacity>
    reason: str | None = None  # <unavailabilityReason>
    balancing_zones: list[str]  # every <balancingZone> (EIC codes), in published order
    market_participant_eic: str | None = None  # <marketParticipant><eic> (common schema)
    details_url: str | None = None  # Atom entry link (umm.gassco.no/details?id=...); not in ACER data
    # ACER_ONLY_FIELDS: keep these three last (see the module docstring).
    remarks: str | None = None  # ACER column "Remarks", free text, e.g. "Uncertain duration"
    direction: str | None = None  # ACER column "Direction" (empty in every row of the 2026-12-06 export)
    asset_eic: str | None = None  # ACER column "Affected Asset or Unit EIC code" (empty in every row too)

    @field_validator("published_at_utc", "event_start_utc", "event_stop_utc", mode="after")
    @classmethod
    def _require_offset_and_convert_to_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamp has no UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def _ids_match_message_id(self) -> UmmMessage:
        # Catches a loader that fills thread/incident/version from a different column than messageId.
        expected = split_message_id(self.message_id)
        actual = (self.thread_id, self.incident_id, self.version)
        if actual != expected:
            raise ValueError(f"{self.message_id}: ids {actual} do not match messageId {expected}")
        return self

    @model_validator(mode="after")
    def _atom_has_no_acer_fields(self) -> UmmMessage:
        # The Atom store has no columns for these, so a value here would be dropped when stored.
        if self.source == "gassco_atom":
            filled = [name for name in ACER_ONLY_FIELDS if getattr(self, name) is not None]
            if filled:
                raise ValueError(f"{self.message_id}: ACER-only field(s) set on an Atom message: {filled}")
        return self

    @classmethod
    def csv_columns(cls, *, acer_extras: bool = False) -> list[str]:
        """Column order of a CSV file: the field order above.

        Default: the Atom store (data/history/gassco_umm_messages.csv), without ACER_ONLY_FIELDS.
        acer_extras=True: the ACER history file, the same columns plus ACER_ONLY_FIELDS at the end.
        """
        return [name for name in cls.model_fields if acer_extras or name not in ACER_ONLY_FIELDS]

    def to_csv_row(self, columns: list[str] | None = None) -> dict[str, str]:
        """Serialise for a CSV file: timestamps as UTC ISO 8601, zones joined with ';', None as ''.

        `columns` defaults to the Atom store's. Raises if a field left out of `columns` holds a value,
        so no value is ever dropped without notice.
        """
        columns = columns if columns is not None else self.csv_columns()
        dropped = [
            name for name in type(self).model_fields
            if name not in columns and getattr(self, name) is not None
        ]
        if dropped:
            raise ValueError(f"{self.message_id}: columns {columns} would drop the values of {dropped}")
        row: dict[str, str] = {}
        for name in columns:
            value = getattr(self, name)
            if value is None:
                row[name] = ""
            elif isinstance(value, datetime):
                row[name] = format_utc(value)
            elif isinstance(value, list):
                row[name] = ";".join(value)
            else:
                row[name] = str(value)  # floats: repr round-trips ("-5.0", "23.6"), no rounding
        return row
