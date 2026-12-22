"""Write the public JSON the site reads: one data file per dataset plus its entry in meta.json.

Datasets so far: outages.json and nominations.json (hourly job), storage.json, flows.json and prices.json
(daily job), network.geojson (the topology job, run by hand), event_study.json (the event_study job, run by hand).

Why this care: the site reads only these files (CLAUDE.md), so each must always be complete and valid.
A data file and meta.json are built and validated against their pydantic contracts (pipeline/models.py)
in memory before anything is written. Each is then written to a temp file in the same folder and swapped
in with os.replace, so a crash leaves the old file or the new one, never half of one.

meta.json is shared by every dataset. A job replaces only its own entry and generated_at; the other
datasets' entries are kept. A meta.json that does not match the contract raises and nothing is written:
rewriting a file we cannot read could drop another dataset's entry.

A run whose content equals the file on disk (everything but generated_at) writes nothing, so generated_at
keeps the time of the last real change. Without this the scheduled jobs would rewrite, and commit, the
files on every run even when the source published nothing new.

The one deliberate exception is meta.json's `checked_at` (mark_checked): the daily job sets it on every
run in which a dataset succeeded, so the site can tell a quiet source from a dead pipeline, and the repo
gets at least one commit a day (GitHub disables scheduled workflows in a public repo after 60 days
without activity). Writing a dataset entry keeps the `checked_at` already in the file.

The hourly job's version is `outages_checked_at` (mark_outages_checked): it is set after every run in which the
outage step succeeded, but a run that changed nothing else leaves it alone until it is OUTAGES_CHECK_REFRESH old
(less OUTAGES_CHECK_SLACK). So a run that commits anyway (new nominations, a new UMM) carries the fresh time for
free, and a run that would otherwise commit nothing commits at most once every six hourly runs.

nominations.json compares on its values, not its times: Gassco moves the feed's <updated> every 5 minutes, so a
run that sees the same gas day and the same values writes nothing (publish_nominations).
"""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from pipeline.models import (
    DatasetMeta,
    EventStudyFile,
    FlowsFile,
    MetaFile,
    NetworkFile,
    NominationsFile,
    OutagesFile,
    PriceOutlookFile,
    PricesFile,
    SimulatorParamsFile,
    StorageFile,
    format_utc,
)
from pipeline.sources.prices import LABEL as PRICES_LABEL

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DIR = REPO_ROOT / "data" / "public"
META_FILENAME = "meta.json"

OUTAGES_FILENAME = "outages.json"
OUTAGES_DATASET_ID = "outages"
OUTAGES_NAME = "Norwegian gas outages (UMM)"
OUTAGES_SOURCE_URL = "https://umm.gassco.no"  # live messages: the Atom feed on this site
OUTAGES_HISTORY_SOURCE_URL = "https://remitportal.acer.europa.eu/portal/inside-information-access"

STORAGE_FILENAME = "storage.json"
STORAGE_DATASET_ID = "storage"
STORAGE_NAME = "EU gas storage"
STORAGE_SOURCE_URL = "https://agsi.gie.eu"
# GIE requires credit wherever AGSI+ data appears, or the API key can be disabled.
STORAGE_CREDIT = "Data: GIE (Gas Infrastructure Europe) AGSI+"

FLOWS_FILENAME = "flows.json"
FLOWS_DATASET_ID = "flows"
FLOWS_NAME = "Norwegian pipeline exports"
FLOWS_SOURCE_URL = "https://transparency.entsog.eu"

