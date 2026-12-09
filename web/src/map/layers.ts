// The map's deck.gl layers, built by pure functions: data in, layer descriptions out. No React, no state, no
// fetching here, so each function can be tested on its own (layers.test.ts).
//
// Two steps, for a reason:
// 1. prepareMapData(): sort, join and derive the arrays each layer draws. Run ONCE per data load.
// 2. buildLayers(): wrap those arrays in deck.gl layers. Run whenever a display switch changes (zoomedIn).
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
  Position,
} from '../types/contracts';
import {formatMcmd} from '../format';
import {COLORS, GLOBE_DOT_SCALE, LABEL_NUDGE, MONO_FONT, RADII, SCHEMATIC_DASH, SOLID, WIDTHS, type RGBA} from './style';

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

/** A landing point as the map shows it: its place from network.geojson, its flow from flows.json. */
export interface LandingPointView {
  id: string;
  name: string;
  country: string | null;
  position: Position;
  /** mcm/d on `gasDay`; null when flows.json has no value (or no entry) for this point. */
  flowMcmd: number | null;
  status: FlowStatus | null;
  inNorwayTotal: boolean;
  note: string | null;
  gasDay: GasDay;
}

/**
 * Join each landing point in the network to its flow on the latest gas day, by id (the ids of points.yaml are used
 * on both sides). A point with no entry in flows.json is shown as "no data", never as zero.
 */
export function joinLandingPoints(landingPoints: DrawableFeature[], flows: FlowsFile): LandingPointView[] {
  const byId = new Map(flows.points.map((point) => [point.landing_point_id, point]));
  return landingPoints
    .filter((feature) => feature.geometry.type === 'Point')
    .map((feature) => {
      const flow = byId.get(feature.properties.id);
      return {
        id: feature.properties.id,
        name: feature.properties.name,
        country: feature.properties.country,
        position: feature.geometry.coordinates as Position,
        flowMcmd: flow?.flow_mcmd ?? null,
        status: flow?.status ?? null,
        inNorwayTotal: flow?.in_norway_total ?? false,
        note: flow?.note ?? null,
        gasDay: flows.latest_gas_day,
      };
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
  network: NetworkParts;
  landingPoints: LandingPointView[];
}

export interface MapInput {
  land50m: BaseGeoFile;
  land10mNorthSea: BaseGeoFile;
  network: NetworkFile;
  flows: FlowsFile;
}

export function prepareMapData({land50m, land10mNorthSea, network, flows}: MapInput): MapData {
  const parts = splitNetwork(network);
  const land = [land50m, land10mNorthSea];
  return {
    land,
    coastline: land.flatMap(coastlinePaths),
    network: parts,
    landingPoints: joinLandingPoints(parts.landingPoints, flows),
  };
}

// ------------------------------------------------------------------------------------------------------------
// Styling rules (exported so the tests can check them without drawing anything)
// ------------------------------------------------------------------------------------------------------------

/** Pipelines outside Gassled (the UK systems) are drawn dimmer. */
export const pipelineColor = (p: NetworkFeatureProperties): RGBA =>
  p.gassled === false ? COLORS.pipelineOutsideGassled : COLORS.pipeline;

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

/** Label next to a landing point: its name and the flow, or "no data". */
export const landingPointLabel = (lp: LandingPointView): string =>
  lp.flowMcmd === null ? `${lp.name}  no data` : `${lp.name}  ${formatMcmd(lp.flowMcmd)} mcm/d`;

// ------------------------------------------------------------------------------------------------------------
// Step 2: the layers, bottom to top
// ------------------------------------------------------------------------------------------------------------

/** One polygon covering the whole world, drawn first: on the globe it becomes the ocean sphere. */
const WORLD: Position[][] = [[[-180, 90], [0, 90], [180, 90], [180, -90], [0, -90], [-180, -90]]];

export const oceanLayer = () =>
  new SolidPolygonLayer<Position[]>({
    id: 'ocean',
    data: WORLD,
    getPolygon: (polygon) => polygon,
    getFillColor: COLORS.ocean,
  });

export const landLayer = (land: BaseGeoFile, index: number) =>
  new GeoJsonLayer({id: `land-${index}`, data: land, filled: true, stroked: false, getFillColor: COLORS.land});

export const coastlineLayer = (paths: Position[][]) =>
  new PathLayer<Position[]>({
    id: 'coastline',
    data: paths,
    getPath: (path) => path,
    getColor: COLORS.coastline,
    widthUnits: 'pixels',
    getWidth: WIDTHS.coastline,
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
    getLineWidth: WIDTHS.pipeline,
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
    getRadius: (lp) => landingPointRadius(lp.flowMcmd),
    // One multiplier for the whole layer (no accessor re-run): smaller dots on the whole globe.
    radiusScale: zoomedIn ? 1 : GLOBE_DOT_SCALE,
    getFillColor: (lp) => (lp.flowMcmd === null ? COLORS.landingPointNoData : COLORS.landingPointFill),
    stroked: true,
    lineWidthUnits: 'pixels',
    getLineWidth: 1,
    getLineColor: (lp) => (lp.flowMcmd === null ? COLORS.landingPointNoData : COLORS.landingPoint),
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
    // Start just right of the dot, nudged up or down where two points sit close together.
    getPixelOffset: (lp) => [landingPointRadius(lp.flowMcmd) + 5, LABEL_NUDGE[lp.id] ?? 0],
    getTextAnchor: 'start',
    getAlignmentBaseline: 'center',
    getSize: 12,
    getColor: (lp) => (lp.flowMcmd === null ? COLORS.labelNoData : COLORS.label),
    fontFamily: MONO_FONT,
    // Build the font atlas from the characters actually used. TextLayer draws the glyphs itself on a canvas
    // with the system font: no glyph or font file is downloaded.
    characterSet: 'auto',
    background: true,
    getBackgroundColor: COLORS.labelBackground,
    backgroundPadding: [4, 2],
  });

/**
 * Every layer of the map, bottom to top: later layers draw over earlier ones.
 * `zoomedIn`: past style.ts DETAIL_ZOOM, landing points get labels and full-size dots.
 */
export function buildLayers(map: MapData, zoomedIn: boolean): Layer[] {
  return [
    oceanLayer(),
    ...map.land.map(landLayer),
    coastlineLayer(map.coastline),
    fieldLayer(map.network.fields),
    pipelineLayer(map.network.pipelines),
    facilityLayer(map.network.facilities),
    landingPointLayer(map.landingPoints, zoomedIn),
    landingLabelLayer(map.landingPoints, zoomedIn),
  ];
}
