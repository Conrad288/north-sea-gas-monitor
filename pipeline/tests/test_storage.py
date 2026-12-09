"""Tests for GIE AGSI+ storage: the source (pipeline/sources/gie.py), the storage.json transform
(pipeline/transform/storage.py), the writer and the daily job. No network.

Data:
- fixtures/agsi_eu_last30d.json: a real AGSI+ response (EU aggregate, gas days 2026-11-07 to
  2026-12-05), saved by notebooks/00_data_check.ipynb. Data: GIE (Gas Infrastructure Europe) AGSI+.
- fixtures/synthetic_agsi_eu_page2.json and pipeline/tests/synthetic_agsi.py: SYNTHETIC, made up for tests.
The API key in every test is conftest.DUMMY_GIE_KEY, never the real one.
"""

from __future__ import annotations

import json
import logging
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pandas as pd
import pytest

import pipeline.run as run
from pipeline.models import MetaFile, StorageFile
from pipeline.sources import gie
from pipeline.tests.conftest import DUMMY_GIE_KEY, FIXTURES, LATEST_GAS_DAY, STORAGE_NOW
from pipeline.tests.synthetic_agsi import (
    FakeAgsi,
    countries,
    eu_history,
    lng_only_row,
    no_data_row,
    storage_row,
    synthetic_full,
)
from pipeline.transform import publish, storage


def real_rows() -> list[dict]:
    return json.loads((FIXTURES / "agsi_eu_last30d.json").read_text(encoding="utf-8"))["data"]


def client(handler, tmp_path: Path, sleeps: list[float] | None = None, key: str = DUMMY_GIE_KEY) -> gie.AgsiClient:
    return gie.AgsiClient(
        key, http=httpx.Client(transport=httpx.MockTransport(handler)), raw_dir=tmp_path / "raw",
        sleep=(sleeps.append if sleeps is not None else (lambda s: None)),
    )


def cached_bytes(folder: Path) -> list[bytes]:
    return [p.read_bytes() for p in sorted(folder.iterdir())] if folder.exists() else []


# --- parsing ----------------------------------------------------------------------------------------


def test_parse_real_agsi_rows() -> None:
    days = gie.parse_days(real_rows())
    assert len(days) == 29
    first = days.iloc[0].to_dict()
    assert first["gas_day"] == pd.Timestamp("2026-12-05")
    assert (first["code"], first["status"]) == ("eu", "E")
    assert first["gas_in_storage_twh"] == 694.5028  # TWh, as published
    assert first["full_pct"] == 61.33
    assert (first["injection_gwh_d"], first["withdrawal_gwh_d"]) == (213.33, 6469.2)  # GWh/d
    assert first["working_gas_volume_twh"] == 1132.3616
    assert days["gas_day"].min() == pd.Timestamp("2026-11-07")


def test_parse_integer_values_and_the_two_no_data_layouts() -> None:
    day = date(2026, 12, 6)
    rows = [
        {**storage_row(day, 79.0, code="IT", name="Italy"), "full": "79"},  # Italy published "79"
        no_data_row(day, "IE", "Ireland"),  # status N, "-" in every field
        lng_only_row(day, "CY"),  # status N, no storage fields at all
    ]
    days = gie.parse_days(rows).set_index("code")
    assert days.loc["IT", "full_pct"] == 79.0
    assert days.loc[["IE", "CY"], ["gas_in_storage_twh", "full_pct", "injection_gwh_d"]].isna().all().all()


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"full": "-"}, "'-' is not a number \\(status C\\)"),  # "-" only means no data on an N row
        ({"gasInStorage": "abc"}, "'abc' is not a number"),
        ({"full": "NaN"}, "not finite"),
        ({"withdrawal": "inf"}, "not finite"),
        ({"status": "X"}, "status 'X'"),
        ({"gasDayStart": "06/12/2026"}, "gasDayStart is not a date"),
    ],
)
def test_parse_refuses_values_it_cannot_read(change: dict, match: str) -> None:
    row = {**storage_row(date(2026, 12, 6), 60.0), **change}
    with pytest.raises(gie.GieError, match=match):
        gie.parse_days([row])


# --- client: key, cache, retries, spacing -------------------------------------------------------------


def test_key_goes_in_the_header_and_never_into_the_cache(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []
    body = (FIXTURES / "agsi_eu_last30d.json").read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=body)

    with client(handler, tmp_path) as api:
        payload = api.get({"type": "eu", "size": 300}, label="eu_test")
    assert len(payload["data"]) == 29
    assert seen[0].headers["x-key"] == DUMMY_GIE_KEY
    assert DUMMY_GIE_KEY not in str(seen[0].url)  # header only, never a query parameter
    assert cached_bytes(tmp_path / "raw") == [body]  # the body exactly, nothing else


