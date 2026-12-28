// TypeScript mirrors of the public JSON contracts. The definition is the pydantic models in pipeline/models.py
// (and the table in docs/architecture.md); each type names its pydantic class. Change them together (CLAUDE.md).
//
// Types only exist at compile time: they say what the code expects, they do not check the files. The check at
// load time is in src/data/load.ts.

/** A UTC timestamp, ISO 8601 with a "Z", e.g. "2026-12-08T05:00:00Z" (pydantic `UtcDatetime`). */
export type UtcDatetime = string;
/** A gas day, written as its start date, e.g. "2026-12-07" (pydantic `GasDay`). Runs 06:00-06:00 CET. */
export type GasDay = string;

// ------------------------------------------------------------------------------------------------------------
// meta.json
// ------------------------------------------------------------------------------------------------------------

/** pydantic `DatasetMeta`: one dataset's entry in meta.json. */
export interface DatasetMeta {
  name: string;
  as_of: UtcDatetime;
  source_url: string;
  history_source_url?: string | null;
  /** Attribution the source requires; left out of the file when there is none. */
  credit?: string | null;
}

/** pydantic `MetaFile`: data/public/meta.json. */
export interface MetaFile {
  generated_at: UtcDatetime;
  /** Last daily-job run in which a dataset succeeded; absent until the first such run. */
  checked_at?: UtcDatetime | null;
  /**
   * Last hourly run in which the outage step succeeded. Refreshed on every run that commits anyway, otherwise once
   * it is 6 h old (pipeline/transform/publish.py, mark_outages_checked). Absent until the first such run.
   */
  outages_checked_at?: UtcDatetime | null;
  /** Keyed by dataset id: "outages", "storage", "flows", "network", "nominations", "prices", "event_study". */
  datasets: Record<string, DatasetMeta>;
}

// ------------------------------------------------------------------------------------------------------------
// nominations.json
// ------------------------------------------------------------------------------------------------------------

/** pydantic `NominationKind`: a points.yaml landing point, SEGAL, or Gassco's "other exit nominations". */
export type NominationKind = 'landing_point' | 'segal' | 'other';

/** pydantic `ExitNomination`: one exit's nomination for the gas day in progress, as Gassco publishes it. */
export interface ExitNomination {
  /** Landing-point id (as in flows.json), or "segal" / "other". */
  id: string;
  kind: NominationKind;
  name: string;
  /** The feed's entry title, e.g. "Exit Nomination Dornum (MSm3)". */
  gassco_name: string;
  /** Landing points only. */
  country: string | null;
  /** mcm/d (Gassco: MSm3 for the gas day), as published. */
  nomination_mcmd: number;
  /** One of the six points of flows.json's norway_total_mcmd. */
  in_norway_total: boolean;
  note: string | null;
}

/** pydantic `NominationsFile`: data/public/nominations.json. */
export interface NominationsFile {
  generated_at: UtcDatetime;
  /** Equal to updated_at. */
  as_of: UtcDatetime;
  source: 'Gassco';
  unit: 'mcm/d';
  /** The gas day in progress when the values were read. */
  gas_day: GasDay;
  /** The feed's time in the run that first saw these values ("as of", not "checked at"). */
  updated_at: UtcDatetime;
  exits: ExitNomination[];
  /** Gassco's "Sum Exit Nominations NCS", as published: every exit, St Fergus, SEGAL and "other" included. */
  ncs_total_mcmd: number;
  /** Our sum of the in_norway_total exits: the same six points as flows.json's norway_total_mcmd. */
  norway_total_mcmd: number;
}

// ------------------------------------------------------------------------------------------------------------
// event_study.json (Phase 3)
// ------------------------------------------------------------------------------------------------------------

/** pydantic `Coefficient`: an estimate, its standard error, 95% interval (t) and two-sided p-value. */
export interface Coefficient {
  estimate: number;
  se: number;
  ci_low: number;
  ci_high: number;
  p: number;
}

