// The whole app: load the data once, then show the map with its headline, legend, panels and credits, or say
// what went wrong. Around them: the Simple/Trader toggle, the guided tour, the glossary, and the map's summary and
// table for screen readers and keyboard users.
import {useEffect, useMemo, useRef, useState} from 'react';
import {DataLoadError, loadSimulatorParams, loadSiteData, type FileProblem, type SiteData} from './data/load';
import {GlobeMap, type Focus} from './map/GlobeMap';
import type {FocusTarget} from './map/camera';
import {FLY_TO} from './map/style';
import {prepareMapData} from './map/layers';
import {buildRings, dismissedList, inForceList, upcomingPlanned} from './map/outages';
import {Headline} from './ui/Headline';
import {Legend} from './ui/Legend';
import {Credits} from './ui/Credits';
import {Glossary} from './ui/Glossary';
import {MapSummaryText, MapTable} from './ui/MapTable';
import {mapSummary} from './ui/mapSummary';
import {ErrorPanel} from './ui/ErrorPanel';
import {EventStudyPanel, Freshness, NorwayPanel, OutagesPanel, PricePanel, StoragePanel} from './ui/panels/Panels';
import {REDUCED_MOTION, SMALL_SCREEN, useHash, useMediaQuery, useNow} from './ui/hooks';
import {MethodsPage} from './ui/Methods';
import {METHODS_HASH} from './ui/methodsHash';
import {useViewMode} from './ui/viewMode';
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

/** The app is in exactly one of these three states. */
type AppState =
  | {status: 'loading'}
  | {status: 'error'; files: FileProblem[]}
  | {status: 'ready'; data: SiteData};

/**
 * Pixels the panel column covers on the right of a wide screen: its width plus its margin (styles.css, .panels:
 * width 320px, right 16px) plus a little air. Camera targets are centred in the rest.
 */
const PANEL_INSET = 344;

export default function App() {
  const [state, setState] = useState<AppState>({status: 'loading'});
  // #methods: the event study's methods page instead of the map (the map is set up again on the way back).
  const hash = useHash();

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

  if (state.status === 'loading') return <p className="loading">Loading the network…</p>;
  if (state.status === 'error') return <ErrorPanel files={state.files} />;
  if (hash === METHODS_HASH && state.data.event_study) {
    return <MethodsPage study={state.data.event_study} meta={state.data.meta} />;
  }
  return (
    <Site
      data={state.data}
      hash={hash}
      onRenderError={(message) => setState({status: 'error', files: [{file: 'map (WebGL)', problems: [message]}]})}
    />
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

  // The simulator (Phase 4): open while the hash is "#sim..."; its inputs file is fetched the first time it opens.
  const simulating = isSimHash(hash);
  const [simLoad, setSimLoad] = useState<SimLoad | null>(null);
  useEffect(() => {
    if (!simulating || simLoad) return;
    setSimLoad({status: 'loading'});
    loadSimulatorParams()
      .then((params) => setSimLoad({status: 'ready', params}))
      .catch((error: unknown) => setSimLoad({status: 'error', message: error instanceof Error ? error.message : String(error)}));
  }, [simulating, simLoad]);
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
  const simOverlay = useMemo(
    () => (sim.result && simParams ? simLayers(simRoles(sim.result, simParams), mapData) : undefined),
    [sim.result, simParams, mapData],
  );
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
    writeHash('sim', 'push');
  };
  const backToLive = () => {
    setPickProblem(null);
    writeHash('', 'push');
  };
  // Back from the simulator: focus returns to the button that opened it.
  const wasSimulating = useRef(simulating);
  useEffect(() => {
    if (wasSimulating.current && !simulating) document.querySelector<HTMLButtonElement>('.simulate-button')?.focus();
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

  /** Move the camera (and, on a phone, scroll up to the map). */
  const moveCamera = (target: FocusTarget) => {
    setFocus((previous) => ({target, seq: (previous?.seq ?? 0) + 1}));
    if (smallScreen) document.querySelector('.map-area')?.scrollIntoView({behavior: reducedMotion ? 'auto' : 'smooth'});
  };

  /** A click in the outage list: fly the map to that asset. */
  const flyTo = (topologyId: string) => {
    const position = mapData.anchors.get(topologyId);
    if (position) moveCamera({kind: 'position', position});
  };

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

  return (
    <div className={`site mode-${mode}`}>
      <a className="skip-link" href="#panels">
        Skip to the data panels
      </a>
      {/* Top right: the view and the tour. */}
      <div className="toolbar">
        <ViewToggle mode={mode} onChange={setMode} />
        <button type="button" ref={tourButton} className="toolbar-button" onClick={() => showTourStep(0)}>
          {TOUR_TEXT.buttons.start}
        </button>
      </div>
      {/* Top left: what the map shows today, then how to read it. */}
      <header className="overlay-left">
        <Headline nominations={data.nominations} flows={data.flows} mode={mode} />
        <Legend simulating={simulating} />
      </header>
      <main>
        <section className="map-area" aria-label="Map" aria-describedby="map-summary">
          <GlobeMap
            mapData={mapData}
            rings={simulating ? [] : outages.rings}
            particles={!smallScreen}
            reducedMotion={reducedMotion}
            insetRight={smallScreen ? 0 : PANEL_INSET}
            focus={focus}
            onRenderError={onRenderError}
            simOverlay={simulating ? simOverlay : undefined}
            onPick={simulating ? pickOnMap : undefined}
          />
          {simulating && (
            <p className="sim-banner">
              <strong>Simulation</strong>
              {sim.result ? `: ${sim.result.resolved.asset.name} ${sim.result.resolved.mode === 'cut' ? 'offline' : 'run harder'}` : ''}. Not live data.
            </p>
          )}
          <MapSummaryText summary={summary} />
          <div className="map-tools">
            <MapTable summary={summary} />
          </div>
        </section>
        <section className="panels" id="panels" aria-label="Data panels" tabIndex={-1}>
          {/* While simulating, the simulator replaces the outage panel and comes first. */}
          {simulating && (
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
          )}
          <NorwayPanel nominations={data.nominations} flows={data.flows} meta={data.meta} mode={mode} />
          {!simulating && (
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
          )}
          <StoragePanel storage={data.storage} meta={data.meta} mode={mode} />
          {data.prices && <PricePanel prices={data.prices} mode={mode} />}
          {data.event_study && <EventStudyPanel study={data.event_study} meta={data.meta} prices={data.prices} mode={mode} />}
          <Freshness meta={data.meta} />
        </section>
      </main>
      <footer className="corner">
        <Glossary />
        <Credits meta={data.meta} />
      </footer>
      {tourStep !== null && <Tour steps={tourSteps} step={tourStep} onStep={showTourStep} onClose={closeTour} />}
    </div>
  );
}
