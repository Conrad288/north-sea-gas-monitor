import {describe, expect, it} from 'vitest';
import {northSeaView} from './style';

describe('northSeaView', () => {
  it('zooms out one level for a window half as wide (each zoom level doubles the scale)', () => {
    const full = northSeaView(1280, 800);
    const half = northSeaView(640, 800);
    expect(half.zoom).toBeCloseTo(full.zoom - 1, 2);
    expect(half.longitude).toBe(full.longitude);
  });

  it('uses the tighter of width and height', () => {
    expect(northSeaView(2560, 400).zoom).toBeCloseTo(northSeaView(1280, 800).zoom - 1, 2);
  });
});
