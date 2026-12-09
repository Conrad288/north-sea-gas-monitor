// The globe: deck.gl's GlobeView, the camera (open on Europe, then fly to the North Sea), hover and tooltips.
// The layers themselves come from layers.ts.
import {useEffect, useMemo, useState} from 'react';
import DeckGL from '@deck.gl/react';
import {_GlobeView as GlobeView, FlyToInterpolator, type PickingInfo} from '@deck.gl/core';
import type {SiteData} from '../data/load';
import {buildLayers, prepareMapData, type LandingPointView} from './layers';
import {EUROPE_VIEW, FLY_TO, DETAIL_ZOOM, ZOOM_LIMITS, northSeaView, type CameraView} from './style';
import {Tooltip, type HoverTarget} from '../ui/Tooltip';
import type {NetworkFeature} from '../types/contracts';

// GlobeView is experimental in deck.gl (the leading underscore): the spike in docs/design.md says why we use it
// anyway. Made once, at module level, so React re-renders hand deck.gl the same view object.
const GLOBE = new GlobeView({id: 'globe'});

/** The user's "reduce motion" setting: no fly-to, start straight in the North Sea view. */
const prefersReducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** A camera position plus zoom limits, and (for the fly-to) how to get there. */
type CameraState = CameraView &
  typeof ZOOM_LIMITS & {transitionDuration?: number; transitionInterpolator?: FlyToInterpolator};

interface Hover {
  target: HoverTarget;
  x: number;
  y: number;
}

/** Turn deck.gl's picking result into what the tooltip needs, or null when the mouse is over nothing pickable. */
function toHover(info: PickingInfo): Hover | null {
  if (!info.object || !info.layer) return null;
  const target: HoverTarget =
    info.layer.id === 'landing-points'
      ? {kind: 'landing_point', point: info.object as LandingPointView}
      : {kind: 'feature', properties: (info.object as NetworkFeature).properties};
  return {target, x: info.x, y: info.y};
}

interface GlobeMapProps {
  data: SiteData;
  /** Called if deck.gl cannot draw (e.g. no WebGL); the app then shows the error panel. */
  onRenderError: (message: string) => void;
}

export function GlobeMap({data, onRenderError}: GlobeMapProps) {
  const [reducedMotion] = useState(prefersReducedMotion);

  // `initialViewState` is where the camera starts. After that deck.gl moves the camera itself (drag, zoom) and
  // React does not re-render on every frame. Giving it a NEW initialViewState object makes deck.gl jump there,
  // or, with a transition, fly there: that is how the fly-to below works.
  const [initialViewState, setInitialViewState] = useState<CameraState>(() => ({
    ...(reducedMotion ? northSeaView(window.innerWidth, window.innerHeight) : EUROPE_VIEW),
    ...ZOOM_LIMITS,
  }));
  const [zoomedIn, setZoomedIn] = useState(initialViewState.zoom >= DETAIL_ZOOM);
  const [hover, setHover] = useState<Hover | null>(null);

  // Fly from Europe into the North Sea once, shortly after the globe first appears.
  useEffect(() => {
    if (reducedMotion) return;
    const timer = window.setTimeout(() => {
      setInitialViewState({
        ...northSeaView(window.innerWidth, window.innerHeight),
        ...ZOOM_LIMITS,
        transitionDuration: FLY_TO.duration,
        transitionInterpolator: new FlyToInterpolator(),
      });
    }, FLY_TO.delay);
    // Cleanup: if the component goes away before the timer fires (React dev mode mounts twice), cancel it.
    return () => window.clearTimeout(timer);
  }, [reducedMotion]);

  // useMemo keeps a computed value between renders and recomputes it only when a dependency changes.
  // Sorting the network and tracing the coastline: once per data load.
  const mapData = useMemo(() => prepareMapData(data), [data]);
  // The layer list: again when the zoom crosses DETAIL_ZOOM, never on hover (hover only moves the tooltip).
  const layers = useMemo(() => buildLayers(mapData, zoomedIn), [mapData, zoomedIn]);

  return (
    <div className="map">
      <DeckGL
        views={GLOBE}
        initialViewState={initialViewState}
        controller={true}
        layers={layers}
        // Called on every camera move. Setting the same boolean again does not re-render, so React only
        // re-renders when the zoom crosses DETAIL_ZOOM.
        onViewStateChange={({viewState}) => setZoomedIn(viewState.zoom >= DETAIL_ZOOM)}
        onHover={(info) => setHover(toHover(info))}
        // Thin lines are hard to hit exactly: pick anything within 6 px of the cursor.
        pickingRadius={6}
        getCursor={({isDragging, isHovering}) => (isDragging ? 'grabbing' : isHovering ? 'pointer' : 'grab')}
        onError={(error) => onRenderError(error.message)}
      />
      {hover && <Tooltip target={hover.target} x={hover.x} y={hover.y} />}
    </div>
  );
}