NETWORK_FILENAME = "network.geojson"
NETWORK_DATASET_ID = "network"
NETWORK_NAME = "Norwegian gas transport network"
NETWORK_SOURCE_URL = "https://factmaps.sodir.no"
# NLOD 2.0 section 5 (https://data.norge.no/nlod/en/2.0): name the licensor, refer to the licence with a link,
# link the source, and say clearly that the information was changed. Sodir states no wording of its own on
# https://factpages.sodir.no ("Use of content"), so this is the licence's default wording plus those parts.
NETWORK_CREDIT = (
    "Contains data under the Norwegian licence for Open Government data (NLOD) distributed by the Norwegian "
    "Offshore Directorate (Sodir), https://data.norge.no/nlod/en/2.0. Source: Sodir FactMaps, "
    "https://factmaps.sodir.no. Changed by North Sea Gas Monitor: geometry simplified and schematic lines added "
    "where Sodir has none."
)
# The brief's limit for the map file: 2 MB, taken as 2,000,000 bytes (the stricter reading).
NETWORK_MAX_BYTES = 2_000_000

NOMINATIONS_FILENAME = "nominations.json"
NOMINATIONS_DATASET_ID = "nominations"
NOMINATIONS_NAME = "Norwegian exit nominations, gas day in progress"
NOMINATIONS_SOURCE_URL = "https://umm.gassco.no/realTimeAtom.xml"
# Times that move without the data changing (the feed's <updated> moves every 5 minutes): not compared.
NOMINATIONS_TIME_FIELDS = frozenset({"generated_at", "as_of", "updated_at"})

PRICES_FILENAME = "prices.json"
PRICES_DATASET_ID = "prices"
PRICES_NAME = "TTF front-month gas price"
PRICES_SOURCE_URL = "https://finance.yahoo.com/quote/TTF%3DF/"
# How the site credits the series (Phase 2.5 brief): unofficial, so it says so. Same text as prices.json's label.
PRICES_CREDIT = PRICES_LABEL

EVENT_STUDY_FILENAME = "event_study.json"
EVENT_STUDY_DATASET_ID = "event_study"
EVENT_STUDY_NAME = "TTF around unplanned Norwegian outages (event study)"
# The method and every rule behind the numbers: the frozen specification, in the public repository.
EVENT_STUDY_SOURCE_URL = "https://github.com/Conrad288/north-sea-gas-monitor/blob/main/docs/analysis.md"
# Three sources feed the estimate. GIE's credit is required wherever AGSI+ data appears (the storage gap is built
# from it); the price series are unofficial, so that is said too.
EVENT_STUDY_CREDIT = (
    f"Outages: Gassco UMM / ACER REMIT · TTF, Brent and EUA prices: Yahoo Finance, unofficial · Storage gap: "
    f"{STORAGE_CREDIT}"
)

# A run whose outage step succeeded but that changed nothing else refreshes outages_checked_at only once the stored
# value is this old: at most 4 extra commits a day in a quiet stretch. The site warns past 7 h (web/src/map/outages.ts,
# CHECK_OVERDUE_HOURS): this refresh plus one hourly run, so a healthy quiet pipeline never trips it.
OUTAGES_CHECK_REFRESH = timedelta(hours=6)
# ... less this slack, because hourly runs do not start to the second: the stored times 2026-12-09T15:23:47Z and
# 16:23:42Z are 5 s short of an hour. Without it the sixth run would often be a few seconds short of 6 h, the refresh
# would slip to the seventh run, and the 7 h warning would show for the minutes that run takes to deploy.
OUTAGES_CHECK_SLACK = timedelta(minutes=10)

SIMULATOR_PARAMS_FILENAME = "simulator_params.json"
SIMULATOR_PARAMS_DATASET_ID = "simulator_params"
SIMULATOR_PARAMS_NAME = "Shock simulator inputs"
# Every number in it is traced in its capacities table and assumptions list; the config it is built from:
SIMULATOR_PARAMS_SOURCE_URL = "https://github.com/Conrad288/north-sea-gas-monitor/blob/main/pipeline/config/capacities.csv"
# Its sources: Gassco (capacity table, UMM technical capacities, nominations), GIE (the storage path: credit
# required), the event study.
SIMULATOR_PARAMS_CREDIT = (
    f"Capacities and nominations: Gassco · Storage: {STORAGE_CREDIT} · Price range: the event study on this site"
)

