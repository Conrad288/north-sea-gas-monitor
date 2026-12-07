"""Gassco live outage messages (UMMs) from the public Atom feed at https://umm.gassco.no/atom.xml.

Why the Atom feed: Gassco's HTML pages and archive sit behind F5 bot protection that blocks Python
clients (Phase 0, notebooks/00_data_check.ipynb), so they are never scraped and /details is never called.
The feed is served without it. Each <entry> carries, as CDATA text in its <summary>, the full REMIT UMM
XML document of one published message (ACER gas schema V2).

Why a committed store: the feed only holds very recently published messages (0 entries on 2026-11-30,
1 on 2026-12-07), so a message that is not captured while it is in the feed is gone from this source.
The hourly job appends every new message to data/history/gassco_umm_messages.csv, which is committed for
the same reason as the ENTSOG snapshot: the source deletes the data. History from before the store
started comes from the ACER export (Phase 1.2). How long messages stay in the feed is measured by
scripts/probe_gassco_atom_retention.py.

Flow: fetch_atom() -> parse_atom() -> update_store(). Fetch and parse raise on anything unexpected and
finish before the store is opened, so a bad response never reaches the store.

All XML from the internet is parsed with defusedxml (entity-expansion and external-entity attacks).
"""

from __future__ import annotations

import csv
import io
import logging
import math
import os
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring

from pipeline.models import UmmMessage, parse_utc, split_message_id

if TYPE_CHECKING:  # type hints only; parsing always goes through defusedxml above
    from xml.etree.ElementTree import Element

logger = logging.getLogger(__name__)

ATOM_URL = "https://umm.gassco.no/atom.xml"
USER_AGENT = "north-sea-gas-monitor/0.1 (student portfolio project; Gassco UMM Atom feed, hourly)"
TIMEOUT_S = 30.0
# Same retry policy as notebook 00's entsog_get: rate limiting and server errors are worth retrying.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "gassco"  # gitignored cache of every response
STORE_PATH = REPO_ROOT / "data" / "history" / "gassco_umm_messages.csv"  # committed store

# Namespaces, as declared in the real feed (data/raw/datacheck/gassco_atom.xml, 2026-12-07).
ATOM_NS = "{http://www.w3.org/2005/Atom}"
GAS_NS = "{http://www.acer.europa.eu/REMIT/REMITUMMGasSchema_V2.xsd}"
COMMON_NS = "{http://www.acer.europa.eu/REMIT/REMITUMMCommonSchema_V1.xsd}"

# Every element seen in the real feed. Anything else is logged as "not parsed" (never guessed at),
# so a new element such as a remarks field shows up in the job log the first time it appears.
_KNOWN_CHILDREN: dict[str, set[str]] = {
    "UMM": {
        GAS_NS + name
        for name in (
            "messageId", "event", "unavailabilityType", "publicationDateTime", "capacity",
            "unavailabilityReason", "balancingZone", "affectedAsset", "marketParticipant",
        )
    },
    "event": {GAS_NS + n for n in ("eventStatus", "eventType", "eventStart", "eventStop")},
    "capacity": {
        GAS_NS + n
        for n in ("unitMeasure", "unavailableCapacity", "availableCapacity", "technicalCapacity")
    },
    "affectedAsset": {COMMON_NS + "name"},
    "marketParticipant": {COMMON_NS + "name", COMMON_NS + "eic"},
}

_MULTI_INTERVAL_HINT = (
    "Only one <capacity> block per message has been seen in the feed. A message with several needs "
    "interval_index support in this parser; keeping the first would silently drop intervals. "
    "The raw response is cached in data/raw/gassco/."
)


class GasscoFeedError(RuntimeError):
    """The response is not the Gassco Atom feed, or a UMM in it has a shape this parser has not seen."""


# ---------------------------------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------------------------------


