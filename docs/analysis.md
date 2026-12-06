# Analysis spec

The event study estimates how TTF reacts to unplanned Norwegian outages. The
simulator reuses those estimates, with their uncertainty, on top of a simple and
transparent storage balance.

## Event study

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
