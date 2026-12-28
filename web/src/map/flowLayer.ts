// The flow particles' look: deck.gl's TripsLayer with its own fragment shader, so one draw call gives a comet (a soft
// round head, a tail that narrows and fades) with a faint glow under it, and fades each path in and out at its ends.
// What the particles claim (where, how dense, which way) is decided in particles.ts, not here.
import {TripsLayer} from '@deck.gl/geo-layers';
import type {DefaultProps} from '@deck.gl/core';
import type {Trip} from './particles';
import {PARTICLES} from './style';

/** Share of a trip's drawn width taken by the comet itself; the rest is its glow. 1 = no glow (feeders). */
interface FlowProps {
  coreShare: number;
}

const flowUniforms = {
  name: 'flow',
  fs: `\
layout(std140) uniform flowUniforms {
  float coreShare;
} flow;
`,
  uniformTypes: {coreShare: 'f32'},
} as const;

const float = (n: number) => n.toFixed(4);

const SHADERS = {
  // Per path vertex: x = its timestamp (km, particles.ts), y = its fade (0 at the path's ends, 1 inside). One
  // two-number attribute, because a path layer already uses nearly all of the 16 attributes WebGL allows.
  'vs:#decl': `\
in vec2 instanceFlow;
in vec2 instanceNextFlow;
out vec2 vFlow;
flat out float vKmPerHalfWidth;
`,
  // vPathPosition and vPathLength count in half line widths, so this is how many km one half width covers on screen.
  'vs:#main-end': `\
vFlow = mix(instanceFlow, instanceNextFlow, vPathPosition.y / vPathLength);
vKmPerHalfWidth = (instanceNextFlow.x - instanceFlow.x) / max(vPathLength, 0.0001);
`,
  'fs:#decl': 'in vec2 vFlow;\nflat in float vKmPerHalfWidth;\n',
  'fs:DECKGL_FILTER_COLOR': `\
float behind = trips.currentTime - vFlow.x;
if (behind < 0.0 || behind > trips.trailLength) discard;
float along = behind / trips.trailLength; // 0 at the head, 1 at the end of the tail
float tail = (1.0 - along) * (1.0 - along);
// Distance from the comet's spine in half widths: 0 on the line, 1 at the drawn edge. In front of the head's centre it
// is measured from that centre, which rounds the head at every zoom.
float ahead = max(0.0, 1.0 - behind / max(vKmPerHalfWidth, 0.0001));
float across = length(vec2(ahead, geometry.uv.x));
if (across > 1.0) discard;
float edge = flow.coreShare * mix(1.0, 0.5, along);
float core = 1.0 - smoothstep(edge * 0.6, edge, across);
float glow = flow.coreShare < 1.0 ? ${float(PARTICLES.glow)} * (1.0 - across) * (1.0 - across) : 0.0;
color.a *= max(core, glow) * tail * clamp(vFlow.y, 0.0, 1.0);
`,
};

/**
 * [lon, lat, 0, lon, lat, 0, ...]. With `_pathType: 'open'` deck.gl takes a path as it is. Otherwise, on a globe, it
 * cuts every path at each 10° of latitude and longitude and adds a vertex there, but no timestamp: past 60° N or 0° E
 * the particles then ran on their neighbour segment's times (found in Phase 4.8).
 */
export const flatPath = (trip: Trip): number[] => trip.path.flatMap(([lon, lat]) => [lon, lat, 0]);

/** [timestamp, fade] per vertex. */
export const flowValues = (trip: Trip): [number, number][] => trip.timestamps.map((time, i) => [time, trip.fades[i]!]);

const defaultProps: DefaultProps<FlowProps> = {coreShare: {type: 'number', value: 1, min: 0, max: 1}};

export class FlowLayer extends TripsLayer<Trip, FlowProps> {
  static override layerName = 'FlowLayer';
  static override defaultProps = defaultProps as typeof TripsLayer.defaultProps;

  override getShaders() {
    const shaders = super.getShaders();
    return {...shaders, inject: SHADERS, modules: [...shaders.modules, flowUniforms]};
  }

  override initializeState() {
    super.initializeState();
    const attributes = this.getAttributeManager()!;
    attributes.remove(['timestamps']);
    attributes.addInstanced({
      flowValues: {
        size: 2,
        accessor: 'getTimestamps',
        shaderAttributes: {instanceFlow: {vertexOffset: 0}, instanceNextFlow: {vertexOffset: 1}},
      },
    });
  }

  override draw(params: Parameters<TripsLayer['draw']>[0]) {
    this.state.model!.shaderInputs.setProps({flow: {coreShare: this.props.coreShare}});
    super.draw(params);
  }
}
