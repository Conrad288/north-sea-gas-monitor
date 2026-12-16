// "Simulate an outage": the Simulate section's panel (#simulate, #sim=...). Pick an asset (here or on the map) or a
// preset; set the size, duration and start; read what would happen to the landing points, to EU storage and, from the
// event study, the price range. With a scenario the result's sentence and storage chart come first, right under the
// asset, so they fit on one screen with the inputs below them (Phase 4.5, docs/design.md "Navigation"). Every number comes from src/sim/ (pure, tested)
// and every assumption is listed under it. Words: "would", never "will"; no number without its band or "up to";
// outside the data there is no price range at all, only the outage at the sample's end and the closest real outages.
import {useEffect, useId, useRef, useState, type ReactNode} from 'react';
import type {MetaFile, SimulatorParamsFile} from '../../types/contracts';
import {LIMITS, PRESETS, defaultScenario, encodeScenario, type Preset, type Scenario} from '../../sim/scenario';
import type {Flag, SimResult} from '../../sim/simulate';
import type {PriceResult} from '../../sim/price';
import {formatDay, formatSigned} from '../../format';
import {AsOf, Panel} from '../panels/Panels';
import {band} from '../panels/eventStudy';
import {METHODS_HASH} from '../methodsHash';
import type {ViewMode} from '../viewMode';
import {AssetPicker, KIND_LABELS} from './AssetPicker';
import {SimStorageChart} from './SimStorageChart';
import {AssumptionList} from './AssumptionList';

export type SimLoad = {status: 'loading'} | {status: 'error'; message: string} | {status: 'ready'; params: SimulatorParamsFile};

interface SimulatorPanelProps {
  load: SimLoad;
  scenario: Scenario | null;
  result: SimResult | null;
  /** Why the scenario could not be run (ScenarioError), or why a picked asset is not in the simulator. */
  problem: string | null;
  /** The gas day of today's nominations: the default start. */
  today: string;
  /** Exits whose nomination is not in today's nominations.json (the simulator's snapshot is used). */
  fromSnapshot: string[];
  onChange: (scenario: Scenario) => void;
  onBack: () => void;
  meta: MetaFile;
  mode: ViewMode;
  /**
   * Opened by the "Simulate an outage" button: move focus to the panel's first line. Opened from the tabs, a key or
   * a link, focus stays where it is (on the tab, so the arrow keys keep working).
   */
  openedHere?: boolean;
}

const one = (value: number): string => (Math.round(value * 10) / 10).toFixed(1);
const FLAG_WORDS: Record<Flag['level'], string> = {extrapolation: 'Outside the data', warning: 'Check', info: 'Note'};

/** The preset this scenario is, if any (for aria-pressed and its note). */
export const activePreset = (scenario: Scenario | null): Preset | undefined =>
  scenario ? PRESETS.find((p) => encodeScenario(p.scenario) === encodeScenario(scenario)) : undefined;

