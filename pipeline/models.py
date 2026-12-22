"""Pydantic models for pipeline records and for the public JSON contracts.

`UmmMessage` is an internal record, not a public JSON contract: it is what the committed outage store
(`data/history/gassco_umm_messages.csv`) holds, one row per published UMM version.

The public contracts (`data/public/*.json`, docs/architecture.md) are at the end of this module:
`OutagesFile` / `Outage` for outages.json, `StorageFile` / `StoragePoint` / `CountryStorage` for
storage.json, `FlowsFile` / `LandingPointFlow` / `FlowDay` for flows.json, `NominationsFile` / `ExitNomination`
for nominations.json, `PricesFile` / `PricePoint` for prices.json, `EventStudyFile` (and its parts) for
event_study.json, `SimulatorParamsFile` (and its parts) for simulator_params.json, `PriceOutlookFile` (and its parts)
for price_outlook.json, `NetworkFile` / `NetworkFeature`
/ `NetworkFeatureProperties` for network.geojson and `MetaFile` / `DatasetMeta` for meta.json. Their
timestamps are UTC and written as
ISO 8601 with a "Z" (`UtcDatetime`); gas days are dates ("2026-12-06"). Changing one of them means
changing the docs/architecture.md table, the tests and the frontend types together (CLAUDE.md).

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
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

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

    @classmethod
    def from_csv_row(cls, row: Mapping[str, str]) -> UmmMessage:
        """Read one row written by to_csv_row back into a message (the transform reads both stores so).

        The inverse of to_csv_row: balancing zones are split on ';', and '' becomes None for the fields
        that default to None (to_csv_row writes None as ''). Everything else goes through the model's own
        validation, so a timestamp without an offset, a malformed messageId or an unknown column raises
        instead of being read as something it is not.
        """
        data: dict[str, object] = {}
        for name, value in row.items():
            field = cls.model_fields.get(name)
            if name == "balancing_zones":
                data[name] = [zone for zone in value.split(";") if zone]
            elif value == "" and field is not None and not field.is_required() and field.default is None:
                data[name] = None
            else:
                data[name] = value
        return cls.model_validate(data)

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


# ---------------------------------------------------------------------------------------------------
# Public JSON contracts (data/public/*.json; docs/architecture.md, "JSON contracts")
# ---------------------------------------------------------------------------------------------------


def _require_utc(value: datetime) -> datetime:
    # A naive timestamp would have to be guessed as CET or CEST, shifting events by an hour: refuse it.
    if value.tzinfo is None:
        raise ValueError("timestamp has no UTC offset")
    return value.astimezone(UTC)


# Every timestamp in the public JSON: offset required, stored in UTC, written as ISO 8601 with "Z"
# (format_utc, e.g. "2026-12-12T05:00:00Z").
UtcDatetime = Annotated[
    datetime,
    AfterValidator(_require_utc),
    PlainSerializer(format_utc, return_type=str, when_used="json"),
]


class Outage(BaseModel):
    """One record of outages.json: one UMM thread, as of its latest published version.

    Built by pipeline/transform/outages.py, whose rules say where each field comes from: `published_at`
    is the thread's first version (when the market heard of it), everything else the latest version.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str  # UMM thread id, e.g. "2026-170-B"
    # Slug of asset_name ("Aasta Hansteen" -> "aasta-hansteen"): stable per published spelling, kept for analysis
    # and as a key; it is NOT the map id (two spellings of one asset get two slugs).
    asset_id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    # The network.geojson feature id of the affected asset, from pipeline/config/asset_aliases.csv
    # (umm_asset_name -> topology_id): "Gina Krog Import" -> "gina-krog-gassimport", every Hammerfest spelling ->
    # "hammerfest-lng". This, not asset_id, is what the site joins on.
    topology_id: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    asset_name: str  # as published, no spelling fixes
    type: Literal["planned", "unplanned"]
    start: UtcDatetime  # event start of the latest version
    end: UtcDatetime  # event stop of the latest version
    # Unavailable capacity of the latest version in mcm/d, after the sign check. Always above zero:
    # threads whose latest version is a capacity increase, an unexplained negative or 0 mcm/d are not
    # outages (pipeline/transform/outages.py, rule 6).
    volume_mcmd: float = Field(gt=0, allow_inf_nan=False)
    published_at: UtcDatetime  # publication time of the thread's earliest version
    updated_at: UtcDatetime  # publication time of its latest version
    status: Literal["Active", "Dismissed", "Inactive"]  # REMIT event status, as published
    incident_id: str  # follow-up threads ("2026-170", "2026-170-B") share it

    @model_validator(mode="after")
    def _updated_not_before_published(self) -> Outage:
        if self.updated_at < self.published_at:
            raise ValueError(f"{self.id}: updated_at {self.updated_at} is before published_at {self.published_at}")
        return self


class OutagesFile(BaseModel):
    """data/public/outages.json."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime  # when the pipeline wrote this content
    as_of: UtcDatetime  # latest publication time in the source data (newest UMM seen)
    records: list[Outage]


class DatasetMeta(BaseModel):
    """One dataset's entry in meta.json; the site shows name, as_of and source on every panel."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    as_of: UtcDatetime
    source_url: str
    history_source_url: str | None = None  # where the history comes from, if not the live source
    # Attribution the source requires to be shown with the data (GIE: "Data: GIE (Gas Infrastructure
    # Europe) AGSI+"). Left out of the file when there is none.
    credit: str | None = None


class MetaFile(BaseModel):
    """data/public/meta.json: one entry per dataset shown on the site, keyed by dataset id ("outages").

    Two different times, because "the pipeline ran" and "the data is new" are different questions:
    `checked_at` says the scheduled pipeline is alive, each dataset's `as_of` says how new its data is. A
    source that publishes nothing new for a day leaves `as_of` where it was while `checked_at` moves on.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime  # last time any dataset entry was written
    # Last daily-job run in which at least one dataset succeeded, even if no data changed (run.py,
    # run_daily). The hourly job leaves it as it is. Absent until the first such run.
    checked_at: UtcDatetime | None = None
    # Last hourly run in which the outage step succeeded (the Gassco UMM feed was read and outages.json is
    # current), whole seconds. Written on every such run that commits anything anyway, and otherwise only once
    # it is OUTAGES_CHECK_REFRESH (6 h, less a 10-minute slack) old, so a quiet hour does not commit (run.py,
    # run_hourly; publish.mark_outages_checked). The daily job leaves it as it is. Absent until the first such run.
    outages_checked_at: UtcDatetime | None = None
    datasets: dict[str, DatasetMeta]


# A gas day, written as its start date ("2026-12-06"). It runs 06:00-06:00 CET/CEST from that date.
# (An alias, so the fields below can be called `date` without shadowing the type.)
GasDay = date
TradingDay = date  # an exchange trading day ("2026-12-08"), for prices.json
StorageStatus = Literal["E", "C", "N"]  # GIE AGSI+: estimated, confirmed, no data


class StoragePoint(BaseModel):
    """One gas day of the EU storage series in storage.json. Values as GIE AGSI+ publishes them.

    The three band fields come from pipeline/transform/storage.py: EU % full on the same day in the 5
    previous calendar years. They are all null when one of those years has no value for that day.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: GasDay
    eu_twh: float = Field(ge=0, allow_inf_nan=False)  # gasInStorage, TWh
    eu_pct: float = Field(ge=0, le=110, allow_inf_nan=False)  # full, % of working gas volume
    avg5y_pct: float | None = Field(allow_inf_nan=False)  # mean, rounded to 2 decimals like `full`
    min5y_pct: float | None = Field(allow_inf_nan=False)
    max5y_pct: float | None = Field(allow_inf_nan=False)
    status: StorageStatus  # E rows are still revised by GIE; the site can mark them

    @model_validator(mode="after")
    def _band_complete_and_ordered(self) -> StoragePoint:
        band = (self.min5y_pct, self.avg5y_pct, self.max5y_pct)
        if any(v is None for v in band):
            if any(v is not None for v in band):
                raise ValueError(f"{self.date}: band values must be all set or all null, got {band}")
        elif not self.min5y_pct <= self.avg5y_pct <= self.max5y_pct:  # type: ignore[operator]
            raise ValueError(f"{self.date}: band is not min <= avg <= max: {band}")
        return self


