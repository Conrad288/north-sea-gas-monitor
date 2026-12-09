"""Gassco's same-day exit nominations from the public Atom feed at https://umm.gassco.no/realTimeAtom.xml.

What it is (Gassco, "Principles for publication on umm.gassco.no", section 2, 2022-11-01): "Publication of daily
aggregated nomination for current gasday, updated every 5 minutes", per exit: Dornum, the Europipe Metering
Station (the feed calls it Emden), Nybro, Dunkerque, Zeebrugge, Easington, St Fergus/Vesterled, the aggregated
entry into the UK SEGAL system (Gjøa Gas Pipe, Knarr Gas Pipeline and Tampen Link), other exit points (field
injection points and Norwegian exit points), and the sum of exit nominations on the NCS.

The feed's shape, from scripts/probe_gassco_nominations.py (2026-12-09, output in the Phase 2.5 report): an Atom
<feed> with <title>, <id>, <updated> and ten <entry> elements, each with <title> ("Exit Nomination Dornum (MSm3)"),
<author><name>Gassco AS</name></author>, <id> (a urn:uuid that changes with every update), <updated> (the same as
the feed's) and <content> (the value as text, e.g. "67.59"). No gas day is stated in the feed: it is the gas day in
progress at <updated>, which moves every 5 minutes whether or not a value changed.

Unit: the titles say MSm3, and the values are daily totals for the gas day, so MSm3/d = million standard cubic
metres (15 °C, 1.01325 bar) per day. That is the mcm/d of this site (pipeline/config/points.yaml, conversion:
flows are converted to Sm3 so that they compare with Gassco's UMMs and nominations), so no factor is applied.

Why the Atom feed and not the page: umm.gassco.no's pages sit behind a terms click-through and F5 bot protection
(Phase 0); the feed is served without either, like the outage feed (pipeline/sources/gassco.py).

The feed holds only the current gas day, so the hourly job keeps a committed daily history
(data/history/gassco_nominations_daily.csv, update_history): the last value seen for a gas day, which can be up to
an hour before the day ended (the job runs at hh:23; renominations after that are not seen).

Fail loudly: a response that is not this feed, a missing or unknown entry title, a value that is not a finite
number >= 0, entries with different <updated> times, or a feed whose <updated> is more than MAX_FEED_AGE old (or in
the future) raises NominationsFeedError, and nothing is written.
"""

from __future__ import annotations

import csv
import io
import logging
import math
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring

from pipeline.models import format_utc

logger = logging.getLogger(__name__)

FEED_URL = "https://umm.gassco.no/realTimeAtom.xml"
USER_AGENT = "north-sea-gas-monitor/0.1 (student portfolio project; Gassco realTimeAtom nominations, hourly)"
TIMEOUT_S = 30.0
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})  # as the outage feed (sources/gassco.py)

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw" / "gassco_nominations"  # gitignored cache of every response
HISTORY_PATH = REPO_ROOT / "data" / "history" / "gassco_nominations_daily.csv"  # committed

ATOM_NS = "{http://www.w3.org/2005/Atom}"
FEED_TITLE = "Real-time nomination information at umm.gassco.no"
# A gas day runs 06:00-06:00 CET/CEST (CLAUDE.md); Europe/Brussels as in pipeline/transform/flows.py.
GAS_DAY_TZ = ZoneInfo("Europe/Brussels")
GAS_DAY_START_HOURS = 6
# Gassco updates the feed every 5 minutes (it did, every 5 minutes, through the 2026-12-09 probe samples). A feed
# older than this is stuck, and its gas day may be over: fail rather than publish it as today's.
MAX_FEED_AGE = timedelta(hours=3)
MAX_CLOCK_SKEW = timedelta(minutes=10)  # a feed time this far ahead of our clock is wrong, not early

# Every entry title the feed has, in its order, and what it is. The id of a landing point is points.yaml's; SEGAL and
# "other" keep their own rows; the NCS sum is a total, not an exit. Any other title, or a missing one, fails.
NCS_SUM_ID = "ncs-total"
TITLE_IDS: dict[str, str] = {
    "Exit Nomination Dornum (MSm3)": "dornum",
    "Exit Nomination Emden (MSm3)": "emden",
    "Exit Nomination Nybro (MSm3)": "nybro",
    "Exit Nomination Dunkerque (MSm3)": "dunkerque",
    "Exit Nomination Zeebrugge (MSm3)": "zeebrugge",
    "Exit Nomination Easington (MSm3)": "easington",
    "Exit Nomination St.Fergus (MSm3)": "st-fergus",
    "Exit Nomination Fields Delivering into SEGAL (MSm3)": "segal",
    "Exit Nomination Other Exit Nominations (MSm3)": "other",
    "Exit Nomination Sum Exit Nominations NCS (MSm3)": NCS_SUM_ID,
}

