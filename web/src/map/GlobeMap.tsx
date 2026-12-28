// The globe: deck.gl's GlobeView, the camera (open on Europe, fly to the open section's view, fly to an outage or to
// a tour card's view, re-centre when the phone's sheet changes height), the animation
// (particles and ring pulse), hover and tooltips. The layers themselves come from layers.ts.
import {useEffect, useMemo, useRef, useState} from 'react';
import DeckGL, {type DeckGLRef} from '@deck.gl/react';
import {_GlobeView as GlobeView, FlyToInterpolator, type PickingInfo} from '@deck.gl/core';
import {buildLayers, chevronLayer, particleLayer, pulseLayer, ringLayer, trunkOf, type LandingPointView, type MapData} from './layers';
import {cutMotion, parentId, splitTripSets} from './particles';
import {linesOf, reroutePass, type SimRoles} from './simOverlay';
import type {Layer} from '@deck.gl/core';
import type {Ring} from './outages';
import {europeInView, focusTargetView, globeEdge, type FocusTarget} from './camera';
import {EUROPE_VIEW, FLY_TO, DETAIL_ZOOM, MAX_PIXEL_RATIO, PARTICLES, RINGS, ZOOM_LIMITS, type CameraView} from './style';
import {Tooltip, type HoverTarget} from '../ui/Tooltip';
import {useAnimationClock} from '../ui/hooks';
import type {NetworkFeature} from '../types/contracts';

// GlobeView is experimental in deck.gl (the leading underscore): the spike in docs/design.md says why we use it
// anyway. Made once, at module level, so React re-renders hand deck.gl the same view object.
const GLOBE = new GlobeView({id: 'globe'});

/** The atmosphere's drawn size (styles.css .atmosphere): the globe's radius it is drawn for, then scaled to the real one. */
const ATMOSPHERE_PX = 400;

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
  /** Draw flow particles (still chevrons under reduced motion). Off on small screens. */
  particles: boolean;
  /** The reader asked for less motion: no fly-to animations, no particles, no ring pulse. */
  reducedMotion: boolean;
  /** Pixels on the right covered by the panels: camera targets are centred in the rest of the map. */
  insetRight: number;
  /**
   * Pixels at the bottom covered by the phone's sheet and tab bar (ui/nav/sheet.ts mapInsetBottom). When it changes,
   * the camera re-centres the last target in the part left free. Null: the sheet covers the map; keep the view.
   */
  insetBottom?: number | null;
  /** Where the opening flight goes: the open section's view (route.ts SECTION_CAMERA), the North Sea by default. */
  openingTarget?: FocusTarget;
  /** Where "Back to Europe" flies: the open section's view. */
  homeTarget?: FocusTarget;
  focus: Focus | null;
  /** Called if deck.gl cannot draw (e.g. no WebGL); the app then shows the error panel. */
  onRenderError: (message: string) => void;
  /** A simulation's layers (simOverlay.ts), drawn over the rings. */
  simOverlay?: Layer[];
  /** What the simulation does to which lines: a cut line's particles stop, the rerouted lines brighten once. */
  simRoles?: SimRoles;
  /** While simulating: a click on a field, plant, pipeline or landing point picks it (its topology id). */
  onPick?: (id: string) => void;
}

