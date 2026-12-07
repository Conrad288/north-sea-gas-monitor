"""One-off backfill: daily Physical Flow at every Norwegian entry point on ENTSOG, 2021-01-01 to today.

Why this exists: ENTSOG's API archives older data on a rolling basis. On 2026-12-07 queries for 2015 and 2018
answered 404 "Data on the TP is archived on a rolling basis", while January 2021 was still served. The rule is
unknown (possibly by calendar year, so 2021 could go on 2027-01-01). This script takes a snapshot while the data
is still served and writes it to data/history/, which is committed on purpose (see data/history/README.md).

Not a pipeline module: run it once from the repo root with `python scripts/backfill_entsog_no.py`.
Request logic is copied from notebooks/00_data_check.ipynb section 3 (`entsog_get`): retry on 429/5xx with
back-off, and a 404 "No result found" or "archived" is an empty result, not an error.

Outputs:
- data/raw/entsog/*.json                          every raw response (gitignored cache)
- data/history/entsog_no_entry_flows_daily.csv    one row per entry point, operator and gas day (entry direction only),
                                                  unit kWh/d (not converted)
- data/history/entsog_no_entry_flows_daily.md     provenance and coverage, generated from this run (the folder's
                                                  README.md is a hand-written index and is not touched)
"""

from __future__ import annotations

import json
import time
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

ENTSOG = "https://transparency.entsog.eu/api/v1"
REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = REPO_ROOT / "data" / "raw" / "entsog"
HISTORY_DIR = REPO_ROOT / "data" / "history"
CSV_PATH = HISTORY_DIR / "entsog_no_entry_flows_daily.csv"
PROVENANCE_PATH = HISTORY_DIR / "entsog_no_entry_flows_daily.md"  # generated; data/history/README.md is not

START = date(2021, 1, 1)
PAUSE_S = 1.2  # between requests: ENTSOG answered 503 at random when called every 0.3 s
LIMIT = 5000  # rows per request; a year is at most 366 days x 2 directions per point
FLOW_PARAMS = {"indicator": "Physical Flow", "periodType": "day", "timezone": "CET"}

RETRY_STATUSES = {429, 500, 502, 503, 504}
# A 404 with one of these messages means "empty", not "broken" (both observed on 2026-12-07).
EMPTY_404_MESSAGES = ("No result found", "archived on a rolling basis")

# ENTSOG's own field names, kept exactly as the API returns them. Checked against the first response.
KEEP_FIELDS = ["pointKey", "pointLabel", "operatorKey", "operatorLabel", "directionKey", "indicator",
               "value", "unit", "flowStatus", "periodFrom", "periodTo", "lastUpdateDateTime"]

client = httpx.Client(
    timeout=60,
    follow_redirects=True,
    headers={"User-Agent": "north-sea-gas-monitor/0.1 (student portfolio project; data backfill)"},
)


def entsog_get(endpoint: str, params: dict, cache_name: str, retries: int = 4,
               backoff_s: float = 2.0) -> tuple[list[dict], dict]:
    """Return (rows, meta) and cache the raw response body, whatever its status.

    Same rules as notebook 00: 429/5xx are retried with exponential back-off (2, 4, 8, 16 s) and every retry is
    printed; a 404 with an EMPTY_404_MESSAGES text returns ([], {"empty_reason": message}); anything else raises.
    """
    for attempt in range(retries + 1):
        resp = client.get(f"{ENTSOG}/{endpoint}", params=params)
        if resp.status_code not in RETRY_STATUSES or attempt == retries:
            break
        wait_s = backoff_s * 2**attempt
        print(f"    ENTSOG HTTP {resp.status_code} for {endpoint} {params.get('pointKey', '')} "
              f"{params.get('from', '')}: retry {attempt + 1}/{retries} in {wait_s:.0f} s")
        time.sleep(wait_s)
    (RAW_DIR / cache_name).write_text(resp.text, encoding="utf-8")
    if resp.status_code == 404 and any(msg in resp.text for msg in EMPTY_404_MESSAGES):
        is_json = "json" in resp.headers.get("content-type", "")
        return [], {"empty_reason": resp.json().get("message", "") if is_json else resp.text[:200]}
    resp.raise_for_status()
    payload = resp.json()
    return payload[endpoint], payload["meta"]