HISTORY_COLUMNS = ["gas_day", "exit_id", "gassco_name", "nomination_mcmd", "updated_at"]


class NominationsFeedError(RuntimeError):
    """The response is not Gassco's nominations feed, or the feed has a shape or time this module does not accept."""


@dataclass(frozen=True)
class NominationValue:
    id: str  # TITLE_IDS value
    gassco_name: str  # the entry title as published
    mcmd: float  # the <content> value as published


@dataclass(frozen=True)
class NominationsSnapshot:
    """One read of the feed: every entry, the feed time, and the gas day it refers to."""

    updated_at: datetime  # the feed's <updated>, UTC
    gas_day: date  # the gas day in progress at updated_at
    values: list[NominationValue]  # in the feed's order, the NCS sum included

    def by_id(self) -> dict[str, NominationValue]:
        return {v.id: v for v in self.values}


def gas_day_at(moment: datetime) -> date:
    """The gas day in progress at a moment: its date in CET/CEST, minus one day before 06:00."""
    return (moment.astimezone(GAS_DAY_TZ) - timedelta(hours=GAS_DAY_START_HOURS)).date()


# ---------------------------------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------------------------------


def fetch_feed(
    client: httpx.Client | None = None,
    *,
    raw_dir: Path | None = None,
    retries: int = 4,
    backoff_s: float = 2.0,
) -> str:
    """Download the feed and return its text; every response is cached first (data/raw/gassco_nominations/).

    The outage feed's policy (sources/gassco.py fetch_atom): 429 and 5xx retried with back-off (2, 4, 8, 16 s), no
    redirects followed (umm.gassco.no redirects lead to the disclaimer or bot-protection pages, not the feed).
    """
    raw_dir = raw_dir or RAW_DIR
    owns_client = client is None
    if client is None:
        client = httpx.Client(timeout=TIMEOUT_S, follow_redirects=False, headers={"User-Agent": USER_AGENT})
    try:
        for attempt in range(retries + 1):
            resp = client.get(FEED_URL)
            cache_path = _cache_response(resp.content, raw_dir)
            if resp.status_code not in RETRY_STATUSES or attempt == retries:
                break
            wait_s = backoff_s * 2**attempt
            logger.warning("Gassco nominations HTTP %d: retry %d/%d in %.0f s (cached at %s)",
                           resp.status_code, attempt + 1, retries, wait_s, cache_path)
            time.sleep(wait_s)
    finally:
        if owns_client:
            client.close()
    resp.raise_for_status()
    logger.info("Fetched %s: HTTP %d, %d bytes, cached at %s", FEED_URL, resp.status_code, len(resp.content), cache_path)
    return resp.text


def _cache_response(content: bytes, raw_dir: Path) -> Path:
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = raw_dir / f"realTimeAtom_{stamp}.xml"
    n = 1
    while path.exists():
        path = raw_dir / f"realTimeAtom_{stamp}_{n}.xml"
        n += 1
    path.write_bytes(content)
    return path


# ---------------------------------------------------------------------------------------------------
# Parse
# ---------------------------------------------------------------------------------------------------


def parse_feed(xml_text: str, now: datetime) -> NominationsSnapshot:
    """Parse the feed into a snapshot; raise NominationsFeedError on anything not seen in the real feed.

    `now` is the run's clock (UTC), used only for the age check: a feed whose <updated> is more than MAX_FEED_AGE
    before it, or more than MAX_CLOCK_SKEW after it, is refused.
    """
    if not xml_text.strip():
        raise NominationsFeedError("Empty response body: expected Gassco's realTimeAtom feed")
    try:
        root = fromstring(xml_text.strip())
    except (ParseError, DefusedXmlException) as exc:
        raise NominationsFeedError(
            f"Response is not well-formed XML ({exc}); a bot-protection or disclaimer page? "
            f"Starts with: {xml_text.strip()[:200]!r}"
        ) from exc
    if root.tag != ATOM_NS + "feed":
        raise NominationsFeedError(f"Root element is {root.tag!r}, not an Atom feed")
    title = (root.findtext(ATOM_NS + "title") or "").strip()
    if title != FEED_TITLE:
        raise NominationsFeedError(f"Feed title is {title!r}, expected {FEED_TITLE!r}")
    feed_updated = _utc(_required(root, "updated", "feed"), "feed <updated>")

    values: list[NominationValue] = []
    for index, entry in enumerate(root.findall(ATOM_NS + "entry")):
        where = f"entry {index}"
        entry_title = _required(entry, "title", where)
        if entry_title not in TITLE_IDS:
            raise NominationsFeedError(f"{where}: unknown title {entry_title!r} (known: {sorted(TITLE_IDS)})")
        entry_updated = _utc(_required(entry, "updated", where), f"{where} <updated>")
        if entry_updated != feed_updated:
            raise NominationsFeedError(
                f"{where} ({entry_title}): <updated> {format_utc(entry_updated)} differs from the feed's "
                f"{format_utc(feed_updated)}, so the entries may belong to different gas days"
            )
        values.append(NominationValue(TITLE_IDS[entry_title], entry_title, _value(entry, where, entry_title)))

    seen = [v.gassco_name for v in values]
    missing = [t for t in TITLE_IDS if t not in seen]
    repeated = sorted({t for t in seen if seen.count(t) > 1})
    if missing or repeated:
        raise NominationsFeedError(f"entry titles missing: {missing or 'none'}; repeated: {repeated or 'none'}")

    if feed_updated < now - MAX_FEED_AGE:
        raise NominationsFeedError(
            f"feed <updated> {format_utc(feed_updated)} is more than {MAX_FEED_AGE} before the run "
            f"({format_utc(now)}): Gassco updates it every 5 minutes, so the feed is stuck"
        )
    if feed_updated > now + MAX_CLOCK_SKEW:
        raise NominationsFeedError(f"feed <updated> {format_utc(feed_updated)} is after the run's clock {format_utc(now)}")
    return NominationsSnapshot(updated_at=feed_updated, gas_day=gas_day_at(feed_updated), values=values)


