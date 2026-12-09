// Camera targets that leave room for the panels: on a wide screen the panels cover the right of the map, so a
// view meant for "the middle of the screen" must be centred in the part the reader can see instead.
import {_GlobeViewport as GlobeViewport} from '@deck.gl/core';
import type {Position} from '../types/contracts';
import {europeOverview, landingPointsView, northSeaView, type CameraView} from './style';

/** Zoom when flying to one asset from the outage list: about the Norwegian coast from Bergen to Stavanger. */
export const FOCUS_ZOOM = 5.2;

/**
 * Shift a view so that what it would show at the window's centre shows at the centre of the area left of
 * `insetRight` pixels. It asks deck.gl's own globe projection which point lies insetRight/2 pixels right of the
 * centre and centres the camera there, so the target moves left by that much. Returns the view unchanged when
 * there is no inset or the point falls off the globe.
 */
export function centreLeftOfInset(view: CameraView, width: number, height: number, insetRight: number): CameraView {
  if (insetRight <= 0 || width <= insetRight) return view;
  const viewport = new GlobeViewport({...view, width, height});
  const [longitude, latitude] = viewport.unproject([width / 2 + insetRight / 2, height / 2]);
  if (!Number.isFinite(longitude) || !Number.isFinite(latitude)) return view;
  return {...view, longitude: longitude!, latitude: latitude!};
}

/** The view for "fly to this asset", centred in the visible part of the map. */
export const focusView = (position: Position, width: number, height: number, insetRight: number): CameraView =>
  centreLeftOfInset({longitude: position[0], latitude: position[1], zoom: FOCUS_ZOOM}, width, height, insetRight);

/**
 * Where to send the camera: one asset (an outage in the list, the tour's outage card), or one of the named views.
 * GlobeMap turns it into a CameraView for the current map size (focusTargetView).
 */
export type FocusTarget =
  | {kind: 'position'; position: Position}
  | {kind: 'north-sea'}
  | {kind: 'landing-points'}
  | {kind: 'europe'};

/** The camera view for a focus target, centred in the part of the map the panels leave free. */
export function focusTargetView(target: FocusTarget, width: number, height: number, insetRight: number): CameraView {
  if (target.kind === 'position') return focusView(target.position, width, height, insetRight);
  const fit = target.kind === 'north-sea' ? northSeaView : target.kind === 'landing-points' ? landingPointsView : europeOverview;
  return centreLeftOfInset(fit(width - insetRight, height), width, height, insetRight);
}