def year_chunks(start: date, end: date) -> list[tuple[date, date]]:
    """Calendar-year chunks [Jan 1, Dec 31], clipped to start/end. ENTSOG's `to` is inclusive (8 days for 11-29..12-06)."""
    return [(max(start, date(y, 1, 1)), min(end, date(y, 12, 31))) for y in range(start.year, end.year + 1)]


def entry_points() -> pd.DataFrame:
    """Norwegian interconnections, to-side (entry) points: same query and filter check as notebook 00 section 3."""
    rows, meta = entsog_get("interconnections", {"fromCountryKey": "NO", "limit": 200}, "interconnections_NO.json")
    ic = pd.DataFrame(rows)
    if not (ic["fromCountryKey"] == "NO").all():
        raise RuntimeError(f"fromCountryKey filter was ignored: {meta.get('query')}")
    points = ic[["toPointKey", "toPointLabel", "toOperatorKey", "toOperatorLabel", "toCountryKey"]].drop_duplicates()
    if points["toPointKey"].duplicated().any():
        raise RuntimeError(f"a to-side point has more than one operator:\n{points.to_string()}")
    return points.sort_values(["toCountryKey", "toPointKey"]).reset_index(drop=True)


def main() -> None:
    today = date.today()
    downloaded_at = datetime.now(timezone.utc)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)

    points = entry_points()
    print(f"{len(points)} Norwegian entry points (to-side of interconnections fromCountryKey=NO):")
    print(points.to_string(index=False))
    time.sleep(PAUSE_S)

    chunks = year_chunks(START, today)
    kept_frames: list[pd.DataFrame] = []
    report: list[dict] = []
    chunk_log: list[dict] = []
    columns_checked = False

    for p in points.itertuples(index=False):
        print(f"\n{p.toPointKey} {p.toPointLabel} ({p.toOperatorKey}, {p.toCountryKey})")
        point_rows: list[dict] = []
        for c_from, c_to in chunks:
            params = {"pointKey": p.toPointKey, **FLOW_PARAMS, "from": c_from.isoformat(), "to": c_to.isoformat(),
                      "limit": LIMIT}
            rows, meta = entsog_get("operationaldata", params,
                                    f"operationaldata_{p.toPointKey}_{c_from}_{c_to}.json")
            time.sleep(PAUSE_S)
            if not rows:
                print(f"    {c_from}..{c_to}: empty ({meta.get('empty_reason')})")
                chunk_log.append({"point": p.toPointKey, "from": c_from, "count": 0, "total": 0})
                continue
            if meta.get("total", 0) >= LIMIT:  # total stops at the limit: possible truncation
                raise RuntimeError(f"{p.toPointKey} {c_from}..{c_to}: meta.total {meta.get('total')} >= limit {LIMIT}")
            if not columns_checked:
                print("    columns returned by operationaldata:", list(rows[0]))
                missing = [f for f in KEEP_FIELDS if f not in rows[0]]
                if missing:
                    raise RuntimeError(f"fields not in the ENTSOG response: {missing}")
                columns_checked = True
            print(f"    {c_from}..{c_to}: {len(rows)} rows (meta count {meta.get('count')}, total {meta.get('total')})")
            chunk_log.append({"point": p.toPointKey, "from": c_from, "count": meta.get("count"),
                              "total": meta.get("total")})
            point_rows.extend(rows)

        # dtype=object keeps each value as the API sent it (an int stays 674791580, not 674791580.0).
        raw = pd.DataFrame(point_rows, columns=KEEP_FIELDS, dtype=object)
        # Keep every entry-direction series, whichever operator reports it (no de-duplication: Phase 1).
        # Exit-direction rows are dropped and counted; any other direction value stops the run.
        is_entry, is_exit = raw["directionKey"].eq("entry"), raw["directionKey"].eq("exit")
        if (~is_entry & ~is_exit).any():
            raise RuntimeError(f"{p.toPointKey}: unexpected directionKey values "
                               f"{raw.loc[~is_entry & ~is_exit, 'directionKey'].unique().tolist()}")
        kept = raw[is_entry].copy()
        exits = raw[is_exit]
        exit_nonzero = int(pd.to_numeric(exits["value"], errors="coerce").fillna(0).ne(0).sum())
        print(f"    exit rows dropped: {len(exits)} (non-zero: {exit_nonzero}); "
              f"entry rows by operator: {kept.groupby('operatorKey').size().to_dict()}")

        kept.insert(0, "gas_day", kept["periodFrom"].str[:10])  # periodFrom is local CET, 06:00 start of gas day
        kept.insert(1, "toCountryKey", p.toCountryKey)
        # Unique key is ENTSOG's own period: St. Fergus mixes 06:00 CET gas days with 01:00 CET (00:00 UK) periods
        # in 2021-22, so a gas day can have two rows. Both are kept (no de-duplication) and counted below.
        dupes = kept[kept.duplicated(["pointKey", "operatorKey", "periodFrom"], keep=False)]
        if len(dupes):
            raise RuntimeError(f"{p.toPointKey}: more than one entry row per operator and period:\n"
                               f"{dupes.head(10).to_string()}")
        kept = kept.sort_values(["operatorKey", "gas_day", "periodFrom"])
        kept_frames.append(kept)

        # Coverage per series (point x operator); a point with no entry rows gets one line for its listed operator.
        series = list(kept.groupby("operatorKey")) or [(p.toOperatorKey, kept)]
        for operator_key, s in series:
            if len(s):
                first, last = s["gas_day"].iloc[0], s["gas_day"].iloc[-1]
                span = pd.date_range(first, last, freq="D").strftime("%Y-%m-%d")
                missing_days = sorted(set(span) - set(s["gas_day"]))
                odd = s[s["periodFrom"].str[11:16] != "06:00"]  # periods that do not start at 06:00 CET
                multi_days = int(s["gas_day"].duplicated().sum())
                print(f"    {operator_key}: first date with rows: {first}, last: {last}, rows: {len(s)}, "
                      f"missing gas days in between: {len(missing_days)}")
                if missing_days:
                    print("      missing:", ", ".join(missing_days[:20]) + (" ..." if len(missing_days) > 20 else ""))
                if len(odd) or multi_days:
                    print(f"      periods not starting 06:00: {len(odd)} ({odd['gas_day'].min()} to "
                          f"{odd['gas_day'].max()}, start times {odd['periodFrom'].str[11:16].value_counts().to_dict()}, "
                          f"{odd['flowStatus'].value_counts().to_dict()}); gas days with 2+ rows: {multi_days}")
            else:
                first = last = None
                missing_days = []
                odd, multi_days = s, 0
                print(f"    {operator_key}: no entry rows from 2021-01-01 to today")
            report.append({
                "toCountryKey": p.toCountryKey, "pointKey": p.toPointKey, "pointLabel": p.toPointLabel,
                "operatorKey": operator_key, "listed_operator": operator_key == p.toOperatorKey,
                "first": first, "last": last, "rows": len(s),
                "missing_days": len(missing_days), "missing_list": missing_days,
                "non_0600": len(odd), "non_0600_from": odd["gas_day"].min() if len(odd) else None,
                "non_0600_to": odd["gas_day"].max() if len(odd) else None,
                "non_0600_starts": odd["periodFrom"].str[11:16].value_counts().to_dict() if len(odd) else {},
                "multi_row_days": multi_days,
                "provisional": int(s["flowStatus"].eq("Provisional").sum()),
                "exit_dropped": len(exits), "exit_nonzero": exit_nonzero,
            })

    flows = pd.concat(kept_frames, ignore_index=True)
    flows = flows.sort_values(["toCountryKey", "pointKey", "operatorKey", "gas_day", "periodFrom"]).reset_index(drop=True)
    flows.to_csv(CSV_PATH, index=False, encoding="utf-8", lineterminator="\n")
    size_mb = CSV_PATH.stat().st_size / 1e6

    rep = pd.DataFrame(report)
    log = pd.DataFrame(chunk_log)
    gaps = log[(log["count"] > 0) & (log["total"] != log["count"])]

    print("\n=== per point and operator (exit counts are per point) ===")
    print(rep[["toCountryKey", "pointKey", "pointLabel", "operatorKey", "listed_operator", "first", "last", "rows",
               "missing_days", "non_0600", "multi_row_days", "provisional", "exit_dropped",
               "exit_nonzero"]].to_string(index=False))
    print(f"\nCSV: {CSV_PATH.relative_to(REPO_ROOT)}  rows: {len(flows)}  columns: {list(flows.columns)}")
    print(f"size: {size_mb:.2f} MB" + ("  <-- OVER 10 MB" if size_mb > 10 else ""))
    print(f"chunks where meta.total != meta.count: {len(gaps)} of {int((log['count'] > 0).sum())}")
    print(f"flowStatus: {flows['flowStatus'].value_counts().to_dict()}")

    write_provenance(flows, rep, gaps, log, chunks, downloaded_at, size_mb)
    print(f"Provenance: {PROVENANCE_PATH.relative_to(REPO_ROOT)}")


