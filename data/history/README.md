# data/history: committed snapshots of data the source deletes

Raw data normally stays in `data/raw/` (gitignored). This folder is the deliberate exception: it holds
snapshots of data the source will stop serving, so they survive a lost laptop.

## entsog_no_entry_flows_daily.csv

Daily physical gas flows at every Norwegian entry point into the EU/UK network, from 2021-01-01 to the
download date.

- **Source:** ENTSOG Transparency Platform, operational data.
- **Why it is kept:** the API archives older data on a rolling basis. On 2026-12-07 it answered 404
  "Data on the TP is archived on a rolling basis" for 2015 and 2018 but still served January 2021. The
  rule is unknown (possibly by calendar year), so 2021 may stop being served soon.
- **Downloaded:** 2026-12-07 15:55 UTC by `scripts/backfill_entsog_no.py` (rerun it to refresh).
- **Endpoint:** `GET https://transparency.entsog.eu/api/v1/operationaldata`
- **Query parameters, per point and year:** `pointKey=<point>`, `indicator=Physical Flow`, `periodType=day`,
  `timezone=CET`, `from=<YYYY-01-01>`, `to=<YYYY-12-31>` (inclusive; the last chunk ends on the download
  date), `limit=5000`. 6 yearly chunks per point, at least 1.2 s between requests,
  429/5xx retried with back-off.
- **Points:** the to-side (entry) points of `GET https://transparency.entsog.eu/api/v1/interconnections?fromCountryKey=NO`,
  15 in total. Duplicate reporting is **not** removed: Dornum appears under 3 points and Emden
  EPT1 under 4, often with the same or nearly the same value (de-duplication is Phase 1 work).
- **Rows kept:** every `entry` row at these points, from whichever operator reports it: one row per
  point, operator and period (`periodFrom`), which is one row per gas day except where noted under
  "Period boundaries". Entry series from an operator other than the one the interconnection
  lists: none. Exit-direction rows at the same points
  were dropped: 17333 rows, 0 of them non-zero. They remain in the raw cache.

**Rows:** 25288 · **File size:** 4.87 MB · **flowStatus:** {'Confirmed': 15556, 'Provisional': 9732} ·
**rows with an empty `value`:** 3

**Provisional values may be revised.** `flowStatus` is `Provisional` until the operator confirms the
value; `lastUpdateDateTime` says when the row last changed. Some operators leave every row Provisional
(see the coverage table). 4 rows are for gas day 2026-12-07, which was still in progress
at download.

### Columns

ENTSOG's own field names, values exactly as returned (unit `kWh/d`, not converted to mcm/d):
`pointKey`, `pointLabel`, `operatorKey`, `operatorLabel`, `directionKey`, `indicator`, `value`, `unit`,
`flowStatus`, `periodFrom`, `periodTo` (period start/end, local time with offset; normally 06:00, see
"Period boundaries"), `lastUpdateDateTime`.

