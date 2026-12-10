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
  /** What the result does and does not show: 3-5 plain lines with their numbers, never "will". */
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
 * lines along which the land was cut. Edges along a cut are not coast, so the coastline skips them.
 */
export interface BaseGeoFile {
  type: 'FeatureCollection';
  cuts?: {lon: number[]; lat: number[]};
  features: {type: 'Feature'; properties: Record<string, never>; geometry: NetworkGeometry}[];
}
