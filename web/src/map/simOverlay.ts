// The map during a simulation: the cut asset in red (dashed), the landing points that lose gas (red ring) or gain it
// (white ring) with the change as a label, the lines rerouted gas would use (white), and, for an uprate, where the
// extra gas gets stuck (yellow, dotted). Colour is never the only signal: each has its own dash or shape, and the
// simulator panel lists the same things in words. Pure role-finding (tested) plus the deck.gl layers.
import {GeoJsonLayer, ScatterplotLayer, TextLayer} from '@deck.gl/layers';
import {PathStyleExtension} from '@deck.gl/extensions';
import type {Layer, Position} from '@deck.gl/core';
import type {NetworkFeatureProperties, SimulatorParamsFile} from '../types/contracts';
import type {SimResult} from '../sim/simulate';
import {ADDITIVE, type DrawableFeature, type MapData} from './layers';
import {parentId} from './particles';
import {COLORS, LABEL_LEFT, LABEL_NUDGE, MONO_FONT} from './style';

export interface SimRoles {
  mode: 'cut' | 'uprate';
  /** Pipeline ids (network.geojson, parts drawn with their parent) of the cut asset. */
  cutLines: string[];
  /** Node ids of the cut or uprated asset (a group: its member fields too). */
  assetPoints: string[];
  reroutedLines: string[];
  bottleneckLines: string[];
  bottleneckPoints: string[];
  /** Landing points whose gas changes: after minus before, mcm/d. */
  exits: {id: string; delta: number}[];
}

/** Below this a change is rounding, not shown (mcm/d). */
const SHOWN = 0.05;

export function simRoles(result: SimResult, params: SimulatorParamsFile): SimRoles {
  const edges = new Map(params.edges.map((e) => [e.id, e]));
  const nodes = new Set(params.nodes.map((n) => n.id));
  const {asset} = result.resolved;
  const pipelineOf = (edgeId: string): string[] => {
    const edge = edges.get(edgeId);
    return edge?.kind === 'pipeline' && edge.asset_id ? [edge.asset_id] : [];
  };
  const unique = (ids: string[]) => [...new Set(ids)];
  // A group is drawn as its member fields (the inlets into it).
  const members = params.edges.filter((e) => e.kind === 'inlet' && asset.nodes.includes(e.to_node) && asset.kind === 'group').map((e) => e.from_node);
  return {
    mode: result.resolved.mode,
    cutLines: result.resolved.mode === 'cut' && asset.kind === 'pipeline' ? [asset.id] : [],
    assetPoints: unique([...asset.nodes, ...members]),
    reroutedLines: unique([...result.physical.edgeFlows.keys()].flatMap(pipelineOf)).filter((id) => id !== asset.id),
    bottleneckLines: unique(result.physical.bottlenecks.flatMap((b) => pipelineOf(b.id))),
    bottleneckPoints: unique(result.physical.bottlenecks.filter((b) => nodes.has(b.id)).map((b) => b.id)),
    exits: result.physical.exits.map((x) => ({id: x.id, delta: x.after - x.before})).filter((x) => Math.abs(x.delta) >= SHOWN),
  };
}

/** Simulation colours (docs/design.md, "Simulator"): vermilion, near-white and yellow, apart in hue and lightness. */
export const SIM_COLORS = {
  cut: [240, 96, 64, 255] as [number, number, number, number],
  gained: [235, 245, 255, 255] as [number, number, number, number],
  bottleneck: [240, 228, 66, 255] as [number, number, number, number],
};

/** "−46.5", "+12.0": a landing point's change, with a true minus sign. */
export const deltaLabel = (delta: number): string => `${delta > 0 ? '+' : '−'}${Math.abs(delta).toFixed(1)}`;

type DashProps = {getDashArray: (f: DrawableFeature) => [number, number]; dashJustified: boolean};

const lines = (id: string, features: DrawableFeature[], color: [number, number, number, number], width: number, dash: [number, number]) =>
  new GeoJsonLayer<NetworkFeatureProperties, DashProps>({
    id,
    data: features,
    stroked: true,
    getLineColor: color,
    lineWidthUnits: 'pixels',
    getLineWidth: width,
    lineCapRounded: true,
    lineJointRounded: true,
    extensions: [new PathStyleExtension({dash: true})],
    getDashArray: () => dash,
    dashJustified: true,
    pickable: false,
  });