Added by the script: `gas_day` (the date part of `periodFrom`) and `toCountryKey` (from the
interconnections endpoint, ENTSOG's field name).

### Coverage per point and operator

| country | pointKey | pointLabel | operatorKey | first gas day | last gas day | rows | provisional | missing days | rows not starting 06:00 | gas days with 2+ rows |
|---|---|---|---|---|---|---|---|---|---|---|
| BE | ITP-00106 | Zeebrugge ZPT | BE-TSO-0001 | 2021-01-01 | 2026-12-06 | 2164 | 2 | 2 | 0 | 0 |
| DE | ITP-00075 | Emden PPC/ NPT | DE-TSO-0002 | – | – | 0 | 0 | 0 | 0 | 0 |
| DE | ITP-00080 | Emden EPT | DE-TSO-0009 | 2021-01-01 | 2026-12-07 | 2167 | 2167 | 0 | 0 | 0 |
| DE | ITP-00081 | EMDEN - EPT1 | DE-TSO-0005 | 2021-01-01 | 2026-12-06 | 2166 | 36 | 0 | 0 | 0 |
| DE | ITP-00086 | EMDEN - NPT | DE-TSO-0005 | – | – | 0 | 0 | 0 | 0 | 0 |
| DE | ITP-00105 | Emden EMS/ EPT | DE-TSO-0002 | 2021-01-01 | 2026-12-06 | 2165 | 0 | 1 | 0 | 0 |
| DE | ITP-00126 | Dornum | DE-TSO-0009 | 2021-01-01 | 2026-12-07 | 2167 | 2167 | 0 | 0 | 0 |
| DE | ITP-00188 | DORNUM | DE-TSO-0005 | 2021-01-01 | 2026-12-06 | 2166 | 36 | 0 | 0 | 0 |
| DE | ITP-00525 | Dornum GASPOOL | DE-TSO-0009 | 2021-01-01 | 2026-12-07 | 2167 | 2167 | 0 | 0 | 0 |
| DK | ITP-00630 | North Sea Entry | DK-TSO-0001 | 2022-11-29 | 2026-12-07 | 1469 | 1469 | 1 | 0 | 0 |
| FR | ITP-00045 | DUNKERQUE | FR-TSO-0003 | 2021-01-01 | 2026-12-06 | 2166 | 67 | 0 | 0 | 0 |
| NL | ITP-00160 | Emden (EPT1) | NL-TSO-0001 | 2021-01-01 | 2026-12-06 | 2166 | 26 | 0 | 0 | 0 |
| NL | ITP-00161 | Emden (NPT) | NL-TSO-0001 | – | – | 0 | 0 | 0 | 0 | 0 |
| UK | ITP-00022 | St. Fergus | UK-TSO-0001 | 2021-01-01 | 2026-12-06 | 2163 | 795 | 14 | 181 | 11 |
| UK | ITP-00091 | Easington | UK-TSO-0001 | 2021-01-01 | 2026-12-06 | 2162 | 800 | 15 | 175 | 11 |

Points with no entry rows at all: ITP-00075 (Emden PPC/ NPT), ITP-00086 (EMDEN - NPT), ITP-00161 (Emden (NPT)).
Points whose first gas day is after 2021-01-01: ITP-00630 DK-TSO-0001 (2022-11-29).

Missing gas days between a point's first and last row:
- ITP-00106 BE-TSO-0001: 2025-06-17, 2025-09-13
- ITP-00105 DE-TSO-0002: 2026-06-09
- ITP-00630 DK-TSO-0001: 2023-10-31
- ITP-00022 UK-TSO-0001: 2021-01-31, 2021-03-31, 2021-04-30, 2021-05-29, 2021-05-31, 2021-06-20, 2021-06-28, 2021-07-03, 2021-07-21, 2021-10-01, 2021-10-31, 2022-01-31, 2022-03-27, 2022-03-31
- ITP-00091 UK-TSO-0001: 2021-01-31, 2021-03-31, 2021-04-30, 2021-05-29, 2021-05-31, 2021-06-20, 2021-06-28, 2021-07-03, 2021-07-21, 2021-10-01, 2021-10-31, 2022-01-31, 2022-03-29, 2022-03-31, 2022-05-31

### Period boundaries

Gas days normally run 06:00 to 06:00 CET (`periodFrom` time 06:00). Series with periods that start at
another time:
- ITP-00022 UK-TSO-0001: 181 rows, gas days 2021-02-28 to 2022-04-30, start times {'01:00': 181}; 11 gas days have two rows
- ITP-00091 UK-TSO-0001: 175 rows, gas days 2021-02-28 to 2022-04-30, start times {'01:00': 175}; 11 gas days have two rows

These rows were kept as ENTSOG returns them. Their `gas_day` is still the date part of `periodFrom`, so
it is approximate for them; a 01:00 CET start is 00:00 UK time. Where a gas day has two rows, they cover
different periods (not exact duplicates). Choosing one is Phase 1 work.

### Quirk

ENTSOG's `meta.total` differed from `meta.count` (rows returned) in 46 of
71 non-empty chunks, by at most
2 rows. Completeness was checked per gas day
instead (missing days above).