def fetch_atom(
    client: httpx.Client | None = None,
    *,
    raw_dir: Path | None = None,
    retries: int = 4,
    backoff_s: float = 2.0,
) -> str:
    """Download the feed and return its text. Every response, including retried ones, is cached first.

    Retry policy is notebook 00's `entsog_get`: 429 and 5xx are retried with exponential back-off
    (2, 4, 8, 16 s), each retry is logged, and after the last one the HTTP error is raised. Redirects are
    not followed: the feed answers directly, and the redirects seen on umm.gassco.no lead to the
    disclaimer or bot-protection pages, which are not the feed.
    """
    raw_dir = raw_dir or RAW_DIR
    owns_client = client is None
    if client is None:
        client = httpx.Client(
            timeout=TIMEOUT_S, follow_redirects=False, headers={"User-Agent": USER_AGENT}
        )
    try:
        for attempt in range(retries + 1):
            resp = client.get(ATOM_URL)
            cache_path = _cache_response(resp.content, raw_dir)
            if resp.status_code not in RETRY_STATUSES or attempt == retries:
                break
            wait_s = backoff_s * 2**attempt
            logger.warning(
                "Gassco Atom HTTP %d: retry %d/%d in %.0f s (response cached at %s)",
                resp.status_code, attempt + 1, retries, wait_s, cache_path,
            )
            time.sleep(wait_s)
    finally:
        if owns_client:
            client.close()
    resp.raise_for_status()
    logger.info(
        "Fetched %s: HTTP %d, %d bytes, cached at %s",
        ATOM_URL, resp.status_code, len(resp.content), cache_path,
    )
    return resp.text


