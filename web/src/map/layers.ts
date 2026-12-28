// The map's deck.gl layers, built by pure functions: data in, layer descriptions out. No React, no state, no
// fetching here, so each function can be tested on its own (layers.test.ts).
//
// Two steps, for a reason:
// 1. prepareMapData(): sort, join and derive the arrays each layer draws. Run ONCE per data load.
// 2. buildLayers(): wrap those arrays in deck.gl layers. Run whenever a display switch changes (zoomedIn), and on
//    every animation frame for the particles and the ring pulse, whose per-frame change is one number (the
//    layer's currentTime, radiusScale or opacity), not their data.
// A deck.gl layer is a description, not a drawing: `new PathLayer({...})` is cheap. deck.gl matches new layers to
// old ones by `id` and re-uploads data to the GPU only when a layer's `data` is a different object (or an
// `updateTriggers` entry changed). Step 1 gives every layer the SAME array objects on each rebuild, so step 2
// costs nothing on the GPU.
import {GeoJsonLayer, PathLayer, ScatterplotLayer, SolidPolygonLayer, TextLayer} from '@deck.gl/layers';
import {PathStyleExtension} from '@deck.gl/extensions';
import type {Layer} from '@deck.gl/core';
import type {
  BaseGeoFile,
  FlowStatus,
  FlowsFile,
  GasDay,
  NetworkFeature,
  NetworkFeatureProperties,
  NetworkFile,
  NetworkGeometry,
  NominationsFile,
  Position,
} from '../types/contracts';
import {formatMcmd} from '../format';
import {anchorsById} from './anchors';
import {lineParts} from './geometry';
import {ringRadius, type Ring} from './outages';
import {FlowLayer, flatPath, flowValues} from './flowLayer';
import {buildChevrons, buildTripSets, loopTime, parentId, planParticles, type Chevron, type FinalTrunk, type TripSet} from './particles';
import {SpotlightExtension} from './spotlightExtension';
import {
  CHEVRONS,
  COLORS,
  COUNTRY_LABELS,
  FACILITY_LABELS,
  GLOBE_DOT_SCALE,
  LABEL_LEFT,
  LABEL_NUDGE,
  MONO_FONT,
  PARTICLES,
  RADII,
  RINGS,
  SANS_FONT,
  SCHEMATIC_DASH,
  SOLID,
  WIDTHS,
  type FacilityLabel,
  type RGBA,
} from './style';

/** A network feature with a geometry (every type but groups). */
export type DrawableFeature = NetworkFeature & {geometry: NetworkGeometry};

// ------------------------------------------------------------------------------------------------------------
// Step 1: preparing the data
// ------------------------------------------------------------------------------------------------------------

export interface NetworkParts {
  fields: DrawableFeature[];
  pipelines: DrawableFeature[];
  /** Plants and hubs. */
  facilities: DrawableFeature[];
  landingPoints: DrawableFeature[];
  /** Groups (e.g. "Gassled area D") are not drawn: they have no geometry of their own, only member ids. */
  groups: NetworkFeature[];
}

/** Sort the network's features by `properties.type` into the groups each layer draws. */
export function splitNetwork(network: NetworkFile): NetworkParts {
  const parts: NetworkParts = {fields: [], pipelines: [], facilities: [], landingPoints: [], groups: []};
  for (const feature of network.features) {
    const {type} = feature.properties;
    if (type === 'group' || feature.geometry === null) {
      parts.groups.push(feature);
      continue;
    }
    const drawable = feature as DrawableFeature;
    if (type === 'field') parts.fields.push(drawable);
    else if (type === 'pipeline') parts.pipelines.push(drawable);
    else if (type === 'plant' || type === 'hub') parts.facilities.push(drawable);
    else if (type === 'landing_point') parts.landingPoints.push(drawable);
  }
  return parts;
}

/**
 * A landing point as the map shows it: its place from network.geojson, today's nomination from nominations.json
 * (the dot and the label) and the latest measured flow from flows.json (the tooltip, next to it).
 */
