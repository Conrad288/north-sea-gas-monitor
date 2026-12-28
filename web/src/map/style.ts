// Every colour, width and camera position of the map in one place (docs/design.md, "Look" and "Globe").
// deck.gl colours are [red, green, blue, alpha], each 0-255.

export type RGBA = [number, number, number, number];

/** One accent colour for gas: pipelines, fields and the landing-point dots all use it. */
const GAS: [number, number, number] = [77, 208, 225];
const gas = (alpha: number): RGBA => [...GAS, alpha];

export const COLORS = {
  /** Outside the globe (space): near-black blue. Also the page background in styles.css (--space). */
  space: [6, 10, 17, 255] as RGBA,
  ocean: [10, 16, 25, 255] as RGBA,
  land: [24, 32, 44, 255] as RGBA,
  coastline: [62, 74, 90, 255] as RGBA,
  /** Country borders: fainter than the coast. */
  border: [62, 74, 90, 170] as RGBA,
  /** Country names: the quietest text on the map (4.7:1 on the land colour). */
  countryLabel: [126, 138, 154, 255] as RGBA,

  fieldFill: gas(30),
  fieldLine: gas(110),
  /** Fields Sodir lists as "Shut down": dimmer still. */
  fieldFillShutDown: gas(10),
  fieldLineShutDown: gas(45),

  /** Main export lines (network.geojson tier "trunk"): bright. */
  pipelineTrunk: gas(235),
  /** Field lines (tier "feeder"): faint, so the trunks read first. */
  pipelineFeeder: gas(95),

  landingPoint: gas(235),
  /** Dot fill at partial opacity, so overlapping dots (Dornum and Emden) and the pipes under them stay visible. */
  landingPointFill: gas(150),
  /** A landing point with no flow on the latest gas day. */
  landingPointNoData: [125, 131, 140, 255] as RGBA,
  /** Plants and hubs: neutral, so the eye goes to the gas first. */
  facility: [196, 202, 210, 230] as RGBA,

  /** Landing-point labels (--text in styles.css). */
  label: [230, 235, 241, 255] as RGBA,
  labelNoData: [143, 153, 167, 255] as RGBA,
  /** Plant and hub labels: quieter than the landing points (--text-2 in styles.css, a step down the grey ramp). */
  facilityLabel: [170, 180, 193, 255] as RGBA,
  /** Behind each label, so it stays readable where it crosses a pipeline (contrast: docs/design.md, "Palette"). */
  labelBackground: [6, 10, 17, 199] as RGBA,
  /** Hover highlight (deck.gl autoHighlight). */
  highlight: [255, 255, 255, 90] as RGBA,

  /**
   * Flow particles: a pale, near-white cyan, so they stand out from the cyan lines they run on (in the line colour
   * they disappear into it). Dimmer on routes outside Gassled, like the lines under them.
   */
  particle: [214, 250, 255, 255] as RGBA,
  /** On feeders: dimmer, like the line under them. */
  particleFeeder: [214, 250, 255, 110] as RGBA,

  // Outages: one warning hue (amber) in two tints, checked for colour-blind separation (docs/design.md). The words
  // "Planned" / "Unplanned" go with them in every list and tooltip, so colour is never the only signal.
  /** Planned outage ring: muted amber #c08a4c (--planned). */
  ringPlanned: [192, 138, 76, 255] as RGBA,
  ringPlannedFill: [192, 138, 76, 40] as RGBA,
  /** Unplanned outage ring: bright amber #ffa23a (--unplanned). */
  ringUnplanned: [255, 162, 58, 255] as RGBA,
  ringUnplannedFill: [255, 162, 58, 64] as RGBA,
  /** A dismissed message (shown only with the toggle): faint, so it never reads as in force. */
  ringDismissed: [192, 138, 76, 110] as RGBA,
  ringDismissedFill: [192, 138, 76, 12] as RGBA,
};

/** Line widths in screen pixels, so they stay thin at every zoom. */
export const WIDTHS = {
  coastline: 0.6,
  border: 0.7,
  fieldOutline: 0.8,
  /** About twice the feeders: the eye follows the export system first (docs/design.md, "Hierarchy"). */
  pipelineTrunk: 2.4,
  pipelineFeeder: 1.1,
};

/**
 * Dash pattern for schematic lines: [dash, gap] in deck.gl's default dash unit, the line width (dashJustified).
 * On a 2.4 px trunk, [6, 4] draws dashes of about 7 px with 5 px gaps; on a 1.1 px feeder, 3 px with 2 px gaps.
 */
export const SCHEMATIC_DASH: [number, number] = [6, 4];
/** [0, 0] means "no dash" for deck.gl's PathStyleExtension. */
export const SOLID: [number, number] = [0, 0];

