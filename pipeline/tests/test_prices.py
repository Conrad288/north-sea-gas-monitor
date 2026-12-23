"""Tests for TTF prices (pipeline/sources/prices.py, the prices.json contract, publish, the daily job's prices step).

No network: the parser reads a saved slice of the real Yahoo download (fixtures/yahoo_ttf_2026-10-01_2026-12-09.csv,
fetched 2026-12-09 15:09 UTC; its last row is that day's intraday quote).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from pydantic import ValidationError

import pipeline.run as run
from pipeline.models import MetaFile, PricesFile
from pipeline.sources import prices
from pipeline.tests.conftest import PRICES_FIXTURE, read_fixture
from pipeline.transform import publish

START = date(2026, 10, 1)
AFTERNOON_9TH = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)


def closes() -> pd.Series:
    return prices.parse_closes(read_fixture(PRICES_FIXTURE))


def build(series: pd.Series | None = None, now: datetime = AFTERNOON_9TH) -> PricesFile:
    return prices.build_prices_file(closes() if series is None else series, now, start=START)


def test_parses_the_saved_download() -> None:
    s = closes()
    assert len(s) == 49 and s.index[0] == date(2026, 10, 1) and s.index[-1] == date(2026, 12, 9)
    assert s[date(2026, 12, 7)] == pytest.approx(74.51000213623047)


def test_todays_intraday_row_is_dropped_and_closes_rounded() -> None:
    f = build()
    assert f.series[-1].date == date(2026, 12, 8)  # the 9th's row is intraday at 15:00 UTC on the 9th
    assert f.series[-1].close == 79.44  # 79.44000244140625 rounded to 3 decimals
    assert f.as_of == datetime(2026, 12, 8, tzinfo=UTC)
    assert f.unit == "EUR/MWh" and f.label == prices.LABEL


@pytest.mark.parametrize(
    ("now", "newest"),
    [
        (datetime(2026, 12, 8, 22, 41, tzinfo=UTC), date(2026, 12, 7)),  # the daily job on time: the 8th is not final
        (datetime(2026, 12, 9, 3, 31, tzinfo=UTC), date(2026, 12, 7)),  # started late: still not final (was published)
        (datetime(2026, 12, 9, 9, 59, 59, tzinfo=UTC), date(2026, 12, 7)),
        (datetime(2026, 12, 9, 10, 0, tzinfo=UTC), date(2026, 12, 8)),
        (datetime(2026, 12, 9, 22, 41, tzinfo=UTC), date(2026, 12, 8)),
        (datetime(2026, 12, 10, 1, 40, tzinfo=UTC), date(2026, 12, 8)),  # a late run never takes a close back
        (datetime(2026, 12, 9, 11, 30, tzinfo=timezone(timedelta(hours=2))), date(2026, 12, 7)),  # 09:30 UTC
    ],
)
def test_a_close_is_published_only_once_final(now: datetime, newest: date) -> None:
    assert build(now=now).series[-1].date == newest


def test_rows_after_today_are_dropped_too() -> None:
    assert build(now=datetime(2026, 12, 8, 23, 59, tzinfo=UTC)).series[-1].date == date(2026, 12, 7)


@pytest.mark.parametrize(
    ("delivery_month", "last_trading_day"),
    [
        (date(2027, 1, 1), date(2026, 12, 30)),  # Yahoo's expireDate for TTFF27.NYM was 2026-12-30 (notebook 00)
        (date(2026, 12, 1), date(2026, 11, 27)),  # Tuesday -> the Friday before
        (date(2026, 11, 1), date(2026, 10, 29)),  # Sunday -> Thursday
        (date(2026, 6, 1), date(2026, 5, 28)),  # Monday -> Thursday
    ],
)
def test_expiry_is_two_business_days_before_the_delivery_month(delivery_month: date, last_trading_day: date) -> None:
    assert prices.expiry(delivery_month) == last_trading_day


def test_roll_days_are_the_first_rows_after_each_expiry() -> None:
    f = build()
    # Nov contract expired Thu 2026-10-29 -> Fri 10-30 rolls; Dec contract Fri 11-27 -> Mon 11-30 rolls. The Oct
    # contract expired 09-29, before the first row, so the first row is not flagged.
    assert [p.date for p in f.series if p.is_roll_day] == [date(2026, 10, 30), date(2026, 11, 30)]


def test_a_roll_day_after_a_missing_expiry_row_is_still_found() -> None:
    s = closes().drop(date(2026, 11, 27))  # as if Yahoo had no row on the expiry day itself
    assert [p.date for p in build(s).series if p.is_roll_day] == [date(2026, 10, 30), date(2026, 11, 30)]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s.iloc[0:0], "no final TTF rows"),
        (lambda s: s.where(s.index != date(2026, 11, 2), -1.0), "finite numbers > 0"),
        (lambda s: s.where(s.index != date(2026, 11, 2), float("nan")), "finite numbers > 0"),
        (lambda s: pd.concat([s, s.iloc[[3]]]).sort_index(), "repeated dates"),
        (lambda s: pd.concat([s, pd.Series([50.0], index=[date(2026, 11, 7)])]).sort_index(), "weekend rows"),
        (lambda s: s[s.index >= date(2026, 11, 2)], "days after"),
    ],
    ids=["empty", "negative", "nan", "duplicate", "saturday", "starts-late"],
)
def test_bad_data_fails_loudly(change, message: str) -> None:
    with pytest.raises(prices.PricesCheckError, match=message):
        build(change(closes()))


def test_a_stale_series_fails() -> None:
    with pytest.raises(prices.PricesCheckError, match="more than 7 days"):
        build(now=datetime(2026, 12, 17, tzinfo=UTC))  # the newest close, 12-09, is 8 days before 12-17


def test_a_csv_without_a_close_column_fails() -> None:
    with pytest.raises(prices.PricesCheckError, match="Close"):
        prices.parse_closes("Date,Open\n2026-12-08,1.0\n")


def test_contract_refuses_unsorted_rows_and_a_wrong_as_of() -> None:
    data = json.loads(build().model_dump_json())
    data["series"] = list(reversed(data["series"]))
    with pytest.raises(ValidationError, match="strictly increasing"):
        PricesFile.model_validate(data)
    data = json.loads(build().model_dump_json())
    data["as_of"] = "2026-12-08T22:00:00Z"
    with pytest.raises(ValidationError, match="00:00 UTC"):
        PricesFile.model_validate(data)


def test_prices_json_round_trips() -> None:
    f = build()
    data = json.loads(f.model_dump_json())
    assert data["as_of"] == "2026-12-08T00:00:00Z"
    assert data["series"][-1] == {"date": "2026-12-08", "close": 79.44, "is_roll_day": False}
    assert PricesFile.model_validate_json(f.model_dump_json()) == f


def test_publish_credits_the_unofficial_source(tmp_path: Path) -> None:
    assert publish.publish_prices(build(), tmp_path) == publish.PublishResult(True, True)
    entry = MetaFile.model_validate_json((tmp_path / "meta.json").read_bytes()).datasets["prices"]
    assert entry.credit == "TTF front-month, ICE Endex, via Yahoo Finance (TTF=F), end-of-day, unofficial"
    assert entry.as_of == datetime(2026, 12, 8, tzinfo=UTC)
    assert publish.publish_prices(build(), tmp_path) == publish.PublishResult(False, False)


def test_daily_job_writes_prices(offline_gie, offline_entsog, offline_prices, tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    f = PricesFile.model_validate_json((tmp_path / "public" / "prices.json").read_bytes())
    assert f.series[-1].date == date(2026, 12, 7)  # the job's clock is 2026-12-08 12:00 UTC (conftest)
    assert offline_prices.calls == 1


def test_a_failing_yahoo_leaves_prices_json_and_still_writes_the_rest(offline_gie, offline_entsog, offline_prices,
                                                                     tmp_path: Path) -> None:
    assert run.main(["--job", "daily"]) == 0
    before = (tmp_path / "public" / "prices.json").read_bytes()
    offline_prices.fail = True
    assert run.main(["--job", "daily"]) == 1
    assert (tmp_path / "public" / "prices.json").read_bytes() == before