def test_a_body_that_echoes_the_key_is_refused_and_not_cached(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "bad key", "message": f"key {DUMMY_GIE_KEY} rejected"})

    with client(handler, tmp_path) as api, pytest.raises(gie.GieError, match="contains the API key") as excinfo:
        api.get({"type": "eu"}, label="eu_test")
    assert DUMMY_GIE_KEY not in str(excinfo.value)
    assert cached_bytes(tmp_path / "raw") == []


def test_5xx_and_timeouts_are_retried_with_backoff(tmp_path: Path) -> None:
    outcomes = iter(["timeout", 503, 429, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        outcome = next(outcomes)
        if outcome == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if outcome != 200:
            return httpx.Response(outcome, text="busy")
        return httpx.Response(200, json={"last_page": 1, "total": 0, "data": []})

    sleeps: list[float] = []
    with client(handler, tmp_path, sleeps) as api:
        api.get({"type": "eu"}, label="eu_test")
        assert api.requests == 4
    assert [s for s in sleeps if s >= 2] == [2.0, 4.0, 8.0]  # back-off; the small waits are request spacing
    assert len(cached_bytes(tmp_path / "raw")) == 3  # every response body; the timeout had none


def test_http_error_raised_after_the_last_retry(tmp_path: Path) -> None:
    with client(lambda r: httpx.Response(503, text="busy"), tmp_path) as api, pytest.raises(httpx.HTTPStatusError):
        api.get({"type": "eu"}, label="eu_test")


@pytest.mark.parametrize(
    ("response", "match"),
    [
        (httpx.Response(200, json={"error": "access denied", "message": "Invalid or missing API key"}),
         "access denied / Invalid or missing API key"),
        (httpx.Response(200, text="<html>maintenance</html>"), "not JSON"),
        (httpx.Response(200, json={"last_page": 1}), "no 'data' list"),
        (httpx.Response(200, json=[1, 2]), "expected a JSON object"),
    ],
)
def test_responses_that_are_not_data_raise(tmp_path: Path, response: httpx.Response, match: str) -> None:
    with client(lambda r: response, tmp_path) as api, pytest.raises(gie.GieError, match=match):
        api.get({"type": "eu"}, label="eu_test")


def test_requests_are_spaced_to_respect_the_rate_limit(tmp_path: Path) -> None:
    sleeps: list[float] = []
    api = gie.AgsiClient(
        DUMMY_GIE_KEY, http=httpx.Client(transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"last_page": 1, "total": 0, "data": []}))),
        raw_dir=tmp_path / "raw", sleep=sleeps.append, clock=lambda: 100.0,  # frozen clock: no time passes
    )
    for _ in range(3):
        api.get({"type": "eu"}, label="eu_test")
    assert sleeps == [gie.REQUEST_INTERVAL_S, gie.REQUEST_INTERVAL_S]
    assert 60 / gie.REQUEST_INTERVAL_S < 60  # under GIE's 60 calls per minute


def test_fetch_eu_history_reads_every_page(tmp_path: Path) -> None:
    page_two = json.loads((FIXTURES / "synthetic_agsi_eu_page2.json").read_text(encoding="utf-8"))
    page_one_rows = [storage_row(date(2026, 11, 3) + timedelta(days=i), 79.0) for i in range(3)][::-1]
    asked: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        asked.append(params)
        if params["page"] == "1":
            return httpx.Response(200, json={"last_page": 2, "total": 3, "data": page_one_rows})
        return httpx.Response(200, json=page_two)

    with client(handler, tmp_path) as api:
        rows = gie.fetch_eu_history(api, date(2026, 11, 1), date(2026, 11, 5))
    assert [p["page"] for p in asked] == ["1", "2"]
    assert asked[0] == {"type": "eu", "from": "2026-11-01", "to": "2026-11-05", "size": "300", "page": "1"}
    assert [r["gasDayStart"] for r in rows] == ["2026-11-05", "2026-11-04", "2026-11-03", "2026-11-02", "2026-11-01"]


def test_fetch_countries_asks_each_code_and_keeps_empty_ones_out(tmp_path: Path, caplog) -> None:
    fake = FakeAgsi({}, countries(LATEST_GAS_DAY), key=DUMMY_GIE_KEY)
    with client(fake, tmp_path) as api, caplog.at_level(logging.INFO):
        rows = gie.fetch_countries(api, ["DE", "MT", "IE"])
    assert [p["country"] for p in fake.requests] == ["DE", "MT", "IE"]
    assert {r["code"] for r in rows} == {"DE", "IE"}
    assert "no rows (no storage reported): MT" in caplog.text


