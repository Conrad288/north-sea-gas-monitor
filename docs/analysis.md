# Analysis spec

The event study estimates how TTF reacts to unplanned Norwegian outages. The
simulator reuses those estimates, with their uncertainty, on top of a simple and
transparent storage balance.

## Main specification (frozen 2026-12-10 before estimation)

Written and committed with the event data set (`data/history/events.csv`, `data/history/gie_eu_daily.csv`) before
any regression, return average or event-time curve was computed. The commit time is the proof. The main
specification below is THE result; every other run is listed here in advance and only shows how stable it is.
Anything changed after this commit goes in "Deviations from the frozen spec" with its reason.

**Question.** How much does the TTF front-month price move on the next trading day after Gassco first publishes an
unplanned outage, per 10 mcm/d of capacity lost, and does the move depend on how full EU storage is against normal?

**Data.**
- Outages: Gassco's UMMs (REMIT), ACER's export plus the live Atom store, read with rules 1-3 of
  `pipeline/transform/outages.py`. At the freeze the events were first published from 2021-07-16 to 2026-12-07;
  the first unplanned one on 2021-12-01.
- Prices: TTF front-month daily closes from `data/public/prices.json` (Yahoo `TTF=F`, 2021-01-04 on, roll days
  flagged). Controls: Brent `BZ=F` (Yahoo, NYMEX Brent Last Day Financial) and EUA via `CO2.L` (Yahoo: SparkChange
  Physical Carbon EUA ETC, LSE, EUR, physically backed by EUAs, from 2021-10-18). No free EUA futures series exists
  on Yahoo (probe: `EUA=F`, `CO2=F`, `MO=F`, contract tickers return nothing; `ECF=F` has one row); `CO2.L`'s levels
  track the EUA price (2022-2026 yearly ranges in the probe) with 0.1% unchanged closes and 5.7% zero-volume days.
- Storage: GIE AGSI+ EU aggregate % full from 2016-01-01 (`data/history/gie_eu_daily.csv`).

**Events** (`pipeline/analysis/events.py`). One event per incident and type: the threads of one incident id
(follow-ups "-A", "-B") with the same type (planned/unplanned) are one event; an unplanned follow-up under a planned
incident is its own unplanned event (it is unplanned news at its own time). The event's first message (lowest
version of its earliest thread) gives its publication time and its volume.

**Main sample rules**, applied in this order (the first that fails is the event's `excluded_reason`):
1. not an implausible volume (technical capacity or volume above 1,000 mcm/d: m3/d under an "mcm/d" label);
2. the first message is not a capacity increase (pattern A) or an unexplained negative (pattern C);
3. unplanned;
4. not Dismissed (an event is Dismissed only if every thread of it ended Dismissed);
5. version 1 present (otherwise the first publication time is unknown);
6. first-message volume >= **10 mcm/d**;
7. a TTF close on day -1 and day 0;
8. not overlapping: sorted by day 0, an event whose day 0 falls within days 0..4 of the last kept event is
   dropped (the first is kept).

Counts at the freeze: 2,647 threads -> 2,222 events -> 92 in the main sample (the full funnel is in the Phase 3
report, "Counts"). Day 0 runs from 2021-12-01 to 2026-11-27.

**Timing.** ICE Endex fixes the TTF end-of-day settlement in a window from 17:05 to 17:15 Amsterdam time (ICE Endex
Market Rules, Appendix B.1), and Yahoo's daily close for `TTF=F` is that settlement on Monday to Thursday (Friday:
the last NYMEX trade, seen up to 17:50). An event first published at or after **17:05 Amsterdam time**, or on a day
without a Yahoo row, counts from the next trading day (day 0). Trading days are Yahoo's rows. Evidence: the report's
"Timing evidence"; code: `pipeline/analysis/market.py`.

**Outcome.** r = 100 × ln(P_{h-1} / P_{-1}): the front-month log return in % from the close before day 0 to the
close of day h-1. Main: **h = 1** (the close of day -1 to the close of day 0). A window that contains a roll day is
dropped for that h (Yahoo keeps no history of expired contracts, so the same contract cannot be used on both sides).

**Model** (OLS, one row per event):

   r = α + β·Lost + γ·(Lost × StorageGap) + δ'X + ε

