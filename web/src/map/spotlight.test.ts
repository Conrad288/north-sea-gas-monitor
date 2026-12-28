import {readFileSync} from 'node:fs';
import {describe, expect, it} from 'vitest';
import {arcDistanceKm, brightness, SPOTLIGHT} from './spotlight';
import {SPOTLIGHT_SHADERS} from './spotlightExtension';
import {haversineKm} from './geometry';
import {COUNTRY_LABELS} from './style';
import {realNetwork} from '../test/realData';
import type {BaseGeoFile, Position} from '../types/contracts';

const light = (place: Position) => brightness(arcDistanceKm(place));
/** Every [lon, lat] in a nested coordinate array. */
const places = (coordinates: unknown): Position[] =>
  Array.isArray(coordinates) && typeof coordinates[0] === 'number' ? [coordinates as Position] : (coordinates as unknown[]).flatMap(places);

describe('Europe in the light', () => {
  it('puts every point of the real network in full light', () => {
    const all = realNetwork().features.flatMap((f) => (f.geometry ? places(f.geometry.coordinates) : []));
    expect(all.length).toBeGreaterThan(1000);
    expect(Math.min(...all.map(light))).toBe(1);
    for (const label of COUNTRY_LABELS) expect(light(label.position), label.text).toBeGreaterThan(0.85);
  });

  it('puts Iberia, Italy and the Baltic states in the soft edge, and the rest of the world in the dark', () => {
    const soft = {madrid: [-3.7, 40.4], rome: [12.5, 41.9], riga: [24.1, 56.9], vilnius: [25.3, 54.7]} as const;
    for (const [name, place] of Object.entries(soft)) {
      expect(light([...place]), name).toBeLessThan(1);
      expect(light([...place]), name).toBeGreaterThan(SPOTLIGHT.floor);
    }
    const dark = {cairo: [31, 30], newYork: [-74, 40.7], delhi: [77, 28.6], sydney: [151, -34], antipode: [-176, -57]} as const;
    for (const [name, place] of Object.entries(dark)) expect(light([...place]), name).toBeCloseTo(SPOTLIGHT.floor, 6);
  });

  it('fades without a step', () => {
    for (let km = 0; km < 3000; km += 10) {
      expect(brightness(km + 10)).toBeLessThanOrEqual(brightness(km));
      expect(brightness(km) - brightness(km + 10)).toBeLessThan(0.01);
    }
  });

  it('measures from the nearest point of the arc: its ends beyond it, the great circle beside it', () => {
    expect(arcDistanceKm([4, 47])).toBeCloseTo(haversineKm([4, 47], [4, 57]), 3);
    expect(arcDistanceKm([9.4, 63])).toBeLessThan(60); // on the coast half-way up
  });

  it('gives the shader the same numbers', () => {
    const glsl = SPOTLIGHT_SHADERS['fs:#decl'];
    expect(glsl).toContain(SPOTLIGHT.floor.toFixed(7));
    expect(glsl).toContain((SPOTLIGHT.fullKm / 6371.0088).toFixed(7));
    expect(glsl).toContain((SPOTLIGHT.darkKm / 6371.0088).toFixed(7));
  });

  it('keeps borders only inside the light', () => {
    const file = JSON.parse(readFileSync(new URL('../../public/geo/borders-50m-europe.geojson', import.meta.url), 'utf8')) as BaseGeoFile;
    const all = file.features.flatMap((f) => places(f.geometry.coordinates));
    expect(all.length).toBeGreaterThan(1000);
    expect(Math.max(...all.map((p) => arcDistanceKm(p)))).toBeLessThan(SPOTLIGHT.darkKm + 1);
  });
});