/** Dot radii in screen pixels. */
export const RADII = {
  facility: 2.5,
  /**
   * Landing point radius = sqrt(flow in mcm/d) * this, so the dot's AREA is proportional to the flow:
   * 25 mcm/d -> 5 px, 100 mcm/d -> 10 px.
   */
  landingPointPerSqrtMcmd: 1,
  /** Floor, so a very small flow still shows; it only applies below 3^2 = 9 mcm/d. */
  landingPointMin: 3,
  /** A landing point with no data: a small grey dot. */
  landingPointNoData: 3,
};

/** Outage rings (src/map/outages.ts, ringRadius). */
export const RINGS = {
  /**
   * Ring radius = sqrt(unavailable mcm/d) * this, so the ring's AREA is proportional to the volume:
   * 4 mcm/d -> 6 px, 16 mcm/d -> 12 px, 36 mcm/d -> 18 px.
   */
  radiusPerSqrtMcmd: 3,
  /** Floor, so a small outage still shows; it only applies below (5/3)^2 = 2.8 mcm/d. */
  minRadius: 5,
  lineWidth: 1.5,
  /**
   * Unplanned rings are twice as thick as planned ones: a second signal besides the brighter tint, so the two
   * differ without colour (docs/design.md, "Palette": colour-blind check).
   */
  unplannedLineWidth: 3,
  /** One pulse: the ring grows to 1.8x and fades out, every 2.8 s. Slow on purpose; off under reduced motion. */
  pulseSeconds: 2.8,
  pulseGrowth: 0.8,
};

/** Flow particles (src/map/particles.ts). Distances in km along the line, so speed and spacing are the same everywhere. */
export const PARTICLES = {
  /** 42 km of pipeline per second: about 8 px/s in the North Sea view (60 until Phase 4.8). */
  speedKmPerSecond: 42,
  /** Default distance between particles (direction only). */
  spacingKm: 120,
  /** Length of each particle's fading tail. */
  trailKm: 70,
  /** Particles fade in over a path's first km and out over its last (at most a third of a short path each). */
  fadeKm: 45,
  /** Peak opacity of the glow round a comet, trunks only (flowLayer.ts). */
  glow: 0.5,
  /** Drawn width of a trunk's comet with its glow. */
  glowWidthPx: 11,
  /** A cut line's particles slow to a stop and fade out over this time; rerouted lines brighten once over the next. */
  cutSeconds: 0.6,
  rerouteSeconds: 1.2,
  /** On a final trunk, this flow gives the default spacing; density is proportional to flow (particles.ts). */
  referenceFlowMcmd: 50,
  /** Closest spacing on a trunk, whatever the flow, so a large flow does not become a solid line. */
  minSpacingKm: 30,
  /** Cap on the number of trips (copies of paths) handed to the GPU; spacing stretches to stay under it. */
  maxTrips: 600,
  widthPx: 3.4,
  /** Feeders: particles this many times further apart (fewer), thinner and dimmer (COLORS.particleFeeder). */
  feederSpacingFactor: 2.5,
  feederWidthPx: 1.6,
};

/** Reduced motion: still chevrons in place of particles, evenly spaced everywhere, because they say direction only. */
export const CHEVRONS = {spacingKm: 120, feederSpacingKm: 300, armKm: 21, feederArmKm: 16, widthPx: 1.5, feederWidthPx: 1.1};

/** The canvas is drawn at most at this many device pixels per CSS pixel: 3x screens cost 2.25x the pixels for no visible gain. */
export const MAX_PIXEL_RATIO = 2;

/** Monospace for numbers; system fonts only, no font is downloaded (no third-party calls). */
export const MONO_FONT = 'ui-monospace, "SF Mono", "Cascadia Mono", Consolas, "Liberation Mono", monospace';
/** System sans for words (the plant labels), as in styles.css --sans. */
export const SANS_FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';

/**
 * From this zoom on, landing points get their labels and full-size dots. On the whole globe the labels would pile up
 * on each other and full-size dots would hide the network.
 */
export const DETAIL_ZOOM = 3.2;
/** Dot size on the whole globe, as a share of full size. The same factor for every point keeps areas comparable. */
export const GLOBE_DOT_SCALE = 0.5;

/**
 * Hand-placed vertical nudges (pixels, + is down) for labels of landing points that sit close together: Dornum
 * is 30 km north of Emden, Zeebrugge 60 km north-east of Dunkerque. Without them the labels touch.
 */
export const LABEL_NUDGE: Record<string, number> = {dornum: -7, emden: 7, zeebrugge: -7, dunkerque: 7};
/**
 * Landing points whose label goes LEFT of the dot: St Fergus, whose label to the right would run into the Sleipner
 * and Draupner labels (seen on the default-view screenshot, data/raw/reports/phase-2.5/).
 */
export const LABEL_LEFT = new Set(['st-fergus']);