interface Ring {
  position: Position;
  color: [number, number, number, number];
  radius: number;
  label: string | null;
  /** The landing point, for where its label goes. */
  id: string;
}

/**
 * A change label goes on the other side of the dot from the landing point's own label (layers.ts), nudged a little
 * further apart than those where two points sit close together (Dornum and Emden, Zeebrugge and Dunkerque).
 */
export const labelSide = (id: string): {left: boolean; nudge: number} => ({left: !LABEL_LEFT.has(id), nudge: (LABEL_NUDGE[id] ?? 0) * 1.6});

/** The pipeline features (their schematic links too) of these pipelines. */
export function linesOf(map: MapData, ids: string[]): DrawableFeature[] {
  const wanted = new Set(ids);
  return map.network.pipelines.filter((f) => wanted.has(parentId(f.properties)));
}

/**
 * A new scenario: the rerouted lines brighten once and settle. Every line brightens the same and at the same moment, so
 * the pass says "these lines", never how much. `phase` runs 0 -> 1; `features` must be the same array on every frame.
 */
export const reroutePass = (features: DrawableFeature[], phase: number): Layer =>
  new GeoJsonLayer<NetworkFeatureProperties>({
    id: 'sim-reroute-pass',
    data: features,
    stroked: true,
    getLineColor: SIM_COLORS.gained,
    lineWidthUnits: 'pixels',
    getLineWidth: 11,
    parameters: ADDITIVE,
    opacity: 0.3 * Math.sin(Math.PI * phase) ** 2,
    pickable: false,
  });

export function simLayers(roles: SimRoles, map: MapData): Layer[] {
  const landing = new Map(map.landingPoints.map((lp) => [lp.id, lp.position]));
  const at = (id: string): Position | undefined => landing.get(id) ?? map.anchors.get(id);
  const rings: Ring[] = [];
  for (const id of roles.assetPoints) {
    const position = at(id);
    // The asset itself: red when it is cut, white when it is run harder.
    if (position) rings.push({position, color: roles.mode === 'cut' ? SIM_COLORS.cut : SIM_COLORS.gained, radius: 13, label: null, id});
  }
  for (const id of roles.bottleneckPoints) {
    const position = at(id);
    if (position) rings.push({position, color: SIM_COLORS.bottleneck, radius: 16, label: null, id});
  }
  for (const exit of roles.exits) {
    const position = landing.get(exit.id);
    if (!position) continue;
    rings.push({
      position, color: exit.delta < 0 ? SIM_COLORS.cut : SIM_COLORS.gained,
      radius: 9 + Math.min(Math.sqrt(Math.abs(exit.delta)) * 1.6, 16), label: deltaLabel(exit.delta), id: exit.id,
    });
  }
  return [
    lines('sim-rerouted', linesOf(map, roles.reroutedLines), SIM_COLORS.gained, 4, [0, 0]),
    lines('sim-bottleneck', linesOf(map, roles.bottleneckLines), SIM_COLORS.bottleneck, 5, [1, 1.6]),
    lines('sim-cut', linesOf(map, roles.cutLines), SIM_COLORS.cut, 4.5, [3, 2]),
    new ScatterplotLayer<Ring>({
      id: 'sim-rings',
      data: rings,
      getPosition: (r) => r.position,
      radiusUnits: 'pixels',
      getRadius: (r) => r.radius,
      filled: false,
      stroked: true,
      lineWidthUnits: 'pixels',
      getLineWidth: 2.5,
      getLineColor: (r) => r.color,
      pickable: false,
    }),
    new TextLayer<Ring>({
      id: 'sim-labels',
      data: rings.filter((r) => r.label !== null),
      getPosition: (r) => r.position,
      getText: (r) => r.label!,
      getColor: (r) => r.color,
      getSize: 13,
      getPixelOffset: (r) => [(labelSide(r.id).left ? -1 : 1) * (r.radius + 4), labelSide(r.id).nudge],
      getTextAnchor: (r) => (labelSide(r.id).left ? 'end' : 'start'),
      getAlignmentBaseline: 'center',
      fontFamily: MONO_FONT,
      background: true,
      getBackgroundColor: COLORS.labelBackground,
      backgroundPadding: [4, 2],
      characterSet: 'auto',
      pickable: false,
    }),
  ];
}