def test_missing_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(gie.KEY_ENV_VAR, raising=False)
    with pytest.raises(gie.GieError, match="GIE_API_KEY is not set"):
        gie.api_key()


# --- bands and dates --------------------------------------------------------------------------------


def test_five_year_bands_hand_checked() -> None:
    # SYNTHETIC: % full on 1 March 2021-2025 = 50, 60, 55, 70, 65.
    full = {date(2021, 3, 1): 50.0, date(2022, 3, 1): 60.0, date(2023, 3, 1): 55.0,
            date(2024, 3, 1): 70.0, date(2025, 3, 1): 65.0, date(2020, 3, 1): 99.0}
    bands = storage.five_year_bands(full, [date(2026, 3, 1)])
    # 2020 is not among the 5 calendar years before 2026: (50 + 60 + 55 + 70 + 65) / 5 = 60
    assert bands[date(2026, 3, 1)] == storage.Band(avg=60.0, min=50.0, max=70.0)


def test_band_mean_is_rounded_to_two_decimals() -> None:
    full = {date(y, 7, 1): v for y, v in zip(range(2021, 2026), [10.01, 10.02, 10.02, 10.02, 10.02], strict=True)}
    assert storage.five_year_bands(full, [date(2026, 7, 1)])[date(2026, 7, 1)].avg == 10.02  # 10.018


def test_29_february_uses_28_february_in_years_without_it() -> None:
    assert storage.band_source_day(date(2028, 2, 29), 2027) == date(2027, 2, 28)
    assert storage.band_source_day(date(2028, 2, 29), 2024) == date(2024, 2, 29)
    assert storage.band_source_day(date(2028, 2, 28), 2024) == date(2024, 2, 28)  # 28 Feb stays 28 Feb
    # SYNTHETIC: 2024 is the only leap year in 2023-2027; its 29 Feb (40) is used, not its 28 Feb (1).
    full = {date(2023, 2, 28): 30.0, date(2024, 2, 28): 1.0, date(2024, 2, 29): 40.0,
            date(2025, 2, 28): 35.0, date(2026, 2, 28): 45.0, date(2027, 2, 28): 50.0}
    assert storage.five_year_bands(full, [date(2028, 2, 29)])[date(2028, 2, 29)] == storage.Band(40.0, 30.0, 50.0)


def test_band_is_null_when_one_year_has_no_value() -> None:
    full = {date(y, 3, 1): 50.0 for y in range(2021, 2026)}
    full[date(2023, 3, 1)] = math.nan  # a status N row
    assert storage.five_year_bands(full, [date(2026, 3, 1)]) == {date(2026, 3, 1): None}
    del full[date(2023, 3, 1)]  # no row at all
    assert storage.five_year_bands(full, [date(2026, 3, 1)]) == {date(2026, 3, 1): None}


@pytest.mark.parametrize(
    ("latest", "window", "bands_from"),
    [
        (date(2026, 12, 6), date(2025, 1, 1), date(2020, 1, 1)),
        (date(2027, 1, 1), date(2026, 1, 1), date(2021, 1, 1)),
    ],
)
def test_window_and_band_history(latest: date, window: date, bands_from: date) -> None:
    assert storage.window_start(latest) == window
    assert storage.band_history_start(latest) == bands_from


def test_fetch_start_covers_a_run_early_in_january() -> None:
    # Run on 2 January 2027: the latest gas day may still be in 2026 (window from 2025, bands from 2020).
    assert storage.history_start(date(2027, 1, 2)) == date(2020, 1, 1)
    assert storage.history_start(date(2027, 1, 10)) == date(2021, 1, 1)


@pytest.mark.parametrize(
    ("gas_day", "end_utc"),
    [(date(2026, 12, 6), datetime(2026, 12, 7, 5, tzinfo=UTC)),  # CET, UTC+1
     (date(2026, 7, 6), datetime(2026, 7, 7, 4, tzinfo=UTC))],  # CEST, UTC+2
)
def test_gas_day_ends_at_six_brussels_time(gas_day: date, end_utc: datetime) -> None:
    assert storage.gas_day_end_utc(gas_day) == end_utc


# --- storage.json content -----------------------------------------------------------------------------


def build(eu_rows: dict[date, dict], country_rows: dict | None = None) -> StorageFile:
    country_list = [r for rows in (country_rows or countries(LATEST_GAS_DAY)).values() for r in rows]
    return storage.build_storage_file(gie.parse_days(list(eu_rows.values())), gie.parse_days(country_list),
                                      STORAGE_NOW)


