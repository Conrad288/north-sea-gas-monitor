"""Gassco's same-day exit nominations -> nominations.json (Phase 2.5).

Input: a NominationsSnapshot (pipeline/sources/gassco_nominations.py) and pipeline/config/points.yaml.
Output: models.NominationsFile.

Rules:
1. Every feed entry but the NCS sum becomes one exit, in the feed's order, with the value as published (MSm3 per
   gas day = mcm/d; the source module says why no factor applies).
2. The seven landing points take points.yaml's id, name, country and in_norway_total, so the site shows them like
   flows.json. A landing point in points.yaml with no feed entry, or the reverse, fails.
3. SEGAL and "other" keep their own rows, with Gassco's own description of what they hold.
4. Two totals: `ncs_total_mcmd` is Gassco's "Sum Exit Nominations NCS" as published; `norway_total_mcmd` is our sum
   of the in_norway_total exits, the same six landing points as flows.json's norway_total_mcmd (the two then
   compare like for like). The contract checks that the exits add up to Gassco's sum within rounding.
"""

from __future__ import annotations

from datetime import UTC, datetime

from pipeline.models import ExitNomination, NominationsFile
from pipeline.sources.gassco_nominations import NCS_SUM_ID, NominationsSnapshot
from pipeline.transform.flows import PointsConfig

SOURCE = "Gassco"
UNIT = "mcm/d"

# Gassco, "Principles for publication on umm.gassco.no", section 2 (2022-11-01): what the two non-landing rows hold.
_OTHER_ROWS = {
    "segal": ("Fields delivering into SEGAL",
              "Gjøa Gas Pipe, Knarr Gas Pipeline and Tampen Link into the UK SEGAL system, landed at St Fergus "
              "(Gassco, Principles for publication on umm.gassco.no)."),
    "other": ("Other exit nominations",
              "Field injection points and Norwegian exit points (Gassco, Principles for publication on "
              "umm.gassco.no). Not exported."),
}
# Why Gassco's St Fergus differs from ENTSOG's (points.yaml st-fergus): Gassco's exit is the Vesterled line only.
_LANDING_NOTES = {
    "st-fergus": "Gassco's St Fergus exit is Vesterled only (Norwegian gas); ENTSOG's St. Fergus entry also takes "
                 "UK-sector gas, so the two are not comparable.",
    "emden": "Gassco's Principles call this exit the aggregated Europipe Metering Station.",
}


class NominationsCheckError(ValueError):
    """The snapshot does not match points.yaml; nominations.json must not be written from it."""


def utc_now() -> datetime:
    """The run's clock (tests fix it); the feed age check in the source module uses it too."""
    return datetime.now(UTC).replace(microsecond=0)


def build_nominations_file(snapshot: NominationsSnapshot, config: PointsConfig, now: datetime) -> NominationsFile:
    """Rules 1-4 of the module docstring; the pydantic contract checks the totals."""
    points = {p.id: p for p in config.landing_points}
    values = snapshot.by_id()
    feed_landing = [v.id for v in snapshot.values if v.id not in (NCS_SUM_ID, *_OTHER_ROWS)]
    if sorted(feed_landing) != sorted(points):
        raise NominationsCheckError(
            f"feed landing points {sorted(feed_landing)} differ from points.yaml's {sorted(points)}"
        )

    exits: list[ExitNomination] = []
    for value in snapshot.values:
        if value.id == NCS_SUM_ID:
            continue
        if value.id in _OTHER_ROWS:
            name, note = _OTHER_ROWS[value.id]
            exits.append(ExitNomination(
                id=value.id, kind=value.id, name=name, gassco_name=value.gassco_name, country=None,
                nomination_mcmd=value.mcmd, in_norway_total=False, note=note,
            ))
            continue
        point = points[value.id]
        exits.append(ExitNomination(
            id=point.id, kind="landing_point", name=point.name, gassco_name=value.gassco_name,
            country=point.country, nomination_mcmd=value.mcmd, in_norway_total=point.in_norway_total,
            note=_LANDING_NOTES.get(point.id),
        ))

    six = round(sum(e.nomination_mcmd for e in exits if e.in_norway_total), 2)
    return NominationsFile(
        generated_at=now,
        as_of=snapshot.updated_at,
        source=SOURCE,
        unit=UNIT,
        gas_day=snapshot.gas_day,
        updated_at=snapshot.updated_at,
        exits=exits,
        ncs_total_mcmd=values[NCS_SUM_ID].mcmd,
        norway_total_mcmd=six,
    )
