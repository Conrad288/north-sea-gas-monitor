"""Write the public JSON the site reads: one data file per dataset plus its entry in meta.json.

Datasets so far: outages.json (hourly job), storage.json and flows.json (daily job), network.geojson (the
topology job, run by hand).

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
"""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from pipeline.models import DatasetMeta, FlowsFile, MetaFile, NetworkFile, OutagesFile, StorageFile, format_utc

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

DataFile = OutagesFile | StorageFile | FlowsFile | NetworkFile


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


def _same_content(path: Path, content: DataFile) -> bool:
    """True if the file on disk equals `content` in everything but generated_at."""
    if not path.exists():
        return False
    try:
        existing = type(content).model_validate_json(path.read_bytes())
    except ValidationError:
        logger.warning("%s does not match the %s contract; it will be replaced", path, type(content).__name__)
        return False
    return existing.model_copy(update={"generated_at": content.generated_at}) == content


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