PRICE_OUTLOOK_FILENAME = "price_outlook.json"
PRICE_OUTLOOK_DATASET_ID = "price_outlook"
PRICE_OUTLOOK_NAME = "TTF price outlook (a range, not a prediction)"
# The method, the frozen specification and every rule behind the numbers, in the public repository.
PRICE_OUTLOOK_SOURCE_URL = "https://github.com/Conrad288/north-sea-gas-monitor/blob/main/docs/analysis.md"
# Built from the unofficial TTF series (said so) and, in the challenger, the storage gap (GIE credit required).
PRICE_OUTLOOK_CREDIT = f"TTF prices: Yahoo Finance (TTF=F), unofficial · Storage gap: {STORAGE_CREDIT}"

DataFile = (OutagesFile | StorageFile | FlowsFile | NetworkFile | NominationsFile | PricesFile | EventStudyFile
            | SimulatorParamsFile | PriceOutlookFile)


class NetworkTooLargeError(ValueError):
    """network.geojson would be bigger than NETWORK_MAX_BYTES; nothing was written."""


class PublishResult(NamedTuple):
    data_written: bool
    meta_written: bool


def publish_outages(outages: OutagesFile, public_dir: Path | None = None) -> PublishResult:
    """Write outages.json and merge its meta.json entry, unless nothing changed."""
    entry = DatasetMeta(
        name=OUTAGES_NAME,
        as_of=outages.as_of,
        source_url=OUTAGES_SOURCE_URL,
        history_source_url=OUTAGES_HISTORY_SOURCE_URL,
    )
    return _publish(public_dir or PUBLIC_DIR, OUTAGES_FILENAME, outages, OUTAGES_DATASET_ID, entry,
                    summary=f"{len(outages.records)} records")


def publish_storage(storage: StorageFile, public_dir: Path | None = None) -> PublishResult:
    """Write storage.json and merge its meta.json entry (with GIE's credit), unless nothing changed."""
    entry = DatasetMeta(
        name=STORAGE_NAME,
        as_of=storage.as_of,
        source_url=STORAGE_SOURCE_URL,
        credit=STORAGE_CREDIT,
    )
    return _publish(public_dir or PUBLIC_DIR, STORAGE_FILENAME, storage, STORAGE_DATASET_ID, entry,
                    summary=f"{len(storage.series)} gas days, {len(storage.by_country)} countries")


def publish_flows(flows: FlowsFile, public_dir: Path | None = None) -> PublishResult:
    """Write flows.json and merge its meta.json entry, unless nothing changed."""
    entry = DatasetMeta(name=FLOWS_NAME, as_of=flows.as_of, source_url=FLOWS_SOURCE_URL)
    return _publish(public_dir or PUBLIC_DIR, FLOWS_FILENAME, flows, FLOWS_DATASET_ID, entry,
                    summary=f"{len(flows.history)} gas days to {flows.latest_gas_day}, "
                            f"Norway total {flows.norway_total_mcmd} mcm/d")