export function GlobeMap({mapData, rings, particles, reducedMotion, insetRight, insetBottom = 0, openingTarget = {kind: 'north-sea'},
  homeTarget = {kind: 'north-sea'}, focus, onRenderError, simOverlay, simRoles, onPick}: GlobeMapProps) {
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
  /** Europe has left the view: offer the way back. */
  const [lost, setLost] = useState(false);
  const atmosphere = useRef<HTMLDivElement>(null);
  const deck = useRef<DeckGLRef>(null);
  const [hover, setHover] = useState<Hover | null>(null);

  // The insets now, read when a flight starts (the opening one starts after a delay, when a phone's peek height may
  // have been measured since), and the last place the camera was sent, re-centred when the sheet changes height.
  const insets = useRef({right: insetRight, bottom: insetBottom ?? 0});
  if (insetBottom !== null) insets.current = {right: insetRight, bottom: insetBottom};
  else insets.current = {...insets.current, right: insetRight};
  // On a phone the globe is drawn only above the sheet (camera.ts focusTargetView says why): a view as tall as that
  // strip. The sheet and the tab bar are opaque, so nothing is lost under them. At full height (null) the last strip
  // stays.
  const bottomNow = insets.current.bottom;
  const stripHeight = bottomNow > 0 ? Math.max((container.current?.clientHeight ?? window.innerHeight) - bottomNow, 1) : null;
  const views = useMemo(() => (stripHeight === null ? GLOBE : new GlobeView({id: 'globe', height: stripHeight})), [stripHeight]);
  /**
   * After every camera move: label switch, "Back to Europe", and the glow round the globe's edge. Setting the same
   * boolean again does not re-render, and the glow is moved by hand (one CSS transform, no React), so this is cheap.
   */
  const onCamera = (view: CameraView) => {
    setZoomedIn(view.zoom >= DETAIL_ZOOM);
    const {width, height} = size();
    const strip = Math.max(height - insets.current.bottom, 1);
    setLost(!europeInView(view, width, height, insets.current));
    if (!atmosphere.current) return;
    const {radiusPx} = globeEdge(view, strip);
    // Zoomed in, the edge is off screen: do not make the browser paint a huge invisible ring.
    const visible = radiusPx < Math.hypot(width, strip) / 2;
    atmosphere.current.style.visibility = visible ? 'visible' : 'hidden';
    if (visible) atmosphere.current.style.transform = `translate(${width / 2}px, ${strip / 2}px) scale(${radiusPx / ATMOSPHERE_PX})`;
  };
  const lastTarget = useRef<FocusTarget>(openingTarget);
  /** The last target's kind ("opening" until the first move), on the map element for the browser tests (web/e2e/). */
  const [cameraKind, setCameraKind] = useState<string>('opening');
  const openingPending = useRef(true);
  const go = (target: FocusTarget, animate: boolean, duration: number) => {
    const {width, height} = size();
    const view = focusTargetView(target, width, height, insets.current);
    lastTarget.current = target;
    setCameraKind(target.kind);
    setInitialViewState(camera(view, animate && !reducedMotion, duration));
    // A cut does not report a camera move (a flight does, frame by frame), so say it here.
    if (!animate || reducedMotion) onCamera(view);
  };

  // Once, after the first render (the map's size is known then): fly from Europe to the open section's view (the
  // North Sea for Today, Europe for Storage and Price), or, under reduced motion, go straight there. Fitted to and
  // centred in the part of the map the panels leave free.
  useEffect(() => {
    onCamera(initialViewState); // the glow, before the first move
    if (reducedMotion) {
      openingPending.current = false;
      go(openingTarget, false, 0);
      return;
    }
    const timer = window.setTimeout(() => {
      if (!openingPending.current) return; // a click came first: it decides where the camera goes
      openingPending.current = false;
      go(openingTarget, true, FLY_TO.duration);
    }, FLY_TO.delay);
    // Cleanup: if the component goes away before the timer fires (React dev mode mounts twice), cancel it.
    return () => window.clearTimeout(timer);
    // Deliberately once: a later change of window size or setting must not throw the reader back to this view.
  }, []);

  // A click in the outage list, a tour card or a new section: fly there (cut there under reduced motion). A new
  // bottom inset alone (the phone's sheet changed height): re-centre the last target above the sheet, quickly. One
  // effect for both, so a section change that also raises the sheet makes one flight, not two.
  const seen = useRef({seq: focus?.seq ?? null, bottom: insetBottom});
  useEffect(() => {
    const focusChanged = (focus?.seq ?? null) !== seen.current.seq;
    const insetChanged = insetBottom !== seen.current.bottom;
    seen.current = {seq: focus?.seq ?? null, bottom: insetBottom};
    if (focusChanged && focus) {
      openingPending.current = false;
      go(focus.target, true, FLY_TO.focusDuration);
    } else if (insetChanged && insetBottom !== null && !openingPending.current) {
      go(lastTarget.current, true, FLY_TO.recentreDuration);
    }
  }, [focus, insetBottom]);

  // The clock runs only while something moves: particles, or the pulse of at least one in-force ring.
  const pulseRings = useMemo(() => rings.filter((ring) => !ring.dismissed), [rings]);
  const showParticles = particles && !reducedMotion && zoomedIn;
  const showChevrons = particles && reducedMotion && zoomedIn;
  const pulsing = !reducedMotion && pulseRings.length > 0;
  const seconds = useAnimationClock(showParticles || pulsing);

  // A simulation: when the cut lines or the rerouted ones change, note the time, and play the change from there. The
  // keys are the line ids, so moving a slider (same lines, other numbers) does not play it again.
  const cutKey = simRoles?.cutLines.join() ?? '';
  const rerouteKey = simRoles ? [simRoles.mode, ...simRoles.assetPoints, ...simRoles.reroutedLines].join() : '';
  const cutLines = useMemo(() => (cutKey ? cutKey.split(',') : []), [cutKey]);
  const flows = useMemo(() => splitTripSets(mapData.tripSets, cutLines), [mapData, cutLines]);
  const chevrons = useMemo(() => mapData.chevrons.filter((c) => !c.lineId || !cutLines.includes(c.lineId)), [mapData, cutLines]);
  const rerouted = useMemo(() => linesOf(mapData, simRoles?.reroutedLines ?? []), [mapData, rerouteKey]);
  const cutAt = useRef({key: '', seconds: 0});
  if (cutAt.current.key !== cutKey) cutAt.current = {key: cutKey, seconds};
  const reroutedAt = useRef({key: '', seconds: 0});
  if (reroutedAt.current.key !== rerouteKey) reroutedAt.current = {key: rerouteKey, seconds};

  /** Particles, or under reduced motion chevrons; nothing on the whole globe or on a phone. */
  const flowLayers = (): Layer[] => {
    if (showChevrons) return [chevronLayer(chevrons)];
    if (!showParticles) return [];
    const stopping = cutMotion(seconds - cutAt.current.seconds);
    return [
      ...flows.running.map((set) => particleLayer(set, seconds)),
      ...(stopping ? flows.cut.map((set) => particleLayer(set, cutAt.current.seconds + stopping.seconds, stopping.opacity)) : []),
    ];
  };
  /** The one bright pass over the rerouted lines, right after the cut. */
  const passLayers = (): Layer[] => {
    const phase = (seconds - reroutedAt.current.seconds - PARTICLES.cutSeconds) / PARTICLES.rerouteSeconds;
    return showParticles && rerouted.length && phase > 0 && phase < 1 ? [reroutePass(rerouted, phase)] : [];
  };

  // Every layer, rebuilt on each animation frame. That is cheap: deck.gl compares each new layer with the old one
  // of the same id and re-uploads data only if `data` changed. Per frame only currentTime (particles) and the
  // pulse's radiusScale and opacity change, which are single numbers handed to the GPU.
  const layers = useMemo(() => {
    const phase = (seconds / RINGS.pulseSeconds) % 1;
    return buildLayers(mapData, zoomedIn, {
      particles: flowLayers(),
      rings: [ringLayer(rings), ...(pulsing ? [pulseLayer(pulseRings, phase)] : [])],
      sim: [...passLayers(), ...(simOverlay ?? [])],
    });
  }, [mapData, zoomedIn, rings, pulseRings, showParticles, showChevrons, pulsing, seconds, simOverlay, flows, chevrons, rerouted]);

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
    <div className="map" ref={container} data-camera={cameraKind} tabIndex={-1}>
      <div className="atmosphere" ref={atmosphere} aria-hidden="true" />
      <DeckGL
        ref={deck}
        // Once, not as a prop: deck.gl recomputes its drawing-buffer size every time it is handed this one, and props are
        // handed over on every frame. Screens up to 2x keep deck.gl's own exact sizing.
        onLoad={() => {
          if (window.devicePixelRatio > MAX_PIXEL_RATIO) deck.current?.deck?.setProps({useDevicePixels: MAX_PIXEL_RATIO});
        }}
        views={views}
        initialViewState={initialViewState}
        controller={true}
        layers={layers}
        // The glow waits for the globe: on the first load the shaders take a moment, and a ring round nothing looks broken.
        onAfterRender={() => atmosphere.current?.classList.add('drawn')}
        onViewStateChange={({viewState}) => onCamera(viewState as CameraView)}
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
      {lost && insetBottom !== null && (
        <button
          type="button"
          className="corner-button back-to-europe"
          style={{left: `calc((100% - ${insetRight}px) / 2)`, bottom: insetBottom + 12}}
          onClick={() => {
            openingPending.current = false;
            go(homeTarget, true, FLY_TO.focusDuration);
            container.current?.focus(); // the button is about to go: keep the keyboard's place on the map
          }}
        >
          Back to Europe
        </button>
      )}
      {hover && <Tooltip target={hover.target} x={hover.x} y={hover.y} width={size().width - insetRight} />}
    </div>
  );
}
