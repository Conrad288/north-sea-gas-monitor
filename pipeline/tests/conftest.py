"""Shared test helpers. Tests never touch the network or write to the real data/ folders.

Stated exceptions for reading (read-only):
- test_outages_history.py reads the committed data/history/acer_gassco_umm_messages.csv to pin the known facts
  of that snapshot.
- test_topology.py reads the committed topology config (pipeline/config/), points.yaml and the asset names of
  both committed UMM stores in data/history/, to check that the config covers every name the UMMs use.
- The outage transform reads the committed pipeline/config/asset_aliases.csv (rule 5, topology_id), so the
  synthetic UMM stores use only asset names that are in it.
- The nominations transform reads the committed pipeline/config/points.yaml (names, countries, the Norway total).
- test_price_outlook.py reads data/public/prices.json (the trading calendar against its missing weekdays) and checks
  the committed price_outlook.json against its model; everything else there is synthetic.
- test_simulator_params.py reads the committed pipeline/config/ (capacities.csv, sim_junctions.csv, the topology),
  data/history/ (gie_eu_daily.csv, events.csv, both UMM stores) and storage.json, nominations.json and
  event_study.json in data/public/, to check the simulator's inputs against them; the job itself writes to tmp_path.

Fixtures that are real responses, saved once: gassco_realtime_atom.xml (Gassco's realTimeAtom.xml, fetched
2026-12-09 15:03 UTC) and yahoo_ttf_2026-10-01_2026-12-09.csv (Yahoo TTF=F via yfinance, fetched 2026-12-09
15:09 UTC; its last row is that day's intraday quote).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

import pipeline.run as run
from pipeline.sources import acer, entsog, gassco, gassco_nominations, gie, prices, sodir
from pipeline.tests.synthetic_agsi import FakeAgsi, countries, eu_history
from pipeline.tests.synthetic_entsog import FakeEntsog, series_rows_for
from pipeline.transform import flows, nominations, outages, publish, storage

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

# ENTSOG in tests: synthetic rows for every series of the real points.yaml, up to gas day 2026-12-07, which
# ended at 05:00 UTC on 2026-12-08 and was last updated at 08:00 UTC, before FLOWS_NOW.
FLOWS_NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
FLOWS_LATEST_GAS_DAY = date(2026, 12, 7)
# The real client class, kept before the autouse guard below replaces it in the module for each test.
RealEntsogClient = entsog.EntsogClient

# meta.json's checked_at in tests (run.utc_now, pinned for every test below). Pinned, two daily runs in one
# test write the same checked_at, so "a second run changes nothing" tests stay exact; test_checked_at.py
# moves the clock on to test that checked_at itself changes.
CHECKED_NOW = datetime(2026, 12, 8, 22, 41, 7, 123456, tzinfo=UTC)  # microseconds: written as whole seconds

# Gassco nominations in tests: the saved feed's <updated> is 2026-12-09T15:03:10Z (gas day 2026-12-09); the hourly
# job's clock for the age check is 20 minutes later.
NOMINATIONS_FIXTURE = "gassco_realtime_atom.xml"
NOMINATIONS_NOW = datetime(2026, 12, 9, 15, 23, 11, tzinfo=UTC)

# Yahoo TTF in tests: the saved slice starts 2026-10-01 and ends with 2026-12-09's intraday row. The daily job's
# clock is the storage and flows clock (2026-12-08 12:00 UTC), so rows from 2026-12-08 on are dropped and the last
# close is 2026-12-07's.
PRICES_FIXTURE = "yahoo_ttf_2026-10-01_2026-12-09.csv"
PRICES_START = date(2026, 10, 1)
PRICES_NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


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
    # The hourly job's other step, same-day nominations: the saved real feed, history in tmp_path.
    monkeypatch.setattr(gassco_nominations, "fetch_feed", lambda *args, **kwargs: read_fixture(NOMINATIONS_FIXTURE))
    monkeypatch.setattr(gassco_nominations, "HISTORY_PATH", tmp_path / "gassco_nominations_daily.csv")
    monkeypatch.setattr(nominations, "utc_now", lambda: NOMINATIONS_NOW)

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


@pytest.fixture(autouse=True)
def _no_live_nominations_or_prices(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test: the live Gassco nominations feed and Yahoo raise instead of being called.

    offline_gassco (nominations) and offline_prices replace these with saved real responses.
    """

    def refuse(*args: object, **kwargs: object) -> str:
        raise RuntimeError("tests must not call Gassco's nominations feed or Yahoo: use offline_gassco / offline_prices")

    monkeypatch.setattr(gassco_nominations, "fetch_feed", refuse)
    monkeypatch.setattr(prices, "fetch_ttf", refuse)


