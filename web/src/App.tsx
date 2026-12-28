// The whole app: load the data once, then show the map with the key-numbers strip along the top and one section at a
// time beside it (Today, Storage, Price, Simulate, About; Phase 4.5), or say what went wrong. Around them: the
// Simple/Trader toggle, the guided tour, and the map's summary and table for screen readers and keyboard users. The
// hash says which section is open (ui/nav/route.ts), so back, forward, reload and shared links all work.
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {DataLoadError, loadSimulatorParams, loadSiteData, type FileProblem, type SiteData} from './data/load';
import {GlobeMap, type Focus} from './map/GlobeMap';
import type {FocusTarget} from './map/camera';
import {FLY_TO} from './map/style';
import {prepareMapData} from './map/layers';
import {buildRings, dismissedList, inForceList, upcomingPlanned} from './map/outages';
import {Headline} from './ui/Headline';
import {Legend} from './ui/Legend';
import {MapSummaryText, MapTable} from './ui/MapTable';
import {mapSummary} from './ui/mapSummary';
import {ErrorPanel} from './ui/ErrorPanel';
import {EventStudyPanel, NorwayPanel, OutagesPanel, PricePanel, StoragePanel} from './ui/panels/Panels';
import {REDUCED_MOTION, SMALL_SCREEN, useHash, useMediaQuery, useNow} from './ui/hooks';
import {MethodsPage} from './ui/Methods';
import {OutlookPanel} from './ui/outlook/OutlookPanel';
import {readViewMode, useViewMode} from './ui/viewMode';
import {ViewToggle} from './ui/ViewToggle';
import {browserStorage} from './ui/storage';
import {Tour} from './ui/tour/Tour';
import {buildTourSteps, markTourSeen, shouldAutoStartTour} from './ui/tour/tourSteps';
import {TOUR_TEXT} from './content/tour';
import {simLayers, simRoles} from './map/simOverlay';
import {decodeScenario, defaultScenario, encodeScenario, type Scenario} from './sim/scenario';
import {ScenarioError, simulate} from './sim/simulate';
import {SimulatorPanel, type SimLoad} from './ui/sim/SimulatorPanel';
import {hashAssetId, isSimHash, liveNominations, writeHash} from './ui/sim/simState';
import {availableSections, parseHash, routeHash, SECTION_CAMERA, type SectionId} from './ui/nav/route';
import {buildAssetIndex, outagesOn, type AssetEntry} from './ui/nav/assets';
import {AssetSearch, type AssetSearchHandle} from './ui/nav/AssetSearch';
import {AssetCard} from './ui/nav/AssetCard';
import {mapInsetBottom, nextSheet, PEEK_PX, peekHeight, SHEET_LABELS, sheetPx, snapSheet, type SheetHeight} from './ui/nav/sheet';
import {keyAction} from './ui/nav/keys';
import {keyNumbers} from './ui/nav/tiles';
import {KeyNumbers} from './ui/nav/KeyNumbers';
import {panelId, SectionTabs, tabId} from './ui/nav/SectionTabs';
import {AboutSection} from './ui/nav/AboutSection';
import {SiteSkeleton} from './ui/Skeleton';
import {MOTION, useLeaving} from './ui/motion';

/** The app is in exactly one of these three states. */
type AppState =
  | {status: 'loading'}
  | {status: 'error'; files: FileProblem[]}
  | {status: 'ready'; data: SiteData};

/**
 * Pixels the side panel covers on the right of a wide screen: its width plus its margin (styles.css, .side: width
 * 400px, right 16px) plus a little air. Camera targets are centred in the rest.
 */
const PANEL_INSET = 432;

