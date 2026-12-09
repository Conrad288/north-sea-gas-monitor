import {describe, expect, it} from 'vitest';
import {northSeaView} from './style';

describe('northSeaView', () => {
  it('zooms out one level for a map area half as wide (each zoom level doubles the scale)', () => {
    const full = northSeaView(720, 800);
    const half = northSeaView(360, 800);
    expect(half.zoom).toBeCloseTo(full.zoom - 1, 2);
    expect(half.longitude).toBe(full.longitude);
  });

  it('uses the tighter of width and height', () => {
    expect(northSeaView(2560, 400).zoom).toBeCloseTo(northSeaView(1280, 800).zoom - 1, 2);
  });

  it('keeps the 2.2 zoom when the panels take 340 px of a 1280 x 800 window (the view is bound by height)', () => {
    expect(northSeaView(1280 - 340, 800).zoom).toBe(northSeaView(1280, 800).zoom);
  });
});
