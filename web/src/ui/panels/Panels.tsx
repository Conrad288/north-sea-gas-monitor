// The three panels beside the map: Norway exports, EU storage, outages. Each shows its source and as-of time
// (meta.json). On a phone they stack under the map; each can be collapsed to its one-line summary.
import type {ReactNode} from 'react';
import type {FlowsFile, MetaFile, Outage, StorageFile} from '../../types/contracts';
import {formatMcmd, formatPct, formatTwh, formatUtc, formatUtcMs} from '../../format';
import {Sparkline, StorageChart} from '../charts/Charts';
import {lastTwelveMonths, storageSentence} from './storage';
import {ageHours, isStale, UPCOMING_DAYS} from '../../map/outages';

interface PanelProps {
  title: string;
  /** The one figure shown even when the panel is collapsed. */
  summary: ReactNode;
  /** Source and as-of: outside the collapsible part, so a credit is shown whenever the data is. */
  source: ReactNode;
  children: ReactNode;
}

function Panel({title, summary, source, children}: PanelProps) {
  return (
    <section className="panel">
      {/* <details>/<summary>: the browser's own collapsible box; click the title line to fold it. */}
      <details open>
        <summary>
          <h2>{title}</h2>
          <span className="panel-summary">{summary}</span>
        </summary>
        <div className="panel-body">{children}</div>
      </details>
      <p className="panel-source">{source}</p>
    </section>
  );
}

const AsOf = ({timestamp}: {timestamp: string | undefined}) =>
  timestamp ? (
    <>
      {' '}· as of <span className="num">{formatUtc(timestamp)}</span>
    </>
  ) : null;

// ------------------------------------------------------------------------------------------------------------

