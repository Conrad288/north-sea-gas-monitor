"""Write the public JSON the site reads: one data file per dataset plus its entry in meta.json.

Datasets so far: outages.json (hourly job), storage.json and flows.json (daily job).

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
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from pipeline.models import DatasetMeta, FlowsFile, MetaFile, OutagesFile, StorageFile, format_utc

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

DataFile = OutagesFile | StorageFile | FlowsFile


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


def _publish(
    public_dir: Path, filename: str, content: DataFile, dataset_id: str, entry: DatasetMeta, summary: str
) -> PublishResult:
    """Write one data file and its meta.json entry; both payloads are built before either file is touched.

    meta.json is also written when the data file is unchanged but its entry is missing or differs (for
    example a meta.json that was deleted).
    """
    data_path = public_dir / filename
    meta_path = public_dir / META_FILENAME

    datasets = _read_meta_datasets(meta_path)
    data_changed = not _same_content(data_path, content)
    meta_changed = data_changed or datasets.get(dataset_id) != entry

    payloads: list[tuple[Path, bytes]] = []
    if data_changed:
        payloads.append((data_path, _to_bytes(content)))
    if meta_changed:
        meta = MetaFile(generated_at=content.generated_at, datasets={**datasets, dataset_id: entry})
        # exclude_none: an optional entry field that is not set (credit, history_source_url) is left out.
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


def _read_meta_datasets(path: Path) -> dict[str, DatasetMeta]:
    """The dataset entries of an existing meta.json ({} if there is none yet)."""
    if not path.exists():
        return {}
    try:
        return dict(MetaFile.model_validate_json(path.read_bytes()).datasets)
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
    # Data files keep None as null (storage.json bands, flows.json days without a value).
    return (model.model_dump_json(indent=2, exclude_none=exclude_none) + "\n").encode("utf-8")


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