/** A quiet label for a plant or hub: where it sits (the feature whose point it takes) and which side it goes on. */
export interface FacilityLabel {
  /** network.geojson feature id. */
  id: string;
  text: string;
  /** 'right': the label starts right of the dot; 'left': it ends left of it. */
  side: 'left' | 'right';
  /** Vertical nudge in pixels (+ is down). */
  nudge: number;
}

/**
 * The plants and hubs that get a label (docs/design.md, "Hierarchy"). Fields get none: their name is on hover.
 * Draupner S and E sit 100 m apart: one label, "Draupner". Sleipner is 38 km west of Draupner, so their labels go
 * on opposite sides (checked for overlap on the default-view screenshot, data/raw/reports/phase-2.5/).
 */
export const FACILITY_LABELS: FacilityLabel[] = [
  {id: 'kollsnes', text: 'Kollsnes', side: 'left', nudge: 0},
  {id: 'kaarstoe', text: 'Kårstø', side: 'right', nudge: 0},
  {id: 'nyhamna', text: 'Nyhamna', side: 'right', nudge: 0},
  {id: 'sleipner-a', text: 'Sleipner', side: 'left', nudge: -2},
  {id: 'draupner-s', text: 'Draupner', side: 'right', nudge: 4},
  {id: 'hammerfest-lng', text: 'Melkøya (Hammerfest LNG)', side: 'right', nudge: 0},
];

/** A few country names, so a newcomer sees where they are. Hand-placed clear of the network and its labels. */
export const COUNTRY_LABELS: {text: string; position: [number, number]}[] = [
  {text: 'Norway', position: [9.3, 61.3]},
  {text: 'United Kingdom', position: [-1.9, 52.6]},
  {text: 'Denmark', position: [9.6, 56.75]},
  {text: 'Germany', position: [10.4, 51.2]},
  {text: 'Netherlands', position: [6.1, 52.7]},
  {text: 'Belgium', position: [4.9, 50.5]},
  {text: 'France', position: [2.9, 49.55]},
  {text: 'Poland', position: [18.8, 52.3]},
];

// ------------------------------------------------------------------------------------------------------------
// Camera
// ------------------------------------------------------------------------------------------------------------

export interface CameraView {
  longitude: number;
  latitude: number;
  zoom: number;
}

/** The globe as it opens: Europe in the middle. */
export const EUROPE_VIEW: CameraView = {longitude: 10, latitude: 48, zoom: 1.4};

/**
 * Where the fly-to ends: the network from the Channel to Polarled, with room for the headline above and the credits
 * below. At this zoom the network and its labels need about 720 x 800 pixels (measured on the 2.2 screenshots:
 * the view is bound by height).
 */
const NORTH_SEA_VIEW: CameraView = {longitude: 5.5, latitude: 59.3, zoom: 3.85};
const REFERENCE_SIZE = {width: 720, height: 800};

/**
 * The North Sea view for a map area of this size (the part not covered by panels). Each zoom level doubles the
 * scale, so an area half as wide needs one zoom level less to show the same: zoom + log2(ratio), using the tighter
 * of width and height.
 */
export const northSeaView = (width: number, height: number): CameraView => fitView(NORTH_SEA_VIEW, width, height);

/**
 * The tour's second card: the seven landing points, from St Fergus to Nybro and down to Dunkerque, with room for
 * their labels on the right (for a 720 x 800 pixel area, like NORTH_SEA_VIEW).
 */
const LANDING_POINTS_VIEW: CameraView = {longitude: 4.2, latitude: 54.5, zoom: 4.75};
export const landingPointsView = (width: number, height: number): CameraView => fitView(LANDING_POINTS_VIEW, width, height);

/** The tour's last card (EU storage and the price): Europe from Norway to Italy (for a 720 x 800 pixel area). */
const EUROPE_OVERVIEW: CameraView = {longitude: 10, latitude: 53, zoom: 2.7};
export const europeOverview = (width: number, height: number): CameraView => fitView(EUROPE_OVERVIEW, width, height);

/** A view chosen for REFERENCE_SIZE, zoomed for an area of this size (see northSeaView). */
function fitView(view: CameraView, width: number, height: number): CameraView {
  const ratio = Math.min(width / REFERENCE_SIZE.width, height / REFERENCE_SIZE.height);
  const zoom = view.zoom + Math.log2(Math.max(ratio, 0.25));
  return {...view, zoom: Math.round(zoom * 100) / 100};
}

/** How far out and in the user may zoom. Beyond 7 the 1:50m coastline looks coarse. */
export const ZOOM_LIMITS = {minZoom: 0.8, maxZoom: 7};

/**
 * Pause on the globe before the fly-to, the flight itself, a flight to one outage, and the short move that re-centres
 * the view when the phone's sheet changes height, in milliseconds.
 */
export const FLY_TO = {delay: 500, duration: 2500, focusDuration: 1600, recentreDuration: 400};