def publish_nominations(nominations: NominationsFile, public_dir: Path | None = None) -> PublishResult:
    """Write nominations.json and its meta.json entry, unless the gas day and every value are unchanged.

    The feed's time moves every 5 minutes, so the times (NOMINATIONS_TIME_FIELDS) are left out of the comparison:
    a run with the same values keeps the file, its updated_at and its meta.json entry exactly as they are.
    """
    public_dir = public_dir or PUBLIC_DIR
    path = public_dir / NOMINATIONS_FILENAME
    if _same_content(path, nominations, ignore=NOMINATIONS_TIME_FIELDS):
        existing = NominationsFile.model_validate_json(path.read_bytes())
        meta = _read_meta(public_dir / META_FILENAME)
        if meta is not None and NOMINATIONS_DATASET_ID in meta.datasets:
            logger.info("%s unchanged (gas day %s, NCS %s mcm/d, values as of %s): not rewritten", path.name,
                        existing.gas_day, existing.ncs_total_mcmd, format_utc(existing.updated_at))
            return PublishResult(data_written=False, meta_written=False)
        nominations = existing  # meta.json lost its entry: restore it from the file, keep the file
    entry = DatasetMeta(name=NOMINATIONS_NAME, as_of=nominations.as_of, source_url=NOMINATIONS_SOURCE_URL)
    return _publish(public_dir, NOMINATIONS_FILENAME, nominations, NOMINATIONS_DATASET_ID, entry,
                    summary=f"gas day {nominations.gas_day}, NCS {nominations.ncs_total_mcmd} mcm/d, "
                            f"six points {nominations.norway_total_mcmd} mcm/d")


def publish_prices(prices: PricesFile, public_dir: Path | None = None) -> PublishResult:
    """Write prices.json and its meta.json entry (with the unofficial-source label as credit), unless unchanged."""
    entry = DatasetMeta(name=PRICES_NAME, as_of=prices.as_of, source_url=PRICES_SOURCE_URL, credit=PRICES_CREDIT)
    last = prices.series[-1]
    return _publish(public_dir or PUBLIC_DIR, PRICES_FILENAME, prices, PRICES_DATASET_ID, entry,
                    summary=f"{len(prices.series)} trading days to {last.date}, last close {last.close} EUR/MWh")


def publish_event_study(event_study: EventStudyFile, public_dir: Path | None = None) -> PublishResult:
    """Write event_study.json and its meta.json entry (with every source's credit, GIE's included), unless unchanged."""
    entry = DatasetMeta(name=EVENT_STUDY_NAME, as_of=event_study.as_of, source_url=EVENT_STUDY_SOURCE_URL,
                        credit=EVENT_STUDY_CREDIT)
    main = event_study.main
    return _publish(public_dir or PUBLIC_DIR, EVENT_STUDY_FILENAME, event_study, EVENT_STUDY_DATASET_ID, entry,
                    summary=f"main beta {main.beta.estimate:+.3f} [{main.beta.ci_low:+.3f}, {main.beta.ci_high:+.3f}] "
                            f"% per 10 mcm/d, n = {main.n}")


def publish_simulator_params(params: SimulatorParamsFile, public_dir: Path | None = None) -> PublishResult:
    """Write simulator_params.json and its meta.json entry (with GIE's credit), unless nothing but generated_at changed."""
    entry = DatasetMeta(name=SIMULATOR_PARAMS_NAME, as_of=params.as_of, source_url=SIMULATOR_PARAMS_SOURCE_URL,
                        credit=SIMULATOR_PARAMS_CREDIT)
    return _publish(public_dir or PUBLIC_DIR, SIMULATOR_PARAMS_FILENAME, params, SIMULATOR_PARAMS_DATASET_ID, entry,
                    summary=f"{len(params.nodes)} nodes, {len(params.edges)} edges, baseline from "
                            f"{params.baseline.start_day}, nominations gas day {params.nominations.gas_day}")


def publish_price_outlook(outlook: PriceOutlookFile, public_dir: Path | None = None) -> PublishResult:
    """Write price_outlook.json and its meta.json entry (with GIE's credit), unless nothing but generated_at changed."""
    entry = DatasetMeta(name=PRICE_OUTLOOK_NAME, as_of=outlook.as_of, source_url=PRICE_OUTLOOK_SOURCE_URL,
                        credit=PRICE_OUTLOOK_CREDIT)
    expiry = outlook.horizons[1]
    span = (f"to {expiry.target_date}: 80% {expiry.bands[1].low}-{expiry.bands[1].high} EUR/MWh" if expiry.h
            else "no range (the contract stops trading)")
    return _publish(public_dir or PUBLIC_DIR, PRICE_OUTLOOK_FILENAME, outlook, PRICE_OUTLOOK_DATASET_ID, entry,
                    summary=f"{outlook.contract.label} contract, close {outlook.close} on {outlook.close_date}, {span}, "
                            f"challenger shown: {outlook.challenger.shown}")