export interface LandingPointView {
  id: string;
  name: string;
  country: string | null;
  position: Position;
  /** Today's Gassco nomination, mcm/d: the dot's size and the label. Null when the feed has none for this point. */
  todayMcmd: number | null;
  /** The gas day in progress the nomination is for. */
  todayGasDay: GasDay;
  /** nominations.json's note for this exit (e.g. St Fergus: Vesterled only). */
  todayNote: string | null;
  /** ENTSOG's measured flow on its latest gas day, mcm/d; null when flows.json has no value (or no entry). */
  measuredMcmd: number | null;
  measuredStatus: FlowStatus | null;
  measuredGasDay: GasDay;
  /** flows.json's note for this point (e.g. St Fergus: includes UK-sector gas). */
  measuredNote: string | null;
  /** One of the six points of the Norway totals (points.yaml). */
  inNorwayTotal: boolean;
}

/** mcm/d per landing-point id: today's nominations, the values the dots, labels and particles show. */
export const nominationValues = (nominations: NominationsFile): Map<string, number | null> =>
  new Map(nominations.exits.filter((e) => e.kind === 'landing_point').map((e) => [e.id, e.nomination_mcmd]));

/**
 * Join each landing point in the network to today's nomination and to its latest measured flow, by id (the ids of
 * points.yaml are used everywhere). A point missing from a file is shown as "no data" for it, never as zero.
 */
export function joinLandingPoints(
  landingPoints: DrawableFeature[],
  nominations: NominationsFile,
  flows: FlowsFile,
): LandingPointView[] {
  const nominated = new Map(nominations.exits.filter((e) => e.kind === 'landing_point').map((e) => [e.id, e]));
  const measured = new Map(flows.points.map((point) => [point.landing_point_id, point]));
  return landingPoints
    .filter((feature) => feature.geometry.type === 'Point')
    .map((feature) => {
      const today = nominated.get(feature.properties.id);
      const flow = measured.get(feature.properties.id);
      return {
        id: feature.properties.id,
        name: feature.properties.name,
        country: feature.properties.country,
        position: feature.geometry.coordinates as Position,
        todayMcmd: today?.nomination_mcmd ?? null,
        todayGasDay: nominations.gas_day,
        todayNote: today?.note ?? null,
        measuredMcmd: flow?.flow_mcmd ?? null,
        measuredStatus: flow?.status ?? null,
        measuredGasDay: flows.latest_gas_day,
        measuredNote: flow?.note ?? null,
        inNorwayTotal: today?.in_norway_total ?? flow?.in_norway_total ?? false,
      };
    });
}

/** A plant or hub label placed on the map (style.ts FACILITY_LABELS). */
export interface FacilityLabelView extends FacilityLabel {
  position: Position;
}

/** The facility labels whose feature is in the network, at that feature's point. */
export function facilityLabels(facilities: DrawableFeature[], labels: FacilityLabel[] = FACILITY_LABELS): FacilityLabelView[] {
  const at = new Map(facilities.filter((f) => f.geometry.type === 'Point').map((f) => [f.properties.id, f.geometry.coordinates as Position]));
  return labels.flatMap((label) => {
    const position = at.get(label.id);
    return position ? [{...label, position}] : [];
  });
}

/** Every ring (outer boundaries and holes) of a Polygon or MultiPolygon. */
function ringsOf(geometry: NetworkGeometry): Position[][] {
  if (geometry.type === 'Polygon') return geometry.coordinates;
  if (geometry.type === 'MultiPolygon') return geometry.coordinates.flat();
  return [];
}

/**
 * The coastline: the outline of the land polygons, minus the straight edges along the lines where the land was cut
 * (the file's `cuts`: the North Sea box, the antimeridian, the South Pole). Those edges are not coast.
 * An edge is a cut if both its ends lie on the same cut line, e.g. both at longitude 30.
 */
export function coastlinePaths(land: BaseGeoFile): Position[][] {
  const cutLon = new Set(land.cuts?.lon ?? []);
  const cutLat = new Set(land.cuts?.lat ?? []);
  const isCut = (a: Position, b: Position) =>
    (a[0] === b[0] && cutLon.has(a[0])) || (a[1] === b[1] && cutLat.has(a[1]));
  const paths: Position[][] = [];
  for (const feature of land.features) {
    for (const ring of ringsOf(feature.geometry)) {
      let path: Position[] = ring.slice(0, 1);
      for (let i = 1; i < ring.length; i++) {
        const [previous, current] = [ring[i - 1]!, ring[i]!];
        if (isCut(previous, current)) {
          if (path.length >= 2) paths.push(path);
          path = [current];
        } else {
          path.push(current);
        }
      }
      if (path.length >= 2) paths.push(path);
    }
  }
  return paths;
}