def synthetic_history() -> dict[date, dict]:
    return eu_history(date(2020, 1, 1), LATEST_GAS_DAY)


def test_storage_file_from_synthetic_history() -> None:
    result = build(synthetic_history())
    assert result.source == "GIE AGSI+"
    assert (result.series[0].date, result.series[-1].date, len(result.series)) == (
        date(2025, 1, 1), LATEST_GAS_DAY, 705)
    assert result.as_of == datetime(2026, 12, 7, 5, tzinfo=UTC)
    assert all(p.avg5y_pct is not None for p in result.series)
    last = result.series[-1]
    assert (last.eu_pct, last.status) == (synthetic_full(LATEST_GAS_DAY), "E")
    assert last.eu_twh == round(1100.0 * synthetic_full(LATEST_GAS_DAY) / 100, 4)
    same_day = [synthetic_full(date(y, 12, 6)) for y in range(2021, 2026)]
    assert (last.avg5y_pct, last.min5y_pct, last.max5y_pct) == (
        round(sum(same_day) / 5, 2), min(same_day), max(same_day))
    assert [(c.country, c.name, c.pct, c.status) for c in result.by_country] == [
        ("DE", "Germany", 47.43, "E"), ("IT", "Italy", 79.0, "C")]


def test_no_data_rows_in_the_history_null_only_the_bands_that_need_them(caplog) -> None:
    rows = synthetic_history()
    rows[date(2021, 3, 1)] = no_data_row(date(2021, 3, 1), "eu", "EU")
    with caplog.at_level(logging.INFO):
        result = build(rows)
    nulls = [p.date for p in result.series if p.avg5y_pct is None]
    # 2021-03-01 is among the 5 years of both 2025-03-01 (2020-2024) and 2026-03-01 (2021-2025).
    assert nulls == [date(2025, 3, 1), date(2026, 3, 1)]
    assert "705 gas days, 2 without a band" in caplog.text


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (lambda rows: rows.pop(date(2026, 6, 1)), "1 gas day\\(s\\) in the window 2025-01-01 to 2026-12-06 have no data"),
        (lambda rows: rows.update({date(2026, 6, 1): no_data_row(date(2026, 6, 1), "eu", "EU")}), "have no data"),
        (lambda rows: rows.update({date(2026, 6, 1): storage_row(date(2026, 6, 1), 110.5)}), "outside 0-110"),
        (lambda rows: rows.update({date(2021, 6, 1): storage_row(date(2021, 6, 1), -0.5)}), "outside 0-110"),
        (lambda rows: rows.pop(date(2022, 2, 14)), "EU history for the bands is incomplete"),
        (lambda rows: [rows.pop(LATEST_GAS_DAY), rows.pop(LATEST_GAS_DAY - timedelta(days=1))],
         "Latest EU gas day with data is 2026-12-04, 4 days before"),
    ],
)
def test_checks_that_stop_the_build(change, match: str) -> None:
    rows = synthetic_history()
    change(rows)
    with pytest.raises(storage.StorageCheckError, match=match):
        build(rows)


def test_country_full_out_of_range_stops_the_build() -> None:
    bad = countries(LATEST_GAS_DAY)
    bad["DE"][0] = storage_row(LATEST_GAS_DAY, 111.0, code="DE", name="Germany")
    with pytest.raises(storage.StorageCheckError, match="country row\\(s\\) with % full outside"):
        build(synthetic_history(), bad)


def test_storage_json_keeps_null_bands_and_writes_dates(tmp_path: Path) -> None:
    rows = synthetic_history()
    rows[date(2021, 3, 1)] = no_data_row(date(2021, 3, 1), "eu", "EU")
    publish.publish_storage(build(rows), tmp_path)
    data = json.loads((tmp_path / "storage.json").read_text(encoding="utf-8"))
    point = next(p for p in data["series"] if p["date"] == "2026-03-01")
    assert point["avg5y_pct"] is None and point["min5y_pct"] is None and point["max5y_pct"] is None
    assert data["as_of"] == "2026-12-07T05:00:00Z" and data["source"] == "GIE AGSI+"
    assert data["by_country"][0] == {"country": "DE", "name": "Germany", "date": "2026-12-06",
                                     "twh": 117.3211, "pct": 47.43, "status": "E"}


# --- daily job end to end -----------------------------------------------------------------------------


def public_files(tmp_path: Path) -> dict[str, bytes]:
    folder = tmp_path / "public"
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())} if folder.exists() else {}


