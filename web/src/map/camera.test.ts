import {describe, expect, it} from 'vitest';
import type {Position} from '../types/contracts';
import {realNetwork} from '../test/realData';
import {mapInsetBottom, PEEK_PX, TABBAR_PX} from '../ui/nav/sheet';
import {SECTION_CAMERA} from '../ui/nav/route';
import {centreInFreeArea, europeInView, focusTargetView, globeEdge, NO_INSETS, projectPoint, type FocusTarget} from './camera';
import {EUROPE_VIEW, northSeaView} from './style';

const landingPoints: [string, Position][] = realNetwork()
  .features.filter((f) => f.properties.type === 'landing_point' && f.geometry?.type === 'Point')
  .map((f) => [f.properties.id, (f.geometry as {coordinates: Position}).coordinates]);

// Phone map areas (width x height of the area under the top bar): 390 x 844 and 430 x 932 screens with their ~90 px
// top bar, and a small 375 x 667 one.
const PHONES = [
  {width: 390, height: 754},
  {width: 430, height: 842},
  {width: 375, height: 577},
];

describe('camera targets above the phone sheet (Phase 4.6)', () => {
  it('reads the seven landing points from the network', () => {
    expect(landingPoints.map(([id]) => id).sort()).toEqual(['dornum', 'dunkerque', 'easington', 'emden', 'nybro', 'st-fergus', 'zeebrugge']);
  });

  // Today (the North Sea), Storage and Price (Europe), Simulate (the North Sea when an asset is picked), and the
  // tour's landing-points card.
  const targets: [string, FocusTarget][] = [
    ['today', SECTION_CAMERA.today!],
    ['storage', SECTION_CAMERA.storage!],
    ['price', SECTION_CAMERA.price!],
    ['simulate', {kind: 'north-sea'}],
    ['tour: landing points', {kind: 'landing-points'}],
  ];
  for (const phone of PHONES) {
    for (const [name, target] of targets) {
      it(`${name}, ${phone.width} x ${phone.height}, sheet at half: every landing point is above the sheet`, () => {
        const bottom = mapInsetBottom('half', phone.height)!;
        // The globe is drawn in the strip above the sheet (GlobeMap), so the view is for that strip.
        const strip = phone.height - bottom;
        const view = focusTargetView(target, phone.width, phone.height, {right: 0, bottom});
        for (const [id, position] of landingPoints) {
          const [x, y] = projectPoint(view, phone.width, strip, position);
          expect(x, id).toBeGreaterThan(0);
          expect(x, id).toBeLessThan(phone.width);
          expect(y, id).toBeGreaterThan(0);
          expect(y, id).toBeLessThan(strip);
        }
        // The target itself is in the middle of the strip, not on the globe's edge: the view's centre is its centre.
        const [cx, cy] = projectPoint(view, phone.width, strip, [view.longitude, view.latitude]);
        expect(Math.abs(cx - phone.width / 2)).toBeLessThan(1);
        expect(Math.abs(cy - strip / 2)).toBeLessThan(1);
      });
    }
  }

  it('centres the target in the free area: above the sheet, left of the panels', () => {
    const {width, height} = PHONES[0]!;
    const bottom = mapInsetBottom('peek', height, PEEK_PX)!;
    expect(bottom).toBe(TABBAR_PX + PEEK_PX);
    const target = {longitude: 5, latitude: 58, zoom: 4};
    const [x, y] = projectPoint(centreInFreeArea(target, width, height, {right: 0, bottom}), width, height, [5, 58]);
    expect(x).toBeCloseTo(width / 2, 0);
    expect(y).toBeCloseTo((height - bottom) / 2, 0);
    const [xr, yr] = projectPoint(centreInFreeArea(target, 1366, 700, {right: 432, bottom: 0}), 1366, 700, [5, 58]);
    expect(xr).toBeCloseTo((1366 - 432) / 2, 0);
    expect(yr).toBeCloseTo(350, 0);
  });

  it('fits the view to the free area, and leaves a wide screen as it was', () => {
    const {width, height} = PHONES[0]!;
    const bottom = mapInsetBottom('half', height)!;
    expect(focusTargetView({kind: 'north-sea'}, width, height, {right: 0, bottom}).zoom).toBe(northSeaView(width, height - bottom).zoom);
    expect(focusTargetView({kind: 'north-sea'}, width, height, NO_INSETS)).toEqual(northSeaView(width, height));
    expect(mapInsetBottom('full', height)).toBeNull();
  });
});

describe('"Back to Europe" and the globe\'s edge (Phase 4.8)', () => {
  const none = {right: 0, bottom: 0};

  it('finds the edge of the globe where deck.gl draws it', () => {
    const view = {longitude: 0, latitude: 0, zoom: 1};
    const {radiusPx, angle} = globeEdge(view, 800);
    const [x] = projectPoint(view, 1000, 800, [(angle * 180) / Math.PI, 0]);
    expect(x - 500).toBeCloseTo(radiusPx, 0);
  });

  it('is not offered while any of Europe shows', () => {
    expect(europeInView(EUROPE_VIEW, 1366, 768, none)).toBe(true);
    for (const kind of ['north-sea', 'landing-points', 'europe'] as const) {
      expect(europeInView(focusTargetView({kind}, 1366, 768, {right: 432, bottom: 0}), 1366, 768, {right: 432, bottom: 0})).toBe(true);
      expect(europeInView(focusTargetView({kind}, 390, 700, {right: 0, bottom: 240}), 390, 700, {right: 0, bottom: 240})).toBe(true);
    }
    // Close up on one plant, none of the sample places may show, but the view is in Europe.
    expect(europeInView({longitude: 5, latitude: 60.5, zoom: 7}, 1366, 768, none)).toBe(true);
  });

  it('is offered on the far side of the globe, and when the reader has panned away close up', () => {
    expect(europeInView({longitude: -170, latitude: -40, zoom: 1.4}, 1366, 768, none)).toBe(false);
    expect(europeInView({longitude: -60, latitude: 30, zoom: 4}, 1366, 768, none)).toBe(false);
  });
});