/** Everything the layers draw, prepared once per data load (see the top of this file). */
export interface MapData {
  /** The world at 1:50m with the North Sea box cut out, and the box at 1:10m (web/public/geo/SOURCE.md). */
  land: BaseGeoFile[];
  coastline: Position[][];
  /** Country borders at 1:50m, inside the lit area only. */
  borders: Position[][];
  network: NetworkParts;
  landingPoints: LandingPointView[];
  facilityLabels: FacilityLabelView[];
  /** Where an outage ring sits, per feature id (anchors.ts). */
  anchors: Map<string, Position>;
  /** Feature names by id, for ring tooltips and the outage list. */
  names: Map<string, string>;
  /** The particle trips, one set per spacing (particles.ts). */
  tripSets: TripSet[];
  /** Reduced motion: still direction marks in place of the trips. */
  chevrons: Chevron[];
  /** The final trunks, by pipeline id, for the pipeline tooltip ("particle density = Dornum's flow"). */
  trunkByLine: Map<string, FinalTrunk>;
}

export interface MapInput {
  land50m: BaseGeoFile;
  land10mNorthSea: BaseGeoFile;
  borders: BaseGeoFile;
  network: NetworkFile;
  flows: FlowsFile;
  nominations: NominationsFile;
}

export function prepareMapData({land50m, land10mNorthSea, borders, network, flows, nominations}: MapInput): MapData {
  const parts = splitNetwork(network);
  const land = [land50m, land10mNorthSea];
  const particles = planParticles(network, nominationValues(nominations));
  return {
    land,
    coastline: land.flatMap(coastlinePaths),
    borders: borders.features.flatMap((f) => lineParts(f.geometry)),
    network: parts,
    landingPoints: joinLandingPoints(parts.landingPoints, nominations, flows),
    facilityLabels: facilityLabels(parts.facilities),
    anchors: anchorsById(network),
    names: new Map(network.features.map((f) => [f.properties.id, f.properties.name])),
    tripSets: buildTripSets(particles),
    chevrons: buildChevrons(particles),
    trunkByLine: new Map(particles.trunks.map((t) => [t.lineId, t])),
  };
}

/** The final trunk a pipeline feature (or its schematic link) belongs to, if any. */
export const trunkOf = (map: MapData, p: NetworkFeatureProperties): FinalTrunk | undefined => map.trunkByLine.get(parentId(p));

// ------------------------------------------------------------------------------------------------------------
// Styling rules (exported so the tests can check them without drawing anything)
// ------------------------------------------------------------------------------------------------------------

/**
 * The hierarchy (docs/design.md, "Hierarchy"): trunks (main export lines) bright and about twice as wide, feeders
 * (field lines) thin and faint. A line without a tier is drawn as a feeder: quiet, never promoted.
 */
const isTrunk = (p: NetworkFeatureProperties) => p.tier === 'trunk';
export const pipelineColor = (p: NetworkFeatureProperties): RGBA => (isTrunk(p) ? COLORS.pipelineTrunk : COLORS.pipelineFeeder);
export const pipelineWidth = (p: NetworkFeatureProperties): number => (isTrunk(p) ? WIDTHS.pipelineTrunk : WIDTHS.pipelineFeeder);

/** Schematic lines are dashed, so a drawn-in segment is not mistaken for a surveyed track. */
export const pipelineDash = (p: NetworkFeatureProperties): [number, number] =>
  p.geometry_quality === 'schematic' ? SCHEMATIC_DASH : SOLID;

const isShutDown = (p: NetworkFeatureProperties) => p.status === 'Shut down';
export const fieldFillColor = (p: NetworkFeatureProperties): RGBA =>
  isShutDown(p) ? COLORS.fieldFillShutDown : COLORS.fieldFill;
export const fieldLineColor = (p: NetworkFeatureProperties): RGBA =>
  isShutDown(p) ? COLORS.fieldLineShutDown : COLORS.fieldLine;

/**
 * Dot radius in pixels. Radius grows with the SQUARE ROOT of the flow, so the dot's area (what the eye compares)
 * is proportional to the flow: a point with 4x the flow gets 2x the radius. Null means no data: a small fixed dot.
 */
export function landingPointRadius(flowMcmd: number | null): number {
  if (flowMcmd === null) return RADII.landingPointNoData;
  return Math.max(RADII.landingPointMin, Math.sqrt(Math.max(flowMcmd, 0)) * RADII.landingPointPerSqrtMcmd);
}