def test_daily_job_writes_storage_and_credits_gie(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    written = StorageFile.model_validate_json((tmp_path / "public" / "storage.json").read_bytes())
    assert len(written.series) == 705 and written.series[-1].date == LATEST_GAS_DAY
    meta = json.loads((tmp_path / "public" / "meta.json").read_text(encoding="utf-8"))
    assert meta["datasets"]["storage"] == {
        "name": "EU gas storage", "as_of": "2026-12-07T05:00:00Z", "source_url": "https://agsi.gie.eu",
        "credit": "Data: GIE (Gas Infrastructure Europe) AGSI+",
    }
    eu_requests = [p for p in offline_gie.requests if p.get("type") == "eu"]
    assert eu_requests[0]["from"] == "2020-01-01" and len(eu_requests) == 9  # 2,532 days / 300 per page
    assert len(offline_gie.requests) == 9 + len(gie.EU_COUNTRIES)


def test_daily_second_run_reports_no_change(offline_gie, offline_entsog, offline_prices, tmp_path: Path, caplog) -> None:
    assert run.main(["--job", "daily"]) == 0
    before = public_files(tmp_path)
    with caplog.at_level(logging.INFO):
        assert run.main(["--job", "daily"]) == 0
    assert "storage.json unchanged" in caplog.text
    assert public_files(tmp_path) == before


def test_a_revised_estimate_rewrites_storage_json(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    offline_gie.eu_rows[LATEST_GAS_DAY] = storage_row(LATEST_GAS_DAY, 60.12, status="E")  # GIE revised the day
    assert run.main(["--job", "daily"]) == 0
    written = StorageFile.model_validate_json((tmp_path / "public" / "storage.json").read_bytes())
    assert written.series[-1].eu_pct == 60.12


@pytest.mark.parametrize(
    "break_it",
    [
        lambda fake: fake.eu_rows.pop(date(2026, 6, 1)),  # missing day in the window
        lambda fake: fake.eu_rows.update({date(2026, 6, 1): storage_row(date(2026, 6, 1), 120.0)}),  # % full
        lambda fake: [fake.eu_rows.pop(LATEST_GAS_DAY - timedelta(days=i)) for i in range(3)],  # stale
        lambda fake: fake.eu_rows.pop(date(2020, 5, 5)),  # band history incomplete
        lambda fake: setattr(fake, "override", {"error": "access denied", "message": "Invalid or missing API key"}),
        lambda fake: setattr(fake, "override", {"last_page": 1, "data": [{"gasDayStart": "2026-12-06", "status": "C",
                                                                          "full": "about half"}]}),
    ],
    ids=["missing-day", "full-out-of-range", "stale", "history-incomplete", "api-error", "non-numeric"],
)
def test_daily_failures_exit_nonzero_and_leave_public_json(offline_gie, offline_entsog, offline_prices, tmp_path: Path, break_it) -> None:
    assert run.main(["--job", "daily"]) == 0
    before = public_files(tmp_path)
    assert set(before) == {"flows.json", "meta.json", "prices.json", "storage.json"}
    break_it(offline_gie)
    assert run.main(["--job", "daily"]) == 1
    assert public_files(tmp_path) == before  # flows.json unchanged too: same synthetic data


def test_daily_without_a_key_fails_before_any_request(offline_gie, offline_entsog, offline_prices, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv(gie.KEY_ENV_VAR)
    assert run.main(["--job", "daily"]) == 1
    assert offline_gie.requests == []
    assert set(public_files(tmp_path)) == {"flows.json", "meta.json", "prices.json"}  # flows, prices still ran


def test_meta_json_keeps_the_outages_entry(offline_gassco, offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    assert run.main(["--job", "hourly"]) == 0
    outages_entry = json.loads((tmp_path / "public" / "meta.json").read_text(encoding="utf-8"))["datasets"]["outages"]
    assert run.main(["--job", "daily"]) == 0
    meta = MetaFile.model_validate_json((tmp_path / "public" / "meta.json").read_bytes())
    assert sorted(meta.datasets) == ["flows", "nominations", "outages", "prices", "storage"]
    raw = json.loads((tmp_path / "public" / "meta.json").read_text(encoding="utf-8"))["datasets"]
    assert raw["outages"] == outages_entry  # untouched, still without a credit field
    assert raw["storage"]["credit"] == "Data: GIE (Gas Infrastructure Europe) AGSI+"


def test_the_key_never_appears_in_cached_or_public_files(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    raw = list((tmp_path / "raw_gie").iterdir())
    assert len(raw) == len(offline_gie.requests)  # one cached body per request
    for path in [*raw, *(tmp_path / "public").iterdir()]:
        assert DUMMY_GIE_KEY.encode() not in path.read_bytes(), path.name