export function SimulatorPanel(props: SimulatorPanelProps) {
  const {load, scenario, result, problem, onChange, onBack, meta, mode} = props;
  const trader = mode === 'trader';
  const entry = meta.datasets.simulator_params;
  const intro = useRef<HTMLParagraphElement>(null);
  const [picking, setPicking] = useState(scenario === null);
  // Opened by the button: focus moves to the panel's first line, so a keyboard or screen-reader user lands in it.
  useEffect(() => {
    if (props.openedHere) intro.current?.focus();
  }, []);
  // A new asset (from a preset, the list, the map or the URL) closes the list; no asset opens it.
  const assetId = scenario?.assetId ?? null;
  useEffect(() => setPicking(assetId === null), [assetId]);

  const asset = load.status === 'ready' && scenario ? load.params.assets.find((a) => a.id === scenario.assetId) : undefined;
  const preset = activePreset(scenario);
  const pick = (id: string) => {
    setPicking(false);
    onChange(defaultScenario(id));
  };
  // The presets move below the result once there is one (a new place in the page), so focus follows the pressed one.
  const presetFocus = useRef(false);
  useEffect(() => {
    if (!presetFocus.current) return;
    presetFocus.current = false;
    document.querySelector<HTMLButtonElement>('.sim-preset[aria-pressed="true"]')?.focus();
  });
  const presets = (
    <>
      <h3 className="sim-h">Presets</h3>
      <ul className="sim-presets">
        {PRESETS.map((p) => (
          <li key={p.id}>
            <button type="button" className="sim-preset" aria-pressed={p === preset} onClick={() => { presetFocus.current = true; setPicking(false); onChange(p.scenario); }}>
              {p.label}
            </button>
          </li>
        ))}
      </ul>
    </>
  );

  return (
    <Panel
      title="Simulate an outage"
      summary={asset ? <>{asset.name}</> : <>choose an asset</>}
      source={<>{entry?.credit ?? 'Gassco · GIE AGSI+ · the event study on this site'}<AsOf timestamp={entry?.as_of} /></>}
    >
      <div className="sim-top">
        <p className="sim-intro" tabIndex={-1} ref={intro}>
          Simulation: what would follow from the inputs below. Not live data and not a forecast.
        </p>
        <button type="button" className="sim-back" onClick={onBack}>
          ← Back to live
        </button>
      </div>
      {load.status === 'loading' && <p className="panel-empty">Loading the simulator…</p>}
      {load.status === 'error' && <p className="panel-warning" role="alert">The simulator could not load: {load.message}</p>}
      {load.status === 'ready' && (
        <>
          {!(scenario && asset && result) && presets}
          <h3 className="sim-h">Asset</h3>
          {asset && !picking ? (
            <p className="sim-chosen">
              <span>
                <strong>{asset.name}</strong> <span className="sim-kind">{KIND_LABELS[asset.kind].replace(/s$/, '').toLowerCase()}</span>
              </span>
              <button type="button" className="link-button" onClick={() => setPicking(true)}>Change</button>
            </p>
          ) : (
            <AssetPicker assets={load.params.assets} selected={scenario?.assetId ?? null} onPick={pick} />
          )}
          {problem && <p className="panel-warning" role="status">{problem}</p>}
          {scenario && asset && result && (
            <>
              <ResultLead result={result} trader={trader} />
              <h3 className="sim-h">Inputs</h3>
              <Controls scenario={scenario} result={result} params={load.params} today={props.today} onChange={onChange} trader={trader} />
              {preset?.note && <p className="panel-detail sim-preset-note">{preset.note}</p>}
              {presets}
              <Results result={result} params={load.params} trader={trader} fromSnapshot={props.fromSnapshot} />
            </>
          )}
          <h3 className="sim-h">Assumptions</h3>
          <AssumptionList assumptions={load.params.assumptions} compact />
          <p className="panel-detail methods-link">
            <a href={`./${METHODS_HASH}`}>How the simulator works</a>, with every assumption in full.
          </p>
        </>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------------------------
// Inputs
// ------------------------------------------------------------------------------------------------------------

/** A number box that lets the reader clear it and type: the scenario changes only on a valid number. */
function NumberField(props: {label: string; value: number; min: number; max: number; step: number; unit: string; note?: ReactNode;
  onCommit: (value: number) => void}) {
  const {label, value, min, max, step, unit, note, onCommit} = props;
  const id = useId();
  const noteId = useId();
  const [draft, setDraft] = useState(String(value));
  useEffect(() => setDraft(String(value)), [value]);
  return (
    <div className="sim-field">
      <label htmlFor={id}>{label}</label>
      <span className="sim-input">
        <input
          id={id}
          type="number"
          inputMode="decimal"
          min={min}
          max={max}
          step={step}
          value={draft}
          aria-describedby={note ? noteId : undefined}
          onChange={(event) => {
            setDraft(event.target.value);
            const number = event.target.valueAsNumber;
            if (Number.isFinite(number) && number >= min && number <= max) onCommit(number);
          }}
          onBlur={() => setDraft(String(value))}
        />
        <span className="sim-unit">{unit}</span>
      </span>
      {note && <p id={noteId} className="slider-note">{note}</p>}
    </div>
  );
}

function Controls({scenario, result, params, today, onChange, trader}: {scenario: Scenario; result: SimResult; params: SimulatorParamsFile;
  today: string; onChange: (s: Scenario) => void; trader: boolean}) {
  const {asset, volume} = result.resolved;
  const ids = {lng: useId(), lag: useId(), start: useId(), base: useId(), mode: useId()};
  const set = (change: Partial<Scenario>) => onChange({...scenario, ...change});
  const days = params.baseline.variants[0]!.days;
  const first = days[0]!.date;
  const last = days[days.length - 1]!.date;
  const cut = scenario.mode === 'cut';
  const volumeNote = cut
    ? asset.kind === 'landing_point'
      ? <>Default: today&apos;s nomination at {asset.name}.</>
      : <>Default: {trader && asset.capacity_text ? asset.capacity_text : `its capacity, ${asset.capacity_mcmd} mcm/d (Gassco)`}
          {result.physical.conflicts.some((c) => c.id === asset.id) ? '; raised to today\'s nominations (see Check below)' : ''}.</>
    : <>Extra gas per day. Default 10 mcm/d.</>;
  return (
    <div className="calculator sim-controls">
      {asset.can_uprate && (
        <fieldset className="sim-mode">
          <legend>What happens</legend>
          <label><input type="radio" name={ids.mode} value="cut" checked={cut} onChange={() => set({mode: 'cut', volume: null})} /> Offline</label>
          <label><input type="radio" name={ids.mode} value="uprate" checked={!cut} onChange={() => set({mode: 'uprate', volume: null})} /> Run harder</label>
        </fieldset>
      )}
      <NumberField
        label={cut ? 'Gas lost' : 'Extra gas'}
        value={Math.round(volume * 10) / 10}
        min={LIMITS.volume.min}
        max={LIMITS.volume.max}
        step={0.1}
        unit="mcm/d"
        note={<>{volumeNote}{scenario.volume !== null && <> <button type="button" className="link-button" onClick={() => set({volume: null})}>Use the default</button></>}</>}
        onCommit={(v) => set({volume: v})}
      />
      <NumberField label="For" value={scenario.durationDays} min={LIMITS.duration.min} max={LIMITS.duration.max} step={0.5} unit="days"
        onCommit={(v) => set({durationDays: v})} />
      <div className="sim-field">
        <label htmlFor={ids.start}>Starting</label>
        <input
          id={ids.start}
          type="date"
          min={first}
          max={last}
          value={scenario.start ?? today}
          onChange={(event) => {
            const value = event.target.value;
            if (/^\d{4}-\d{2}-\d{2}$/.test(value)) set({start: value === today ? null : value});
          }}
        />
        {scenario.start !== null && (
          <button type="button" className="link-button sim-today" onClick={() => set({start: null})}>Today</button>
        )}
      </div>
      <details className="sim-settings" open={trader || scenario.lngCoverPct !== 0 || scenario.lagDays !== 0 || scenario.euOnly || scenario.baseline !== 'all'}>
        <summary>Settings</summary>
        <label className="slider" htmlFor={ids.lng}>
          <span>Extra LNG covers</span>
          <output className="num" htmlFor={ids.lng}>{scenario.lngCoverPct}%</output>
        </label>
        <input id={ids.lng} type="range" min={0} max={100} step={5} value={scenario.lngCoverPct}
          aria-valuetext={`${scenario.lngCoverPct}% of the lost gas`} onChange={(e) => set({lngCoverPct: Number(e.target.value)})} />
        <p className="slider-note">Share of the lost gas replaced by extra LNG cargoes. Default 0%: all of it comes out of storage.</p>
        <label className="slider" htmlFor={ids.lag}>
          <span>Transport lag</span>
          <output className="num" htmlFor={ids.lag}>{scenario.lagDays} {scenario.lagDays === 1 ? 'day' : 'days'}</output>
        </label>
        <input id={ids.lag} type="range" min={LIMITS.lag.min} max={LIMITS.lag.max} step={1} value={scenario.lagDays}
          aria-valuetext={`${scenario.lagDays} days`} onChange={(e) => set({lagDays: Number(e.target.value)})} />
        <p className="slider-note">
          Default 0: Gassco&apos;s nominations are what arrives at the landing points that gas day, so a cut shows there at once.
          The 3–7 days in the methods are how long the market takes to learn of an outage, not how long gas takes to travel.
        </p>
        <label className="toggle">
          <input type="checkbox" checked={scenario.euOnly} onChange={(e) => set({euOnly: e.target.checked})} />
          <span>EU landing points only</span>
        </label>
        <p className="slider-note">Leaves out Easington, St Fergus and SEGAL (UK). Some of their gas reaches the EU through the UK&apos;s interconnectors.</p>
        <label className="slider" htmlFor={ids.base}><span>Storage baseline</span></label>
        <select id={ids.base} className="sim-select" value={scenario.baseline} onChange={(e) => set({baseline: e.target.value === 'ex2022' ? 'ex2022' : 'all'})}>
          {params.baseline.variants.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}
        </select>
      </details>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------------------
// Results
// ------------------------------------------------------------------------------------------------------------

/** The result's first lines: the sentence and the storage chart (above the inputs, so they fit on one screen). */
function ResultLead({result, trader}: {result: SimResult; trader: boolean}) {
  return (
    <div className="sim-lead">
      <p className="panel-lead sim-sentence" role="status" aria-live="polite">
        {trader ? result.sentence.trader : result.sentence.simple}
      </p>
      <h3 className="sim-h">EU storage</h3>
      <SimStorageChart storage={result.storage} />
    </div>
  );
}

/**
 * The closest real outages by size (Phase 4.6): what the front-month actually did after each, from event_study.json's
 * events. Shown under the range, or in its place outside the data.
 */
function ClosestOutages({price, trader}: {price: PriceResult; trader: boolean}) {
  if (!price.closest.length) return null;
  return (
    <div className="sim-closest">
      <p className="move-caption">Closest real outages by size, {price.closest.length} of the event study&apos;s sample</p>
      <ul>
        {price.closest.map((c) => (
          <li key={c.event.event_id}>
            <span className="num">{trader ? c.event.day0 : formatDay(c.event.day0)}</span> · {c.name} ·{' '}
            <span className="num">{Math.round(c.event.first_volume_mcmd * 10) / 10} mcm/d</span>: {trader ? c.text.trader : c.text.simple}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Results({result, params, trader, fromSnapshot}: {result: SimResult; params: SimulatorParamsFile; trader: boolean; fromSnapshot: string[]}) {
  const {physical, storage, price} = result;
  const cut = physical.mode === 'cut';
  const changed = physical.exits.filter((x) => x.before > 0 || x.after > 0);
  const extrapolations = result.flags.filter((f) => f.level === 'extrapolation');
  const others = result.flags.filter((f) => f.level !== 'extrapolation');
  return (
    <div className="sim-results">
      <h3 className="sim-h">Landing points</h3>
      <table className="estimate-table sim-table">
        <caption>
          Landing points, mcm/d{fromSnapshot.length ? ` (${fromSnapshot.join(', ')}: the simulator's own snapshot)` : ''}
        </caption>
        <thead>
          <tr>
            <th scope="col">Landing point</th>
            <th scope="col">Today</th>
            {trader && <th scope="col">{cut ? 'Lost' : '—'}</th>}
            {trader && <th scope="col">{cut ? 'Rerouted ≤' : 'Extra ≤'}</th>}
            {!trader && <th scope="col">Change</th>}
            <th scope="col">After</th>
          </tr>
        </thead>
        <tbody>
          {changed.map((x) => {
            const delta = x.after - x.before;
            return (
              <tr key={x.id} className={Math.abs(delta) >= 0.05 ? 'sim-row-changed' : undefined}>
                <th scope="row">{x.name}{x.eu ? '' : ' (UK)'}</th>
                <td className="num">{one(x.before)}</td>
                {trader && <td className="num">{x.lost >= 0.05 ? `−${one(x.lost)}` : '·'}</td>}
                {trader && <td className="num">{x.added >= 0.05 ? `+${one(x.added)}` : '·'}</td>}
                {!trader && <td className="num">{Math.abs(delta) >= 0.05 ? formatSigned(delta, 1) : '·'}</td>}
                <td className="num">{one(x.after)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {physical.bottlenecks.length > 0 && (
        <p className="panel-detail">
          {cut ? 'What stops more going round: ' : 'Where the extra gas gets stuck: '}
          {physical.bottlenecks.map((b) => b.label).join('; ')}.
        </p>
      )}

      <h3 className="sim-h">EU storage on key dates</h3>
      <table className="estimate-table">
        <caption>% full{trader ? ' (range: each past gas year’s own profile)' : ''}</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">No shock</th>
            <th scope="col">With it</th>
            {trader && <th scope="col">Range</th>}
            <th scope="col">5-yr avg</th>
          </tr>
        </thead>
        <tbody>
          {storage.keyDates.map((k) => {
            // Two decimals when one would hide a small change; one when there is none (before the shock starts).
            const digits = Math.abs(k.deltaPp) < 0.1 && Math.abs(k.deltaPp) >= 0.005 ? 2 : 1;
            return (
            <tr key={k.date}>
              <th scope="row">{formatDay(k.date)}</th>
              <td className="num">{k.baselinePct.toFixed(digits)}</td>
              <td className="num">{k.shockPct.toFixed(digits)}</td>
              {trader && <td className="num">{one(k.shockLow)}–{one(k.shockHigh)}</td>}
              <td className="num">{k.avg5y === null ? '·' : one(k.avg5y)}</td>
            </tr>
            );
          })}
        </tbody>
      </table>
      <p className="panel-detail sim-arithmetic">
        <span className="visually-hidden">The arithmetic: </span>
        <span className="num">{storage.arithmetic}</span>
        {storage.effectStart !== result.resolved.start && <>, from {formatDay(storage.effectStart)}</>}.
      </p>

      <h3 className="sim-h">Price</h3>
      {price?.range ? (
        <div className="move sim-price">
          <p className="move-caption">The event study&apos;s range for an outage of this size: what happened before, not a forecast</p>
          <p className="sim-price-sentence">{trader ? price.sentence.trader : price.sentence.simple}</p>
          <p className="move-number">
            <span className="num">{band(price.range.low, price.range.high)}</span>
            <span className="move-band">95% band, front-month TTF, day of the news</span>
          </p>
          {trader && (
            <p className="move-eur">
              β·L + γ·L·G with L = <span className="num">{one(result.resolved.volume / params.price.lost_unit_mcmd)}</span> (×10 mcm/d),
              G = <span className="num">{formatSigned(price.gap.gap, 1)}</span> pts; β <span className="num">{params.price.beta.toFixed(3)}</span>,
              γ <span className="num">{params.price.gamma.toFixed(4)}</span>, HC3 covariance, t = <span className="num">{params.price.t_critical.toFixed(2)}</span>.
            </p>
          )}
          <ClosestOutages price={price} trader={trader} />
        </div>
      ) : price ? (
        <div className="move sim-price sim-price-outside">
          <p className="move-caption">No price range: the model has no outage like this to learn from</p>
          {price.outside.map((o) => (
            <p key={o.kind} className="sim-price-sentence">{trader ? o.text.trader : o.text.simple}</p>
          ))}
          <ClosestOutages price={price} trader={trader} />
        </div>
      ) : (
        <p className="panel-detail">No price range: the event study looked at outages only.</p>
      )}

      <h3 className="sim-h">Flags</h3>
      <ul className="sim-flags">
        {[...extrapolations, ...others].map((flag) => (
          <li key={flag.id} className={`sim-flag sim-flag-${flag.level}`}>
            <strong>{FLAG_WORDS[flag.level]}:</strong> {flag.text}
            {flag.assumption && <span className="sim-flag-id"> ({flag.assumption})</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}
