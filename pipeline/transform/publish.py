"""Write the public JSON the site reads: data/public/outages.json and the outages entry of meta.json.

Why this care: the site reads only these files (CLAUDE.md), so each must always be complete and valid.
Both files are built and validated against their pydantic contracts (pipeline/models.py) in memory
before anything is written. Each is then written to a temp file in the same folder and swapped in with
os.replace, so a crash leaves the old file or the new one, never half of one.

meta.json is shared by every dataset. Only the "outages" entry and generated_at are replaced; the other
datasets' entries are kept. A meta.json that does not match the contract raises and nothing is written:
rewriting a file we cannot read could drop another dataset's entry.

A run whose outages content (as_of and records) equals the file on disk writes nothing, so generated_at
keeps the time of the last real change. Without this the hourly job would rewrite, and commit, both
files every hour even when Gassco published nothing.
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import NamedTuple

from pydantic import ValidationError

from pipeline.models import DatasetMeta, MetaFile, OutagesFile, format_utc

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DIR = REPO_ROOT / "data" / "public"
OUTAGES_FILENAME = "outages.json"
META_FILENAME = "meta.json"

OUTAGES_DATASET_ID = "outages"
OUTAGES_NAME = "Norwegian gas outages (UMM)"
OUTAGES_SOURCE_URL = "https://umm.gassco.no"  # live messages: the Atom feed on this site
OUTAGES_HISTORY_SOURCE_URL = "https://remitportal.acer.europa.eu/portal/inside-information-access"


class PublishResult(NamedTuple):
    outages_written: bool
    meta_written: bool


def publish_outages(outages: OutagesFile, public_dir: Path | None = None) -> PublishResult:
    """Write outages.json and merge its entry into meta.json, unless nothing changed.

    meta.json is also written when outages.json is unchanged but its entry is missing or differs (for
    example a meta.json that was deleted). Both payloads are built before either file is touched.
    """
    public_dir = public_dir or PUBLIC_DIR
    outages_path = public_dir / OUTAGES_FILENAME
    meta_path = public_dir / META_FILENAME

    datasets = _read_meta_datasets(meta_path)
    entry = DatasetMeta(
        name=OUTAGES_NAME,
        as_of=outages.as_of,
        source_url=OUTAGES_SOURCE_URL,
        history_source_url=OUTAGES_HISTORY_SOURCE_URL,
    )
    outages_changed = not _same_outages(outages_path, outages)
    meta_changed = outages_changed or datasets.get(OUTAGES_DATASET_ID) != entry

    payloads: list[tuple[Path, bytes]] = []
    if outages_changed:
        payloads.append((outages_path, _to_bytes(outages)))
    if meta_changed:
        meta = MetaFile(generated_at=outages.generated_at, datasets={**datasets, OUTAGES_DATASET_ID: entry})
        payloads.append((meta_path, _to_bytes(meta)))
    for path, data in payloads:  # outages.json first, so meta.json never points at data not yet written
        _atomic_write(path, data)

    if outages_changed:
        logger.info("Wrote %s: %d records, as_of %s", outages_path.name, len(outages.records),
                    format_utc(outages.as_of))
    else:
        logger.info("%s unchanged (%d records, as_of %s): not rewritten", outages_path.name,
                    len(outages.records), format_utc(outages.as_of))
    if meta_changed:
        logger.info("Wrote %s: datasets %s", meta_path.name, sorted({*datasets, OUTAGES_DATASET_ID}))
    return PublishResult(outages_written=outages_changed, meta_written=meta_changed)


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


def _same_outages(path: Path, outages: OutagesFile) -> bool:
    """True if the file on disk has the same as_of and records (generated_at is ignored)."""
    if not path.exists():
        return False
    try:
        existing = OutagesFile.model_validate_json(path.read_bytes())
    except ValidationError:
        logger.warning("%s does not match the OutagesFile contract; it will be replaced", path)
        return False
    return existing.as_of == outages.as_of and existing.records == outages.records


def _to_bytes(model: OutagesFile | MetaFile) -> bytes:
    # exclude_none: an optional field that is not set (history_source_url) is left out, not written as null.
    return (model.model_dump_json(indent=2, exclude_none=True) + "\n").encode("utf-8")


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