class CountryStorage(BaseModel):
    """One EU member state's latest gas day with data (storage.json `by_country`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    country: str = Field(pattern=r"^[A-Z]{2}$")  # ISO 3166-1 alpha-2, AGSI+ `code`
    name: str  # as AGSI+ names it, e.g. "Germany"
    date: GasDay  # can differ between countries
    twh: float = Field(ge=0, allow_inf_nan=False)  # gasInStorage, TWh
    pct: float = Field(ge=0, le=110, allow_inf_nan=False)  # full, %
    status: StorageStatus


class StorageFile(BaseModel):
    """data/public/storage.json. GIE requires the credit "GIE AGSI+" wherever this data appears."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime  # when the pipeline wrote this content
    as_of: UtcDatetime  # end of the latest gas day in the series (06:00 CET/CEST the next day), in UTC
    source: Literal["GIE AGSI+"]
    series: list[StoragePoint]  # consecutive gas days, oldest first
    by_country: list[CountryStorage]  # sorted by country code

    @model_validator(mode="after")
    def _series_consecutive(self) -> StorageFile:
        days = [point.date for point in self.series]
        gaps = [(a, b) for a, b in zip(days, days[1:], strict=False) if (b - a).days != 1]
        if gaps:
            raise ValueError(f"series is not consecutive gas days, oldest first: first gap {gaps[0]}")
        return self


# ---------------------------------------------------------------------------------------------------
# flows.json: Norwegian pipeline exports per landing point (pipeline/transform/flows.py)
# ---------------------------------------------------------------------------------------------------

