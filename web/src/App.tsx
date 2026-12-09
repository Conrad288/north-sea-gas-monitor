// The whole app: load the data once, then show the map with its headline, legend, panels and credits, or say
// what went wrong.
import {useEffect, useMemo, useState} from 'react';
import {DataLoadError, loadSiteData, type FileProblem, type SiteData} from './data/load';
import {GlobeMap, type Focus} from './map/GlobeMap';
import {prepareMapData} from './map/layers';
import {buildRings, dismissedList, inForceList, upcomingPlanned} from './map/outages';
import {Headline} from './ui/Headline';
import {Legend} from './ui/Legend';
import {Credits} from './ui/Credits';
import {ErrorPanel} from './ui/ErrorPanel';
import {Freshness, NorwayPanel, OutagesPanel, PricePanel, StoragePanel} from './ui/panels/Panels';
import {REDUCED_MOTION, SMALL_SCREEN, useMediaQuery, useNow} from './ui/hooks';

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
  return (
    <Site
      data={state.data}
      onRenderError={(message) => setState({status: 'error', files: [{file: 'map (WebGL)', problems: [message]}]})}
    />
  );
}

/** The loaded site. A component of its own, because hooks (useState...) cannot be called after App's early returns. */
function Site({data, onRenderError}: {data: SiteData; onRenderError: (message: string) => void}) {
  const smallScreen = useMediaQuery(SMALL_SCREEN);
  const reducedMotion = useMediaQuery(REDUCED_MOTION);
  // The browser clock, refreshed every minute: decides which outages are "in force now".
  const now = useNow();
  const [showDismissed, setShowDismissed] = useState(false);
  const [focus, setFocus] = useState<Focus | null>(null);

  // Sorting the network, tracing the coastline, anchors and particle trips: once per data load.
  const mapData = useMemo(() => prepareMapData(data), [data]);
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

  /** A click in the outage list: fly the map to that asset (and, on a phone, scroll up to the map). */
  const flyTo = (topologyId: string) => {
    const position = mapData.anchors.get(topologyId);
    if (!position) return;
    setFocus((previous) => ({position, seq: (previous?.seq ?? 0) + 1}));
    if (smallScreen) document.querySelector('.map-area')?.scrollIntoView({behavior: reducedMotion ? 'auto' : 'smooth'});
  };

  return (
    <div className="site">
      <div className="map-area">
        <GlobeMap
          mapData={mapData}
          rings={outages.rings}
          particles={!smallScreen}
          reducedMotion={reducedMotion}
          insetRight={smallScreen ? 0 : PANEL_INSET}
          focus={focus}
          onRenderError={onRenderError}
        />
      </div>
      {/* Top left: what the map shows today, then how to read it. */}
      <div className="overlay-left">
        <Headline nominations={data.nominations} flows={data.flows} />
        <Legend />
      </div>
      <aside className="panels" aria-label="Data panels">
        <NorwayPanel nominations={data.nominations} flows={data.flows} meta={data.meta} />
        <OutagesPanel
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
        />
        <StoragePanel storage={data.storage} meta={data.meta} />
        {data.prices && <PricePanel prices={data.prices} />}
        <Freshness meta={data.meta} />
      </aside>
      <div className="corner">
        <Credits meta={data.meta} />
      </div>
    </div>
  );
}
