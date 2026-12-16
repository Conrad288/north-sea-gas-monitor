// "How the simulator works" on the methods page: generated from simulator_params.json (its assumptions, capacities
// and presets), loaded on demand like the simulator itself, so the page and the panel cannot disagree.
import {useEffect, useState} from 'react';
import type {MetaFile} from '../../types/contracts';
import {loadSimulatorParams} from '../../data/load';
import {snapshotNominations} from '../../sim/network';
import {PRESETS} from '../../sim/scenario';
import {simulate} from '../../sim/simulate';
import {formatDay} from '../../format';
import {AssumptionList} from './AssumptionList';
import type {SimLoad} from './SimulatorPanel';

const REPO = 'https://github.com/Conrad288/north-sea-gas-monitor';

export function SimulatorMethods({meta}: {meta: MetaFile}) {
  const [load, setLoad] = useState<SimLoad>({status: 'loading'});
  useEffect(() => {
    let cancelled = false;
    loadSimulatorParams()
      .then((params) => !cancelled && setLoad({status: 'ready', params}))
      .catch((error: unknown) => !cancelled && setLoad({status: 'error', message: String(error instanceof Error ? error.message : error)}));
    return () => {
      cancelled = true;
    };
  }, []);
  const entry = meta.datasets.simulator_params;
  if (!entry) return null;

  return (
    <section aria-labelledby="simulator-methods">
      <h2 id="simulator-methods">How the simulator works</h2>
      <p>
        &quot;Simulate an outage&quot; on the map takes an asset offline (or runs a field or plant harder) and follows the gas in
        three steps, each from published numbers: which landing points would receive less (and how much could go round),
        what that would do to EU storage over the coming year, and what the event study above saw in past outages of that
        size. It is a transparent calculation, not a forecast: nothing in it responds to prices, and every result names
        the assumption behind it.
      </p>
      {load.status === 'loading' && <p>Loading the simulator&apos;s inputs…</p>}
      {load.status === 'error' && <p className="panel-warning">The simulator&apos;s inputs could not load: {load.message}</p>}
      {load.status === 'ready' && <SimulatorFacts params={load.params} />}
      <p className="methods-credit">{entry.credit}</p>
      <p>
        Code: <a href={`${REPO}/tree/main/web/src/sim`} target="_blank" rel="noreferrer">web/src/sim/</a> (the model, with its tests) and{' '}
        <a href={`${REPO}/blob/main/pipeline/analysis/simulator_params.py`} target="_blank" rel="noreferrer">pipeline/analysis/simulator_params.py</a>{' '}
        (its inputs); capacities with their sources in{' '}
        <a href={entry.source_url} target="_blank" rel="noreferrer">pipeline/config/capacities.csv</a>.
      </p>
    </section>
  );
}

function SimulatorFacts({params}: {params: Extract<SimLoad, {status: 'ready'}>['params']}) {
  const known = params.capacities.filter((c) => c.capacity_mcmd !== null).length;
  const modelled = params.assets.filter((a) => a.modelled).length;
  const notModelled = params.assets.filter((a) => !a.modelled);
  const noms = snapshotNominations(params);
  const today = params.nominations.gas_day;
  return (
    <>
      <p>
        <strong>Inputs.</strong> <span className="num">{known}</span> of <span className="num">{params.capacities.length}</span> capacities
        have a source (Gassco&apos;s capacity table or an outage message); the rest are unknown and treated as no limit, and
        anything that needs one is &quot;not modelled&quot;. <span className="num">{modelled}</span> assets can be simulated;{' '}
        <span className="num">{notModelled.length}</span> cannot ({notModelled.map((a) => a.name).join(', ')}). Landing-point flows
        are Gassco&apos;s nominations for gas day <span className="num">{params.nominations.gas_day}</span> (the panel uses the newest
        ones). The storage path starts from GIE AGSI+ on <span className="num">{params.baseline.start_day}</span>.
      </p>
      <h3>Assumptions</h3>
      <AssumptionList assumptions={params.assumptions} />
      <h3>Presets</h3>
      <div className="table-scroll">
        <table className="methods-table">
          <caption>The presets, with today&apos;s nominations ({formatDay(today)} snapshot)</caption>
          <thead>
            <tr>
              <th scope="col">Preset</th>
              <th scope="col">Size, mcm/d</th>
              <th scope="col">Capacity source</th>
              <th scope="col">Inside the event study&apos;s data?</th>
            </tr>
          </thead>
          <tbody>
            {PRESETS.map((preset) => {
              const asset = params.assets.find((a) => a.id === preset.scenario.assetId);
              if (!asset?.modelled) return null;
              const result = simulate(params, noms, preset.scenario, today);
              const outside = result.flags.filter((f) => f.level === 'extrapolation');
              return (
                <tr key={preset.id}>
                  <th scope="row">{preset.label}</th>
                  <td className="num">{result.resolved.volume.toFixed(1)}</td>
                  <td>{asset.capacity_text ?? 'not published'}</td>
                  <td>
                    {preset.scenario.mode === 'uprate'
                      ? 'No price range (outages only)'
                      : outside.length
                        ? `No: no price range (${outside.map((f) => (f.id === 'volume-extrapolation' ? 'size' : 'duration')).join(', ')} outside the data)`
                        : 'Yes'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