def _required(parent, local_name: str, where: str) -> str:  # noqa: ANN001 (an ElementTree element)
    text = parent.findtext(ATOM_NS + local_name)
    if text is None or not text.strip():
        raise NominationsFeedError(f"{where}: missing or empty <{local_name}>")
    return text.strip()


def _utc(text: str, where: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise NominationsFeedError(f"{where}: not an ISO 8601 time: {text!r}") from None
    if parsed.tzinfo is None:
        raise NominationsFeedError(f"{where}: {text!r} has no UTC offset")
    return parsed.astimezone(UTC)


def _value(entry, where: str, title: str) -> float:  # noqa: ANN001
    text = _required(entry, "content", f"{where} ({title})")
    try:
        value = float(text)
    except ValueError:
        raise NominationsFeedError(f"{where} ({title}): <content> is not a number: {text!r}") from None
    if not math.isfinite(value) or value < 0:
        raise NominationsFeedError(f"{where} ({title}): <content> is not a finite number >= 0: {text!r}")
    return value


# ---------------------------------------------------------------------------------------------------
# History: data/history/gassco_nominations_daily.csv
# ---------------------------------------------------------------------------------------------------


def update_history(snapshot: NominationsSnapshot, path: Path | None = None) -> bool:
    """Put the snapshot's values into the daily history; True if the file changed.

    One row per (gas day, exit), the NCS sum included (exit_id "ncs-total"). The rows of the snapshot's gas day are
    replaced when a value differs, so the last value seen for a day stays once the day is over; `updated_at` is
    the feed time of the run that first saw that value. A snapshot with the same values as the stored rows changes
    nothing (no commit in a quiet hour). Rows of other gas days are never touched. A snapshot for a gas day older
    than the newest stored one raises: the feed only ever shows the gas day in progress.

    Written like the UMM store: the whole file to a temp file in the same folder, then os.replace.
    """
    path = path or HISTORY_PATH
    rows = _read_history(path)
    stored_days = {row["gas_day"] for row in rows}
    day = snapshot.gas_day.isoformat()
    if stored_days and day < max(stored_days):
        raise NominationsFeedError(f"feed gas day {day} is older than the newest stored gas day {max(stored_days)}")

    current = [row for row in rows if row["gas_day"] == day]
    new_values = [(v.id, v.gassco_name, _number_text(v.mcmd)) for v in snapshot.values]
    if [(r["exit_id"], r["gassco_name"], r["nomination_mcmd"]) for r in current] == new_values:
        return False
    updated = format_utc(snapshot.updated_at)
    new_rows = [
        {"gas_day": day, "exit_id": i, "gassco_name": name, "nomination_mcmd": value, "updated_at": updated}
        for i, name, value in new_values
    ]
    kept = [row for row in rows if row["gas_day"] != day]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=HISTORY_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(sorted(kept, key=lambda r: r["gas_day"]) + new_rows)
    _atomic_write(path, buffer.getvalue().encode("utf-8"))
    logger.info("Wrote %s: gas day %s, %d exits (%s)", path.name, day, len(new_rows),
                "new day" if not current else "values changed")
    return True


def _number_text(value: float) -> str:
    """As the feed publishes it, without float noise: 67.59 -> '67.59', 21.0 -> '21.0' (repr round-trips)."""
    return repr(value)


def _read_history(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"), newline=""))
    if reader.fieldnames != HISTORY_COLUMNS:
        raise NominationsFeedError(f"{path} has columns {reader.fieldnames}, expected {HISTORY_COLUMNS}")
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
