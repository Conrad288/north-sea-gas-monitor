// The whole app: load the data once, then show the globe with its headline and credits, or say what went wrong.
import {useEffect, useState} from 'react';
import {DataLoadError, loadSiteData, type FileProblem, type SiteData} from './data/load';
import {GlobeMap} from './map/GlobeMap';
import {Headline} from './ui/Headline';
import {Attribution} from './ui/Attribution';
import {ErrorPanel} from './ui/ErrorPanel';

/** The app is in exactly one of these three states. */
type AppState =
  | {status: 'loading'}
  | {status: 'error'; files: FileProblem[]}
  | {status: 'ready'; data: SiteData};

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

  const {data} = state;
  return (
    <>
      <GlobeMap
        data={data}
        onRenderError={(message) => setState({status: 'error', files: [{file: 'map (WebGL)', problems: [message]}]})}
      />
      <Headline flows={data.flows} meta={data.meta} />
      <Attribution meta={data.meta} />
    </>
  );
}
