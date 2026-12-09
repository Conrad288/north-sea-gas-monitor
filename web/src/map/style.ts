// Every colour, width and camera position of the map in one place (docs/design.md, "Look" and "Globe").
// deck.gl colours are [red, green, blue, alpha], each 0-255.

export type RGBA = [number, number, number, number];

/** One accent colour for gas: pipelines, fields and the landing-point dots all use it. */
const GAS: [number, number, number] = [77, 208, 225];
const gas = (alpha: number): RGBA => [...GAS, alpha];

export const COLORS = {
  /** Outside the globe (space). Also the page background in styles.css. */
  space: [7, 9, 12, 255] as RGBA,
  ocean: [14, 18, 24, 255] as RGBA,
  land: [35, 39, 46, 255] as RGBA,
  coastline: [74, 81, 92, 255] as RGBA,

  fieldFill: gas(30),
  fieldLine: gas(110),
  /** Fields Sodir lists as "Shut down": dimmer still. */
  fieldFillShutDown: gas(10),
  fieldLineShutDown: gas(45),

  pipeline: gas(225),
  /** Routes outside Gassled (gassled: false, the UK systems): visibly dimmer. */
  pipelineOutsideGassled: gas(95),

  landingPoint: gas(235),
  /** Dot fill at partial opacity, so overlapping dots (Dornum and Emden) and the pipes under them stay visible. */
  landingPointFill: gas(150),
  /** A landing point with no flow on the latest gas day. */
  landingPointNoData: [125, 131, 140, 255] as RGBA,
  /** Plants and hubs: neutral, so the eye goes to the gas first. */
  facility: [196, 202, 210, 230] as RGBA,

  label: [214, 219, 225, 255] as RGBA,
  labelNoData: [140, 146, 155, 255] as RGBA,
  /** Behind each label, so it stays readable where it crosses a pipeline. */
  labelBackground: [7, 9, 12, 170] as RGBA,
  /** Hover highlight (deck.gl autoHighlight). */
  highlight: [255, 255, 255, 90] as RGBA,
};

/** Line widths in screen pixels, so they stay thin at every zoom. */
export const WIDTHS = {
  coastline: 0.6,
  fieldOutline: 0.8,
  pipeline: 1.4,
};

/**
 * Dash pattern for schematic lines: [dash, gap] in deck.gl's default dash unit, HALF the line width. With a 1.4 px
 * line, [6, 4] draws 4.2 px dashes with 2.8 px gaps.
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

/** Monospace for numbers; system fonts only, no font is downloaded (no third-party calls). */
export const MONO_FONT = 'ui-monospace, "SF Mono", "Cascadia Mono", Consolas, "Liberation Mono", monospace';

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
 * Where the fly-to ends, sized for a 1280 x 800 window: the network from the Channel to Polarled, with room for the
 * headline above and the credits below.
 */
const NORTH_SEA_VIEW: CameraView = {longitude: 5.5, latitude: 59.3, zoom: 3.85};
const REFERENCE_SIZE = {width: 1280, height: 800};

/**
 * The North Sea view for a window of this size. Each zoom level doubles the scale, so a window half as wide needs
 * one zoom level less to show the same area: zoom + log2(ratio), using the tighter of width and height.
 */
export function northSeaView(width: number, height: number): CameraView {
  const ratio = Math.min(width / REFERENCE_SIZE.width, height / REFERENCE_SIZE.height);
  const zoom = NORTH_SEA_VIEW.zoom + Math.log2(Math.max(ratio, 0.25));
  return {...NORTH_SEA_VIEW, zoom: Math.round(zoom * 100) / 100};
}

/** How far out and in the user may zoom. Beyond 7 the 1:50m coastline looks coarse. */
export const ZOOM_LIMITS = {minZoom: 0.8, maxZoom: 7};

/** Pause on the globe before the fly-to, and the flight itself, in milliseconds. */
export const FLY_TO = {delay: 500, duration: 2500};