def network_bytes(network: NetworkFile) -> bytes:
    """network.geojson exactly as it would be written (compact JSON)."""
    return _to_bytes(network)


def publish_network(
    network: NetworkFile, public_dir: Path | None = None, max_bytes: int = NETWORK_MAX_BYTES
) -> PublishResult:
    """Write network.geojson and merge its meta.json entry (with Sodir's credit), unless nothing changed.

    The size is checked before anything is written: a file over max_bytes raises NetworkTooLargeError and both
    files stay as they were.
    """
    size = len(network_bytes(network))
    if size > max_bytes:
        raise NetworkTooLargeError(f"{NETWORK_FILENAME} would be {size:,} bytes, over the limit of {max_bytes:,}")
    entry = DatasetMeta(name=NETWORK_NAME, as_of=network.as_of, source_url=NETWORK_SOURCE_URL, credit=NETWORK_CREDIT)
    return _publish(public_dir or PUBLIC_DIR, NETWORK_FILENAME, network, NETWORK_DATASET_ID, entry,
                    summary=f"{len(network.features)} features, {size:,} bytes")


def _publish(
    public_dir: Path, filename: str, content: DataFile, dataset_id: str, entry: DatasetMeta, summary: str
) -> PublishResult:
    """Write one data file and its meta.json entry; both payloads are built before either file is touched.

    meta.json is also written when the data file is unchanged but its entry is missing or differs (for
    example a meta.json that was deleted).
    """
    data_path = public_dir / filename
    meta_path = public_dir / META_FILENAME

    existing = _read_meta(meta_path)
    datasets = dict(existing.datasets) if existing else {}
    data_changed = not _same_content(data_path, content)
    meta_changed = data_changed or datasets.get(dataset_id) != entry

    payloads: list[tuple[Path, bytes]] = []
    if data_changed:
        payloads.append((data_path, _to_bytes(content)))
    if meta_changed:
        meta = MetaFile(
            generated_at=content.generated_at,
            checked_at=existing.checked_at if existing else None,  # only mark_checked moves it
            outages_checked_at=existing.outages_checked_at if existing else None,  # only mark_outages_checked
            datasets={**datasets, dataset_id: entry},
        )
        # exclude_none: an optional field that is not set (checked_at, credit, history_source_url) is left out.
        payloads.append((meta_path, _to_bytes(meta, exclude_none=True)))
    for path, data in payloads:  # data file first, so meta.json never points at data not yet written
        _atomic_write(path, data)

    if data_changed:
        logger.info("Wrote %s: %s, as_of %s", data_path.name, summary, format_utc(content.as_of))
    else:
        logger.info("%s unchanged (%s, as_of %s): not rewritten", data_path.name, summary, format_utc(content.as_of))
    if meta_changed:
        logger.info("Wrote %s: datasets %s", meta_path.name, sorted({*datasets, dataset_id}))
    return PublishResult(data_written=data_changed, meta_written=meta_changed)


def mark_checked(checked_at: datetime, public_dir: Path | None = None) -> bool:
    """Set meta.json's checked_at (whole seconds, UTC), keeping everything else; True if the file changed.

    Called by the daily job after a run in which at least one dataset succeeded, whether or not its data
    changed. generated_at is not touched: it stays the time of the last data change. That success means
    meta.json was written or already held the dataset's entry, so a missing file is an error here.
    """
    meta_path = (public_dir or PUBLIC_DIR) / META_FILENAME
    existing = _read_meta(meta_path)
    if existing is None:
        raise FileNotFoundError(f"{meta_path} does not exist, so there is no dataset to mark as checked")
    # model_validate (not model_copy) so the new value goes through the UtcDatetime check.
    meta = MetaFile.model_validate(
        {**existing.model_dump(), "checked_at": checked_at.replace(microsecond=0)}
    )
    if meta == existing:
        logger.info("%s checked_at already %s: not rewritten", meta_path.name, format_utc(meta.checked_at))
        return False
    _atomic_write(meta_path, _to_bytes(meta, exclude_none=True))
    logger.info("Wrote %s: checked_at %s", meta_path.name, format_utc(meta.checked_at))
    return True