/** Label next to a landing point: its name and today's nomination, or "no data". */
export const landingPointLabel = (lp: LandingPointView): string =>
  lp.todayMcmd === null ? `${lp.name}  no data` : `${lp.name}  ${formatMcmd(lp.todayMcmd)} mcm/d`;

// ------------------------------------------------------------------------------------------------------------
// Step 2: the layers, bottom to top
// ------------------------------------------------------------------------------------------------------------

/** Darkens the base map away from the network (spotlight.ts). One object, so deck.gl compiles its shader once. */
const SPOTLIT = [new SpotlightExtension()];

/** One polygon covering the whole world, drawn first: on the globe it becomes the ocean sphere. */
const WORLD: Position[][] = [[[-180, 90], [0, 90], [180, 90], [180, -90], [0, -90], [-180, -90]]];

export const oceanLayer = () =>
  new SolidPolygonLayer<Position[]>({
    id: 'ocean',
    data: WORLD,
    getPolygon: (polygon) => polygon,
    getFillColor: COLORS.ocean,
    extensions: SPOTLIT,
  });

export const landLayer = (land: BaseGeoFile, index: number) =>
  new GeoJsonLayer({id: `land-${index}`, data: land, filled: true, stroked: false, getFillColor: COLORS.land, extensions: SPOTLIT});

export const coastlineLayer = (paths: Position[][]) =>
  new PathLayer<Position[]>({
    id: 'coastline',
    data: paths,
    getPath: (path) => path,
    getColor: COLORS.coastline,
    widthUnits: 'pixels',
    getWidth: WIDTHS.coastline,
    extensions: SPOTLIT,
  });

export const borderLayer = (paths: Position[][]) =>
  new PathLayer<Position[]>({
    id: 'borders',
    data: paths,
    getPath: (path) => path,
    getColor: COLORS.border,
    widthUnits: 'pixels',
    getWidth: WIDTHS.border,
    extensions: SPOTLIT,
  });

/** Country names: under the whole network, no background, so gas and its labels always draw over them. */
export const countryLabelLayer = (visible: boolean) =>
  new TextLayer<(typeof COUNTRY_LABELS)[number]>({
    id: 'country-labels',
    data: COUNTRY_LABELS,
    visible,
    getPosition: (label) => label.position,
    getText: (label) => label.text,
    getSize: 11,
    getColor: COLORS.countryLabel,
    fontFamily: SANS_FONT,
    characterSet: 'auto',
  });

export const fieldLayer = (fields: DrawableFeature[]) =>
  new GeoJsonLayer<NetworkFeatureProperties>({
    id: 'fields',
    data: fields,
    filled: true,
    stroked: true,
    getFillColor: (f) => fieldFillColor(f.properties),
    getLineColor: (f) => fieldLineColor(f.properties),
    lineWidthUnits: 'pixels',
    getLineWidth: WIDTHS.fieldOutline,
    pickable: true,
  });

/** The dash props PathStyleExtension adds; declared so TypeScript accepts them on a GeoJsonLayer. */
type DashProps = {getDashArray: (f: DrawableFeature) => [number, number]; dashJustified: boolean};

export const pipelineLayer = (pipelines: DrawableFeature[]) =>
  new GeoJsonLayer<NetworkFeatureProperties, DashProps>({
    id: 'pipelines',
    data: pipelines,
    stroked: true,
    getLineColor: (f) => pipelineColor(f.properties),
    lineWidthUnits: 'pixels',
    getLineWidth: (f) => pipelineWidth(f.properties),
    lineCapRounded: true,
    lineJointRounded: true,
    // PathStyleExtension adds the dash props to the path sub-layer; [0, 0] means solid.
    extensions: [new PathStyleExtension({dash: true})],
    getDashArray: (f) => pipelineDash(f.properties),
    dashJustified: true,
    pickable: true,
    autoHighlight: true,
    highlightColor: COLORS.highlight,
  });

export const facilityLayer = (facilities: DrawableFeature[]) =>
  new GeoJsonLayer<NetworkFeatureProperties>({
    id: 'facilities',
    data: facilities,
    pointType: 'circle',
    pointRadiusUnits: 'pixels',
    getPointRadius: RADII.facility,
    getFillColor: COLORS.facility,
    stroked: false,
    pickable: true,
  });