/** pydantic `Estimate`: one regression (the main specification, a robustness row, the placebo, a post-hoc check). */
export interface Estimate {
  id: string;
  label: string;
  /** Return window in trading days. */
  h: 1 | 3 | 5;
  n: number;
  /** % of the front-month price per 10 mcm/d lost (per 10 mcm of expected lost gas when units says so). */
  beta: Coefficient;
  /** Added to beta per percentage point of EU storage above its 5-year average. */
  gamma: Coefficient;
  r2: number;
  se_type: 'HC3' | 'cluster';
  n_clusters: number | null;
  dropped: {roll: number; controls: number; other: number};
  max_leverage: number;
  units: 'pct_per_10_mcmd' | 'pct_per_10_mcm';
  note: string | null;
  /** beta's 95% interval excludes 0. */
  significant: boolean;
}

/** pydantic `Calculator`: the fitted move alpha + beta L + gamma L G (controls at their means) and its band. */
export interface Calculator {
  alpha: number;
  beta: number;
  gamma: number;
  /** 3 x 3 covariance of (alpha, beta, gamma), HC3. */
  cov: number[][];
  df_resid: number;
  /** t(0.975, df_resid): the 95% band is mean ± t_critical × standard error. */
  t_critical: number;
  /** L = outage (mcm/d) / lost_unit_mcmd. */
  lost_unit_mcmd: number;
  /** The observed ranges: outside them a number is an extrapolation. */
  lost_range_mcmd: [number, number];
  gap_range_pp: [number, number];
  median_lost_mcmd: number;
  /** EU storage minus its 5-year average (pp) on the latest gas day in the data. */
  today_gap_pp: number;
  today_gap_day: GasDay;
}

/** pydantic `CurvePoint`: mean cumulative move (%) since the close of day −1, with its 95% bootstrap band. */
export interface CurvePoint {
  day: number;
  mean: number;
  lower: number;
  upper: number;
  n: number;
}

/** pydantic `EventTimeCurve`: day −5 to +10 around day 0. */
export interface EventTimeCurve {
  id: 'main' | 'placebo';
  label: string;
  n_events: number;
  points: CurvePoint[];
}

/** pydantic `EventStudyFile`: data/public/event_study.json, written by `--job event_study` (run by hand). */
export interface EventStudyFile {
  generated_at: UtcDatetime;
  /** The newest TTF close the estimation could use, at 00:00 UTC. */
  as_of: UtcDatetime;
  /** The day the specification was frozen, before any estimate (docs/analysis.md), and the commit that froze it. */
  frozen_on: string;
  frozen_commit: string;
  /** The frozen main specification in a few plain lines (the full text: docs/analysis.md at frozen_commit). */
  spec: string[];
  /** What the result does and does not show (3-5 lines with their numbers), then the main weaknesses: at most
   * 8 lines, never "will". */
  findings: string[];
  sample: {
    first_day0: string;
    last_day0: string;
    n_events: number;
    threshold_mcmd: number;
    overlap_window_days: number;
    /** "17:05 Europe/Amsterdam": published at or after it, the event counts from the next trading day. */
    cutoff: string;
    counts: {step: string; n: number}[];
  };
  main: Estimate;
  /** h = 1, 3, 5 under the main rules; the first is `main`. */
  horizons: Estimate[];
  calculator: Calculator;
  /** The main curve, then the planned placebo. */
  event_time: EventTimeCurve[];
  robustness: Estimate[];
  placebo: Estimate;
  permutation: {
    n_draws: number;
    beta_real: number;
    p_two_sided: number;
    /** Share of the draws below the real beta, %. */
    percentile: number;
    draws_low: number;
    draws_high: number;
    n_days_pool: number;
    mean_n: number;
  };
  power: {
    /** 2.80 × SE(beta): the smallest effect found with 80% power in a two-sided 5% test. */
    mde_pct_per_10_mcmd: number;
    mde_analytic: number;
    sigma_daily_pct: number;
    sd_lost: number;
    n: number;
  };
  /** Checks found after estimation (docs/analysis.md, "Deviations"); not the result. */
  post_hoc: Estimate[];
  /** Every main-sample event, by day 0 (Phase 4.6): what the price actually did, shown beside the model. */
  events: StudyEvent[];
}

/**
 * pydantic `StudyEvent`: one main-sample event as the site shows it beside the model. Display data from events.csv
 * and prices.json; the move is the main specification's h = 1 return (close of day −1 to close of day 0, the first
 * close after the news), null when that window crosses a contract roll.
 */
