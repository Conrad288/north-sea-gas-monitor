// Camera targets that leave room for the panels: on a wide screen the panels cover the right of the map, on a phone
// the bottom sheet and the tab bar cover its bottom (Phase 4.6). A view meant for "the middle of the screen" must be
// centred, and fitted, in the part the reader can see instead.
import {_GlobeViewport as GlobeViewport} from '@deck.gl/core';
import type {Position} from '../types/contracts';
import {europeOverview, landingPointsView, northSeaView, type CameraView} from './style';

/** Zoom when flying to one asset from the outage list: about the Norwegian coast from Bergen to Stavanger. */
export const FOCUS_ZOOM = 5.2;

/** What covers the map: the panels on the right (wide screens), the sheet and tab bar at the bottom (phones), in px. */
export interface Insets {
  right: number;
  bottom: number;
}

export const NO_INSETS: Insets = {right: 0, bottom: 0};

/**
 * Shift a view so that what it would show at the window's centre shows at the centre of the free area: left of
 * `insets.right` and above `insets.bottom` pixels. It asks deck.gl's own globe projection which point lies where the
 * target is off by, and centres the camera there; the globe is curved, so it repeats that a few times until the
 * target is within half a pixel. Returns the view unchanged when there is no inset or no free area, and the last
 * good view if a point falls off the globe.
 */
export function centreInFreeArea(view: CameraView, width: number, height: number, insets: Insets): CameraView {
  const right = Math.max(insets.right, 0);
  const bottom = Math.max(insets.bottom, 0);
  if ((right <= 0 && bottom <= 0) || width <= right || height <= bottom) return view;
  const target: [number, number] = [view.longitude, view.latitude];
  const want = [(width - right) / 2, (height - bottom) / 2];
  let current = view;
  for (let step = 0; step < 6; step++) {
    const viewport = new GlobeViewport({...current, width, height});
    const [x, y] = viewport.project(target);
    const dx = x! - want[0]!;
    const dy = y! - want[1]!;
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) break;
    const [longitude, latitude] = viewport.unproject([width / 2 + dx, height / 2 + dy]);
    if (!Number.isFinite(longitude) || !Number.isFinite(latitude)) break;
    current = {...current, longitude: longitude!, latitude: latitude!};
  }
  return current;
}

/** The view for "fly to this asset", centred in the visible part of the map. */
export const focusView = (position: Position, width: number, height: number, insets: Insets): CameraView =>
  centreInFreeArea({longitude: position[0], latitude: position[1], zoom: FOCUS_ZOOM}, width, height, insets);

/**
 * Where to send the camera: one asset (an outage in the list, the tour's outage card), or one of the named views.
 * GlobeMap turns it into a CameraView for the current map size (focusTargetView).
 */
export type FocusTarget =
  | {kind: 'position'; position: Position}
  | {kind: 'north-sea'}
  | {kind: 'landing-points'}
  | {kind: 'europe'};

/**
 * The camera view for a focus target, fitted to and centred in the part of the map the panels leave free.
 *
 * The two insets are handled differently. The side panel (right) floats over a map drawn full width, so the camera is
 * shifted left (centreInFreeArea). The phone's sheet and tab bar (bottom) are opaque, and GlobeMap draws the globe
 * only in the strip above them (its view is `height − bottom` tall), so the view is fitted to and centred in that
 * strip as it is. Shifting instead would not work there: a strip that short needs a zoomed-out globe (zoom about 1.5,
 * about 230 px in radius), and moving the target 175 px up tilted it to the horizon (Phase 4.6, seen on Storage).
 * The returned view is for a viewport `width` × (`height` − bottom).
 */
export function focusTargetView(target: FocusTarget, width: number, height: number, insets: Insets): CameraView {
  const strip = Math.max(height - Math.max(insets.bottom, 0), 1);
  const side: Insets = {right: insets.right, bottom: 0};
  if (target.kind === 'position') return focusView(target.position, width, strip, side);
  const fit = target.kind === 'north-sea' ? northSeaView : target.kind === 'landing-points' ? landingPointsView : europeOverview;
  return centreInFreeArea(fit(Math.max(width - Math.max(insets.right, 0), 1), strip), width, strip, side);
}

/** Where a point lands on screen for this view and map size (deck.gl's own globe projection), in px. */
export function projectPoint(view: CameraView, width: number, height: number, position: Position): [number, number] {
  const viewport = new GlobeViewport({...view, width, height});
  const [x, y] = viewport.project([position[0], position[1]]);
  return [x!, y!];
}