export const landingPointLayer = (landingPoints: LandingPointView[], zoomedIn: boolean) =>
  new ScatterplotLayer<LandingPointView>({
    id: 'landing-points',
    data: landingPoints,
    getPosition: (lp) => lp.position,
    radiusUnits: 'pixels',
    getRadius: (lp) => landingPointRadius(lp.todayMcmd),
    // One multiplier for the whole layer (no accessor re-run): smaller dots on the whole globe.
    radiusScale: zoomedIn ? 1 : GLOBE_DOT_SCALE,
    getFillColor: (lp) => (lp.todayMcmd === null ? COLORS.landingPointNoData : COLORS.landingPointFill),
    stroked: true,
    lineWidthUnits: 'pixels',
    getLineWidth: 1,
    getLineColor: (lp) => (lp.todayMcmd === null ? COLORS.landingPointNoData : COLORS.landingPoint),
    pickable: true,
    autoHighlight: true,
    highlightColor: COLORS.highlight,
  });

export const landingLabelLayer = (landingPoints: LandingPointView[], visible: boolean) =>
  new TextLayer<LandingPointView>({
    id: 'landing-labels',
    data: landingPoints,
    visible,
    getPosition: (lp) => lp.position,
    getText: landingPointLabel,
    // Just right of the dot (left for LABEL_LEFT), nudged up or down where two points sit close together.
    getPixelOffset: (lp) => [(LABEL_LEFT.has(lp.id) ? -1 : 1) * (landingPointRadius(lp.todayMcmd) + 5), LABEL_NUDGE[lp.id] ?? 0],
    getTextAnchor: (lp) => (LABEL_LEFT.has(lp.id) ? 'end' : 'start'),
    getAlignmentBaseline: 'center',
    getSize: 12,
    getColor: (lp) => (lp.todayMcmd === null ? COLORS.labelNoData : COLORS.label),
    fontFamily: MONO_FONT,
    // Build the font atlas from the characters actually used. TextLayer draws the glyphs itself on a canvas
    // with the system font: no glyph or font file is downloaded.
    characterSet: 'auto',
    background: true,
    getBackgroundColor: COLORS.labelBackground,
    backgroundPadding: [4, 2],
  });

/**
 * Quiet labels for the plants and hubs (style.ts FACILITY_LABELS): smaller, sans-serif and a step down the grey
 * ramp from the landing-point labels, which carry the numbers. Shown with the landing-point labels (zoomed in).
 */
export const facilityLabelLayer = (labels: FacilityLabelView[], visible: boolean) =>
  new TextLayer<FacilityLabelView>({
    id: 'facility-labels',
    data: labels,
    visible,
    getPosition: (label) => label.position,
    getText: (label) => label.text,
    getPixelOffset: (label) => [label.side === 'right' ? RADII.facility + 4 : -(RADII.facility + 4), label.nudge],
    getTextAnchor: (label) => (label.side === 'right' ? 'start' : 'end'),
    getAlignmentBaseline: 'center',
    getSize: 11,
    getColor: COLORS.facilityLabel,
    fontFamily: SANS_FONT,
    characterSet: 'auto',
    background: true,
    getBackgroundColor: COLORS.labelBackground,
    backgroundPadding: [3, 1],
  });

/** Ring colours: unplanned bright, planned dim, dismissed faint (style.ts COLORS). */
export const ringLineColor = (ring: Ring): RGBA =>
  ring.dismissed ? COLORS.ringDismissed : ring.unplanned ? COLORS.ringUnplanned : COLORS.ringPlanned;
export const ringFillColor = (ring: Ring): RGBA =>
  ring.dismissed ? COLORS.ringDismissedFill : ring.unplanned ? COLORS.ringUnplannedFill : COLORS.ringPlannedFill;
/** Thick for unplanned (in force), thin otherwise: the type shows without colour too. */
export const ringLineWidth = (ring: Ring): number =>
  ring.unplanned && !ring.dismissed ? RINGS.unplannedLineWidth : RINGS.lineWidth;

/**
 * Outage rings: one per asset, area proportional to the unavailable mcm/d. A faint fill makes the whole disc
 * hoverable, not just its 1.5 px outline.
 */
export const ringLayer = (rings: Ring[]) =>
  new ScatterplotLayer<Ring>({
    id: 'outage-rings',
    data: rings,
    getPosition: (ring) => ring.position,
    radiusUnits: 'pixels',
    getRadius: (ring) => ringRadius(ring.totalMcmd),
    filled: true,
    getFillColor: ringFillColor,
    stroked: true,
    lineWidthUnits: 'pixels',
    getLineWidth: ringLineWidth,
    getLineColor: ringLineColor,
    pickable: true,
    autoHighlight: true,
    highlightColor: COLORS.highlight,
  });