export interface StudyEvent {
  event_id: string;
  /** As the UMM names it ("Kaarstoe"); the site shows the topology asset's name when it has one. */
  asset_name: string;
  topology_id: string | null;
  day0: string;
  first_volume_mcmd: number;
  /** Null when unknown. */
  expected_duration_days: number | null;
  /** The regression's StorageGap (pp): EU % full minus its 5-year average on the gas day before day 0. */
  storage_gap_pp: number | null;
  move_pct: number | null;
  move_eur_mwh: number | null;
  in_regression: boolean;
}

// ------------------------------------------------------------------------------------------------------------
// simulator_params.json (Phase 4)
// ------------------------------------------------------------------------------------------------------------

/** pydantic `SimKind`: what a simulator asset is. */
export type SimKind = 'field' | 'plant' | 'group' | 'hub' | 'pipeline' | 'landing_point';
/** pydantic `SimNodeKind`: a junction is where lines meet without a topology node (sim_junctions.csv). */
export type SimNodeKind = 'field' | 'plant' | 'group' | 'hub' | 'landing_point' | 'junction';
/** pydantic `SimEdgeKind`: a pipeline section, a field's tie-in or group member (inlet), or Draupner S -> E (link). */
export type SimEdgeKind = 'pipeline' | 'inlet' | 'link';

/** pydantic `CapacityRecord`: one row of pipeline/config/capacities.csv. A null capacity is unknown: not modelled. */
export interface CapacityRecord {
  /** The topology id, or "<pipeline id>:<from>><to>" for one section of a pipeline. */
  id: string;
  topology_id: string;
  kind: SimKind;
  segment_from: string | null;
  segment_to: string | null;
  capacity_mcmd: number | null;
  basis: string | null;
  source: string | null;
  source_url: string | null;
  /** Where in the source: the table row, or the UMM message id. */
  page_line: string | null;
  /** "2024-12" (Gassco's table) or the UMM's publication day. */
  as_of: string | null;
  note: string | null;
}

/** pydantic `SimNode`: a node of the routing graph. */
export interface SimNode {
  id: string;
  name: string;
  kind: SimNodeKind;
  /** The most gas through this node per day; null: unknown, so not a limit. */
  capacity_mcmd: number | null;
  capacity_id: string | null;
  /** network.geojson has a feature with this id (junctions and SEGAL do not). */
  on_map: boolean;
  /** Exits every route to which passes through this node. */
  sole_supply_of: string[];
  note: string | null;
}

/** pydantic `SimEdge`: gas can move from from_node to to_node. */
export interface SimEdge {
  id: string;
  kind: SimEdgeKind;
  from_node: string;
  to_node: string;
  /** The pipeline, for pipeline sections. */
  asset_id: string | null;
  /** Pipeline sections: capacities.csv (null: unknown, not a limit). Inlets and links: null. */
  capacity_mcmd: number | null;
  capacity_id: string | null;
  sole_supply_of: string[];
}

/** pydantic `SimExit`: a landing point, with Gassco's nomination on SimNominations.gas_day. */
export interface SimExit {
  id: string;
  name: string;
  country: string;
  /** In the EU: counted by the "EU landing points only" option. */
  eu: boolean;
  nomination_mcmd: number;
}

/** pydantic `SimAsset`: something the simulator can cut (or uprate). */
export interface SimAsset {
  id: string;
  name: string;
  kind: SimKind;
  modelled: boolean;
  /** Why it is not modelled. */
  reason: string | null;
  nodes: string[];
  edges: string[];
  /** The default cut (a landing point is cut by today's nomination instead); null: unknown. */
  capacity_mcmd: number | null;
  /** How capacity_mcmd was found, with the arithmetic. */
  capacity_text: string | null;
  capacity_ids: string[];
  reaches: string[];
  sole_supply_of: string[];
  can_uprate: boolean;
}

/** pydantic `SimNominations`: which nominations.json the exits' values come from. */
export interface SimNominations {
  gas_day: GasDay;
  as_of: UtcDatetime;
  source_url: string;
  /** Gassco's "other" exit: not a landing point, not modelled. */
  other_mcmd: number;
  ncs_total_mcmd: number;
}