- Lost = first-message volume in units of **10 mcm/d** (so β is % per 10 mcm/d).
- StorageGap = EU % full minus the mean of the same calendar day in the 5 calendar years before the event's year,
  in percentage points, on the gas day before day 0 (negative = less gas than normal). No StorageGap main effect
  (the brief's model); a run with one is in the robustness list.
- X = Brent and EUA log returns (%) over the same window (each side: the last close on or before the TTF window's
  dates), month-of-day-0 dummies, weekday-of-day-0 dummies. The controls are centred at their sample means, so α is
  the average move at the average controls; β and γ do not change by centring.
- Complete cases only: an event with no Brent or EUA return for its window is dropped (counted).
- Standard errors: **HC3** (heteroskedasticity-robust); 95% intervals from the t distribution with n - k degrees
  of freedom.
- Reported: β, γ, α with 95% intervals, n, R², for h = 1, then h = 3 and 5 with the same rules.

**The site's number** ("What happens to the price?", Phase 3d): the fitted average move m(L, G) = α + β·L + γ·L·G
at outage size L (in 10 mcm/d) and storage gap G, with the controls at their means; its 95% band from the
covariance matrix of (α, β, γ) (HC3). Shown only inside the observed ranges of Lost and StorageGap; outside them it
is labelled an extrapolation and greyed out. If β's 95% interval contains 0, the panel says "No clear effect" first.

**Event-time picture.** Mean cumulative front-month log return from day -5 to day +10, relative to the close of day
-1 (0 there), for the main-sample events: the mean daily return across events at each relative day (roll-day
returns left out of that day's mean), cumulated. 95% band: bootstrap over events (2,000 resamples, percentile).
Raw returns, no controls. The same for the planned placebo.

**Robustness** (one table: β and γ with 95% intervals, n; h = 1 unless stated):
1. h = 3 and h = 5 (main rules);
2. threshold 5 mcm/d and 20 mcm/d;
3. without events whose day 0 is in December 2021 to December 2022;
4. without events in the flagged shock windows (February-March 2022, March 2026);
5. returns winsorised at the sample's 1st and 99th percentiles;
6. Lost × expected duration (first message's stop - start, days; units of 10 mcm) instead of Lost;
7. without controls (Lost and Lost × StorageGap only);
8. overlapping events kept, standard errors clustered by overlap cluster (day 0s less than 5 trading days apart
   chain into one cluster);
9. max volume over the event instead of the first-message volume;
10. Dismissed events included;
11. a StorageGap main effect added;
12. same-day aggregation: the events that pass rules 1-7 are summed by day 0 (Lost = the sum of their first-message
    volumes), one row per day, then the overlap rule on days. Added before estimation because "keep the first"
    can drop a larger outage that follows within 5 trading days.

**Placebos.**
1. Planned maintenance announced at least 7 days before it starts (lead time = first message start - first
   publication >= 7 days), same rules otherwise (type planned, not Dismissed, version 1, >= 10 mcm/d, overlap among
   planned events), day 0 from the publication time with the same 17:05 rule. Same model at h = 1: β should be
   about 0, and the event-time curve flat.
2. Permutation: 2,000 draws; in each, the main-sample events are given day 0s drawn at random without replacement
   from the trading days between the first and last real day 0 that have a clean 1-day return; everything that
   depends on the date (return, controls, storage gap, month, weekday) is recomputed, Lost stays with the event;
   β is re-estimated. Reported: where the real β falls in the draws, and the two-sided p-value (share of |β_perm| >=
   |β_real|).

**Power.** The smallest β the design could detect with 80% power in a two-sided 5% test: (1.96 + 0.84) × SE(β̂) from
the main model, and as a cross-check σ_r / (sd(Lost) √n) × 2.80 from the return volatility alone. Said plainly in
the results.

**Multiple testing.** The main specification is the result. The robustness grid and the placebos show whether it is
stable; none of them is a second chance at significance, and none replaces the main estimate if it differs.

**Code.** `pipeline/analysis/events.py`, `market.py`, `storage_gap.py` (data); `pipeline/analysis/event_study.py`
(estimation, Phase 3c); `python -m pipeline.run --job event_data` builds the data set.

## Results (estimated 2026-12-10)

Every number below is in `data/public/event_study.json` (as of the 2026-12-08 close) and on the site's methods page
(`#methods`). Units: % of the TTF front-month price; Lost in units of 10 mcm/d; 95% bands from the t distribution
with HC3 standard errors unless stated. Nothing here is a forecast: each number is a historical average over the
sample.

**Sample.** 2,647 Gassco UMM threads → 2,222 events (incident × type) → 92 unplanned events of at least 10 mcm/d
with no earlier event within 5 trading days, day 0s from 2021-12-01 to 2026-11-27. At h = 1, 87 of them enter the
regression (2 cross a contract roll, 3 have no Brent or EUA close). Exclusions per step: implausible volume 1,
capacity increase 59, unexplained negative 0, planned 1,533, Dismissed 21, no version 1 0, below 10 mcm/d 437, no
price data 0, overlapping 79.

**Main result: no clear effect.**

| Window | n | β per 10 mcm/d [95% band] | p | γ per pp of storage gap [95% band] | R² |
|--------|---|---------------------------|---|-------------------------------------|----|
| day 0 (h = 1, the main specification) | 87 | +0.37 [−0.92, +1.65] | 0.57 | +0.003 [−0.045, +0.052] | 0.25 |
| days 0–2 (h = 3) | 84 | +1.08 [−1.25, +3.41] | 0.36 | −0.032 [−0.119, +0.056] | 0.32 |
| days 0–4 (h = 5) | 77 | +0.88 [−2.20, +3.96] | 0.57 | +0.027 [−0.088, +0.142] | 0.34 |

- **Size.** On the day an unplanned outage was first announced, TTF moved on average +0.37% per 10 mcm/d of capacity
  lost, with a 95% band from −0.92% to +1.65%. At the 2026-12-08 close of 79.44 EUR/MWh that is about +0.29 EUR/MWh
  per 10 mcm/d (band −0.73 to +1.32), an illustration only. For the median first-message outage (15.8 mcm/d) at
  average storage, the fitted day-0 move is +0.68% (band −0.57% to +1.93%).
- **Storage.** γ is +0.003 percentage points on β per point of storage gap, band −0.045 to +0.052, p = 0.90. Across
  the observed gaps (−18.4 to +21.4 pp) the band on that adjustment is about ±1 point on β: the data cannot say
  whether tight storage makes the reaction bigger.
- **Power.** The smallest β this design finds 80% of the time in a two-sided 5% test is 1.8% per 10 mcm/d
  (2.80 × SE; the volatility-only cross-check gives 1.6%). For a median outage that is about 2.9%, or 2.3 EUR/MWh at
  79.44. Effects smaller than that would usually go unseen: "no clear effect" is not "no effect".
- **Event time.** The mean cumulative move since the close before the news stays inside a band that holds 0 on every
  day from −5 to +10, for unplanned outages (n = 92) and for the planned placebo (n = 94).

**Robustness (stability, not a search).** Every one of the 14 pre-registered rows (the 12 below, plus h = 3 and
h = 5) has a β band that includes 0, and every β lies inside the main estimate's band:

| Run | n | β [95% band] |
|-----|---|--------------|
| threshold 5 mcm/d | 163 | +0.44 [−0.68, +1.56] |
| threshold 20 mcm/d | 36 | +0.20 [−4.08, +4.49] |
| without Dec 2021 – Dec 2022 | 69 | −0.06 [−1.40, +1.27] |
| without the shock windows | 85 | +0.36 [−0.92, +1.64] |
| returns winsorised 1/99% | 87 | +0.35 [−0.94, +1.64] |
| Lost × expected duration (per 10 mcm of expected lost gas) | 87 | +0.06 [−0.64, +0.76] |
| without controls | 87 | +0.19 [−1.08, +1.46] |
| overlapping kept, clustered SEs (80 clusters) | 165 | −0.00 [−0.45, +0.45] |
| max volume of the event | 111 | +0.34 [−0.14, +0.82] |
| Dismissed included | 90 | +0.51 [−0.70, +1.73] |
| StorageGap main effect added | 87 | +0.60 [−0.82, +2.03] |
| same-day aggregation | 87 | +0.37 [−0.36, +1.10] |

(h = 3 and h = 5 are the other two rows; see the main table.)

**Placebos.**
- Planned maintenance announced at least 7 days ahead (n = 89): β = −0.42 [−1.01, +0.16], p = 0.16, as expected
  for news the market already had. Its γ is −0.049 [−0.092, −0.005], p = 0.03: the only one of the 36 β and γ bands
  on the methods page (main horizons, robustness, placebo) that excludes 0, where about 1.8 would by chance alone.
  It is reported as found, not explained away, and it does not change the main result.
- Random dates (2,000 draws from 1,196 trading days, mean n 85): the real β is above 73% of the random-date βs,
  two-sided p = 0.54; the middle 95% of the random-date βs runs from −1.29 to +1.31. The real β looks like an
  ordinary day.

## Deviations from the frozen spec

None in the estimation: every number in notebooks/03_event_study.ipynb sections 1-6 is the frozen specification as
written. Three things were found after estimation (2026-12-10), and one display rule changed later (note 4). They change no frozen number; each is shown next to
the frozen result, not instead of it.

1. **One main-sample event is not news (data).** `2020-16-unplanned` (Hammerfest LNG, the September 2020 fire):
   ACER's export dates its version 1 to 2021-12-01 09:00 UTC, 14 months after the outage began, so it is also the
   "first unplanned" message in the data description above. The market knew of this outage since 2020. Found
   because its 549-day expected duration makes it alone set the Lost × expected duration row (leverage 1.00).
   It stays in the frozen result. The main model without it is in notebook 03, section 7: h = 1 gives β = 0.36,
   95% interval −0.93 to 1.66, n = 86, against 0.37 (−0.92 to 1.65) with it. It is listed in docs/events-review.md
   for the hand-check. A future version should treat an event whose first message starts long before its
   publication as a re-publication, not news.
2. **Leverage 1 (numerical, not a change).** In the threshold-20 row two of the 36 events are the only ones in their
   month, so their month dummies fit them exactly: residual 0, leverage 1, and HC3's term for them is 0/0. They add
   nothing to β or its HC3 standard error, and dropping them gives identical numbers. In the Lost × duration row the
   leverage-1 event is 2020-16 (note 1).
3. **Yahoo rows on ICE Endex holidays (timing, not corrected).** Yahoo's TTF=F lists an unchanged close on Easter
   Mondays and 26 December (8 days since 2021), when ICE Endex is closed. The frozen rule takes Yahoo's rows as
   trading days, so an event can count from such a day. Two main-sample events have day 0 on Easter Monday
   (2023-177 on 2023-04-10, 2026-173 on 2026-04-06). At h = 1 both drop out under the complete-case rule (the LSE
   was closed too, so there is no EUA close). At h = 3 and 5 they are in, with windows one real trading day
   shorter. A future version should use ICE Endex's own calendar.
4. **Outside the data the site shows no number (display only, Phase 4.7, 2026-12-22).** The specification ("The site's
   number") labels a number outside the observed ranges an extrapolation and greys it out. The Price section now shows
   none, only what the data covers and the closest real outages, the rule the simulator has had since Phase 4.6
   (docs/design.md). No estimate changed.

## Weaknesses

**The three main weaknesses** (Phase 4a, decided by Conrad/Claude 2026-12-10). They are also the last three lines of
`event_study.json`'s `findings`, written by `weakness_lines` in `pipeline/analysis/event_study.py` from the file's
own numbers, and so on the methods page under "What this does and doesn't show".
1. **The instrument.** The front-month contract is next month's delivery, while most unplanned outages last hours to
   days: in the main sample the first message's expected duration has a median of 1.0 day, and 86 of the 92 events
   expected 3 days or less (`data/history/events.csv`, `expected_duration_days`). Any price effect is more likely in
   day-ahead or within-day prices, for which no free daily history was found (Phase 4 Part E probed for one:
   `docs/data-sources.md`, "Candidates").
2. **The timing.** Gassco's real-time exit nominations (updated every 5 minutes) can show a drop before the outage
   message is published, so day 0 may be late: part of any move could come before it.
3. **Power and data quality.** 87 events in the day-0 regression give wide bands: effects below about 1.8% per
   10 mcm/d usually go unseen. One event in the sample is not news (2020-16, Deviations note 1), and the UMM history
   joins two sources (point 7 below).

The full list, in rough order of how much they could matter:
1. **Small sample, low power.** 92 events (87 at h = 1). Effects below about 1.8% per 10 mcm/d, or roughly 2.3
   EUR/MWh for a median outage, would usually go unseen. The bands are wide at every horizon.
2. **Unofficial prices on the wrong calendar.** TTF=F on Yahoo is the NYMEX listing of the TTF contract, not ICE
   Endex's settlement, on the US calendar. Yahoo repeats a close on some ICE holidays (Deviations, note 3) and has no
   row on some days ICE trades (US holidays such as Labor Day): a message on such a day counts from the next Yahoo day,
   one ICE trading day late (e.g. 2023-292, Aasta Hansteen). Windows that cross a roll are dropped (2 events at
   h = 1, 8 at h = 3, 15 at h = 5).
3. **Lost is what Gassco expected in the first message, not what was lost.** Many outages ended sooner or later, or
   changed size in later messages. The max-volume row (+0.34 [−0.14, +0.82]) is the closest check.
4. **Day 0 is Gassco's publication.** Traders can hear earlier (operators, the platform, other UMMs), which would put
   part of a move before day 0; the event-time curves show no such drift beyond their bands, but they are wide.
5. **Controls are proxies.** Brent is Yahoo's BZ=F continuous front month (its own rolls are not adjusted). EUA is
   CO2.L, an exchange-traded commodity on the London Stock Exchange, which starts 2021-10-18 and follows the LSE
   calendar (3 events at h = 1 have no Brent or EUA close for their window). Other same-day news (weather, LNG, politics) is in the error
   term.
6. **Storage gap timing.** The gap is read on the gas day before day 0. AGSI+ publishes with a lag of about a day, so
   it is close to what the market knew, not exactly it.
7. **Data.** One main-sample event is not news (2020-16, Deviations note 1). The UMM history joins ACER's REMIT export
   to Gassco's live feed; a gap where the two meet (early December 2026, after the last day 0 used) is not ruled out
   and is an open question for the events hand-check (`docs/events-review.md`).
8. **Many tests.** 36 β and γ bands are reported; one excludes 0 (the placebo γ). The main specification is the
   result; the rest shows stability.

## Event study: the Phase 0 plan

Kept for the record. Where it differs from the frozen specification above, the frozen specification rules.

**Question:** how much does front-month TTF move after an unplanned Norwegian outage,
and is the move bigger when storage is tight?

1. **Events:** unplanned Gassco UMMs with a volume impact of at least 10 mcm/d (also test
   5 and 20). One event per incident: merge updates, use the first publication time.
2. **Timing:** match `published_at` to trading days. An event published after the TTF
   settlement time counts from the next trading day (check the exact ICE Endex
   settlement window).
3. **Outcome:** front-month TTF log return over windows h = 1, 3 and 5 trading days. Handle
   contract rolls so a roll is never counted as a price move.
4. **Model:**

   $$
   r_{i,h} = \alpha + \beta\,\text{Lost}_i + \gamma\,(\text{Lost}_i \times \text{StorageGap}_i) + \delta' X_i + \varepsilon_i
   $$

   - Lost = unplanned volume in mcm/d (also test expected lost energy = mcm/d ×
     expected duration)
   - StorageGap = EU % full minus the 5-year average on the event date
   - X = controls: Brent and EUA returns over the same window, month dummies, weekday
5. **Inference:** heteroskedasticity-robust standard errors; cluster or drop overlapping
   events.
6. **Robustness:** with and without the 2021–22 crisis period, different thresholds,
   winsorised returns.
7. **Placebo:** planned maintenance announced long in advance should show no day-0
   effect. If it does, the design is picking up something else.
8. **Output:** `event_study.json` plus a methods page: sample, n events, coefficients with
   95% intervals, what the result does and doesn't show.

## Storage balance and simulator

- **Scope:** EU aggregate, daily.
- **Baseline:** projected storage path = current level + the average net
  injection/withdrawal for each calendar day over the last 5 years (excluding 2022 as a
  robustness option).
- **Shock:** user picks an asset, lost volume (default: its capacity) and duration. Supply
  loss reaches the market with the 3–7 day transport lag, with no supply response by
  default. An optional slider lets extra LNG cover X% of the gap.
- **Storage impact:** lost mcm/d × days → TWh, using the stated conversion factor →
  change in % full on key dates (1 Nov, 1 Feb, end of winter).
- **Price impact:** β + γ × StorageGap from the event study, applied to the shock size,
  shown as a central estimate with its 95% band. Never a single number with no band.
- **Shown in the interface:** every assumption (conversion factor, lag, no supply response,
  sample period) in a visible "assumptions" panel.

**Honesty rule:** shocks larger than anything in the historical sample (for example Troll fully
offline for weeks) are out-of-sample. The simulator flags them as extrapolation.

## Price outlook (Phase 4.7): frozen specification

Written and committed on 2026-12-21, after the forward-curve probe (Phase 4.7a) and **before** any range, backtest,
coverage, volatility or challenger number was computed: the commit time is the proof, and its hash is in
`price_outlook.json` (`frozen_spec_commit`). Anything changed after this commit goes under "Deviations from the frozen
spec (price outlook)" below with its reason, as in the event study.

**Question.** Over the next week, and up to the day the current front-month contract stops trading, how far has the
TTF price typically moved, and do ranges built from that hold as often as they claim? A second question, answered
under a rule fixed here: does EU storage against its 5-year average add anything to "the price stays where it is"?
Nobody can call TTF's direction from public data, and the outlook does not try.

**Data.**
- Prices: TTF front-month daily closes in `data/public/prices.json` (Yahoo `TTF=F`, the NYMEX listing of the TTF
  contract, from 2021-01-04; US trading calendar). No forward curve: Phase 4.7a found no source the site may show
  (docs/data-sources.md, "Candidates: TTF forward curve"), so `forward_curve` is null with that reason.
- Contract boundaries: a new contract starts at every row with `is_roll_day` true (and at the first row). The outlook
  reads the flag and never recomputes it. The flag itself comes from `pipeline/sources/prices.py`: the first row after
  each expiry under ICE Endex's rule (trading stops two business days before the delivery month), checked against
  Yahoo's own `expireDate` (2026-12-30 for the January 2027 contract) and against Yahoo's month-coded series
  (`TTFF27.NYM` equals `TTF=F` from the 2026-11-30 roll on, Phase 4.7a). A contract's last trading day is the row
  before the next roll day.
- Delivery month of a contract: two months after the month of the previous contract's last trading day (that contract
  stopped trading in the month before its own delivery month); for the first contract in the data, one month after
  its own last trading day. Example: the contract that starts on the 2024-04-02 roll (the previous one last traded
  2024-03-28) delivers in May 2024.
- The current (live) contract's end is not observed yet. Its expected last trading day is the same rule as the flag
  (two business days, Monday to Friday, before the first day of its delivery month; `prices.expiry`). Trading days
  ahead of the last close are counted on Yahoo's calendar: weekdays that are not US exchange holidays (New Year's Day,
  Martin Luther King Jr. Day, Presidents' Day, Good Friday, Memorial Day, Juneteenth from 2022, Independence Day,
  Labor Day, Thanksgiving, Christmas; a Saturday holiday is taken on the Friday before, a Sunday one on the Monday
  after, except New Year's Day on a Saturday). A test checks this calendar against the weekdays with no row in
  prices.json. If the expected last trading day is not a trading day on that calendar, the trading day before it is
  used.
- Storage (challenger only): EU aggregate % full from `data/history/gie_eu_daily.csv` (GIE AGSI+), and, for gas days
  after that file's last day, from `data/public/storage.json` (the daily job's fetch, same rule). Credit: "Data: GIE
  (Gas Infrastructure Europe) AGSI+".

**Target and horizons.** The close of the **current front-month contract** h trading days (rows) after the origin
day t, only while that contract still trades: never across a roll, because the next contract has its own seasonal
level (winter vs summer), and a range across the roll would mix volatility with that step. Two horizons:
- **5 trading days** (h = 5): only if the contract has at least 5 more trading days after t.
- **To expiry**: h = the number of trading days after t up to and including the contract's last trading day, capped
  at 23. No forecast when t is the last trading day (h = 0).
Outcome: R = ln(P_{t+h} / P_t), both closes of the same contract.

**Returns.** r_t = ln(P_t / P_{t-1}) for every row that is not a roll day (and not the first row). A roll day has no
return: its change compares two contracts. Yahoo's unchanged closes on some ICE Endex holidays (Easter Monday, 26
December; event study Deviations, note 3) stay in as zero returns: stated, not corrected.

**Benchmark (the range the site shows by default).**
- Central value: today's close (a random walk: no drift, no direction).
- Volatility: EWMA of daily within-contract log returns with decay λ = 0.94, the RiskMetrics daily value (J.P.
  Morgan/Reuters, *RiskMetrics: Technical Document*, 4th ed., 1996): σ²_t = λ·σ²_{t-1} + (1 − λ)·r_t², zero mean. On a
  roll day there is no return and σ²_t = σ²_{t-1}. Start: σ² is set to the mean of the first 20 squared returns, on
  the row of the 20th return; the recursion runs from the next return on. σ_t uses returns up to and including day
  t (known at t's close). Annualized volatility = σ_t × √252 (252 trading days a year, the usual convention).
- Fat tails: standardized returns z_s = r_s / σ_{s-1} (each return divided by the volatility known the day before),
  for every return after the start period. At origin t the quantiles come from all z_s with s ≤ t (expanding window);
  at least **250** are required, otherwise the origin has no range ("not enough history").
- Range for horizon h: log-return bounds q_p × σ_t × √h, where q_p is the empirical p-quantile of those z (numpy's
  default linear interpolation), for p = 0.025 and 0.975 (95%), 0.10 and 0.90 (80%), 0.25 and 0.75 (50%). Price
  bounds = P_t × exp(bound), in EUR/MWh, rounded to 2 decimals for display.
- Known before computing: daily quantiles scaled by √h keep the daily fat tails at every horizon, while sums of daily
  returns are less fat-tailed, so wide intervals may be too wide at longer horizons; volatility that comes in bursts
  pulls the other way. The backtest decides; nothing is tuned after it.

**Backtest (benchmark).**
- Rolling origin: every trading day from **2022-01-03** to the last close, using only data up to and including the
  origin (the EWMA and the quantiles above are already causal). An origin enters a horizon's backtest when its range
  exists and its outcome is observed: for 5 days, the row t + 5 exists in the same contract; for "to expiry", the
  contract's last trading day has been observed (so the live contract is left out of that horizon). Origins without
  enough history are counted and reported.
- Hit: lower ≤ outcome ≤ upper (closed interval). Coverage = share of hits, per interval (50, 80, 95%) and horizon.
- **Overlap:** consecutive origins share most of their window (5-day windows overlap by 4 days; to-expiry windows in
  one contract all end on the same day), so hits are not independent. Coverage and width are reported over all
  origins; the **tests use non-overlapping origins**: walking forward from the first eligible origin, an origin is
  taken if it is on or after the outcome day of the last one taken. For 5 days that is about every fifth day; for to
  expiry it is one origin per contract.
- Kupiec unconditional-coverage test (Kupiec 1995, proportion of failures) on the non-overlapping origins: LR = −2
  ln[(1 − p)^(n−x) p^x / ((1 − x/n)^(n−x) (x/n)^x)] with p = 1 − nominal coverage, x = misses, n = origins (0·ln 0 =
  0), p-value from χ² with 1 degree of freedom.
- Mean width in EUR/MWh: the mean over all origins of P_t × (exp(upper) − exp(lower)).
- Coverage by calendar year of the origin (2022 on its own: the crisis; then 2023, 2024, 2025, 2026), over all
  origins, with n.
- Wording rule for the site (Phase 4.7d): the Simple sentence may say "an 80% chance" for a horizon only if the 80%
  range at that horizon passes the Kupiec test at 5% (p ≥ 0.05). Otherwise it states the backtest's own number:
  ranges built this way held X% of the time.

**Challenger (fundamentals).**
- Storage gap G(d) = EU % full on gas day d minus the mean of the same calendar day in the 5 calendar years before
  d's year (`pipeline/transform/storage.py`, `five_year_bands`, the rule storage.json uses), in percentage points.
- At origin t the model uses the gap **known at t's close**: gas day t − 2 calendar days. AGSI+ publishes a gas day
  on the evening after it ends, after the TTF close, so the newest published gas day at the close of t is t − 2.
  (Read this way so the backtest has no lookahead; storage moves a few tenths of a point a day.)
- Regressors: G(t − 2); its 20-day change G(t − 2) − G(t − 22) (gas days, since storage is a calendar-day series);
  11 dummies for the contract's delivery month (January the base) and an intercept.
- Model: OLS of y = R / h (the outcome's average daily log return) on the regressors; the point forecast of R is h ×
  ŷ. For 5 days this is plain OLS of R; for "to expiry" it lets one regression serve horizons from 1 to 23 days.
  One model per horizon type.
- Expanding window: at origin t the model is fitted on every earlier origin s (from the first trading day of 2021)
  whose outcome day is on or before t, with all regressors present. The first out-of-sample forecast is on
  2023-01-02 (the first trading day on or after it); the fit is redone at every origin.
- Score, out of sample (origins from 2023-01-02 with an observed outcome): squared error of the point forecast,
  (R − R̂)², against the random walk's R² (its forecast of the log return is 0). Loss differential d_t = (R − R̂)² −
  R². Diebold-Mariano: mean(d) / √(Newey-West long-run variance of d / n), Bartlett kernel with lag h − 1: 4 for 5
  days, 22 for to expiry (the cap 23, less 1), over all out-of-sample origins (HAC-corrected for the overlap);
  two-sided p from the standard normal.
- **Pre-set rule:** the challenger is shown on the site only if its out-of-sample mean squared error is lower than
  the random walk's at **both** horizons **and** the DM test rejects equal accuracy at 5% (two-sided p < 0.05) at
  **at least one** horizon. If it passes, the site shows its point forecast next to the benchmark range (the range
  stays the benchmark's). Otherwise the site shows only the benchmark, and the methods page reports the challenger's
  numbers and says it did not beat "the price stays where it is".

**Output.** `data/public/price_outlook.json` (pydantic `PriceOutlookFile`): as_of, the current contract (the roll day
it started on, its delivery month, its expected last trading day), today's close, per horizon the target date and the
50/80/95% bounds in EUR/MWh, the EWMA volatility (daily and annualized), the backtest table, the challenger table and
the rule's verdict, `forward_curve` (null, with the reason) and `frozen_spec_commit`. Built by `python -m
pipeline.run --job price_outlook` and as the last step of the daily job, after prices. Code:
`pipeline/analysis/price_outlook.py`.

**What it does not claim.**
- No direction: the central value is today's close, and the range is how far the price has moved, not where it
  goes.
- No fundamentals beyond storage, and storage only in the challenger, under the rule above.
- Nothing about news: an outage, a cold spell or a political event can move the price outside any range; the
  ranges assume the next weeks are like the recent past.
- Nothing past the current contract's expiry: without a forward curve there is no price for the next contract.
- Not advice. The prices are Yahoo's unofficial end-of-day series (docs/data-sources.md).

## Price outlook: results (run of 2026-12-22, prices to 2026-12-21)

First computed on 2026-12-21, after the specification above was committed (`6143511`, 11:45 UTC). The daily job
recomputes everything, so `price_outlook.json` and the methods page move on from the numbers here.

**Backtest of the range.** Origins from 2022-02-16 to 2026-12-14 (5 days; 31 earlier origins had fewer than 250
standardized returns). Coverage and width over all origins, Kupiec test on the non-overlapping ones:

| Horizon | Range | Coverage | Origins | Kupiec p (non-overlapping) | Mean width, EUR/MWh | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|
| 5 trading days | 50% | 48.1% | 923 | 0.216 (212) | 9.79 | 49.1 | 55.0 | 41.4 | 47.4 | 47.8 |
| 5 trading days | 80% | 76.7% | 923 | 0.658 (212) | 19.02 | 73.3 | 78.5 | 73.8 | 82.8 | 74.5 |
| 5 trading days | 95% | 93.7% | 923 | 0.191 (212) | 34.73 | 90.3 | 94.8 | 96.3 | 93.8 | 92.9 |
| To expiry | 50% | 52.3% | 1,144 | 0.293 (58) | 13.81 | 47.9 | 49.8 | 55.6 | 52.1 | 55.8 |
| To expiry | 80% | 80.4% | 1,144 | 0.280 (58) | 27.14 | 73.2 | 82.8 | 84.9 | 80.4 | 79.7 |
| To expiry | 95% | 94.8% | 1,144 | 0.952 (58) | 51.51 | 92.3 | 92.0 | 99.2 | 95.4 | 94.5 |

No range is rejected at 5%, so the wording rule allows "an 80% chance" at both horizons. Three limits: the 5-day
ranges held slightly less often than they claim (76.7% against 80%); in 2022 the 80% ranges held only 73% of the
time, probably because volatility rose faster than the EWMA followed; and the to-expiry test has 58 independent cases, so it
could miss a moderate error. A pass means "not rejected", not "proved".

**Challenger (storage gap).** Out of sample from 2023-01-03:

| Horizon | Origins | MSE, storage model (%²) | MSE, random walk (%²) | Ratio | DM statistic | p |
|---|---|---|---|---|---|---|
| 5 trading days | 758 | 98.9 | 85.5 | 1.16 | 1.94 | 0.053 |
| To expiry | 935 | 339.0 | 140.6 | 2.41 | 3.36 | 0.0008 |

A positive DM statistic means the storage model did worse. **Verdict: not shown.** It lost at both horizons, and to
expiry the loss is statistically clear. The likely reason: 11 delivery-month dummies are fitted on a handful of
contracts per month, and to expiry that average daily drift is multiplied by up to 23 days. That is how the frozen
model was specified, so it stays; a leaner model would be a new question with its own frozen rule. What this does
not show: that storage has no bearing on price, only that this model did not beat "the price stays where it is".

## Deviations from the frozen spec (price outlook)

1. **A close on a US holiday that is the contract's last trading day (2026-12-22, after the first results).** The
   spec moves an expected last trading day that falls on a US holiday to the trading day before. Yahoo has rows on two
   such holidays (2023-11-23 and 2025-07-04), so a close dated on the rule's own day would have stopped the job as
   "past expiry". Such a close now counts as the contract's last day. It touches only the live contract on such a day:
   no backtest, volatility or challenger number uses it, and none changed because of it.