def write_provenance(flows: pd.DataFrame, rep: pd.DataFrame, gaps: pd.DataFrame, log: pd.DataFrame,
                 chunks: list[tuple[date, date]], downloaded_at: datetime, size_mb: float) -> None:
    """Provenance and coverage, generated from this run so the numbers cannot drift from the data."""
    table = ["| country | pointKey | pointLabel | operatorKey | first gas day | last gas day | rows | provisional "
             "| missing days | rows not starting 06:00 | gas days with 2+ rows |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rep.itertuples(index=False):
        first = r.first if pd.notna(r.first) else "–"  # None becomes NaN in the DataFrame
        last = r.last if pd.notna(r.last) else "–"
        table.append(f"| {r.toCountryKey} | {r.pointKey} | {r.pointLabel} | {r.operatorKey} | {first} | {last} | "
                     f"{r.rows} | {r.provisional} | {r.missing_days} | {r.non_0600} | {r.multi_row_days} |")
    download_day = downloaded_at.astimezone().date().isoformat()
    in_progress = int(flows["gas_day"].eq(download_day).sum())
    empty_values = int(flows["value"].isna().sum())
    odd_notes = [f"- {r.pointKey} {r.operatorKey}: {r.non_0600} rows, gas days {r.non_0600_from} to {r.non_0600_to}, "
                 f"start times {r.non_0600_starts}; {r.multi_row_days} gas days have two rows"
                 for r in rep.itertuples(index=False) if r.non_0600]
    missing_notes = [f"- {r.pointKey} {r.operatorKey}: {', '.join(r.missing_list)}"
                     for r in rep.itertuples(index=False) if 0 < r.missing_days <= 30]
    missing_notes += [f"- {r.pointKey} {r.operatorKey}: {r.missing_days} days (see the script output to list them)"
                      for r in rep.itertuples(index=False) if r.missing_days > 30]
    empty_points = [f"{r.pointKey} ({r.pointLabel})" for r in rep.itertuples(index=False) if r.rows == 0]
    late_points = [f"{r.pointKey} {r.operatorKey} ({r.first})" for r in rep.itertuples(index=False)
                   if r.rows and r.first > START.isoformat()]
    per_point = rep.drop_duplicates("pointKey")  # exit counts are per point, repeated on each operator's line
    exit_dropped = int(per_point["exit_dropped"].sum())
    exit_nonzero = int(per_point["exit_nonzero"].sum())
    extra_series = [f"{r.pointKey} by {r.operatorKey}" for r in rep.itertuples(index=False) if not r.listed_operator]
    status = flows["flowStatus"].value_counts().to_dict()

    text = f"""# entsog_no_entry_flows_daily.csv

Generated by `scripts/backfill_entsog_no.py` in the run that wrote the CSV, so the numbers match the data.
Do not edit by hand: rerun the script. The index of this folder is the hand-written [README.md](README.md).

Daily physical gas flows at every Norwegian entry point into the EU/UK network, from 2021-01-01 to the
download date.

- **Source:** ENTSOG Transparency Platform, operational data.
- **Why it is kept:** the API archives older data on a rolling basis. On 2026-12-07 it answered 404
  "Data on the TP is archived on a rolling basis" for 2015 and 2018 but still served January 2021. The
  rule is unknown (possibly by calendar year), so 2021 may stop being served soon.
- **Downloaded:** {downloaded_at:%Y-%m-%d %H:%M} UTC by `scripts/backfill_entsog_no.py` (rerun it to refresh).
- **Endpoint:** `GET {ENTSOG}/operationaldata`
- **Query parameters, per point and year:** `pointKey=<point>`, `indicator=Physical Flow`, `periodType=day`,
  `timezone=CET`, `from=<YYYY-01-01>`, `to=<YYYY-12-31>` (inclusive; the last chunk ends on the download
  date), `limit={LIMIT}`. {len(chunks)} yearly chunks per point, at least {PAUSE_S} s between requests,
  429/5xx retried with back-off.
- **Points:** the to-side (entry) points of `GET {ENTSOG}/interconnections?fromCountryKey=NO`,
  {rep["pointKey"].nunique()} in total. Duplicate reporting is **not** removed: Dornum appears under 3 points and Emden
  EPT1 under 4, often with the same or nearly the same value (de-duplication is Phase 1 work).
- **Rows kept:** every `entry` row at these points, from whichever operator reports it: one row per
  point, operator and period (`periodFrom`), which is one row per gas day except where noted under
  "Period boundaries". Entry series from an operator other than the one the interconnection
  lists: {", ".join(extra_series) if extra_series else "none"}. Exit-direction rows at the same points
  were dropped: {exit_dropped} rows, {exit_nonzero} of them non-zero. They remain in the raw cache.

**Rows:** {len(flows)} · **File size:** {size_mb:.2f} MB · **flowStatus:** {status} ·
**rows with an empty `value`:** {empty_values}

**Provisional values may be revised.** `flowStatus` is `Provisional` until the operator confirms the
value; `lastUpdateDateTime` says when the row last changed. Some operators leave every row Provisional
(see the coverage table). {in_progress} rows are for gas day {download_day}, which was still in progress
at download.

## Columns

ENTSOG's own field names, values exactly as returned (unit `kWh/d`, not converted to mcm/d):
`pointKey`, `pointLabel`, `operatorKey`, `operatorLabel`, `directionKey`, `indicator`, `value`, `unit`,
`flowStatus`, `periodFrom`, `periodTo` (period start/end, local time with offset; normally 06:00, see
"Period boundaries"), `lastUpdateDateTime`.

Added by the script: `gas_day` (the date part of `periodFrom`) and `toCountryKey` (from the
interconnections endpoint, ENTSOG's field name).

## Coverage per point and operator

{chr(10).join(table)}

Points with no entry rows at all: {", ".join(empty_points) if empty_points else "none"}.
Points whose first gas day is after 2021-01-01: {", ".join(late_points) if late_points else "none"}.

Missing gas days between a point's first and last row:
{chr(10).join(missing_notes) if missing_notes else "- none"}

## Period boundaries

Gas days normally run 06:00 to 06:00 CET (`periodFrom` time 06:00). Series with periods that start at
another time:
{chr(10).join(odd_notes) if odd_notes else "- none"}

These rows were kept as ENTSOG returns them. Their `gas_day` is still the date part of `periodFrom`, so
it is approximate for them; a 01:00 CET start is 00:00 UK time. Where a gas day has two rows, they cover
different periods (not exact duplicates). Choosing one is Phase 1 work.

## Quirk

ENTSOG's `meta.total` differed from `meta.count` (rows returned) in {len(gaps)} of
{int((log["count"] > 0).sum())} non-empty chunks, by at most
{int((gaps["total"] - gaps["count"]).max()) if len(gaps) else 0} rows. Completeness was checked per gas day
instead (missing days above).
"""
    PROVENANCE_PATH.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