/** pydantic `BaselineDay`: one gas day of the projected EU storage path with no shock. */
export interface BaselineDay {
  date: GasDay;
  twh: number;
  pct: number;
  /** The lowest and highest of the paths from today's level with each gas year's own profile. */
  low_pct: number;
  high_pct: number;
  /** EU % full on this calendar day in the band years (null if one year has no value). */
  avg5y_pct: number | null;
  min5y_pct: number | null;
  max5y_pct: number | null;
}

/** pydantic `BaselineVariant`: all five gas years, or without 2022. */
export interface BaselineVariant {
  id: 'all' | 'ex2022';
  label: string;
  gas_years: string[];
  spread_years: string[];
  band_note: string;
  /** Consecutive gas days, the start day first. */
  days: BaselineDay[];
}

/** pydantic `StorageBaseline`. */
export interface StorageBaseline {
  start_day: GasDay;
  start_twh: number;
  start_pct: number;
  /** EU working gas volume (GIE AGSI+) on capacity_day, TWh. */
  capacity_twh: number;
  capacity_day: GasDay;
  key_dates: {date: GasDay; label: string}[];
  /** "all" first, then "ex2022". */
  variants: BaselineVariant[];
  source_url: string;
  credit: string;
}

/** pydantic `SimConversion`: 1 Sm3 = 11.111 kWh, so 1 mcm = 0.011111 TWh. */
export interface SimConversion {
  kwh_per_sm3: number;
  twh_per_mcm: number;
  source_url: string;
  source_quote: string;
}

/** pydantic `SimPrice`: the event study's numbers the price range needs. */
export interface SimPrice {
  as_of: UtcDatetime;
  alpha: number;
  beta: number;
  gamma: number;
  /** 3 x 3, order (alpha, beta, gamma), HC3. */
  cov: number[][];
  t_critical: number;
  lost_unit_mcmd: number;
  lost_range_mcmd: [number, number];
  gap_range_pp: [number, number];
  /** Expected durations in the main sample, without the event that is not news, days. */
  duration_range_days: [number, number];
  first_day0: string;
  last_day0: string;
  n_events: number;
  /** event_study.json's events, copied unchanged. */
  events: StudyEvent[];
  /** The event at each end of lost_range_mcmd and duration_range_days (ties: the latest day 0). */
  range_events: {volume_low: string; volume_high: string; duration_low: string; duration_high: string};
}

/** pydantic `Assumption`: one line of the Assumptions panel and of "How the simulator works". */
export interface Assumption {
  id: string;
  label: string;
  value: string;
  detail: string;
  source: string;
  source_url: string | null;
}

/** pydantic `SimulatorParamsFile`: data/public/simulator_params.json. */
export interface SimulatorParamsFile {
  generated_at: UtcDatetime;
  /** storage.json's as_of: the input that moves every day. */
  as_of: UtcDatetime;
  nodes: SimNode[];
  edges: SimEdge[];
  exits: SimExit[];
  assets: SimAsset[];
  capacities: CapacityRecord[];
  nominations: SimNominations;
  baseline: StorageBaseline;
  conversion: SimConversion;
  price: SimPrice;
  assumptions: Assumption[];
}

// ------------------------------------------------------------------------------------------------------------
// prices.json
// ------------------------------------------------------------------------------------------------------------

/** pydantic `PricePoint`: one trading day. */
export interface PricePoint {
  date: string;
  /** EUR/MWh. */
  close: number;
  /** The first row after a front-month expiry: its change from the previous row compares two contracts. */
  is_roll_day: boolean;
}

/** pydantic `PricesFile`: data/public/prices.json (optional on the site: the TTF panel hides without it). */
export interface PricesFile {
  generated_at: UtcDatetime;
  /** The last trading day at 00:00 UTC. */
  as_of: UtcDatetime;
  source: 'Yahoo Finance TTF=F';
  label: string;
  unit: 'EUR/MWh';
  /** Trading days, oldest first. */
  series: PricePoint[];
}

// ------------------------------------------------------------------------------------------------------------
// price_outlook.json (Phase 4.7; docs/analysis.md, "Price outlook: frozen specification")
// ------------------------------------------------------------------------------------------------------------