def _cache_response(content: bytes, raw_dir: Path) -> Path:
    """Write the raw body to data/raw/gassco/atom_<UTC timestamp>.xml, never overwriting a file."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = raw_dir / f"atom_{stamp}.xml"
    n = 1
    while path.exists():  # two fetches in the same second (e.g. the probe and the hourly job)
        path = raw_dir / f"atom_{stamp}_{n}.xml"
        n += 1
    path.write_bytes(content)
    return path


# ---------------------------------------------------------------------------------------------------
# Parse
# ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AtomEntry:
    """The Atom envelope of one message; `summary` is the embedded UMM XML document as text."""

    entry_id: str
    title: str
    updated: str  # as published, e.g. "2026-12-07T06:52:31Z"
    link: str | None  # https://umm.gassco.no/details?id=<uuid>
    summary: str


@dataclass(frozen=True)
class AtomFeed:
    updated: str  # feed-level <updated>, as published
    entries: list[AtomEntry]


def parse_atom(xml_text: str) -> list[UmmMessage]:
    """Parse a Gassco Atom response into one UmmMessage per published UMM.

    Returns an empty list only for a well-formed Atom feed with no entries (the normal state of this
    feed). Anything else that is not the feed (an HTML or bot-protection page, a truncated body, an entry
    without a UMM) raises GasscoFeedError.
    """
    feed = parse_feed(xml_text)
    messages: list[UmmMessage] = []
    for entry in feed.entries:
        messages.extend(parse_umm_document(entry.summary, details_url=entry.link))
    return messages


def parse_feed(xml_text: str) -> AtomFeed:
    """Parse the Atom envelope only. Raises GasscoFeedError if the text is not an Atom feed.

    An HTML page such as F5's "Request Rejected" is usually not well-formed XML and fails to parse; if
    it is well-formed, its root is <html>, not <feed>. Either way the caller gets an error, not [].
    """
    if not xml_text.strip():
        raise GasscoFeedError("Empty response body: expected the Gassco Atom feed")
    root = _parse_xml(xml_text, what="Response")
    if root.tag != ATOM_NS + "feed":
        raise GasscoFeedError(
            f"Response is XML but not an Atom feed: root element is {root.tag!r}. "
            f"Starts with: {_preview(xml_text)}"
        )
    updated = _required_text(root, ATOM_NS + "updated", "Atom feed")
    entries = [_parse_entry(entry, i) for i, entry in enumerate(root.findall(ATOM_NS + "entry"))]
    return AtomFeed(updated=updated, entries=entries)


def _parse_entry(entry: Element, index: int) -> AtomEntry:
    where = f"Atom entry {index}"
    entry_id = _required_text(entry, ATOM_NS + "id", where)
    where = f"Atom entry {entry_id}"
    # Atom: a <link> without rel means rel="alternate". Gassco's points at /details?id=<uuid>.
    alternates = [
        link.get("href")
        for link in entry.findall(ATOM_NS + "link")
        if link.get("rel", "alternate") == "alternate"
    ]
    return AtomEntry(
        entry_id=entry_id,
        title=(entry.findtext(ATOM_NS + "title") or "").strip(),
        updated=_required_text(entry, ATOM_NS + "updated", where),
        link=alternates[0] if alternates else None,
        summary=_required_text(entry, ATOM_NS + "summary", where),
    )


def parse_umm_document(umm_xml: str, details_url: str | None = None) -> list[UmmMessage]:
    """Parse one embedded REMITUrgentMarketMessages document into its UMM records.

    The root element's name is plural, so every <UMM> child is parsed (the feed has only been seen with
    one). A document with no <UMM> raises: an entry that yields nothing is a broken entry.
    """
    root = _parse_xml(umm_xml, what="Embedded UMM document")
    if root.tag != GAS_NS + "REMITUrgentMarketMessages":
        raise GasscoFeedError(f"Embedded document has root {root.tag!r}, expected REMITUrgentMarketMessages")
    _warn_unknown_children(root, {GAS_NS + "UMM"}, "REMITUrgentMarketMessages")
    umms = root.findall(GAS_NS + "UMM")
    if not umms:
        raise GasscoFeedError("Embedded UMM document contains no <UMM> element")
    return [_parse_umm(umm, details_url) for umm in umms]


def _parse_umm(umm: Element, details_url: str | None) -> UmmMessage:
    message_id = _required_text(umm, GAS_NS + "messageId", "UMM")
    where = f"UMM {message_id}"
    _warn_unknown_children(umm, _KNOWN_CHILDREN["UMM"], where)

    event = _exactly_one(umm, GAS_NS + "event", where)
    capacity = _exactly_one(umm, GAS_NS + "capacity", where, hint=_MULTI_INTERVAL_HINT)
    asset = _exactly_one(umm, GAS_NS + "affectedAsset", where)
    participants = umm.findall(GAS_NS + "marketParticipant")
    if len(participants) > 1:
        raise GasscoFeedError(f"{where}: expected at most one <marketParticipant>, found {len(participants)}")
    participant = participants[0] if participants else None
    for name, element in (("event", event), ("capacity", capacity), ("affectedAsset", asset),
                          ("marketParticipant", participant)):
        if element is not None:
            _warn_unknown_children(element, _KNOWN_CHILDREN[name], f"{where} <{name}>")

    try:
        thread_id, incident_id, version = split_message_id(message_id)
        return UmmMessage(
            source="gassco_atom",
            message_id=message_id,
            thread_id=thread_id,
            incident_id=incident_id,
            version=version,
            interval_index=0,  # one <capacity> block per message, enforced above
            published_at_utc=parse_utc(_required_text(umm, GAS_NS + "publicationDateTime", where)),
            event_status=_required_text(event, GAS_NS + "eventStatus", where),
            unavailability_type=_required_text(umm, GAS_NS + "unavailabilityType", where),
            event_type=_required_text(event, GAS_NS + "eventType", where),
            event_start_utc=parse_utc(_required_text(event, GAS_NS + "eventStart", where)),
            event_stop_utc=parse_utc(_required_text(event, GAS_NS + "eventStop", where)),
            asset_name=_required_text(asset, COMMON_NS + "name", where),
            unit=_required_text(capacity, GAS_NS + "unitMeasure", where),
            unavailable_capacity=_number(capacity, "unavailableCapacity", where),
            available_capacity=_number(capacity, "availableCapacity", where),
            technical_capacity=_number(capacity, "technicalCapacity", where),
            reason=_optional_text(umm, GAS_NS + "unavailabilityReason"),
            balancing_zones=[
                zone.text.strip()
                for zone in umm.findall(GAS_NS + "balancingZone")
                if zone.text and zone.text.strip()
            ],
            market_participant_eic=(
                _optional_text(participant, COMMON_NS + "eic") if participant is not None else None
            ),
            details_url=details_url,
        )
    except ValueError as exc:  # includes pydantic.ValidationError and bad timestamps / message ids
        raise GasscoFeedError(f"{where}: {exc}") from exc


def _parse_xml(text: str, what: str) -> Element:
    try:
        return fromstring(text.strip())
    except (ParseError, DefusedXmlException) as exc:
        raise GasscoFeedError(
            f"{what} is not well-formed XML ({exc}); is it an HTML or bot-protection page? "
            f"Starts with: {_preview(text)}"
        ) from exc


def _exactly_one(parent: Element, tag: str, where: str, hint: str = "") -> Element:
    found = parent.findall(tag)
    if len(found) != 1:
        raise GasscoFeedError(
            f"{where}: expected exactly one <{_local(tag)}>, found {len(found)}. {hint}".rstrip()
        )
    return found[0]


def _required_text(parent: Element, tag: str, where: str) -> str:
    text = parent.findtext(tag)
    if text is None or not text.strip():
        raise GasscoFeedError(f"{where}: missing or empty <{_local(tag)}>")
    return text.strip()


def _optional_text(parent: Element, tag: str) -> str | None:
    text = parent.findtext(tag)
    return text.strip() if text and text.strip() else None


def _number(parent: Element, local_name: str, where: str) -> float:
    """Parse a capacity value as published: the sign is kept, nothing is rounded or converted."""
    text = _required_text(parent, GAS_NS + local_name, where)
    try:
        value = float(text)
    except ValueError:
        raise GasscoFeedError(f"{where}: <{local_name}> is not a number: {text!r}") from None
    if not math.isfinite(value):
        raise GasscoFeedError(f"{where}: <{local_name}> is not finite: {text!r}")
    return value


def _warn_unknown_children(element: Element, known: set[str], where: str) -> None:
    unknown = sorted({_local(child.tag) for child in element if child.tag not in known})
    if unknown:
        logger.warning("%s: element(s) not parsed (not seen before): %s", where, ", ".join(unknown))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _preview(text: str, n: int = 200) -> str:
    return repr(text.strip()[:n])


# ---------------------------------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------------------------------


class StoreUpdate(NamedTuple):
    new_rows: int
    total_rows: int


def update_store(messages: Iterable[UmmMessage], path: Path | None = None) -> StoreUpdate:
    """Append messages that are not in the store yet. Idempotent: re-ingesting a feed changes nothing.

    Key: (message_id, interval_index). A stored row is never rewritten. If the feed shows a stored key
    with different content, that is logged as a warning and the stored row is kept: REMIT publishes
    every change as a new version with a new messageId, so a changed row would be a source anomaly
    worth seeing, not something to overwrite quietly.

    Existing bytes are copied unchanged and new rows go after them, in a temp file in the same folder
    that then replaces the store in one step (os.replace), so a crash leaves the old file or the new
    one, never half of one. When there is nothing new the file is not touched at all.
    """
    path = path or STORE_PATH
    columns = UmmMessage.csv_columns()
    existing = path.read_bytes() if path.exists() else b""
    stored_rows = _read_store(existing, columns, path)
    known = {(row["message_id"], row["interval_index"]): row for row in stored_rows}

    new_rows: list[dict[str, str]] = []
    ordered = sorted(messages, key=lambda m: (m.published_at_utc, m.message_id, m.interval_index))
    for message in ordered:
        row = message.to_csv_row()
        key = (row["message_id"], row["interval_index"])
        if key in known:
            if known[key] != row:
                changed = [c for c in columns if known[key][c] != row[c]]
                logger.warning(
                    "%s interval %s is already stored but now differs in %s; kept the stored row",
                    key[0], key[1], ", ".join(changed),
                )
            continue
        known[key] = row
        new_rows.append(row)

    if existing and not new_rows:
        return StoreUpdate(new_rows=0, total_rows=len(stored_rows))

    # Match the file's line ending: with git's autocrlf on Windows the checkout may hold CRLF.
    newline = "\r\n" if b"\r\n" in existing else "\n"
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator=newline)
    if not existing:
        writer.writeheader()
    writer.writerows(new_rows)
    prefix = existing if not existing or existing.endswith(b"\n") else existing + newline.encode()
    _atomic_write(path, prefix + buffer.getvalue().encode("utf-8"))
    return StoreUpdate(new_rows=len(new_rows), total_rows=len(stored_rows) + len(new_rows))


def _read_store(existing: bytes, columns: list[str], path: Path) -> list[dict[str, str]]:
    if not existing:
        return []
    reader = csv.DictReader(io.StringIO(existing.decode("utf-8"), newline=""))
    if reader.fieldnames != columns:
        raise RuntimeError(
            f"{path} has columns {reader.fieldnames}, but UmmMessage now has {columns}. "
            "Migrate the store before appending to it."
        )
    return list(reader)


def _atomic_write(path: Path, data: bytes) -> None:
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