FlowStatus = Literal["Confirmed", "Provisional"]  # ENTSOG flowStatus; Provisional values may be revised
# Stable landing point id, e.g. "st-fergus"; the same ids are used in pipeline/config/points.yaml.
LandingPointId = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
FlowMcmd = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Conversion(BaseModel):
    """How ENTSOG's kWh/d became mcm/d: mcm/d = kWh/d / kwh_per_m3 / 1,000,000 (pipeline/config/points.yaml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kwh_per_m3: float = Field(gt=0, allow_inf_nan=False)
    reference: str  # reference conditions of the m3 and of the energy, in words
    source_url: str


class LandingPointFlow(BaseModel):
    """One landing point on the latest gas day (flows.json `points`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    landing_point_id: LandingPointId
    name: str
    country: str = Field(pattern=r"^[A-Z]{2}$")  # ISO 3166-1 alpha-2 of the receiving country (GB, not UK)
    # Null only for a point outside the Norway total with no value on the latest gas day (the latest gas day
    # is chosen so that every point in the total has one).
    flow_mcmd: FlowMcmd | None
    status: FlowStatus | None  # Confirmed only if every series value behind the flow is Confirmed
    in_norway_total: bool
    note: str | None = None  # e.g. St. Fergus: includes UK-sector gas

    @model_validator(mode="after")
    def _status_with_flow(self) -> LandingPointFlow:
        if (self.flow_mcmd is None) != (self.status is None):
            raise ValueError(f"{self.landing_point_id}: flow_mcmd and status must be both set or both null")
        return self


class FlowDay(BaseModel):
    """One gas day of flows.json `history`: every landing point's flow, null where it has no value."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    gas_day: GasDay
    norway_total_mcmd: FlowMcmd | None  # null when a point in the total has no value that day
    points: dict[LandingPointId, FlowMcmd | None]


class FlowsFile(BaseModel):
    """data/public/flows.json: daily Norwegian pipeline exports per landing point, in mcm/d, from ENTSOG."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime  # when the pipeline wrote this content
    as_of: UtcDatetime  # end of latest_gas_day (06:00 CET/CEST the next day), in UTC
    source: Literal["ENTSOG Transparency Platform"]
    unit: Literal["mcm/d"]
    conversion: Conversion
    latest_gas_day: GasDay  # newest gas day on which every point in the Norway total has a value
    norway_total_mcmd: FlowMcmd  # sum of the points with in_norway_total on latest_gas_day
    points: list[LandingPointFlow]  # in the order of pipeline/config/points.yaml
    history: list[FlowDay]  # consecutive gas days, oldest first, ending with latest_gas_day

    @model_validator(mode="after")
    def _history_matches_latest(self) -> FlowsFile:
        days = [day.gas_day for day in self.history]
        gaps = [(a, b) for a, b in zip(days, days[1:], strict=False) if (b - a).days != 1]
        if gaps:
            raise ValueError(f"history is not consecutive gas days, oldest first: first gap {gaps[0]}")
        if not self.history or days[-1] != self.latest_gas_day:
            raise ValueError(f"history must end with latest_gas_day {self.latest_gas_day}")
        last = self.history[-1]
        if last.norway_total_mcmd != self.norway_total_mcmd:
            raise ValueError(f"norway_total_mcmd {self.norway_total_mcmd} differs from the history's last day "
                             f"{last.norway_total_mcmd}")
        ids = [point.landing_point_id for point in self.points]
        if len(set(ids)) != len(ids):
            raise ValueError(f"landing point ids repeat: {ids}")
        for day in self.history:
            if set(day.points) != set(ids):
                raise ValueError(f"{day.gas_day}: history points {sorted(day.points)} differ from points {sorted(ids)}")
        latest_flows = {point.landing_point_id: point.flow_mcmd for point in self.points}
        if latest_flows != last.points:
            raise ValueError("points' flow_mcmd differ from the last history day")
        return self


# ---------------------------------------------------------------------------------------------------
# nominations.json: Gassco's same-day exit nominations (pipeline/sources/gassco_nominations.py)
# ---------------------------------------------------------------------------------------------------

# landing_point: one of points.yaml's landing points. segal: "Fields Delivering into SEGAL" (Gjøa Gas Pipe, Knarr
# Gas Pipeline and Tampen Link into the UK SEGAL system). other: "Other Exit Nominations" (field injection points and
# Norwegian exit points). Both descriptions: Gassco, "Principles for publication on umm.gassco.no", section 2.
NominationKind = Literal["landing_point", "segal", "other"]
# Gassco's "Sum Exit Nominations NCS" is the sum of the other nine entries, each published rounded; their sum may
# differ from it by rounding only. A larger gap means the feed's entries changed meaning: fail.
NCS_SUM_TOLERANCE_MCMD = 1.0


class ExitNomination(BaseModel):
    """One exit of nominations.json: Gassco's aggregated nomination for the gas day, as published."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: LandingPointId  # points.yaml landing-point id ("dornum"), or "segal" / "other"
    kind: NominationKind
    name: str  # our name: points.yaml's for landing points
    gassco_name: str  # the feed's entry title, as published, e.g. "Exit Nomination Dornum (MSm3)"
    country: str | None = Field(pattern=r"^[A-Z]{2}$")  # landing points only (points.yaml)
    nomination_mcmd: FlowMcmd  # as published (MSm3 per gas day = mcm/d), no rounding
    in_norway_total: bool  # the six points of flows.json's norway_total_mcmd (points.yaml in_norway_total)
    note: str | None = None

    @model_validator(mode="after")
    def _fields_match_kind(self) -> ExitNomination:
        if (self.country is not None) != (self.kind == "landing_point"):
            raise ValueError(f"{self.id}: country is set for landing points and only for them")
        if self.in_norway_total and self.kind != "landing_point":
            raise ValueError(f"{self.id}: only landing points can be in the Norway total")
        if self.kind != "landing_point" and self.id != self.kind:
            raise ValueError(f"{self.id}: a {self.kind} row has the id {self.kind!r}")
        return self


class NominationsFile(BaseModel):
    """data/public/nominations.json: Gassco's exit nominations for the gas day in progress, in mcm/d.

    Two totals, on purpose:
    - `ncs_total_mcmd` is Gassco's "Sum Exit Nominations NCS" as published: every exit from the Norwegian
      continental shelf system, the six landing points plus St Fergus (Vesterled), SEGAL and "other".
    - `norway_total_mcmd` is our sum of the exits with in_norway_total: the same six landing points (Dornum,
      Emden, Zeebrugge, Dunkerque, Easington, Nybro) as flows.json's norway_total_mcmd, so the two compare
      like for like (nominated today vs measured on ENTSOG's latest gas day).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime  # when the pipeline wrote this content
    as_of: UtcDatetime  # = updated_at (every data file has an as_of; meta.json takes it from here)
    source: Literal["Gassco"]
    unit: Literal["mcm/d"]
    gas_day: GasDay  # the gas day in progress at updated_at (06:00-06:00 CET/CEST)
    # The feed's <updated> in the run that first saw these values. A later run that sees the same gas day and the
    # same values writes nothing, so this stays put while the values do (it is "as of", not "checked at").
    updated_at: UtcDatetime
    exits: list[ExitNomination]  # in the feed's order
    ncs_total_mcmd: FlowMcmd  # Gassco's "Sum Exit Nominations NCS", as published
    norway_total_mcmd: FlowMcmd  # our sum of the in_norway_total exits, rounded to 0.01

    @model_validator(mode="after")
    def _totals_consistent(self) -> NominationsFile:
        if self.as_of != self.updated_at:
            raise ValueError(f"as_of {self.as_of} differs from updated_at {self.updated_at}")
        ids = [e.id for e in self.exits]
        if len(set(ids)) != len(ids):
            raise ValueError(f"exit ids repeat: {ids}")
        six = round(sum(e.nomination_mcmd for e in self.exits if e.in_norway_total), 2)
        if self.norway_total_mcmd != six:
            raise ValueError(f"norway_total_mcmd {self.norway_total_mcmd} is not the sum of the in_norway_total "
                             f"exits ({six})")
        parts = sum(e.nomination_mcmd for e in self.exits)
        if abs(parts - self.ncs_total_mcmd) > NCS_SUM_TOLERANCE_MCMD:
            raise ValueError(f"the exits add up to {parts:.2f} mcm/d, but Gassco's NCS sum is {self.ncs_total_mcmd}: "
                             f"more than rounding ({NCS_SUM_TOLERANCE_MCMD} mcm/d) apart")
        return self


# ---------------------------------------------------------------------------------------------------
# prices.json: TTF front-month daily closes (pipeline/sources/prices.py)
# ---------------------------------------------------------------------------------------------------


class PricePoint(BaseModel):
    """One trading day of prices.json."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: TradingDay  # Yahoo's row date; US trading calendar, so US holidays have no row
    close: float = Field(gt=0, allow_inf_nan=False)  # EUR/MWh, as Yahoo publishes it (3 decimals)
    # True on the first row after a front-month expiry (ICE Endex: trading ceases two business days before the
    # delivery month), so this row's change from the previous row compares two different contracts.
    is_roll_day: bool


class PricesFile(BaseModel):
    """data/public/prices.json: TTF front-month end-of-day closes, EUR/MWh, from Yahoo Finance (unofficial)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime  # when the pipeline wrote this content
    # The last row's trading day as a UTC midnight timestamp ("2026-12-08T00:00:00Z"): the date of the newest close.
    # No exchange closing time is assumed, because Yahoo states none for this series.
    as_of: UtcDatetime
    source: Literal["Yahoo Finance TTF=F"]
    label: str  # how the site credits it: "TTF front-month, ICE Endex, via Yahoo Finance (TTF=F), end-of-day, unofficial"
    unit: Literal["EUR/MWh"]
    series: list[PricePoint]  # trading days, oldest first, no duplicates

    @model_validator(mode="after")
    def _series_sorted(self) -> PricesFile:
        days = [p.date for p in self.series]
        if not days:
            raise ValueError("series is empty")
        if any(b <= a for a, b in zip(days, days[1:], strict=False)):
            raise ValueError("series is not strictly increasing by date")
        expected = datetime.combine(days[-1], datetime.min.time(), tzinfo=UTC)
        if self.as_of != expected:
            raise ValueError(f"as_of {self.as_of} is not the last trading day at 00:00 UTC ({expected})")
        return self


# ---------------------------------------------------------------------------------------------------
# event_study.json: Phase 3's estimates (pipeline/analysis/event_study.py; docs/analysis.md, frozen specification)
# ---------------------------------------------------------------------------------------------------

Finite = Annotated[float, Field(allow_inf_nan=False)]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
EstimateId = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
# beta and gamma are % of the TTF front-month price per 10 mcm/d of lost capacity (gamma: also per pp of storage
# gap); the duration row's are per 10 mcm of expected lost gas.
EstimateUnits = Literal["pct_per_10_mcmd", "pct_per_10_mcm"]
EVENT_TIME_DAYS = tuple(range(-5, 11))


class Coefficient(BaseModel):
    """One coefficient: the estimate, its standard error, the 95% interval (t distribution) and the two-sided p."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    estimate: Finite
    se: NonNegative
    ci_low: Finite
    ci_high: Finite
    p: float = Field(ge=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def _interval_holds_estimate(self) -> Coefficient:
        if not self.ci_low <= self.estimate <= self.ci_high:
            raise ValueError(f"interval [{self.ci_low}, {self.ci_high}] does not contain the estimate {self.estimate}")
        return self


class DroppedEvents(BaseModel):
    """Events of a run's sample left out of its regression, by reason."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    roll: int = Field(ge=0)  # the return window contains a front-month roll day
    controls: int = Field(ge=0)  # no Brent or EUA return for the window (complete cases)
    other: int = Field(ge=0)  # no storage gap, or the run's regressor is missing (e.g. no expected duration)


class Estimate(BaseModel):
    """One regression: the main specification, a robustness row, the placebo or a post-hoc check."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: EstimateId
    label: str
    h: Literal[1, 3, 5]  # return window in trading days
    n: int = Field(ge=1)  # events in the regression
    beta: Coefficient  # Lost (per 10 mcm/d)
    gamma: Coefficient  # Lost x StorageGap
    r2: float = Field(ge=0, le=1, allow_inf_nan=False)
    se_type: Literal["HC3", "cluster"]
    n_clusters: int | None = Field(default=None, ge=1)  # only for clustered standard errors
    dropped: DroppedEvents
    max_leverage: float = Field(ge=0, le=1, allow_inf_nan=False)  # 1: an event its dummies fit exactly
    units: EstimateUnits
    note: str | None = None
    significant: bool  # beta's 95% interval excludes 0

    @model_validator(mode="after")
    def _consistent(self) -> Estimate:
        if (self.se_type == "cluster") != (self.n_clusters is not None):
            raise ValueError("n_clusters is given exactly when se_type is cluster")
        if self.significant != (self.beta.ci_low > 0 or self.beta.ci_high < 0):
            raise ValueError("significant must say whether beta's 95% interval excludes 0")
        return self


class CountStep(BaseModel):
    """One line of the sample's funnel: UMM threads -> events -> each exclusion -> main sample."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    step: str
    n: int = Field(ge=0)


class EventStudySample(BaseModel):
    """The main sample and the rules that made it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    first_day0: TradingDay
    last_day0: TradingDay
    n_events: int = Field(ge=1)
    threshold_mcmd: float = Field(gt=0)  # first-message volume at least this
    overlap_window_days: int = Field(ge=1)  # trading days; the first event of a window is kept
    cutoff: str  # "17:05 Europe/Amsterdam": published at or after it -> counts from the next trading day
    counts: list[CountStep]


class Calculator(BaseModel):
    """What the site's slider panel needs: the fitted move alpha + beta L + gamma L G (controls at their means) and
    its 95% band, from the covariance of (alpha, beta, gamma) of the main specification (HC3)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    alpha: Finite
    beta: Finite
    gamma: Finite
    cov: list[list[Finite]]  # 3 x 3, order (alpha, beta, gamma)
    df_resid: float = Field(gt=0)
    t_critical: float = Field(gt=0)  # t(0.975, df_resid)
    lost_unit_mcmd: float = Field(gt=0)  # L = outage in mcm/d / lost_unit_mcmd
    lost_range_mcmd: tuple[Finite, Finite]  # observed first-message volumes in the regression
    gap_range_pp: tuple[Finite, Finite]  # observed storage gaps in the regression
    median_lost_mcmd: Finite
    today_gap_pp: Finite  # EU storage vs its 5-year average on the latest gas day in gie_eu_daily.csv
    today_gap_day: GasDay

    @model_validator(mode="after")
    def _shapes(self) -> Calculator:
        if len(self.cov) != 3 or any(len(row) != 3 for row in self.cov):
            raise ValueError("cov must be 3 x 3")
        if any(abs(self.cov[i][j] - self.cov[j][i]) > 1e-9 * max(1.0, abs(self.cov[i][j])) for i in range(3) for j in range(3)):
            raise ValueError("cov must be symmetric")
        if any(self.cov[i][i] < 0 for i in range(3)):
            raise ValueError("cov's diagonal must be >= 0")
        for name in ("lost_range_mcmd", "gap_range_pp"):
            low, high = getattr(self, name)
            if low > high:
                raise ValueError(f"{name} is not (low, high)")
        return self


class CurvePoint(BaseModel):
    """One relative trading day of an event-time curve: mean cumulative move (%) since the close of day -1."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    day: int
    mean: Finite
    lower: Finite  # 95% bootstrap band
    upper: Finite
    n: int = Field(ge=0)  # events with a return that day


class EventTimeCurve(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: Literal["main", "placebo"]
    label: str
    n_events: int = Field(ge=1)
    points: list[CurvePoint]

    @model_validator(mode="after")
    def _days(self) -> EventTimeCurve:
        if tuple(p.day for p in self.points) != EVENT_TIME_DAYS:
            raise ValueError("points must run from day -5 to day +10")
        anchor = self.points[EVENT_TIME_DAYS.index(-1)]
        if not (anchor.mean == anchor.lower == anchor.upper == 0):
            raise ValueError("day -1 is the reference: 0 by construction")
        if any(p.lower > p.upper for p in self.points):
            raise ValueError("a band's lower edge is above its upper edge")
        return self


class PermutationResult(BaseModel):
    """Placebo 2: the real beta among betas estimated with day 0s drawn at random."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    n_draws: int = Field(ge=1)
    beta_real: Finite
    p_two_sided: float = Field(ge=0, le=1)
    percentile: float = Field(ge=0, le=100)  # share of draws below the real beta, %
    draws_low: Finite  # 2.5th and 97.5th percentile of the draws
    draws_high: Finite
    n_days_pool: int = Field(ge=1)
    mean_n: float = Field(gt=0)


class PowerResult(BaseModel):
    """The smallest beta the design could detect with 80% power in a two-sided 5% test."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mde_pct_per_10_mcmd: float = Field(gt=0)  # 2.80 x SE(beta) of the main model
    mde_analytic: float = Field(gt=0)  # 2.80 x sigma_daily / (sd(Lost) sqrt(n)): rough cross-check
    sigma_daily_pct: float = Field(gt=0)
    sd_lost: float = Field(gt=0)  # units of 10 mcm/d
    n: int = Field(ge=1)


class StudyEvent(BaseModel):
    """One event of the main sample as the site shows it beside the model (Phase 4.6): display data, not an estimate.

    Every number comes from events.csv and prices.json through the code the regression uses: the move is the main
    specification's h = 1 return (pipeline/analysis/market.window_return), from the close of day -1 to the close of
    day 0, the first close after the news. A window that crosses a contract roll has no clean move (null), as in the
    regression.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str = Field(min_length=1)
    asset_name: str = Field(min_length=1)  # as the UMM names it ("Kaarstoe")
    topology_id: str | None  # pipeline/config/topology.csv id; the site shows that asset's name
    day0: TradingDay
    first_volume_mcmd: float = Field(gt=0, allow_inf_nan=False)
    expected_duration_days: NonNegative | None  # event_stop - event_start of the first message; null when unknown
    storage_gap_pp: Finite | None  # the regression's StorageGap: EU % full minus its 5-year average, gas day before day 0
    move_pct: Finite | None  # 100 x ln(close day 0 / close day -1)
    move_eur_mwh: Finite | None  # close day 0 - close day -1, EUR/MWh
    in_regression: bool  # used by the main h = 1 regression (not dropped for a roll or missing controls)

    @model_validator(mode="after")
    def _move(self) -> StudyEvent:
        if (self.move_pct is None) != (self.move_eur_mwh is None):
            raise ValueError(f"{self.event_id}: move_pct and move_eur_mwh are both set or both null")
        if self.move_pct is not None and self.move_eur_mwh is not None and self.move_pct * self.move_eur_mwh < 0:
            raise ValueError(f"{self.event_id}: the % and EUR/MWh moves have opposite signs")
        if self.in_regression and self.move_pct is None:
            raise ValueError(f"{self.event_id}: an event in the regression has a move")
        return self


class EventStudyFile(BaseModel):
    """data/public/event_study.json: the event study's estimates, written by `--job event_study` (run by hand).

    "As of" is the newest TTF close the estimation could use. Every number is historical ("on average, over the
    sample"), never a forecast; the site greys out inputs outside lost_range_mcmd and gap_range_pp.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime
    as_of: UtcDatetime
    frozen_on: date  # the day the specification was frozen, before any estimate (docs/analysis.md)
    frozen_commit: str = Field(pattern=r"^[0-9a-f]{40}$")  # the commit that froze it
    # The frozen main specification in a few plain lines (the full text: docs/analysis.md at frozen_commit).
    spec: list[str] = Field(min_length=3, max_length=8)
    # What the result does and does not show (3-5 plain lines with their numbers), then the main weaknesses (Phase
    # 4a): at most 8 lines, for the methods page.
    findings: list[str] = Field(min_length=3, max_length=8)
    sample: EventStudySample
    main: Estimate
    horizons: list[Estimate]  # h = 1, 3, 5 under the main rules; the first is `main`
    calculator: Calculator
    event_time: list[EventTimeCurve]  # main, then placebo
    robustness: list[Estimate]
    placebo: Estimate
    permutation: PermutationResult
    power: PowerResult
    post_hoc: list[Estimate]  # checks found after estimation (docs/analysis.md, "Deviations"); not the result
    # Every main-sample event, by day 0 (Phase 4.6): what the price actually did, shown beside the model's range.
    events: list[StudyEvent]

    @model_validator(mode="after")
    def _consistent(self) -> EventStudyFile:
        if len(self.events) != self.sample.n_events:
            raise ValueError("events must list every main-sample event")
        if len({e.event_id for e in self.events}) != len(self.events):
            raise ValueError("event ids repeat")
        if [e.day0 for e in self.events] != sorted(e.day0 for e in self.events):
            raise ValueError("events are sorted by day 0")
        if sum(e.in_regression for e in self.events) != self.main.n:
            raise ValueError("in_regression must mark exactly the main regression's events")
        if [e.h for e in self.horizons] != [1, 3, 5] or self.horizons[0] != self.main:
            raise ValueError("horizons must be h = 1, 3, 5 with the main estimate first")
        if self.main.h != 1 or self.main.units != "pct_per_10_mcmd":
            raise ValueError("the main estimate is h = 1, per 10 mcm/d")
        c = self.calculator
        if (c.beta, c.gamma) != (self.main.beta.estimate, self.main.gamma.estimate):
            raise ValueError("the calculator's beta and gamma must be the main estimate's")
        if [curve.id for curve in self.event_time] != ["main", "placebo"]:
            raise ValueError("event_time must hold the main curve, then the placebo")
        ids = [e.id for e in (*self.horizons, *self.robustness, self.placebo, *self.post_hoc)]
        if len(set(ids) - {self.main.id}) != len(ids) - 1:
            raise ValueError("estimate ids must be unique")
        if self.sample.first_day0 > self.sample.last_day0:
            raise ValueError("first_day0 is after last_day0")
        for line in (*self.spec, *self.findings):
            if not line.strip():
                raise ValueError("spec and findings lines must not be empty")
            # The site never forecasts: a historical average is not what the price "will" do.
            if re.search(r"\bwill\b", line, flags=re.IGNORECASE):
                raise ValueError(f"no forecast language ('will') in event_study.json: {line!r}")
        return self


# ---------------------------------------------------------------------------------------------------
# simulator_params.json: the shock simulator's inputs (pipeline/analysis/simulator_params.py, Phase 4b)
# ---------------------------------------------------------------------------------------------------

SimId = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
# A capacities.csv row: the topology id, or "<pipeline id>:<from>><to>" for one section of a pipeline.
CapacityId = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*(:[a-z0-9-]+>[a-z0-9-]+)?$")]
# A graph edge: a pipeline section (its capacity id), "inlet:<from>><to>" (a field's tie-in, a group member, a plant's
# processing row without a pipeline) or "link:<from>><to>" (Draupner S to Draupner E).
SimEdgeId = Annotated[str, Field(pattern=r"^([a-z0-9]+(-[a-z0-9]+)*|inlet|link):[a-z0-9-]+>[a-z0-9-]+$")]
SimKind = Literal["field", "plant", "group", "hub", "pipeline", "landing_point"]
# junction: a point where lines meet that is not a topology node (pipeline/config/sim_junctions.csv).
SimNodeKind = Literal["field", "plant", "group", "hub", "landing_point", "junction"]
SimEdgeKind = Literal["pipeline", "inlet", "link"]
AssumptionId = Annotated[str, Field(pattern=r"^A-[a-z0-9]+(-[a-z0-9]+)*$")]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Capacity = Annotated[float, Field(gt=0, allow_inf_nan=False)]


def _no_will(text: str, where: str) -> None:
    """The site never forecasts (Phase 4 brief): a simulation shows what follows from the inputs, not what "will" be."""
    if re.search(r"\bwill\b", text, flags=re.IGNORECASE):
        raise ValueError(f"no forecast language ('will') in {where}: {text!r}")


class CapacityRecord(BaseModel):
    """One row of pipeline/config/capacities.csv, empty cells as null. A null capacity is unknown: not modelled."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: CapacityId
    topology_id: SimId
    kind: SimKind
    segment_from: SimId | None  # pipelines in the graph: the section's two ends
    segment_to: SimId | None
    capacity_mcmd: Capacity | None
    basis: str | None  # "Gassco 2024 capacity table", "UMM technical capacity, max reported", ...
    source: str | None
    source_url: str | None
    page_line: str | None  # where in the source: the table row, or the UMM message id
    as_of: str | None  # "2024-12" (Gassco's table) or the UMM's publication day
    note: str | None

    @model_validator(mode="after")
    def _sourced(self) -> CapacityRecord:
        cited = (self.basis, self.source, self.source_url, self.page_line, self.as_of)
        if self.capacity_mcmd is None:
            if any(v is not None for v in cited):
                raise ValueError(f"{self.id}: no capacity, so no basis or source either")
            if not (self.note or "").startswith("unknown"):
                raise ValueError(f"{self.id}: an unknown capacity says so in its note ('unknown...')")
        elif any(v is None for v in cited):
            raise ValueError(f"{self.id}: a capacity needs its basis, source, source_url, page_line and as_of")
        if (self.segment_from is None) != (self.segment_to is None):
            raise ValueError(f"{self.id}: segment_from and segment_to are set together")
        if self.segment_from is not None and self.kind != "pipeline":
            raise ValueError(f"{self.id}: only pipelines have sections")
        expected = (self.topology_id if self.segment_from is None
                    else f"{self.topology_id}:{self.segment_from}>{self.segment_to}")
        if self.id != expected:
            raise ValueError(f"{self.id}: the id of this row is {expected!r}")
        return self


class SimNode(BaseModel):
    """A node of the routing graph: a topology node, a junction (sim_junctions.csv) or the SEGAL exit."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: SimId
    name: str
    kind: SimNodeKind
    # The most gas through this node per day (a field's or group's output, a plant's or landing point's throughput);
    # null: unknown, so not a limit (not modelled). Junctions have none.
    capacity_mcmd: Capacity | None
    capacity_id: CapacityId | None  # its capacities.csv row; null for junctions
    on_map: bool  # network.geojson has a feature with this id (junctions and SEGAL do not)
    # Exits every route to which passes through this node: today's nominations there are known to flow through it.
    sole_supply_of: list[SimId]
    note: str | None = None


class SimEdge(BaseModel):
    """A directed edge: gas can move from from_node to to_node. Routes are the union of topology.csv's rows."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: SimEdgeId
    kind: SimEdgeKind
    from_node: SimId
    to_node: SimId
    asset_id: SimId | None  # the pipeline, for pipeline sections; null for inlets and links
    capacity_mcmd: Capacity | None  # pipeline sections: capacities.csv (null: unknown, not a limit); others: null
    capacity_id: CapacityId | None
    sole_supply_of: list[SimId]  # exits every route to which uses this edge

    @model_validator(mode="after")
    def _kind_fields(self) -> SimEdge:
        if (self.kind == "pipeline") != (self.asset_id is not None):
            raise ValueError(f"{self.id}: asset_id is set for pipeline sections and only for them")
        if self.kind != "pipeline" and (self.capacity_mcmd is not None or self.capacity_id is not None):
            raise ValueError(f"{self.id}: only pipeline sections carry a capacity")
        if self.kind == "pipeline" and self.capacity_id != self.id:
            raise ValueError(f"{self.id}: a pipeline section's capacity row has its id")
        if self.kind != "pipeline" and not self.id.startswith(f"{self.kind}:"):
            raise ValueError(f"{self.id}: a {self.kind} edge's id starts with '{self.kind}:'")
        if not self.id.endswith(f":{self.from_node}>{self.to_node}"):
            raise ValueError(f"{self.id}: the id ends with ':{self.from_node}>{self.to_node}'")
        return self


class SimExit(BaseModel):
    """Where gas leaves the system: a landing point node, with Gassco's nomination for it (nominations.json)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: SimId  # node id = nominations.json exit id
    name: str
    country: str = Field(pattern=r"^[A-Z]{2}$")
    eu: bool  # in the EU: counted by the "EU landing points only" option
    nomination_mcmd: FlowMcmd  # on SimNominations.gas_day


class SimAsset(BaseModel):
    """Something the simulator can cut (or uprate): a topology node or pipeline, with what it reaches."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: SimId  # topology id
    name: str
    kind: SimKind
    modelled: bool  # false: listed, but no effect is computed (reason says why)
    reason: str | None  # why it is not modelled
    nodes: list[SimId]  # graph nodes removed by a cut (the asset itself, for nodes)
    edges: list[SimEdgeId]  # graph edges removed by a cut (a pipeline's sections)
    # The default cut: a field's, plant's or group's highest reported technical capacity, a pipeline's capacity
    # where gas enters it (its entry sections added), a landing point's published capacity (the simulator cuts
    # today's nomination there instead). Null: unknown.
    capacity_mcmd: Capacity | None
    capacity_text: str | None  # how capacity_mcmd was found, with the arithmetic
    capacity_ids: list[CapacityId]  # the capacities.csv rows behind it
    reaches: list[SimId]  # exits gas from this asset can reach
    sole_supply_of: list[SimId]  # exits every route to which passes through this asset
    can_uprate: bool  # fields, plants and groups that are modelled

    @model_validator(mode="after")
    def _consistent(self) -> SimAsset:
        if self.modelled == (self.reason is not None):
            raise ValueError(f"{self.id}: reason is set exactly when the asset is not modelled")
        if self.modelled and not self.reaches:
            raise ValueError(f"{self.id}: a modelled asset reaches at least one exit")
        if not set(self.sole_supply_of) <= set(self.reaches):
            raise ValueError(f"{self.id}: sole_supply_of must be part of reaches")
        if (self.capacity_mcmd is None) != (self.capacity_text is None):
            raise ValueError(f"{self.id}: capacity_text explains capacity_mcmd")
        if self.can_uprate and (not self.modelled or self.kind not in ("field", "plant", "group")):
            raise ValueError(f"{self.id}: only modelled fields, plants and groups can be uprated")
        return self


class SimNominations(BaseModel):
    """Which nominations.json the exits' nomination_mcmd come from. The site uses the live file when it is newer."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    gas_day: GasDay
    as_of: UtcDatetime
    source_url: str
    other_mcmd: FlowMcmd  # Gassco's "other" exit: not a landing point, not modelled
    ncs_total_mcmd: FlowMcmd


class BaselineDay(BaseModel):
    """One gas day of the projected EU storage path with no shock."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: GasDay
    twh: NonNegative  # today's level plus the average profile's net injections up to this day
    pct: NonNegative  # twh / capacity_twh x 100
    # The lowest and highest of the paths from today's level with each gas year's own profile (the baseline's spread)
    low_pct: NonNegative
    high_pct: NonNegative
    # EU % full on this calendar day in the band years (StoragePoint's 5-year band; null if one year has no value)
    avg5y_pct: Finite | None
    min5y_pct: Finite | None
    max5y_pct: Finite | None

    @model_validator(mode="after")
    def _ordered(self) -> BaselineDay:
        if not self.low_pct - 1e-6 <= self.pct <= self.high_pct + 1e-6:
            raise ValueError(f"{self.date}: pct {self.pct} is outside its spread [{self.low_pct}, {self.high_pct}]")
        band = (self.min5y_pct, self.avg5y_pct, self.max5y_pct)
        if any(v is None for v in band) and any(v is not None for v in band):
            raise ValueError(f"{self.date}: band values are all set or all null")
        return self


class BaselineVariant(BaseModel):
    """The baseline built from one set of gas years: all five, or without 2022 (the robustness option)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: Literal["all", "ex2022"]
    label: str
    gas_years: list[str]  # "2021/22" = 1 Oct 2021 to 30 Sep 2022: the profile's years
    spread_years: list[str]  # the gas years whose own paths give low_pct and high_pct
    band_note: str  # which calendar years avg5y/min5y/max5y come from
    days: list[BaselineDay]  # consecutive gas days, the start day first

    @model_validator(mode="after")
    def _consecutive(self) -> BaselineVariant:
        dates = [d.date for d in self.days]
        if any((b - a).days != 1 for a, b in zip(dates, dates[1:], strict=False)):
            raise ValueError(f"{self.id}: days are consecutive gas days, oldest first")
        return self


class KeyDate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    date: GasDay
    label: str  # "1 Feb", "1 Apr (end of winter)", "1 Nov (start of winter)"


class StorageBaseline(BaseModel):
    """The no-shock EU storage path from the latest gas day in storage.json to the 1 Nov after the next 1 Apr."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start_day: GasDay  # storage.json's latest gas day; its level is the first day of every variant
    start_twh: NonNegative
    start_pct: NonNegative
    capacity_twh: Capacity  # EU working gas volume (GIE AGSI+) on capacity_day
    capacity_day: GasDay
    key_dates: list[KeyDate]
    variants: list[BaselineVariant]  # "all" first, then "ex2022"
    source_url: str
    credit: str  # GIE's required credit

    @model_validator(mode="after")
    def _variants(self) -> StorageBaseline:
        if [v.id for v in self.variants] != ["all", "ex2022"]:
            raise ValueError("variants are 'all' then 'ex2022'")
        for variant in self.variants:
            first = variant.days[0]
            if first.date != self.start_day or abs(first.twh - self.start_twh) > 1e-6:
                raise ValueError(f"{variant.id}: the path starts at start_day's level")
            days = {d.date for d in variant.days}
            if any(k.date not in days for k in self.key_dates):
                raise ValueError(f"{variant.id}: every key date is on the path")
        return self


class SimConversion(BaseModel):
    """Volume to energy: 1 Sm3 = 11.111 kWh (40 MJ), so 1 mcm = 11.111 GWh = 0.011111 TWh."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kwh_per_sm3: Capacity
    twh_per_mcm: Capacity  # kwh_per_sm3 x 1e6 Sm3 / 1e9 kWh per TWh
    source_url: str
    source_quote: str

    @model_validator(mode="after")
    def _arithmetic(self) -> SimConversion:
        if abs(self.twh_per_mcm - self.kwh_per_sm3 * 1e6 / 1e9) > 1e-12:
            raise ValueError("twh_per_mcm must be kwh_per_sm3 x 1e6 / 1e9")
        return self


class SimRangeEvents(BaseModel):
    """Event ids at the ends of the simulator's observed ranges (SimPrice.range_events)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    volume_low: str
    volume_high: str
    duration_low: str
    duration_high: str


class SimPrice(BaseModel):
    """The event study's numbers the simulator's price range needs (event_study.json's calculator and sample)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    as_of: UtcDatetime  # event_study.json's as_of
    alpha: Finite
    beta: Finite
    gamma: Finite
    cov: list[list[Finite]]  # 3 x 3, order (alpha, beta, gamma), HC3
    t_critical: float = Field(gt=0)
    lost_unit_mcmd: Capacity
    lost_range_mcmd: tuple[Finite, Finite]
    gap_range_pp: tuple[Finite, Finite]
    # Expected durations (event_stop - event_start of the first message) in the main sample, without the event that is
    # not news (2020-16: a 549-day outage first published 14 months late), in days.
    duration_range_days: tuple[Finite, Finite]
    first_day0: date
    last_day0: date
    n_events: int = Field(ge=1)
    # event_study.json's events, copied unchanged (Phase 4.6): the closest real outages shown beside the range, and
    # the outage named when a shock is outside the data.
    events: list[StudyEvent]
    # The event at each end of the observed ranges: lost_range_mcmd (events in the regression) and duration_range_days
    # (the events duration_range_days is taken from). Ties: the latest day 0.
    range_events: SimRangeEvents

    @model_validator(mode="after")
    def _shapes(self) -> SimPrice:
        if len(self.cov) != 3 or any(len(row) != 3 for row in self.cov):
            raise ValueError("cov must be 3 x 3")
        for name in ("lost_range_mcmd", "gap_range_pp", "duration_range_days"):
            low, high = getattr(self, name)
            if low > high:
                raise ValueError(f"{name} is not (low, high)")
        by_id = {e.event_id: e for e in self.events}
        r = self.range_events
        checks = ((r.volume_low, "first_volume_mcmd", self.lost_range_mcmd[0]),
                  (r.volume_high, "first_volume_mcmd", self.lost_range_mcmd[1]),
                  (r.duration_low, "expected_duration_days", self.duration_range_days[0]),
                  (r.duration_high, "expected_duration_days", self.duration_range_days[1]))
        for event_id, column, bound in checks:
            event = by_id.get(event_id)
            if event is None:
                raise ValueError(f"range event {event_id} is not in events")
            value = getattr(event, column)
            if value is None or abs(value - bound) > 1e-3:
                raise ValueError(f"range event {event_id}: {column} {value} is not the range's end {bound}")
        return self



class Assumption(BaseModel):
    """One line of the simulator's Assumptions panel and of the methods page's "How the simulator works"."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: AssumptionId
    label: str  # short name
    value: str  # the setting, with its number
    detail: str  # why, in plain words
    source: str  # where the number or rule comes from
    source_url: str | None

    @model_validator(mode="after")
    def _plain(self) -> Assumption:
        for text in (self.label, self.value, self.detail):
            if not text.strip():
                raise ValueError(f"{self.id}: empty text")
            _no_will(text, f"assumption {self.id}")
        return self


class SimulatorParamsFile(BaseModel):
    """data/public/simulator_params.json: everything the shock simulator (web/src/sim/) computes from.

    Built by `--job simulator_params` and refreshed by the daily job. as_of is storage.json's: the input that moves
    every day. The graph and capacities change only with pipeline/config/; the price block only with event_study.json.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime
    as_of: UtcDatetime
    nodes: list[SimNode]
    edges: list[SimEdge]
    exits: list[SimExit]
    assets: list[SimAsset]
    capacities: list[CapacityRecord]  # pipeline/config/capacities.csv, in file order
    nominations: SimNominations
    baseline: StorageBaseline
    conversion: SimConversion
    price: SimPrice
    assumptions: list[Assumption]

    @model_validator(mode="after")
    def _references(self) -> SimulatorParamsFile:
        nodes = {n.id: n for n in self.nodes}
        capacities = {c.id: c for c in self.capacities}
        edges = {e.id for e in self.edges}
        for name, ids in (("node", [n.id for n in self.nodes]), ("edge", [e.id for e in self.edges]),
                          ("asset", [a.id for a in self.assets]), ("capacity", [c.id for c in self.capacities]),
                          ("exit", [x.id for x in self.exits]), ("assumption", [a.id for a in self.assumptions])):
            if len(set(ids)) != len(ids):
                raise ValueError(f"{name} ids repeat")
        for node in self.nodes:
            if node.capacity_id is not None:
                row = capacities.get(node.capacity_id)
                if row is None or row.capacity_mcmd != node.capacity_mcmd:
                    raise ValueError(f"node {node.id}: capacity must be its capacities.csv row's")
        for edge in self.edges:
            if edge.from_node not in nodes or edge.to_node not in nodes:
                raise ValueError(f"edge {edge.id}: unknown node")
            if edge.capacity_id is not None:
                row = capacities.get(edge.capacity_id)
                if row is None or row.capacity_mcmd != edge.capacity_mcmd:
                    raise ValueError(f"edge {edge.id}: capacity must be its capacities.csv row's")
        exit_ids = {x.id for x in self.exits}
        for exit_ in self.exits:
            if exit_.id not in nodes or nodes[exit_.id].kind != "landing_point":
                raise ValueError(f"exit {exit_.id}: not a landing point node")
        for asset in self.assets:
            if any(n not in nodes for n in asset.nodes) or any(e not in edges for e in asset.edges):
                raise ValueError(f"asset {asset.id}: unknown node or edge")
            if any(c not in capacities for c in asset.capacity_ids):
                raise ValueError(f"asset {asset.id}: unknown capacity row")
            if not set(asset.reaches) <= exit_ids:
                raise ValueError(f"asset {asset.id}: reaches something that is not an exit")
        return self


# ---------------------------------------------------------------------------------------------------
# price_outlook.json: a range for the current TTF front-month contract (pipeline/analysis/price_outlook.py, Phase 4.7;
# docs/analysis.md, "Price outlook (Phase 4.7): frozen specification")
# ---------------------------------------------------------------------------------------------------

OUTLOOK_TITLE = "Price outlook: a range, not a prediction or advice"
OutlookLevel = Literal[50, 80, 95]  # the intervals' nominal coverage, %
OUTLOOK_LEVELS: tuple[OutlookLevel, ...] = (50, 80, 95)
OutlookHorizonId = Literal["5d", "expiry"]  # 5 trading days; to the contract's last trading day (capped at 23)
Price = Annotated[float, Field(gt=0, allow_inf_nan=False)]  # EUR/MWh
Share = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
PValue = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
YearMonth = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


class OutlookBand(BaseModel):
    """One interval of the range: the price stayed inside it in about `level`% of comparable past cases."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    level: OutlookLevel
    low: Price  # EUR/MWh
    high: Price

    @model_validator(mode="after")
    def _ordered(self) -> OutlookBand:
        if self.low > self.high:
            raise ValueError(f"{self.level}% band: low {self.low} above high {self.high}")
        return self


def _check_bands(bands: list[OutlookBand], where: str) -> None:
    """Bands come as 50, 80, 95 and nest: each wider interval holds the narrower one."""
    if [b.level for b in bands] != list(OUTLOOK_LEVELS):
        raise ValueError(f"{where}: bands must be the 50, 80 and 95% intervals in that order")
    for inner, outer in zip(bands, bands[1:], strict=False):
        if outer.low > inner.low or outer.high < inner.high:
            raise ValueError(f"{where}: the {outer.level}% band must contain the {inner.level}% band")


class OutlookHorizon(BaseModel):
    """One horizon of today's outlook. No range (h null, bands empty) when the contract has too few days left."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: OutlookHorizonId
    label: str
    h: int | None = Field(default=None, ge=1, le=23)  # trading days after the last close
    target_date: TradingDay | None = None  # the h-th trading day on Yahoo's (US) calendar
    bands: list[OutlookBand]
    unavailable_reason: str | None = None  # why there is no range (the contract stops trading first)

    @model_validator(mode="after")
    def _consistent(self) -> OutlookHorizon:
        if self.h is None:
            if self.bands or self.target_date is not None or not self.unavailable_reason:
                raise ValueError(f"horizon {self.id}: without h, no bands or target date, and a reason")
        else:
            if self.target_date is None or self.unavailable_reason is not None:
                raise ValueError(f"horizon {self.id}: with h, a target date and no reason")
            _check_bands(self.bands, f"horizon {self.id}")
        return self


class OutlookFanPoint(BaseModel):
    """The range on one future trading day, for the fan chart from the last close to the contract's last day."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: TradingDay
    h: int = Field(ge=1, le=23)
    bands: list[OutlookBand]

    @model_validator(mode="after")
    def _nested(self) -> OutlookFanPoint:
        _check_bands(self.bands, f"fan {self.date}")
        return self


class OutlookContract(BaseModel):
    """The current front-month contract: where it starts in the data and when it stops trading."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    started_on: TradingDay  # the roll day (prices.json is_roll_day) it started on
    delivery_month: YearMonth  # two months after the previous contract's last trading day
    label: str  # "January 2027"
    # Expected, not observed: two business days before the delivery month (pipeline/sources/prices.py, expiry), the
    # rule behind is_roll_day, moved back to a trading day on Yahoo's calendar if needed.
    expected_last_trading_day: TradingDay
    trading_days_left: int = Field(ge=0)  # after the last close, up to and including the expected last trading day


class ZQuantile(BaseModel):
    """An empirical quantile of the standardized daily returns (fat tails: compare 1.28 for p = 0.90 if normal)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    p: float = Field(gt=0, lt=1)
    z: Finite


class OutlookVolatility(BaseModel):
    """Today's EWMA volatility and the standardized-return quantiles the range uses."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lam: Literal[0.94]  # RiskMetrics daily decay factor
    daily_pct: NonNegative  # sigma of one day's log return, in %
    annualized_pct: NonNegative  # daily x sqrt(252)
    # Descriptive, not part of the model: the plain standard deviation of the last 63 within-contract daily returns
    # (about 3 months), annualized the same way. A check on the EWMA, for the trader view.
    realized_3m_annualized_pct: NonNegative
    n_standardized: int = Field(ge=250)  # standardized returns behind the quantiles
    quantiles: list[ZQuantile]


class YearCoverage(BaseModel):
    """Coverage of one interval at one horizon over the origins of one calendar year."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    year: int
    n: int = Field(ge=1)
    coverage: Share


class BacktestRow(BaseModel):
    """One interval at one horizon over the rolling-origin backtest (benchmark)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    horizon: OutlookHorizonId
    level: OutlookLevel
    n: int = Field(ge=1)  # all origins (windows overlap)
    hits: int = Field(ge=0)
    coverage: Share  # hits / n
    mean_width: Price  # EUR/MWh, mean over all origins
    n_test: int = Field(ge=1)  # non-overlapping origins used by the Kupiec test
    hits_test: int = Field(ge=0)
    kupiec_lr: NonNegative
    kupiec_p: PValue
    passes: bool  # kupiec_p >= 0.05: the coverage is consistent with the nominal level
    by_year: list[YearCoverage]

    @model_validator(mode="after")
    def _consistent(self) -> BacktestRow:
        if self.hits > self.n or self.hits_test > self.n_test:
            raise ValueError("more hits than origins")
        if abs(self.coverage - self.hits / self.n) > 1e-9:
            raise ValueError("coverage must be hits / n")
        if self.passes != (self.kupiec_p >= 0.05):
            raise ValueError("passes must say whether the Kupiec p-value is at least 0.05")
        if sum(y.n for y in self.by_year) != self.n:
            raise ValueError("by_year must split all origins")
        return self


class OutlookBacktest(BaseModel):
    """The benchmark's rolling-origin backtest from 2022-01-03 (docs/analysis.md, frozen specification)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start: TradingDay  # the first origin considered
    first_origin: TradingDay  # the first origin with a range (250 standardized returns before it)
    last_origin: TradingDay
    n_without_history: int = Field(ge=0)  # origins from `start` with fewer than 250 standardized returns
    rows: list[BacktestRow]  # 5d 50/80/95, then expiry 50/80/95

    @model_validator(mode="after")
    def _rows(self) -> OutlookBacktest:
        if [(r.horizon, r.level) for r in self.rows] != [(h, lv) for h in ("5d", "expiry") for lv in OUTLOOK_LEVELS]:
            raise ValueError("backtest rows must be 5d 50/80/95, then expiry 50/80/95")
        return self


class StorageCoefficients(BaseModel):
    """The challenger's last fit (all data up to the last outcome): % per trading day per percentage point."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    gap: Finite
    gap_change_20d: Finite
    n: int = Field(ge=1)


class ChallengerRow(BaseModel):
    """The storage challenger against the random walk at one horizon, out of sample."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    horizon: OutlookHorizonId
    n: int = Field(ge=1)  # out-of-sample origins
    first_origin: TradingDay
    last_origin: TradingDay
    mse_challenger: NonNegative  # mean squared error of the log return, in %^2
    mse_random_walk: NonNegative  # the random walk forecasts a log return of 0
    ratio: NonNegative  # mse_challenger / mse_random_walk (below 1: the challenger did better)
    dm_stat: Finite  # Diebold-Mariano, negative when the challenger's loss is lower
    dm_p: PValue  # two-sided, standard normal
    nw_lag: int = Field(ge=0)  # Newey-West (Bartlett) lag: h - 1
    lower_loss: bool
    dm_rejects: bool  # dm_p < 0.05
    last_fit: StorageCoefficients

    @model_validator(mode="after")
    def _consistent(self) -> ChallengerRow:
        if self.lower_loss != (self.mse_challenger < self.mse_random_walk):
            raise ValueError("lower_loss must compare the two mean squared errors")
        if self.dm_rejects != (self.dm_p < 0.05):
            raise ValueError("dm_rejects must say whether the DM p-value is below 0.05")
        return self


class ChallengerForecast(BaseModel):
    """The challenger's point forecast today (only when the pre-set rule lets it on the site)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    horizon: OutlookHorizonId
    log_return_pct: Finite
    price: Price


def challenger_passes(rows: list[ChallengerRow]) -> bool:
    """The pre-set rule (frozen spec): lower loss at both horizons and DM rejects at 5% at one horizon or more."""
    return len(rows) == 2 and all(r.lower_loss for r in rows) and any(r.dm_rejects for r in rows)


class OutlookChallenger(BaseModel):
    """The storage-gap challenger, scored out of sample under a rule fixed before any number existed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule: str
    rows: list[ChallengerRow]  # 5d, then expiry
    shown: bool  # the rule's verdict
    verdict: str  # one plain sentence for the methods page
    forecasts: list[ChallengerForecast] | None = None  # only when shown

    @model_validator(mode="after")
    def _verdict_follows_numbers(self) -> OutlookChallenger:
        if [r.horizon for r in self.rows] != ["5d", "expiry"]:
            raise ValueError("challenger rows must be 5d, then expiry")
        if self.shown != challenger_passes(self.rows):
            raise ValueError("shown must be the pre-set rule applied to the rows")
        if self.shown != (self.forecasts is not None):
            raise ValueError("forecasts are given exactly when the challenger is shown")
        return self


class PriceOutlookFile(BaseModel):
    """data/public/price_outlook.json: a range for the current TTF front-month contract, its backtest and challenger.

    Built by `--job price_outlook` and as the daily job's last step. as_of is prices.json's (the last close, 00:00
    UTC). Nothing here says where the price goes: the central value is the last close, and every line is checked for
    forecast language.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: UtcDatetime
    as_of: UtcDatetime
    title: Literal["Price outlook: a range, not a prediction or advice"]
    frozen_on: date  # the day the specification was frozen, before any number (docs/analysis.md)
    frozen_spec_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    spec: list[str] = Field(min_length=3, max_length=10)  # the frozen specification in plain lines
    not_claimed: list[str] = Field(min_length=3, max_length=8)  # what the outlook does not claim
    close_date: TradingDay
    close: Price  # EUR/MWh: the central value (no drift)
    contract: OutlookContract
    volatility: OutlookVolatility
    horizons: list[OutlookHorizon]  # 5d, then expiry
    fan: list[OutlookFanPoint]  # every trading day from the next one to the expiry horizon's target date
    backtest: OutlookBacktest
    challenger: OutlookChallenger
    forward_curve: None = None  # no free source the site may show (docs/data-sources.md); see forward_curve_reason
    forward_curve_reason: str

    @model_validator(mode="after")
    def _consistent(self) -> PriceOutlookFile:
        if [h.id for h in self.horizons] != ["5d", "expiry"]:
            raise ValueError("horizons must be 5d, then expiry")
        if self.as_of != datetime.combine(self.close_date, datetime.min.time(), tzinfo=UTC):
            raise ValueError("as_of must be the last close's trading day at 00:00 UTC")
        expiry = self.horizons[1]
        if expiry.h is None:
            if self.fan:
                raise ValueError("no fan without an expiry horizon")
        else:
            if [p.h for p in self.fan] != list(range(1, expiry.h + 1)):
                raise ValueError("the fan must hold every trading day up to the expiry horizon")
            if self.fan[-1].date != expiry.target_date or self.fan[-1].bands != expiry.bands:
                raise ValueError("the fan's last point must be the expiry horizon")
            if any(b <= a for a, b in zip([self.close_date] + [p.date for p in self.fan],
                                          [p.date for p in self.fan], strict=False)):
                raise ValueError("fan dates must increase after the last close")
        week = self.horizons[0]
        if week.h is not None and (week.h != 5 or self.fan[4].bands != week.bands):
            raise ValueError("the 5-day horizon must be the fan's fifth point")
        if self.challenger.forecasts is not None and any(
                f.horizon == h.id and h.h is None for f in self.challenger.forecasts for h in self.horizons):
            raise ValueError("no challenger forecast for a horizon without a range")
        texts = [*self.spec, *self.not_claimed, self.forward_curve_reason, self.challenger.rule,
                 self.challenger.verdict, *(h.label for h in self.horizons),
                 *(h.unavailable_reason or "" for h in self.horizons)]
        for text in texts:
            _no_will(text, "price_outlook.json")
        return self


# ---------------------------------------------------------------------------------------------------
# network.geojson: fields, plants, pipelines and landing points (pipeline/transform/topology.py)
# ---------------------------------------------------------------------------------------------------

# hub: a platform where gas changes pipeline (Draupner S, Draupner E); it processes nothing.
NetworkNodeType = Literal["field", "plant", "pipeline", "landing_point", "group", "hub"]
# "sodir": Sodir FactMaps geometry, simplified. "schematic": a straight line standing in for a segment Sodir
# does not have (UK pipelines, onshore lines, a T-connection). "none": no geometry (groups).
GeometryQuality = Literal["sodir", "schematic", "none"]
# Whether a pipeline's coordinates run the way the gas moves (see NetworkFeatureProperties.direction).
PipelineDirection = Literal["downstream", "unknown"]
# The map's hierarchy (Phase 2.5): a trunk is a main export line, a feeder brings gas from fields to plants or trunks.
# pipeline/transform/topology.py, pipeline_tiers, has the rule.
PipelineTier = Literal["trunk", "feeder"]
# A topology id ("europipe-ii", the same id as in pipeline/config/topology.csv), or a schematic link that
# completes a pipeline to a node, written "<pipeline id>--<node id>" ("europipe-i--emden").
NetworkId = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*(--[a-z0-9]+(-[a-z0-9]+)*)?$")]
Longitude = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
Latitude = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
Position = tuple[Longitude, Latitude]  # GeoJSON order, WGS 84 (EPSG:4326)
LinearRing = Annotated[list[Position], Field(min_length=4)]


class _Geometry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PointGeometry(_Geometry):
    type: Literal["Point"]
    coordinates: Position


class LineStringGeometry(_Geometry):
    type: Literal["LineString"]
    coordinates: Annotated[list[Position], Field(min_length=2)]


class MultiLineStringGeometry(_Geometry):
    type: Literal["MultiLineString"]
    coordinates: Annotated[list[Annotated[list[Position], Field(min_length=2)]], Field(min_length=1)]


class PolygonGeometry(_Geometry):
    type: Literal["Polygon"]
    coordinates: Annotated[list[LinearRing], Field(min_length=1)]


class MultiPolygonGeometry(_Geometry):
    type: Literal["MultiPolygon"]
    coordinates: Annotated[list[Annotated[list[LinearRing], Field(min_length=1)]], Field(min_length=1)]


NetworkGeometry = Annotated[
    PointGeometry | LineStringGeometry | MultiLineStringGeometry | PolygonGeometry | MultiPolygonGeometry,
    Field(discriminator="type"),
]
# Which geometries each node type may have; a group has none.
_GEOMETRY_TYPES: dict[str, set[str]] = {
    "field": {"Polygon", "MultiPolygon"},
    "plant": {"Point"},
    "landing_point": {"Point"},
    "pipeline": {"LineString", "MultiLineString"},
    "group": set(),
    "hub": {"Point"},
}


class NetworkFeatureProperties(BaseModel):
    """Properties of one network.geojson feature. Every key is always present (null where it does not apply)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: NetworkId
    type: NetworkNodeType
    name: str
    country: str | None = Field(pattern=r"^[A-Z]{2}$")  # landing points only: ISO 3166-1 alpha-2, as points.yaml
    geometry_quality: GeometryQuality
    source: str  # where the geometry comes from, in words (Sodir layer and npdid, or what the schematic line joins)
    source_url: str  # the page that cites the node (Sodir FactPages, Lovdata, Gassco UMM)
    members: list[NetworkId] | None  # groups only: the ids that are member_of the group in topology.csv
    part_of: NetworkId | None  # schematic links only: the pipeline the link completes
    # Pipelines only (links too): does the pipeline's route run in Gassled, the system Gassco operates? False for
    # the routes through UK systems (FLAGS, FUKA into SEGAL). From topology.csv's `gassled` column.
    gassled: bool | None
    # Fields only: Sodir's activity status as published (fldCurrentActivitySatus), e.g. "Producing", "Shut down".
    status: str | None
    # Pipelines only (links too): "downstream" = every part of the line is ordered the way the gas moves (first
    # coordinate upstream), from the via chains in topology.csv; "unknown" = it could not be oriented (rows
    # disagree, or a part is not oriented by any row), and the coordinates are as Sodir/the schematic gives them.
    # pipeline/transform/topology.py, orient_pipelines, has the rule.
    direction: PipelineDirection | None
    # Pipelines only (links take their pipeline's): "trunk" = a main export line (Gassled area D, a line ending at
    # a landing point, Polarled, Langeled North, and the rich-gas lines into Kårstø: Åsgard Transport, Statpipe rich
    # gas); "feeder" = every other line. Drawn brighter and wider vs thin.
    tier: PipelineTier | None

    @model_validator(mode="after")
    def _fields_match_type(self) -> NetworkFeatureProperties:
        if (self.gassled is not None) != (self.type == "pipeline"):
            raise ValueError(f"{self.id}: gassled is set for pipelines and only for them")
        if (self.direction is not None) != (self.type == "pipeline"):
            raise ValueError(f"{self.id}: direction is set for pipelines and only for them")
        if (self.tier is not None) != (self.type == "pipeline"):
            raise ValueError(f"{self.id}: tier is set for pipelines and only for them")
        if (self.status is not None) != (self.type == "field"):
            raise ValueError(f"{self.id}: status is set for fields and only for them")
        if (self.country is not None) != (self.type == "landing_point"):
            raise ValueError(f"{self.id}: country is set for landing points and only for them")
        if (self.members is not None) != (self.type == "group"):
            raise ValueError(f"{self.id}: members is set for groups and only for them")
        if (self.geometry_quality == "none") != (self.type == "group"):
            raise ValueError(f"{self.id}: geometry_quality 'none' is for groups and only for them")
        if self.part_of is not None and (self.type != "pipeline" or self.geometry_quality != "schematic"):
            raise ValueError(f"{self.id}: part_of is only for schematic pipeline links")
        return self


class NetworkFeature(BaseModel):
    """One GeoJSON Feature of network.geojson."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: Literal["Feature"]
    geometry: NetworkGeometry | None  # null for groups (GeoJSON allows a null geometry)
    properties: NetworkFeatureProperties

    @model_validator(mode="after")
    def _geometry_matches_type(self) -> NetworkFeature:
        allowed = _GEOMETRY_TYPES[self.properties.type]
        actual = None if self.geometry is None else self.geometry.type
        if (actual is None and allowed) or (actual is not None and actual not in allowed):
            raise ValueError(f"{self.properties.id}: a {self.properties.type} cannot have geometry {actual}")
        return self


class NetworkFile(BaseModel):
    """data/public/network.geojson: a GeoJSON FeatureCollection; generated_at and as_of are foreign members.

    Ids are the stable ids of pipeline/config/topology.csv; outages join to them through
    pipeline/config/asset_aliases.csv. Sodir's licence (NLOD 2.0) asks for the credit in meta.json.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: Literal["FeatureCollection"]
    generated_at: UtcDatetime  # when the pipeline wrote this content
    as_of: UtcDatetime  # newest "date updated" among the Sodir records used
    features: list[NetworkFeature]

    @model_validator(mode="after")
    def _ids_unique_and_references_resolve(self) -> NetworkFile:
        ids = [feature.properties.id for feature in self.features]
        repeated = sorted({i for i in ids if ids.count(i) > 1})
        if repeated:
            raise ValueError(f"feature ids repeat: {repeated}")
        known = set(ids)
        for feature in self.features:
            props = feature.properties
            missing = [m for m in (props.members or []) + ([props.part_of] if props.part_of else []) if m not in known]
            if missing:
                raise ValueError(f"{props.id}: refers to ids that are not features: {missing}")
        return self