export type OutlookLevel = 50 | 80 | 95;
export type OutlookHorizonId = '5d' | 'expiry';

/** pydantic `OutlookBand`: one interval, EUR/MWh. */
export interface OutlookBand {
  level: OutlookLevel;
  low: number;
  high: number;
}

/** pydantic `OutlookHorizon`: h, target_date and bands are given together, or a reason why there is no range. */
export interface OutlookHorizon {
  id: OutlookHorizonId;
  label: string;
  /** Trading days after the last close. */
  h: number | null;
  target_date: string | null;
  /** 50, 80, 95, nested; empty without h. */
  bands: OutlookBand[];
  unavailable_reason: string | null;
}

/** pydantic `OutlookFanPoint`: the range on one future trading day. */
export interface OutlookFanPoint {
  date: string;
  h: number;
  bands: OutlookBand[];
}

/** pydantic `BacktestRow`: one interval at one horizon over the rolling-origin backtest. */
export interface BacktestRow {
  horizon: OutlookHorizonId;
  level: OutlookLevel;
  /** All origins (their windows overlap). */
  n: number;
  hits: number;
  /** hits / n, 0 to 1. */
  coverage: number;
  /** EUR/MWh. */
  mean_width: number;
  /** Non-overlapping origins, for the Kupiec test. */
  n_test: number;
  hits_test: number;
  kupiec_lr: number;
  kupiec_p: number;
  /** kupiec_p >= 0.05. */
  passes: boolean;
  by_year: {year: number; n: number; coverage: number}[];
}

/** pydantic `ChallengerRow`: the storage challenger against the random walk, out of sample. */
export interface ChallengerRow {
  horizon: OutlookHorizonId;
  n: number;
  first_origin: string;
  last_origin: string;
  /** Mean squared error of the log return, %^2. */
  mse_challenger: number;
  mse_random_walk: number;
  ratio: number;
  /** Diebold-Mariano: positive when the challenger did worse. */
  dm_stat: number;
  dm_p: number;
  nw_lag: number;
  lower_loss: boolean;
  dm_rejects: boolean;
  last_fit: {gap: number; gap_change_20d: number; n: number};
}

/** pydantic `PriceOutlookFile`: data/public/price_outlook.json (optional: the outlook block hides without it). */
export interface PriceOutlookFile {
  generated_at: UtcDatetime;
  /** The last close's trading day at 00:00 UTC. */
  as_of: UtcDatetime;
  title: 'Price outlook: a range, not a prediction or advice';
  frozen_on: string;
  frozen_spec_commit: string;
  spec: string[];
  not_claimed: string[];
  close_date: string;
  /** EUR/MWh: the range's centre. */
  close: number;
  contract: {
    started_on: string;
    /** "2027-01". */
    delivery_month: string;
    /** "January 2027". */
    label: string;
    expected_last_trading_day: string;
    trading_days_left: number;
  };
  volatility: {
    lam: 0.94;
    daily_pct: number;
    annualized_pct: number;
    realized_3m_annualized_pct: number;
    n_standardized: number;
    quantiles: {p: number; z: number}[];
  };
  /** 5d, then expiry. */
  horizons: OutlookHorizon[];
  /** Every trading day from the next one to the expiry horizon's target date. */
  fan: OutlookFanPoint[];
  backtest: {
    start: string;
    first_origin: string;
    last_origin: string;
    n_without_history: number;
    /** 5d 50/80/95, then expiry 50/80/95. */
    rows: BacktestRow[];
  };
  challenger: {
    rule: string;
    rows: ChallengerRow[];
    shown: boolean;
    verdict: string;
    /** Only when shown. */
    forecasts: {horizon: OutlookHorizonId; log_return_pct: number; price: number}[] | null;
  };
  /** No free source the site may show (docs/data-sources.md). */
  forward_curve: null;
  forward_curve_reason: string;
}

// ------------------------------------------------------------------------------------------------------------
// flows.json
// ------------------------------------------------------------------------------------------------------------

/** pydantic `FlowStatus` (ENTSOG flowStatus). Provisional values may be revised. */
export type FlowStatus = 'Confirmed' | 'Provisional';

