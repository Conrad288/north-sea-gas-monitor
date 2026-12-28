// The spotlight on the graphics card: a deck.gl LayerExtension adds a few lines to a layer's shaders that darken each
// pixel by its distance from the lit arc (spotlight.ts has the rule and the numbers). Per pixel, because the ocean and
// the big countries are polygons with few corners: colouring corners, or whole polygons, would show as facets.
import {LayerExtension} from '@deck.gl/core';
import {ARC, RADIUS_KM, SPOTLIGHT, type Vector} from './spotlight';

const float = (n: number) => n.toFixed(7);
const vec3 = (v: Vector) => `vec3(${v.map(float).join(', ')})`;

/** GLSL added to a layer's shaders. deck.gl calls DECKGL_FILTER_COLOR on every pixel's final colour. */
export const SPOTLIGHT_SHADERS = {
  // geometry.position is the point on deck.gl's globe (a sphere round the origin), so its direction is the place.
  'vs:#decl': 'out vec3 spotlight_vPosition;\n',
  'vs:#main-end': 'spotlight_vPosition = geometry.position.xyz;\n',
  'fs:#decl': `\
in vec3 spotlight_vPosition;
const vec3 SPOT_A = ${vec3(ARC.a)};
const vec3 SPOT_B = ${vec3(ARC.b)};
const vec3 SPOT_N = ${vec3(ARC.normal)};
// arcDistanceKm() and brightness() of spotlight.ts.
float spotlight_brightness(vec3 position) {
  vec3 p = normalize(position);
  bool beside = dot(cross(SPOT_N, SPOT_A), p) > 0.0 && dot(cross(SPOT_B, SPOT_N), p) > 0.0;
  float angle = beside ? asin(min(1.0, abs(dot(p, SPOT_N)))) : acos(clamp(max(dot(p, SPOT_A), dot(p, SPOT_B)), -1.0, 1.0));
  float t = smoothstep(${float(SPOTLIGHT.fullKm / RADIUS_KM)}, ${float(SPOTLIGHT.darkKm / RADIUS_KM)}, angle);
  return mix(1.0, ${float(SPOTLIGHT.floor)}, t);
}
// Half a colour step of fixed noise: the colours are so dark that the fade would otherwise show as rings.
float spotlight_noise() {
  return (fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) - 0.5) / 255.0;
}
`,
  'fs:DECKGL_FILTER_COLOR': `\
float spotlight = spotlight_brightness(spotlight_vPosition);
color.rgb = color.rgb * spotlight + (spotlight < 1.0 ? spotlight_noise() : 0.0);
`,
};

export class SpotlightExtension extends LayerExtension {
  static override extensionName = 'SpotlightExtension';
  override getShaders() {
    return {inject: SPOTLIGHT_SHADERS};
  }
}
