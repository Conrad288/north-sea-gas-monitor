// The globe: deck.gl's GlobeView, the camera (open on Europe, fly to the North Sea, fly to an outage or to a tour
// card's view), the animation
// (particles and ring pulse), hover and tooltips. The layers themselves come from layers.ts.
import {useEffect, useMemo, useRef, useState} from 'react';
import DeckGL from '@deck.gl/react';
import {_GlobeView as GlobeView, FlyToInterpolator, type PickingInfo} from '@deck.gl/core';
import {buildLayers, particleLayer, pulseLayer, ringLayer, trunkOf, type LandingPointView, type MapData} from './layers';
import {parentId} from './particles';
import type {Layer} from '@deck.gl/core';
import type {Ring} from './outages';
import {centreLeftOfInset, focusTargetView, type FocusTarget} from './camera';
import {EUROPE_VIEW, FLY_TO, DETAIL_ZOOM, RINGS, ZOOM_LIMITS, northSeaView, type CameraView} from './style';
import {Tooltip, type HoverTarget} from '../ui/Tooltip';
import {useAnimationClock} from '../ui/hooks';
import type {NetworkFeature} from '../types/contracts';

// GlobeView is experimental in deck.gl (the leading underscore): the spike in docs/design.md says why we use it
// anyway. Made once, at module level, so React re-renders hand deck.gl the same view object.
const GLOBE = new GlobeView({id: 'globe'});

/** A camera position plus zoom limits, and (for a fly-to) how to get there. */
type CameraState = CameraView &
  typeof ZOOM_LIMITS & {
    transitionDuration?: number;
    transitionInterpolator?: FlyToInterpolator;
    /**
     * A counter, one per camera request. deck.gl moves the camera only when initialViewState is not deep-equal to
     * the previous one, so without it a second click on the same outage (after dragging away) would do nothing.
     */
    request?: number;
  };

/** A request to move the camera (an outage's asset, a tour card's view); `seq` makes each click a new request. */
export interface Focus {
  target: FocusTarget;
  seq: number;
}

interface Hover {
  target: HoverTarget;
  x: number;
  y: number;
}

interface GlobeMapProps {
  mapData: MapData;
  /** Outage rings to draw (outages.ts buildRings). */
  rings: Ring[];
  /** Draw flow particles. Off on small screens and under reduced motion. */
  particles: boolean;
  /** The reader asked for less motion: no fly-to animations, no particles, no ring pulse. */
  reducedMotion: boolean;
  /** Pixels on the right covered by the panels: camera targets are centred in the rest of the map. */
  insetRight: number;
  focus: Focus | null;
  /** Called if deck.gl cannot draw (e.g. no WebGL); the app then shows the error panel. */
  onRenderError: (message: string) => void;
  /** A simulation's layers (simOverlay.ts), drawn over the rings. */
  simOverlay?: Layer[];
  /** While simulating: a click on a field, plant, pipeline or landing point picks it (its topology id). */
  onPick?: (id: string) => void;
}