/** pydantic `Conversion`: mcm/d = kWh/d / kwh_per_m3 / 1,000,000. */
export interface Conversion {
  kwh_per_m3: number;
  reference: string;
  source_url: string;
}

/** pydantic `LandingPointFlow`: one landing point on the latest gas day. */
export interface LandingPointFlow {
  landing_point_id: string;
  name: string;
  /** ISO 3166-1 alpha-2 of the receiving country (GB, not UK). */
  country: string;
  /** mcm/d; null only for a point outside the Norway total with no value on the latest gas day. */
  flow_mcmd: number | null;
  status: FlowStatus | null;
  in_norway_total: boolean;
  note: string | null;
}

/** pydantic `FlowDay`: one gas day of the 90-day history. */
export interface FlowDay {
  gas_day: GasDay;
  norway_total_mcmd: number | null;
  points: Record<string, number | null>;
}

/** pydantic `FlowsFile`: data/public/flows.json. Flow per LANDING POINT (ENTSOG), not per pipeline. */
export interface FlowsFile {
  generated_at: UtcDatetime;
  as_of: UtcDatetime;
  source: 'ENTSOG Transparency Platform';
  unit: 'mcm/d';
  conversion: Conversion;
  latest_gas_day: GasDay;
  /** Sum of the points with in_norway_total on latest_gas_day. */
  norway_total_mcmd: number;
  points: LandingPointFlow[];
  history: FlowDay[];
}

// ------------------------------------------------------------------------------------------------------------
// outages.json
// ------------------------------------------------------------------------------------------------------------

/** REMIT event status, as published (pydantic `Outage.status`). */
export type OutageStatus = 'Active' | 'Dismissed' | 'Inactive';

/** pydantic `Outage`: one UMM thread, as of its latest version. */
export interface Outage {
  /** UMM thread id, e.g. "2026-170-B". */
  id: string;
  /** Slug of the published asset name (one per spelling). Not the map id: use topology_id. */
  asset_id: string;
  /** The network.geojson feature id of the affected asset (pipeline/config/asset_aliases.csv). The map joins on it. */
  topology_id: string;
  /** As published, e.g. "Kaarstoe" (Gassco writes Norwegian letters in ASCII). */
  asset_name: string;
  type: 'planned' | 'unplanned';
  /** Event start and end of the latest version, UTC. */
  start: UtcDatetime;
  end: UtcDatetime;
  /** Unavailable capacity in mcm/d, always > 0. */
  volume_mcmd: number;
  /** Publication time of the thread's first version (when the market first heard). */
  published_at: UtcDatetime;
  /** Publication time of its latest version. */
  updated_at: UtcDatetime;
  status: OutageStatus;
  /** Follow-up threads ("2026-170", "2026-170-B") share it. */
  incident_id: string;
}

/** pydantic `OutagesFile`: data/public/outages.json. */
export interface OutagesFile {
  generated_at: UtcDatetime;
  /** Newest publication time in the source data: how fresh the outage list is. */
  as_of: UtcDatetime;
  records: Outage[];
}

// ------------------------------------------------------------------------------------------------------------
// storage.json
// ------------------------------------------------------------------------------------------------------------

/** pydantic `StorageStatus`, GIE AGSI+: E estimated (still revised), C confirmed, N no data. */
export type StorageStatus = 'E' | 'C' | 'N';

/**
 * pydantic `StoragePoint`: one gas day of the EU series. The band is EU % full on the same day in the 5 previous
 * calendar years; all three band values are null when one of those years has no value for that day.
 */
export interface StoragePoint {
  date: GasDay;
  /** Gas in storage, TWh. */
  eu_twh: number;
  /** % of working gas volume. */
  eu_pct: number;
  avg5y_pct: number | null;
  min5y_pct: number | null;
  max5y_pct: number | null;
  status: StorageStatus;
}

/** pydantic `CountryStorage`: one member state's latest gas day with data. */
export interface CountryStorage {
  country: string;
  name: string;
  date: GasDay;
  twh: number;
  pct: number;
  status: StorageStatus;
}

/** pydantic `StorageFile`: data/public/storage.json. GIE requires its credit wherever this data appears. */
export interface StorageFile {
  generated_at: UtcDatetime;
  /** End of the latest gas day in the series, UTC. */
  as_of: UtcDatetime;
  source: 'GIE AGSI+';
  /** Consecutive gas days, oldest first. */
  series: StoragePoint[];
  by_country: CountryStorage[];
}

