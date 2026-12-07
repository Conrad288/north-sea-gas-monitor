"""Shared test helpers. Tests never touch the network or write to the real data/ folders.

One stated exception for reading: test_outages_history.py reads the committed
data/history/acer_gassco_umm_messages.csv (read-only) to pin the known facts of that snapshot.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pipeline.sources import acer, gassco
from pipeline.transform import outages, publish

FIXTURES = Path(__file__).parent / "fixtures"
# Synthetic UMM stores (every row's reason starts with "SYNTHETIC:"); test_outages.py lists the threads.
SYNTHETIC_ACER = FIXTURES / "synthetic_acer_umm_messages.csv"
SYNTHETIC_ATOM = FIXTURES / "synthetic_gassco_umm_messages.csv"
# The clock the synthetic fixtures are written for: the 90-day window runs from 2026-09-09.
TEST_NOW = datetime(2026, 12, 8, tzinfo=UTC)


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def offline_gassco(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[str], Path]:
    """Run the hourly job offline: Gassco store, quarantine and data/public/ in tmp_path, fixture feed.

    fetch_atom returns a fixture; the ACER history is the synthetic fixture (read-only) and the clock is
    TEST_NOW, so outages.json is written to tmp_path / "public" with the same records on any date.
    Returns a setter: offline_gassco("gassco_f5_block_page.html") changes what the next fetch returns.
    The default is the real one-entry feed. The return value of the setter is the temp store path; the
    quarantine folder is tmp_path / "quarantine".
    """
    store = tmp_path / "gassco_umm_messages.csv"
    monkeypatch.setattr(gassco, "STORE_PATH", store)
    monkeypatch.setattr(gassco, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(gassco, "QUARANTINE_DIR", tmp_path / "quarantine")
    monkeypatch.setattr(gassco, "REPO_ROOT", tmp_path)  # run.py logs the quarantine path relative to it
    monkeypatch.setattr(acer, "HISTORY_PATH", SYNTHETIC_ACER)
    monkeypatch.setattr(publish, "PUBLIC_DIR", tmp_path / "public")
    monkeypatch.setattr(outages, "utc_now", lambda: TEST_NOW)
    current = {"text": read_fixture("gassco_atom_1entry.xml")}
    monkeypatch.setattr(gassco, "fetch_atom", lambda *args, **kwargs: current["text"])

    def use(fixture_name: str) -> Path:
        current["text"] = read_fixture(fixture_name)
        return store

    return use