export function GlobeMap({mapData, rings, particles, reducedMotion, insetRight, focus, onRenderError, simOverlay, onPick}: GlobeMapProps) {
  const container = useRef<HTMLDivElement>(null);
  /** The map's size in pixels (the window on a wide screen, the top of the page on a phone). */
  const size = () => ({
    width: container.current?.clientWidth ?? window.innerWidth,
    height: container.current?.clientHeight ?? window.innerHeight,
  });
  const requests = useRef(0);
  const camera = (view: CameraView, animate: boolean, duration: number): CameraState => ({
    ...view,
    ...ZOOM_LIMITS,
    request: ++requests.current,
    ...(animate ? {transitionDuration: duration, transitionInterpolator: new FlyToInterpolator()} : {}),
  });

  // `initialViewState` is where the camera starts. After that deck.gl moves the camera itself (drag, zoom) and
  // React does not re-render on every camera move. Giving it a NEW initialViewState makes deck.gl jump there,
  // or, with a transition, fly there: that is how both fly-tos below work.
  const [initialViewState, setInitialViewState] = useState<CameraState>(() => ({...EUROPE_VIEW, ...ZOOM_LIMITS}));
  const [zoomedIn, setZoomedIn] = useState(false);
  const [hover, setHover] = useState<Hover | null>(null);

  // Once, after the first render (the map's size is known then): fly from Europe into the North Sea, or, under
  // reduced motion, go straight there. Centred in the part of the map the panels leave free.
  useEffect(() => {
    const {width, height} = size();
    const target = centreLeftOfInset(northSeaView(width - insetRight, height), width, height, insetRight);
    if (reducedMotion) {
      setInitialViewState(camera(target, false, 0));
      setZoomedIn(target.zoom >= DETAIL_ZOOM);
      return;
    }
    const timer = window.setTimeout(() => setInitialViewState(camera(target, true, FLY_TO.duration)), FLY_TO.delay);
    // Cleanup: if the component goes away before the timer fires (React dev mode mounts twice), cancel it.
    return () => window.clearTimeout(timer);
    // Deliberately once: a later change of window size or setting must not throw the reader back to this view.
  }, []);

  // A click in the outage list or a tour card: fly there (cut there under reduced motion).
  useEffect(() => {
    if (!focus) return;
    const {width, height} = size();
    const view = focusTargetView(focus.target, width, height, insetRight);
    setInitialViewState(camera(view, !reducedMotion, FLY_TO.focusDuration));
    // A cut does not report a camera move (a flight does, frame by frame), so set the label switch here.
    if (reducedMotion) setZoomedIn(view.zoom >= DETAIL_ZOOM);
  }, [focus]);

  // The clock runs only while something moves: particles, or the pulse of at least one in-force ring.
  const pulseRings = useMemo(() => rings.filter((ring) => !ring.dismissed), [rings]);
  const showParticles = particles && !reducedMotion && zoomedIn;
  const pulsing = !reducedMotion && pulseRings.length > 0;
  const seconds = useAnimationClock(showParticles || pulsing);

  // Every layer, rebuilt on each animation frame. That is cheap: deck.gl compares each new layer with the old one
  // of the same id and re-uploads data only if `data` changed. Per frame only currentTime (particles) and the
  // pulse's radiusScale and opacity change, which are single numbers handed to the GPU.
  const layers = useMemo(() => {
    const phase = (seconds / RINGS.pulseSeconds) % 1;
    return buildLayers(mapData, zoomedIn, {
      particles: showParticles ? mapData.tripSets.map((set) => particleLayer(set, seconds)) : [],
      rings: [ringLayer(rings), ...(pulsing ? [pulseLayer(pulseRings, phase)] : [])],
      sim: simOverlay ?? [],
    });
  }, [mapData, zoomedIn, rings, pulseRings, showParticles, pulsing, seconds, simOverlay]);

  /** The topology id of what a click hit, for picking an asset to simulate. */
  const pickedId = (info: PickingInfo): string | null => {
    if (!info.object || !info.layer) return null;
    if (info.layer.id === 'landing-points') return (info.object as LandingPointView).id;
    if (info.layer.id === 'outage-rings') return null;
    return parentId((info.object as NetworkFeature).properties);
  };

  /** Turn deck.gl's picking result into what the tooltip needs, or null when the mouse is over nothing pickable. */
  const toHover = (info: PickingInfo): Hover | null => {
    if (!info.object || !info.layer) return null;
    let target: HoverTarget;
    if (info.layer.id === 'landing-points') target = {kind: 'landing_point', point: info.object as LandingPointView};
    else if (info.layer.id === 'outage-rings') target = {kind: 'outage', ring: info.object as Ring};
    else {
      const properties = (info.object as NetworkFeature).properties;
      target = {kind: 'feature', properties, trunk: trunkOf(mapData, properties)};
    }
    return {target, x: info.x, y: info.y};
  };

  return (
    <div className="map" ref={container}>
      <DeckGL
        views={GLOBE}
        initialViewState={initialViewState}
        controller={true}
        layers={layers}
        // Called on every camera move. Setting the same boolean again does not re-render, so React only
        // re-renders when the zoom crosses DETAIL_ZOOM.
        onViewStateChange={({viewState}) => setZoomedIn(viewState.zoom >= DETAIL_ZOOM)}
        onHover={(info) => setHover(toHover(info))}
        // On a touch screen there is no hover: a tap shows the tooltip instead.
        onClick={(info) => {
          setHover(toHover(info));
          const id = onPick ? pickedId(info) : null;
          if (id) onPick!(id);
        }}
        // Thin lines are hard to hit exactly: pick anything within 6 px of the cursor.
        pickingRadius={6}
        getCursor={({isDragging, isHovering}) => (isDragging ? 'grabbing' : isHovering ? 'pointer' : 'grab')}
        onError={(error) => onRenderError(error.message)}
      />
      {hover && <Tooltip target={hover.target} x={hover.x} y={hover.y} width={size().width - insetRight} />}
    </div>
  );
}