// ------------------------------------------------------------------------------------------------------------
// network.geojson
// ------------------------------------------------------------------------------------------------------------

/** pydantic `NetworkNodeType`. A hub is a platform where gas changes pipeline (Draupner S/E). */
export type NetworkNodeType = 'field' | 'plant' | 'pipeline' | 'landing_point' | 'group' | 'hub';
/** pydantic `GeometryQuality`: "schematic" is a straight line standing in for a segment Sodir does not have. */
export type GeometryQuality = 'sodir' | 'schematic' | 'none';

/** pydantic `Position`: [longitude, latitude], WGS 84. */
export type Position = [number, number];

/** pydantic `PointGeometry` | `LineStringGeometry` | ... (`NetworkGeometry`). */
export type NetworkGeometry =
  | {type: 'Point'; coordinates: Position}
  | {type: 'LineString'; coordinates: Position[]}
  | {type: 'MultiLineString'; coordinates: Position[][]}
  | {type: 'Polygon'; coordinates: Position[][]}
  | {type: 'MultiPolygon'; coordinates: Position[][][]};

/**
 * pydantic `NetworkFeatureProperties`. Every key is always present, null where it does not apply.
 * (A `type`, not an `interface`: only a type alias fits GeoJSON's `{[key: string]: any}` properties, which deck.gl's
 * GeoJsonLayer expects.)
 */
export type NetworkFeatureProperties = {
  id: string;
  type: NetworkNodeType;
  name: string;
  /** Landing points only. */
  country: string | null;
  geometry_quality: GeometryQuality;
  source: string;
  source_url: string;
  /** Groups only. */
  members: string[] | null;
  /** Schematic links only: the pipeline the link completes. */
  part_of: string | null;
  /** Pipelines only: false for routes outside Gassled (FLAGS, FUKA into SEGAL). */
  gassled: boolean | null;
  /** Fields only: Sodir's activity status as published, e.g. "Producing", "Shut down". */
  status: string | null;
  /**
   * Pipelines only (links too). "downstream": the coordinates of every part run the way the gas moves (first point
   * upstream), so particles can follow them. "unknown": not oriented (rows disagree, or no row orients a part);
   * the map draws no particles on it.
   */
  direction: PipelineDirection | null;
  /**
   * Pipelines only (links take their pipeline's). "trunk": a main export line (Gassled area D, a line ending at a
   * landing point, Polarled, Langeled North, Åsgard Transport, Statpipe rich gas), drawn bright and wide; "feeder":
   * every other line, thin and faint.
   */
  tier: PipelineTier | null;
};

/** pydantic `PipelineDirection`. */
export type PipelineDirection = 'downstream' | 'unknown';

/** pydantic `PipelineTier` (pipeline/transform/topology.py, pipeline_tiers). */
export type PipelineTier = 'trunk' | 'feeder';

/** pydantic `NetworkFeature`. Groups have a null geometry. */
export interface NetworkFeature {
  type: 'Feature';
  geometry: NetworkGeometry | null;
  properties: NetworkFeatureProperties;
}

/** pydantic `NetworkFile`: data/public/network.geojson, a FeatureCollection with two foreign members. */
export interface NetworkFile {
  type: 'FeatureCollection';
  generated_at: UtcDatetime;
  as_of: UtcDatetime;
  features: NetworkFeature[];
}

// ------------------------------------------------------------------------------------------------------------
// Natural Earth base layer (web/public/geo/, not a pipeline contract)
// ------------------------------------------------------------------------------------------------------------

/**
 * A land file (web/scripts/build-geo.mjs): a FeatureCollection of polygons, properties emptied, plus `cuts`, the
 * lines along which the land was cut. Edges along a cut are not coast, so the coastline skips them. The borders file
 * (build-borders.mjs) has the same shape, with lines and no `cuts`.
 */
export interface BaseGeoFile {
  type: 'FeatureCollection';
  cuts?: {lon: number[]; lat: number[]};
  features: {type: 'Feature'; properties: Record<string, never>; geometry: NetworkGeometry}[];
}
