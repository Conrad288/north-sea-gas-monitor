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

## Deviations from the frozen spec

None so far.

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