class OfflinePrices:
    """What the next offline Yahoo fetch returns: the saved CSV, or an error if `fail` is set."""

    def __init__(self) -> None:
        self.text = read_fixture(PRICES_FIXTURE)
        self.fail = False
        self.calls = 0

    def __call__(self, today: date, **kwargs: object) -> str:
        self.calls += 1
        if self.fail:
            raise prices.PricesCheckError("Yahoo returned no rows for TTF=F after 3 retries (offline test)")
        return self.text


@pytest.fixture
def offline_prices(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> OfflinePrices:
    """Run the prices step of the daily job offline: the saved Yahoo slice, data/public/ in tmp_path / "public"."""
    fake = OfflinePrices()
    monkeypatch.setattr(prices, "fetch_ttf", fake)
    monkeypatch.setattr(prices, "HISTORY_START", PRICES_START)
    monkeypatch.setattr(prices, "utc_now", lambda: PRICES_NOW)
    monkeypatch.setattr(publish, "PUBLIC_DIR", tmp_path / "public")
    return fake


# The daily job's steps as run.py defines them, read before any test changes them (test_simulator_params.py checks
# the order).
DAILY_STEP_NAMES = tuple(run.DAILY_STEPS)


@pytest.fixture(autouse=True)
def _daily_without_simulator_params(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test: the daily job runs without its simulator_params and price_outlook steps.

    Those steps read files the other steps do not write (nominations.json, event_study.json; the committed
    prices.json, storage.json and history); the daily-job tests run in an empty data/public/ in tmp_path, where they
    would fail or read the real files. They are tested on their own in test_simulator_params.py and
    test_price_outlook.py.
    """
    monkeypatch.delitem(run.DAILY_STEPS, "simulator_params", raising=False)
    monkeypatch.delitem(run.DAILY_STEPS, "price_outlook", raising=False)


@pytest.fixture(autouse=True)
def _fixed_checked_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test: meta.json's checked_at comes from CHECKED_NOW, never from the wall clock."""
    monkeypatch.setattr(run, "utc_now", lambda: CHECKED_NOW)


@pytest.fixture(autouse=True)
def _no_live_entsog(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test: an EntsogClient without an explicit http client (the live API) raises instead of calling."""

    class GuardedEntsogClient(RealEntsogClient):
        def __init__(self, **kwargs: object) -> None:
            if kwargs.get("http") is None:
                raise RuntimeError("tests must not call the live ENTSOG API: use the offline_entsog fixture")
            super().__init__(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(entsog, "EntsogClient", GuardedEntsogClient)


@pytest.fixture
def offline_entsog(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeEntsog:
    """Run the flows step of the daily job offline against FakeEntsog (pipeline/tests/synthetic_entsog.py).

    Rows are SYNTHETIC, made for every series of the real pipeline/config/points.yaml from 130 days before
    FLOWS_LATEST_GAS_DAY to it; raw responses go to tmp_path / "raw_entsog", data/public/ to
    tmp_path / "public", the clock is FLOWS_NOW and no request waits. Change the returned FakeEntsog's rows
    or status_override before running the job to build failure cases.
    """
    config = flows.load_points()
    fake = FakeEntsog(series_rows_for(config, FLOWS_LATEST_GAS_DAY - timedelta(days=130), FLOWS_LATEST_GAS_DAY))
    monkeypatch.setattr(entsog, "RAW_DIR", tmp_path / "raw_entsog")
    monkeypatch.setattr(publish, "PUBLIC_DIR", tmp_path / "public")
    monkeypatch.setattr(flows, "utc_now", lambda: FLOWS_NOW)
    class OfflineEntsogClient(RealEntsogClient):
        def __init__(self, **kwargs: object) -> None:
            kwargs.setdefault("http", httpx.Client(transport=httpx.MockTransport(fake)))
            kwargs.setdefault("sleep", lambda seconds: None)
            super().__init__(**kwargs)

    monkeypatch.setattr(entsog, "EntsogClient", OfflineEntsogClient)
    return fake


RealSodirFetchAll = sodir.fetch_all


@pytest.fixture(autouse=True)
def _no_live_sodir(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test: sodir.fetch_all without an explicit http client (the live FactMaps API) raises instead."""

    def guarded(http: httpx.Client | None = None, raw_dir: Path | None = None) -> dict[str, Path]:
        if http is None:
            raise RuntimeError("tests must not call the live Sodir API: pass an httpx.MockTransport client")
        return RealSodirFetchAll(http, raw_dir)

    monkeypatch.setattr(sodir, "fetch_all", guarded)
