"""Shared test helpers. Tests never touch the network or write to the real data/ folders.

One stated exception for reading: test_outages_history.py reads the committed
data/history/acer_gassco_umm_messages.csv (read-only) to pin the known facts of that snapshot.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from pipeline.sources import acer, gassco, gie
from pipeline.tests.synthetic_agsi import FakeAgsi, countries, eu_history
from pipeline.transform import outages, publish, storage

FIXTURES = Path(__file__).parent / "fixtures"
# Synthetic UMM stores (every row's reason starts with "SYNTHETIC:"); test_outages.py lists the threads.
SYNTHETIC_ACER = FIXTURES / "synthetic_acer_umm_messages.csv"
SYNTHETIC_ATOM = FIXTURES / "synthetic_gassco_umm_messages.csv"
# The clock the synthetic fixtures are written for: the 90-day window runs from 2026-09-09.
TEST_NOW = datetime(2026, 12, 8, tzinfo=UTC)

# GIE AGSI+ in tests: a dummy key (never the real one) and synthetic data up to gas day 2026-12-06.
DUMMY_GIE_KEY = "dummy-gie-key-for-tests-0123456789"
STORAGE_NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
LATEST_GAS_DAY = date(2026, 12, 6)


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


@pytest.fixture
def offline_gie(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeAgsi:
    """Run the daily job offline against FakeAgsi (pipeline/tests/synthetic_agsi.py, synthetic data).

    GIE_API_KEY is a dummy key, raw responses go to tmp_path / "raw_gie", data/public/ to
    tmp_path / "public", the clock is STORAGE_NOW and no request waits. Change the returned FakeAgsi's
    eu_rows / country_rows / override before running the job to build failure cases.
    """
    fake = FakeAgsi(eu_history(date(2019, 1, 1), LATEST_GAS_DAY), countries(LATEST_GAS_DAY), key=DUMMY_GIE_KEY)
    monkeypatch.setenv(gie.KEY_ENV_VAR, DUMMY_GIE_KEY)
    monkeypatch.setattr(gie, "RAW_DIR", tmp_path / "raw_gie")
    monkeypatch.setattr(publish, "PUBLIC_DIR", tmp_path / "public")
    monkeypatch.setattr(storage, "utc_now", lambda: STORAGE_NOW)

    class OfflineAgsiClient(gie.AgsiClient):
        def __init__(self, key: str, **kwargs: object) -> None:
            kwargs.setdefault("http", httpx.Client(transport=httpx.MockTransport(fake)))
            kwargs.setdefault("sleep", lambda seconds: None)
            super().__init__(key, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(gie, "AgsiClient", OfflineAgsiClient)
    return fake