/**
 * The pulse: a copy of the in-force rings that grows and fades once per RINGS.pulseSeconds. `phase` runs 0 -> 1.
 * Only radiusScale and opacity change per frame: both are layer-wide numbers, so no data is re-uploaded.
 */
export const pulseLayer = (rings: Ring[], phase: number) =>
  new ScatterplotLayer<Ring>({
    id: 'outage-pulse',
    data: rings,
    getPosition: (ring) => ring.position,
    radiusUnits: 'pixels',
    getRadius: (ring) => ringRadius(ring.totalMcmd),
    radiusScale: 1 + RINGS.pulseGrowth * phase,
    opacity: 0.9 * (1 - phase),
    filled: false,
    stroked: true,
    lineWidthUnits: 'pixels',
    getLineWidth: 1,
    getLineColor: ringLineColor,
  });

/** Light adds up: a comet brightens the line it runs on instead of painting over it. */
export const ADDITIVE = {
  blendColorSrcFactor: 'src-alpha',
  blendColorDstFactor: 'one',
  blendAlphaSrcFactor: 'zero',
  blendAlphaDstFactor: 'one',
} as const;

/**
 * One layer per trip set: the same paths each frame, only `currentTime` moves (particles.ts explains it). A set is all
 * trunks or all feeders; only trunks get the glow. `opacity` is below 1 only while a cut line's particles fade out.
 */
export const particleLayer = (set: TripSet, seconds: number, opacity = 1) => {
  const feeder = set.trips[0]?.feeder ?? false;
  return new FlowLayer({
    id: set.id,
    data: set.trips,
    // Flat paths, used as they are (flowLayer.ts flatPath says why).
    _pathType: 'open',
    getPath: flatPath as never,
    getTimestamps: flowValues as never,
    getColor: feeder ? COLORS.particleFeeder : COLORS.particle,
    widthUnits: 'pixels',
    getWidth: feeder ? PARTICLES.feederWidthPx : PARTICLES.glowWidthPx,
    coreShare: feeder ? 1 : PARTICLES.widthPx / PARTICLES.glowWidthPx,
    trailLength: PARTICLES.trailKm,
    currentTime: loopTime(set, seconds),
    opacity,
    parameters: ADDITIVE,
  });
};

/** Reduced motion: still chevrons pointing the way the gas moves, drawn on the globe like the lines they mark. */
export const chevronLayer = (chevrons: Chevron[]) =>
  new PathLayer<Chevron>({
    id: 'chevrons',
    data: chevrons,
    getPath: (c) => c.path,
    getColor: (c) => (c.feeder ? COLORS.particleFeeder : COLORS.particle),
    widthUnits: 'pixels',
    getWidth: (c) => (c.feeder ? CHEVRONS.feederWidthPx : CHEVRONS.widthPx),
    capRounded: true,
    jointRounded: true,
  });

/**
 * Layers that are only there sometimes: particles or, under reduced motion, chevrons (above the pipelines), outage rings (above the dots) and a
 * simulation (simOverlay.ts: above the rings, under the labels).
 */
export interface Overlays {
  particles: Layer[];
  rings: Layer[];
  sim?: Layer[];
}

/**
 * Every layer of the map, bottom to top: later layers draw over earlier ones.
 * `zoomedIn`: past style.ts DETAIL_ZOOM, landing points get labels and full-size dots.
 */
export function buildLayers(map: MapData, zoomedIn: boolean, overlays: Overlays = {particles: [], rings: []}): Layer[] {
  return [
    oceanLayer(),
    ...map.land.map(landLayer),
    coastlineLayer(map.coastline),
    borderLayer(map.borders),
    countryLabelLayer(zoomedIn),
    fieldLayer(map.network.fields),
    pipelineLayer(map.network.pipelines),
    ...overlays.particles,
    facilityLayer(map.network.facilities),
    landingPointLayer(map.landingPoints, zoomedIn),
    ...overlays.rings,
    ...(overlays.sim ?? []),
    facilityLabelLayer(map.facilityLabels, zoomedIn),
    landingLabelLayer(map.landingPoints, zoomedIn),
  ];
}