export function NorwayPanel({flows, meta}: {flows: FlowsFile; meta: MetaFile}) {
  const included = flows.points.filter((p) => p.in_norway_total).length;
  return (
    <Panel
      title="Norway exports"
      summary={<span className="num">{formatMcmd(flows.norway_total_mcmd)} mcm/d</span>}
      source={<>Source: ENTSOG<AsOf timestamp={meta.datasets.flows?.as_of} /></>}
    >
      <p className="panel-detail">
        Gas day <span className="num">{flows.latest_gas_day}</span> · sum of {included} landing points
      </p>
      <Sparkline days={flows.history.map((d) => d.gas_day)} values={flows.history.map((d) => d.norway_total_mcmd)} />
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------------------------

export function StoragePanel({storage, meta}: {storage: StorageFile; meta: MetaFile}) {
  const year = lastTwelveMonths(storage.series);
  const latest = year.at(-1)!;
  const entry = meta.datasets.storage;
  return (
    <Panel
      title="EU gas storage"
      summary={<span className="num">{formatPct(latest.eu_pct)} full</span>}
      // GIE's terms: this credit wherever AGSI+ data appears. The text comes from meta.json (checked in load.ts).
      source={<>{entry?.credit}<AsOf timestamp={entry?.as_of} /></>}
    >
      <p className="panel-lead">{storageSentence(latest)}</p>
      <p className="panel-detail">
        <span className="num">{formatTwh(latest.eu_twh)}</span> · gas day <span className="num">{latest.date}</span>
        {latest.status === 'E' && <span className="provisional"> · provisional</span>}
      </p>
      <StorageChart points={year} />
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------------------------

/** A small ring in the outage's tint, the same key as on the map. */
const RingKey = ({outage}: {outage: Outage}) => (
  <svg className={`ring-key ${outage.status === 'Dismissed' ? 'dismissed' : outage.type}`} viewBox="0 0 12 12" aria-hidden="true">
    <circle cx="6" cy="6" r="4.5" />
  </svg>
);

interface OutageRowProps {
  outage: Outage;
  name: string;
  when: string;
  onSelect: () => void;
}

/** One outage: a button, because clicking it flies the map to the asset. */
function OutageRow({outage, name, when, onSelect}: OutageRowProps) {
  return (
    <li>
      <button type="button" className={`outage-row ${outage.status === 'Dismissed' ? 'dismissed' : ''}`} onClick={onSelect} title={`Show ${name} on the map`}>
        <RingKey outage={outage} />
        <span className="outage-name">
          {name}
          <span className="outage-type">{outage.status === 'Dismissed' ? 'Dismissed' : outage.type === 'unplanned' ? 'Unplanned' : 'Planned'}</span>
        </span>
        <span className="num outage-volume">{formatMcmd(outage.volume_mcmd)}</span>
        <span className="num outage-when">{when}</span>
      </button>
    </li>
  );
}

interface OutagesPanelProps {
  asOf: string;
  meta: MetaFile;
  now: number;
  inForce: Outage[];
  upcoming: Outage[];
  dismissed: Outage[];
  showDismissed: boolean;
  onShowDismissed: (show: boolean) => void;
  /** Feature names by topology_id. */
  names: Map<string, string>;
  /** topology_ids that have no place on the map (should be none). */
  unplaced: string[];
  onSelect: (topologyId: string) => void;
}

export function OutagesPanel(props: OutagesPanelProps) {
  const {asOf, meta, now, inForce, upcoming, dismissed, showDismissed, onShowDismissed, names, unplaced, onSelect} = props;
  const total = inForce.reduce((sum, o) => sum + o.volume_mcmd, 0);
  const nameOf = (o: Outage) => names.get(o.topology_id) ?? o.asset_name;
  const row = (o: Outage, when: string) => (
    <OutageRow key={o.id} outage={o} name={nameOf(o)} when={when} onSelect={() => onSelect(o.topology_id)} />
  );
  const nowTime = formatUtcMs(now).slice(11);
  return (
    <Panel
      title="Outages"
      summary={
        <>
          <span className="num">{inForce.length}</span> in force · <span className="num">{formatMcmd(total)}</span> mcm/d
        </>
      }
      source={<>Source: Gassco UMM / ACER REMIT<AsOf timestamp={meta.datasets.outages?.as_of ?? asOf} /></>}
    >
      {isStale(asOf, now) && (
        <p className="panel-warning">
          Newest message is {ageHours(asOf, now)} h old (published {formatUtc(asOf)}): the feed may be behind.
        </p>
      )}
      <h3>
        {/* "Now" is the reader's own clock: say so, next to the time it read. */}
        In force now <span className="num" title="Your computer's clock">{nowTime} (your clock)</span>
        <span className="column-head">mcm/d · until</span>
      </h3>
      {inForce.length ? (
        <ul className="outage-list">{inForce.map((o) => row(o, o.end.slice(0, 10)))}</ul>
      ) : (
        <p className="panel-empty">None in force.</p>
      )}
      <h3>
        Planned, starting in the next {UPCOMING_DAYS} days
        <span className="column-head">mcm/d · from</span>
      </h3>
      {upcoming.length ? (
        <ul className="outage-list">{upcoming.map((o) => row(o, formatUtc(o.start).slice(5, 16)))}</ul>
      ) : (
        <p className="panel-empty">None.</p>
      )}
      <label className="toggle">
        <input type="checkbox" checked={showDismissed} onChange={(e) => onShowDismissed(e.target.checked)} />
        <span>
          Show dismissed (<span className="num">{dismissed.length}</span>)
        </span>
      </label>
      {showDismissed && dismissed.length > 0 && (
        <ul className="outage-list">{dismissed.map((o) => row(o, o.end.slice(0, 10)))}</ul>
      )}
      {unplaced.length > 0 && <p className="panel-warning">Not on the map (no place for): {unplaced.join(', ')}</p>}
    </Panel>
  );
}

/** When the scheduled pipeline last ran (meta.json checked_at), even if no source had new data. */
export const Freshness = ({meta}: {meta: MetaFile}) =>
  meta.checked_at ? (
    <p className="freshness">
      Pipeline checked <span className="num">{formatUtc(meta.checked_at)}</span>
    </p>
  ) : null;