export default function App() {
  const [state, setState] = useState<AppState>({status: 'loading'});
  // #methods: the event study's methods page instead of the map (the map is set up again on the way back).
  const hash = useHash();
  const route = parseHash(hash);

  // Runs once after the first render ([] = no dependencies): fetch every file, then store the result.
  useEffect(() => {
    let cancelled = false; // ignore a result that arrives after this component was removed
    loadSiteData()
      .then((data) => {
        if (!cancelled) setState({status: 'ready', data});
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const files = error instanceof DataLoadError ? error.files : [{file: 'site data', problems: [String(error)]}];
        setState({status: 'error', files});
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // The page's outline while the files load. It stays a moment longer, fading out over the finished page.
  const skeleton = useLeaving(state.status === 'loading' ? 'skeleton' : null, MOTION.base);
  if (state.status === 'error') return <ErrorPanel files={state.files} />;
  return (
    <>
      {state.status === 'ready' &&
        (route.view === 'methods' && state.data.event_study ? (
          <MethodsPage study={state.data.event_study} outlook={state.data.price_outlook} meta={state.data.meta} />
        ) : (
          <Site
            data={state.data}
            hash={hash}
            onRenderError={(message) => setState({status: 'error', files: [{file: 'map (WebGL)', problems: [message]}]})}
          />
        ))}
      {skeleton.shown && (
        <SiteSkeleton section={route.view === 'site' ? route.section : null} mode={readViewMode(browserStorage())} leaving={skeleton.leaving} />
      )}
    </>
  );
}

/** The loaded site. A component of its own, because hooks (useState...) cannot be called after App's early returns. */
function Site({data, hash, onRenderError}: {data: SiteData; hash: string; onRenderError: (message: string) => void}) {
  const smallScreen = useMediaQuery(SMALL_SCREEN);
  const reducedMotion = useMediaQuery(REDUCED_MOTION);
  // The browser clock, refreshed every minute: decides which outages are "in force now".
  const now = useNow();
  const [showDismissed, setShowDismissed] = useState(false);
  const [focus, setFocus] = useState<Focus | null>(null);
  const [mode, setMode] = useViewMode();
  /** The tour card shown, or null when the tour is closed. */
  const [tourStep, setTourStep] = useState<number | null>(null);
  const tourButton = useRef<HTMLButtonElement>(null);

  // Sorting the network, tracing the coastline, anchors and particle trips: once per data load.
  const mapData = useMemo(() => prepareMapData(data), [data]);

  // The open section (ui/nav/route.ts): Price only with price data or the event study; any other hash opens Today.
  const sections = useMemo(() => availableSections(Boolean(data.prices || data.event_study)), [data]);
  const route = parseHash(hash, sections);
  const section: SectionId = route.view === 'site' ? route.section : 'today';
  // Where the map opens: the section's own view, so #storage and #price land on Europe without a stop over the North
  // Sea (Phase 4.6). Read once: later sections move the camera themselves (below).
  const [openingTarget] = useState<FocusTarget>(() => SECTION_CAMERA[section] ?? {kind: 'north-sea'});
  // The last simulation, so leaving Simulate and coming back reopens it.
  const lastSim = useRef<string | null>(null);
  if (route.view === 'site' && route.sim) lastSim.current = route.sim;
  /** Open a section: a new history entry, so Back returns to the one before. */
  const openSection = (id: SectionId) => {
    if (id === section) return;
    const target = id === 'simulate' && lastSim.current ? lastSim.current : routeHash({view: 'site', section: id, sim: null});
    writeHash(target.slice(1), 'push');
  };

  // The simulator (Phase 4): open with the Simulate section. Its inputs file is fetched the first time it opens, or
  // the first time the asset search is used (the card's capacity and "Simulate this" come from it).
  const simulating = section === 'simulate';
  const [searchUsed, setSearchUsed] = useState(false);
  const [simLoad, setSimLoad] = useState<SimLoad | null>(null);
  useEffect(() => {
    if (!(simulating || searchUsed) || simLoad) return;
    setSimLoad({status: 'loading'});
    loadSimulatorParams()
      .then((params) => setSimLoad({status: 'ready', params}))
      .catch((error: unknown) => setSimLoad({status: 'error', message: error instanceof Error ? error.message : String(error)}));
  }, [simulating, searchUsed, simLoad]);
  const simParams = simLoad?.status === 'ready' ? simLoad.params : null;
  const live = useMemo(() => (simParams ? liveNominations(simParams, data.nominations) : null), [simParams, data.nominations]);
  const [pickProblem, setPickProblem] = useState<string | null>(null);
  const sim = useMemo(() => {
    if (!simulating || !simParams || !live) return {scenario: null, result: null, problem: null};
    const scenario = decodeScenario(hash, simParams);
    const asked = hashAssetId(hash);
    if (!scenario) {
      const asset = asked ? simParams.assets.find((a) => a.id === asked) : undefined;
      const problem = !asked ? null : asset ? `${asset.name} is not modelled: ${asset.reason}` : `"${asked}" is not in the simulator.`;
      return {scenario: null, result: null, problem};
    }
    try {
      return {scenario, result: simulate(simParams, live.values, scenario, data.nominations.gas_day), problem: null};
    } catch (error) {
      return {scenario, result: null, problem: error instanceof ScenarioError ? error.message : String(error)};
    }
  }, [simulating, simParams, live, hash, data.nominations.gas_day]);
  const roles = useMemo(() => (sim.result && simParams ? simRoles(sim.result, simParams) : undefined), [sim.result, simParams]);
  const simOverlay = useMemo(() => (roles ? simLayers(roles, mapData) : undefined), [roles, mapData]);
  const changeScenario = (scenario: Scenario) => {
    setPickProblem(null);
    writeHash(encodeScenario(scenario), 'replace');
  };
  /** A click on the map while simulating: pick that asset, or say why it cannot be simulated. */
  const pickOnMap = (id: string) => {
    if (!simParams) return;
    const asset = simParams.assets.find((a) => a.id === id);
    if (asset?.modelled) changeScenario(defaultScenario(id));
    else setPickProblem(asset ? `${asset.name} is not modelled: ${asset.reason}` : `${mapData.names.get(id) ?? id} is not in the simulator.`);
  };
  const openedHere = useRef(false);
  const openSimulator = () => {
    openedHere.current = true;
    writeHash(lastSim.current?.slice(1) ?? 'simulate', 'push');
  };
  const backToLive = () => {
    setPickProblem(null);
    writeHash('today', 'push');
  };
  // Back from the simulator: focus returns to the button that opened it, unless the reader moved it (to a tab).
  const wasSimulating = useRef(simulating);
  useEffect(() => {
    const lost = !document.activeElement || document.activeElement === document.body;
    if (wasSimulating.current && !simulating && lost) {
      (document.querySelector<HTMLElement>('.simulate-button') ?? document.getElementById(tabId(section)))?.focus();
    }
    if (!simulating) openedHere.current = false;
    wasSimulating.current = simulating;
  }, [simulating]);
  const records = data.outages.records;
  const outages = useMemo(
    () => ({
      inForce: inForceList(records, now),
      upcoming: upcomingPlanned(records, now),
      dismissed: dismissedList(records, now),
      ...buildRings(records, now, mapData.anchors, mapData.names, showDismissed),
    }),
    [records, now, mapData, showDismissed],
  );

  /** Move the camera (GlobeMap flies, or cuts under reduced motion). */
  const moveCamera = (target: FocusTarget) => setFocus((previous) => ({target, seq: (previous?.seq ?? 0) + 1}));

  // The phone's bottom sheet (ui/nav/sheet.ts): the open section over the map at one of three heights.
  const [sheet, setSheet] = useState<SheetHeight>('peek');
  /** The sheet's height in px while it is dragged, or null. */
  const [dragPx, setDragPx] = useState<number | null>(null);
  /** Peek's height, measured so the sheet ends after the last whole block (sheet.ts peekHeight; Phase 4.6). */
  const [peekPx, setPeekPx] = useState(PEEK_PX);
  /** The map area's height on a phone (the sheet's container), for the camera's bottom inset. */
  const [mainPx, setMainPx] = useState<number | null>(null);

  /** A click in the outage list or a picked asset: fly the map to it (on a phone, lower the sheet to show it). */
  const flyTo = (topologyId: string) => {
    const position = mapData.anchors.get(topologyId);
    if (!position) return;
    moveCamera({kind: 'position', position});
    if (smallScreen) setSheet('peek');
  };

  // A new section: the map follows it (route.ts SECTION_CAMERA), but not on the first render (the opening flight).
  const shownSection = useRef(section);
  useEffect(() => {
    if (shownSection.current === section) return;
    shownSection.current = section;
    const target = SECTION_CAMERA[section];
    if (target) moveCamera(target);
    if (smallScreen && sheet === 'peek') setSheet('half');
  }, [section]);

  // A new asset in the simulator: show the whole North Sea, so the asset and the landing points it reaches are both
  // in view (a fly-to on the asset alone would leave the continent's landing points off screen).
  const simAssetId = sim.scenario?.assetId ?? null;
  useEffect(() => {
    if (simAssetId) moveCamera({kind: 'north-sea'});
  }, [simAssetId]);

  // What the map shows, in words (screen readers) and as a table ("View as table").
  const summary = useMemo(
    () => mapSummary(mapData.landingPoints, outages.inForce, mapData.names, data.nominations),
    [mapData, outages.inForce, data.nominations],
  );

  // The key-numbers strip: the main number of each section, from the panels' own helpers.
  const tiles = useMemo(
    () =>
      keyNumbers({
        nominations: data.nominations,
        inForce: outages.inForce,
        outagesAsOf: data.outages.as_of,
        storage: data.storage.series.at(-1)!,
        prices: data.prices,
        meta: data.meta,
      }),
    [data, outages.inForce],
  );

  // "Find an asset": every asset on the map, plus the simulator's once loaded; the card of the one picked.
  const assetIndex = useMemo(() => buildAssetIndex(data.network, simParams?.assets ?? null), [data.network, simParams]);
  const [card, setCard] = useState<AssetEntry | null>(null);
  /** The card on screen: `card`, or the one just closed while it shrinks back into the search. */
  const shownCard = useLeaving(card, MOTION.fast);
  const search = useRef<AssetSearchHandle>(null);
  const pickAsset = (entry: AssetEntry) => {
    setCard(entry);
    flyTo(entry.id);
  };
  const simulateAsset = (id: string) => {
    setCard(null);
    setPickProblem(null);
    writeHash(encodeScenario(defaultScenario(id)), 'push');
  };
  const closeCard = () => {
    setCard(null);
    search.current?.focus();
  };

  // Keys 1-5 open the sections, "/" the asset search: never while typing or with a dialog open (keys.ts).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || document.querySelector('dialog[open]:modal')) return;
      const action = keyAction(
        {
          key: event.key,
          ctrlKey: event.ctrlKey,
          altKey: event.altKey,
          metaKey: event.metaKey,
          target: event.target instanceof HTMLElement ? event.target : null,
        },
        sections,
      );
      if (!action) return;
      if (action.kind === 'section') {
        event.preventDefault();
        openSection(action.section);
      } else {
        event.preventDefault();
        search.current?.open();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  // The guided tour: four cards filled from today's data.
  const tourSteps = useMemo(
    () =>
      buildTourSteps({
        nominations: data.nominations,
        storage: data.storage.series.at(-1)!,
        prices: data.prices,
        inForce: outages.inForce,
        anchors: mapData.anchors,
        names: mapData.names,
      }),
    [data, outages.inForce, mapData],
  );
  const showTourStep = (step: number) => {
    setTourStep(step);
    moveCamera(tourSteps[step]!.camera);
  };
  const closeTour = () => {
    setTourStep(null);
    markTourSeen(browserStorage());
    tourButton.current?.focus();
  };

  // First visit: start the tour once the opening flight has landed (at once under reduced motion). Not over a
  // shared simulation link: whoever sent it wants the simulation seen first.
  useEffect(() => {
    if (!shouldAutoStartTour(browserStorage()) || isSimHash(window.location.hash)) return;
    const timer = window.setTimeout(() => setTourStep(0), reducedMotion ? 0 : FLY_TO.delay + FLY_TO.duration);
    return () => window.clearTimeout(timer);
    // Once per page load.
  }, []);

  /** The open section's content. */
  const sectionContent = (id: SectionId) => {
    switch (id) {
      case 'today':
        return (
          <>
            <NorwayPanel nominations={data.nominations} flows={data.flows} meta={data.meta} mode={mode} />
            <OutagesPanel
              onSimulate={openSimulator}
              asOf={data.outages.as_of}
              meta={data.meta}
              now={now}
              inForce={outages.inForce}
              upcoming={outages.upcoming}
              dismissed={outages.dismissed}
              showDismissed={showDismissed}
              onShowDismissed={setShowDismissed}
              names={mapData.names}
              unplaced={outages.unplaced}
              onSelect={flyTo}
              mode={mode}
            />
          </>
        );
      case 'storage':
        return <StoragePanel storage={data.storage} meta={data.meta} mode={mode} />;
      case 'price':
        return (
          <>
            {data.prices && <PricePanel prices={data.prices} mode={mode} />}
            {data.price_outlook && <OutlookPanel outlook={data.price_outlook} meta={data.meta} mode={mode} />}
            {data.event_study && (
              <EventStudyPanel study={data.event_study} meta={data.meta} prices={data.prices} names={mapData.names} mode={mode} />
            )}
          </>
        );
      case 'simulate':
        return (
          <SimulatorPanel
            load={simLoad ?? {status: 'loading'}}
            scenario={sim.scenario}
            result={sim.result}
            problem={pickProblem ?? sim.problem}
            today={data.nominations.gas_day}
            fromSnapshot={live?.fromSnapshot ?? []}
            onChange={changeScenario}
            onBack={backToLive}
            meta={data.meta}
            mode={mode}
            openedHere={openedHere.current}
          />
        );
      case 'about':
        return <AboutSection meta={data.meta} sections={sections} hasMethods={Boolean(data.event_study)} />;
    }
  };

  const tourPoints = tourStep !== null ? tourSteps[tourStep]!.points : {tiles: [], tabs: []};

  // The sheet's handle: a tap (or Enter, Space) cycles the heights; a drag moves the sheet and snaps it on release.
  const sideRef = useRef<HTMLElement>(null);
  // On a phone: measure the map area and where the open section's blocks end, after every change of what the sheet
  // shows and on resize. Peek then ends on a clean line instead of cutting a chart in two.
  useLayoutEffect(() => {
    if (!smallScreen) return;
    const measure = () => {
      const side = sideRef.current;
      if (!side) return;
      setMainPx(side.parentElement?.clientHeight ?? window.innerHeight);
      const panel = side.querySelector<HTMLElement>('.tabpanel:not([hidden])');
      if (!panel) return;
      const top = side.getBoundingClientRect().top - panel.scrollTop;
      const blocks = panel.querySelectorAll<HTMLElement>(
        ':scope > .panel > details > summary, :scope > .panel > details > .panel-body > *, :scope > .panel > .panel-source',
      );
      const list = blocks.length ? Array.from(blocks) : Array.from(panel.children as HTMLCollectionOf<HTMLElement>);
      setPeekPx(peekHeight(list.map((el) => {
        const r = el.getBoundingClientRect();
        return {top: r.top - top, bottom: r.bottom - top};
      })));
    };
    measure();
    // Charts size themselves after their first render: measure again whenever the open section's content resizes.
    const observer = new ResizeObserver(() => measure());
    const open = sideRef.current?.querySelector('.tabpanel:not([hidden])');
    for (const child of Array.from(open?.children ?? [])) observer.observe(child);
    window.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [smallScreen, section, mode, data, hash]);
  /** What the sheet and the tab bar cover of the map, for the camera (null at full height: keep the view). */
  const insetBottom = smallScreen && mainPx !== null ? mapInsetBottom(sheet, mainPx, peekPx) : 0;
  const drag = useRef<{startY: number; startPx: number; moved: boolean} | null>(null);
  /** A drag ends with a click on the handle too: that click must not also cycle the height. */
  const justDragged = useRef(false);
  const available = () => sideRef.current?.parentElement?.clientHeight ?? window.innerHeight;
  const handleProps = {
    onPointerDown: (event: React.PointerEvent<HTMLButtonElement>) => {
      justDragged.current = false;
      drag.current = {startY: event.clientY, startPx: sheetPx(sheet, available(), peekPx), moved: false};
      event.currentTarget.setPointerCapture(event.pointerId);
    },
    onPointerMove: (event: React.PointerEvent<HTMLButtonElement>) => {
      const d = drag.current;
      if (!d) return;
      const delta = d.startY - event.clientY;
      if (Math.abs(delta) > 6) d.moved = true;
      if (d.moved) setDragPx(Math.min(Math.max(d.startPx + delta, 48), available()));
    },
    onPointerUp: (event: React.PointerEvent<HTMLButtonElement>) => {
      const d = drag.current;
      drag.current = null;
      if (d?.moved) {
        justDragged.current = true;
        setSheet(snapSheet(d.startPx + d.startY - event.clientY, available(), peekPx));
        setDragPx(null);
      }
    },
    onClick: () => {
      // Only a tap (or Enter, Space) cycles.
      if (justDragged.current) justDragged.current = false;
      else setSheet(nextSheet(sheet));
    },
  };

  /** "Simulation: ... Not live data.", while the map shows a simulation. */
  const simBanner = simulating && (
    <p className="sim-banner">
      <strong>Simulation</strong>
      {sim.result ? `: ${sim.result.resolved.asset.name} ${sim.result.resolved.mode === 'cut' ? 'offline' : 'run harder'}` : ''}. Not live data.
    </p>
  );

  return (
    <div className={`site mode-${mode}`}>
      {/* Not a hash link: the hash is the router's (ui/nav/route.ts). */}
      <button
        type="button"
        className="skip-link"
        onClick={() => document.getElementById(panelId(section))?.focus()}
      >
        Skip to the open section
      </button>
      {/* Along the top: the four key numbers, then the view and the tour. */}
      <header className="topbar">
        <KeyNumbers tiles={tiles} active={section} onOpen={openSection} highlight={tourPoints.tiles} />
        <div className="toolbar">
          <AssetSearch ref={search} entries={assetIndex} onPick={pickAsset} onFirstUse={() => setSearchUsed(true)} />
          <ViewToggle mode={mode} onChange={setMode} />
          <button type="button" ref={tourButton} className="toolbar-button" onClick={() => showTourStep(0)}>
            {TOUR_TEXT.buttons.start}
          </button>
        </div>
      </header>
      <main>
        {/* Top left of the map: what it shows today, then how to read it. */}
        <div className="overlay-left">
          <Headline nominations={data.nominations} flows={data.flows} mode={mode} />
          {/* On a phone the banner follows the headline in this column, so the two cannot overlap however it wraps. */}
          {smallScreen && simBanner}
          {/* On a phone the map is small: its key folds away, one tap to open. */}
          {smallScreen ? (
            <details className="legend-fold">
              <summary>Map key</summary>
              <Legend simulating={simulating} />
            </details>
          ) : (
            <Legend simulating={simulating} />
          )}
        </div>
        <section className="map-area" aria-label="Map" aria-describedby="map-summary">
          <GlobeMap
            mapData={mapData}
            rings={simulating ? [] : outages.rings}
            particles={!smallScreen}
            reducedMotion={reducedMotion}
            insetRight={smallScreen ? 0 : PANEL_INSET}
            insetBottom={insetBottom}
            openingTarget={openingTarget}
            homeTarget={SECTION_CAMERA[section] ?? undefined}
            focus={focus}
            onRenderError={onRenderError}
            simOverlay={simulating ? simOverlay : undefined}
            simRoles={simulating ? roles : undefined}
            onPick={simulating ? pickOnMap : undefined}
          />
          {!smallScreen && simBanner}
          {shownCard.shown && (
            <AssetCard
              entry={shownCard.shown}
              leaving={shownCard.leaving}
              nominations={data.nominations}
              outages={outagesOn(shownCard.shown, outages.inForce)}
              simAsset={simParams ? (simParams.assets.find((a) => a.id === shownCard.shown?.id) ?? null) : simLoad?.status === 'error' ? null : undefined}
              onSimulate={simulateAsset}
              onClose={closeCard}
            />
          )}
          <MapSummaryText summary={summary} />
          {/* On a phone the button stays 8 px above the sheet. At full height the sheet hides the map, and the button too,
              so the keyboard cannot reach a control nobody can see. */}
          <div
            className="map-tools"
            style={!smallScreen ? undefined : insetBottom === null ? {visibility: 'hidden'} : {bottom: insetBottom + 8}}
          >
            <MapTable summary={summary} />
          </div>
        </section>
        {/* One section at a time (the WAI-ARIA tabs pattern: SectionTabs.tsx). */}
        <section
          ref={sideRef}
          className={`side sheet-${sheet}${dragPx !== null ? ' dragging' : ''}`}
          aria-label="Sections"
          style={!smallScreen ? undefined : dragPx !== null ? {height: dragPx} : sheet === 'peek' ? {height: peekPx} : undefined}
        >
          {smallScreen && (
            <button type="button" className="sheet-handle" aria-label={SHEET_LABELS[sheet]} {...handleProps}>
              <span aria-hidden="true" />
            </button>
          )}
          <SectionTabs sections={sections} active={section} onSelect={openSection} highlight={tourPoints.tabs} />
          {sections.map((id) => (
            <div
              key={id}
              className="tabpanel"
              role="tabpanel"
              id={panelId(id)}
              aria-labelledby={tabId(id)}
              tabIndex={0}
              hidden={id !== section}
            >
              {id === section && sectionContent(id)}
            </div>
          ))}
        </section>
      </main>
      {tourStep !== null && <Tour steps={tourSteps} step={tourStep} onStep={showTourStep} onClose={closeTour} />}
    </div>
  );
}
