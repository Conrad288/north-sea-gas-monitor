"""Shared test helpers. Tests never touch the network or the real data/ folders."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from pipeline.sources import gassco

FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def offline_gassco(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[str], Path]:
    """Point the Gassco store and quarantine at tmp_path and make fetch_atom return a fixture.

    Returns a setter: offline_gassco("gassco_f5_block_page.html") changes what the next fetch returns.
    The default is the real one-entry feed. The return value of the setter is the temp store path; the
    quarantine folder is tmp_path / "quarantine".
    """
    store = tmp_path / "gassco_umm_messages.csv"
    monkeypatch.setattr(gassco, "STORE_PATH", store)
    monkeypatch.setattr(gassco, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(gassco, "QUARANTINE_DIR", tmp_path / "quarantine")
    monkeypatch.setattr(gassco, "REPO_ROOT", tmp_path)  # run.py logs the quarantine path relative to it
    current = {"text": read_fixture("gassco_atom_1entry.xml")}
    monkeypatch.setattr(gassco, "fetch_atom", lambda *args, **kwargs: current["text"])

    def use(fixture_name: str) -> Path:
        current["text"] = read_fixture(fixture_name)
        return store

    return use