def mark_outages_checked(
    checked_at: datetime, *, other_changes: bool, public_dir: Path | None = None
) -> bool:
    """Set meta.json's outages_checked_at after an hourly run whose outage step succeeded; True if written.

    `other_changes`: this run already changed a committed file (outages.json, nominations.json, meta.json, the UMM
    store or the nominations history), so the run commits anyway and the fresh time costs no extra commit: it is
    always written. Otherwise it is written only if the stored time is missing or at least OUTAGES_CHECK_REFRESH
    less OUTAGES_CHECK_SLACK old (5 h 50 min: the sixth hourly run, even one that starts a few seconds early), so a
    quiet hour commits nothing. Whole seconds, UTC; everything else in meta.json is kept.
    """
    meta_path = (public_dir or PUBLIC_DIR) / META_FILENAME
    existing = _read_meta(meta_path)
    if existing is None:
        raise FileNotFoundError(f"{meta_path} does not exist, so there is no outages entry to mark as checked")
    checked_at = checked_at.replace(microsecond=0)
    previous = existing.outages_checked_at
    due = OUTAGES_CHECK_REFRESH - OUTAGES_CHECK_SLACK
    if not other_changes and previous is not None and checked_at - previous < due:
        logger.info("%s outages_checked_at %s is less than %s old and nothing else changed: not rewritten",
                    meta_path.name, format_utc(previous), due)
        return False
    meta = MetaFile.model_validate({**existing.model_dump(), "outages_checked_at": checked_at})
    if meta == existing:
        return False
    _atomic_write(meta_path, _to_bytes(meta, exclude_none=True))
    logger.info("Wrote %s: outages_checked_at %s", meta_path.name, format_utc(checked_at))
    return True


def _read_meta(path: Path) -> MetaFile | None:
    """An existing meta.json (None if there is none yet)."""
    if not path.exists():
        return None
    try:
        return MetaFile.model_validate_json(path.read_bytes())
    except ValidationError as exc:
        raise ValueError(
            f"{path} does not match the MetaFile contract, so it cannot be merged without risking other "
            f"datasets' entries. Fix or remove it first. {exc}"
        ) from exc


def _same_content(path: Path, content: DataFile, ignore: frozenset[str] = frozenset({"generated_at"})) -> bool:
    """True if the file on disk equals `content` in everything but the `ignore` fields (default: generated_at)."""
    if not path.exists():
        return False
    try:
        existing = type(content).model_validate_json(path.read_bytes())
    except ValidationError:
        logger.warning("%s does not match the %s contract; it will be replaced", path, type(content).__name__)
        return False
    return existing.model_copy(update={name: getattr(content, name) for name in ignore}) == content


def _to_bytes(model: DataFile | MetaFile, *, exclude_none: bool = False) -> bytes:
    # Data files keep None as null (storage.json bands, flows.json days without a value, a group's geometry).
    # network.geojson is compact, without indentation: it is the one large file, and the site loads it whole.
    indent = None if isinstance(model, NetworkFile) else 2
    return (model.model_dump_json(indent=indent, exclude_none=exclude_none) + "\n").encode("utf-8")


def _atomic_write(path: Path, data: bytes) -> None:
    """Temp file in the same folder, then os.replace: the same step the UMM store uses (sources/gassco.py)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
