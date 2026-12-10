// The panels beside the map: Norway exports, outages, EU storage and the TTF price. Each shows its source and
// as-of time (meta.json). On a phone they stack under the map; each can be collapsed to its one-line summary.
// Simple view: each panel leads with one plain sentence (plain.ts) and drops the dense parts; Trader view: every
// number. Glossary terms (Term.tsx) are dotted-underlined where they appear.
import type {ReactNode} from 'react';
import type {FlowsFile, MetaFile, NominationsFile, Outage, PricesFile, StorageFile} from '../../types/contracts';
import {
  formatEur,
  formatMcmd,
  formatOsloTime,
  formatPct,
  formatShortUtc,
  formatSigned,
  formatTwh,
  formatUtc,
  formatUtcMs,
} from '../../format';
import {Sparkline, StorageChart} from '../charts/Charts';
import {lastTwelveMonths, storageSentence} from './storage';
import {dayChange, lastDays} from './prices';
import {ageHours, isCheckOverdue, UPCOMING_DAYS} from '../../map/outages';
import {Definition} from '../Definition';
import {Term} from '../Term';
import type {ViewMode} from '../viewMode';
import {norwayPlain, outagesPlain, pricePlain, storagePlain} from './plain';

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
    <section className="panel" aria-label={title}>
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
// Norway exports: today's nominations (Gassco) and the measured flow (ENTSOG)
// ------------------------------------------------------------------------------------------------------------

/** One row of the by-exit table: today's nomination and, for a landing point, its latest measured flow. */
export interface ExitRow {
  id: string;
  name: string;
  today: number;
  /** null: no measured value (SEGAL and "other" have no ENTSOG point; a point may have no value that day). */
  measured: number | null;
  /** nominations.json's note (e.g. St Fergus: Vesterled only, not comparable with ENTSOG), shown on the name. */
  note: string | null;
  /**
   * The measured value is not Norway-only: flows.json has a note on the point (Easington: can include non-Norwegian
   * gas; St Fergus: includes UK-sector gas; pipeline/config/points.yaml has the evidence). Marked in the table.
   */
  measuredNotNorwayOnly: boolean;
}

/** The line under the exit table that the footnote mark points to (Trader view). */
export const MEASURED_FOOTNOTE =
  "* Not Norway-only: ENTSOG measures the whole UK entry point. Easington can include non-Norwegian gas and St Fergus " +
  "includes UK-sector gas, so the measured figure can be above Gassco's. That gap is not an error.";

/** The table rows, in nominations.json's order (the six points, St Fergus, then SEGAL and other). */
export function exitRows(nominations: NominationsFile, flows: FlowsFile): ExitRow[] {
  const points = new Map(flows.points.map((p) => [p.landing_point_id, p]));
  return nominations.exits.map((exit) => {
    const point = exit.kind === 'landing_point' ? points.get(exit.id) : undefined;
    return {
      id: exit.id,
      name: exit.name,
      today: exit.nomination_mcmd,
      measured: point?.flow_mcmd ?? null,
      note: exit.note,
      measuredNotNorwayOnly: point?.note != null,
    };
  });
}

interface NorwayPanelProps {
  nominations: NominationsFile;
  flows: FlowsFile;
  meta: MetaFile;
  mode: ViewMode;
}

export function NorwayPanel({nominations, flows, meta, mode}: NorwayPanelProps) {
  const rows = exitRows(nominations, flows);
  const measuredDay = flows.latest_gas_day.slice(5);
  const landingCount = nominations.exits.filter((exit) => exit.kind === 'landing_point').length;
  const sparkline = (caption: string) => (
    <Sparkline
      days={flows.history.map((d) => d.gas_day)}
      values={flows.history.map((d) => d.norway_total_mcmd)}
      format={formatMcmd}
      unit="mcm/d"
      caption={caption}
      label="Norway exports measured by ENTSOG at the six landing points"
    />
  );
  return (
    <Panel
      title="Norway exports"
      summary={<><span className="num">{formatMcmd(nominations.ncs_total_mcmd)}</span> mcm/d today</>}
      source={
        <>
          Nominations: Gassco, updated <span className="num">{formatOsloTime(nominations.updated_at)}</span>
          {' · '}Measured: ENTSOG<AsOf timestamp={meta.datasets.flows?.as_of} />
        </>
      }
    >
      {mode === 'simple' ? (
        <>
          {/* The figure is in the title line (summary) already: the sentence says what it is, not the number again. */}
          <p className="panel-lead">{norwayPlain()}</p>
          <p className="panel-detail">
            It comes ashore at {landingCount} <Term id="landing-point">landing points</Term>, most of it through{' '}
            <Term id="gassled">Gassled</Term> pipelines.
          </p>
          {sparkline('What actually flowed, last 90 days, mcm/d')}
        </>
      ) : (
        <>
          <p className="panel-lead">
            Nominated for <Term id="gas-day">gas day</Term> <span className="num">{nominations.gas_day}</span>:{' '}
            <span className="num">{formatMcmd(nominations.ncs_total_mcmd)}</span> mcm/d, all exits.
          </p>
          <p className="panel-detail">
            <Term id="nomination-measured">Measured</Term>: <span className="num">{formatMcmd(flows.norway_total_mcmd)}</span>{' '}
            mcm/d on gas day <span className="num">{flows.latest_gas_day}</span> at the six landing points; the same six
            are nominated at <span className="num">{formatMcmd(nominations.norway_total_mcmd)}</span> today.
          </p>
          {sparkline('Measured (six points), last 90 gas days, mcm/d')}
          <ExitTable rows={rows} nominations={nominations} flows={flows} measuredDay={measuredDay} />
        </>
      )}
    </Panel>
  );
}

interface ExitTableProps {
  rows: ExitRow[];
  nominations: NominationsFile;
  flows: FlowsFile;
  measuredDay: string;
}

/** Trader view: today's nomination and the latest measured flow, exit by exit, with both totals. */
function ExitTable({rows, nominations, flows, measuredDay}: ExitTableProps) {
  const marked = (row: ExitRow) => row.measured !== null && row.measuredNotNorwayOnly;
  return (
    <>
      <table className="exit-table">
        <caption>By exit, mcm/d</caption>
        <thead>
          <tr>
            <th scope="col">Exit</th>
            <th scope="col">Today</th>
            <th scope="col">Measured {measuredDay}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <th scope="row">{row.note ? <Definition term={row.name}>{row.note}</Definition> : row.name}</th>
              <td className="num">{formatMcmd(row.today)}</td>
              <td className="num">
                {row.measured === null ? '–' : formatMcmd(row.measured)}
                <span className="footnote-mark" aria-hidden="true">{marked(row) ? '*' : ''}</span>
                {marked(row) && <span className="visually-hidden"> (not Norway-only, see the note under the table)</span>}
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row"><Term id="landing-point">Six landing points</Term></th>
            <td className="num">{formatMcmd(nominations.norway_total_mcmd)}</td>
            <td className="num">
              {formatMcmd(flows.norway_total_mcmd)}
              <span className="footnote-mark" aria-hidden="true" />
            </td>
          </tr>
          <tr>
            <th scope="row">All exits (Gassco sum)</th>
            <td className="num">{formatMcmd(nominations.ncs_total_mcmd)}</td>
            <td className="num">
              –<span className="footnote-mark" aria-hidden="true" />
            </td>
          </tr>
        </tfoot>
      </table>
      {rows.some(marked) && <p className="table-note">{MEASURED_FOOTNOTE}</p>}
    </>
  );
}

// ------------------------------------------------------------------------------------------------------------
// EU storage
// ------------------------------------------------------------------------------------------------------------

/** A sentence with its first "5-year average" as the glossary term. */
function withBandTerm(sentence: string) {
  const at = sentence.indexOf('5-year average');
  if (at < 0) return sentence;
  return (
    <>
      {sentence.slice(0, at)}
      <Term id="storage-band">5-year average</Term>
      {sentence.slice(at + '5-year average'.length)}
    </>
  );
}

export function StoragePanel({storage, meta, mode}: {storage: StorageFile; meta: MetaFile; mode: ViewMode}) {
  const year = lastTwelveMonths(storage.series);
  const latest = year.at(-1)!;
  const entry = meta.datasets.storage;
  const plain = storagePlain(latest);
  return (
    <Panel
      title="EU gas storage"
      summary={<><span className="num">{formatPct(latest.eu_pct)}</span> full</>}
      // GIE's terms: this credit wherever AGSI+ data appears. The text comes from meta.json (checked in load.ts).
      source={<>{entry?.credit}<AsOf timestamp={entry?.as_of} /></>}
    >
      {mode === 'simple' ? (
        <p className="panel-lead">
          {plain.full}
          {plain.comparison && (
            <>
              {' '}{plain.comparison} <Term id="storage-band">the 5-year average</Term> for the date.
            </>
          )}
        </p>
      ) : (
        <>
          <p className="panel-lead">{withBandTerm(storageSentence(latest))}</p>
          <p className="panel-detail">
            <span className="num">{formatTwh(latest.eu_twh).replace(' TWh', '')}</span> <Term id="twh">TWh</Term> ·{' '}
            <Term id="gas-day">gas day</Term> <span className="num">{latest.date}</span>
            {latest.status === 'E' && <span className="provisional"> · provisional</span>}
          </p>
        </>
      )}
      <StorageChart points={year} />
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------------------------
// TTF price (optional: only when prices.json is published)
// ------------------------------------------------------------------------------------------------------------

export function PricePanel({prices, mode}: {prices: PricesFile; mode: ViewMode}) {
  const change = dayChange(prices.series);
  const window = lastDays(prices.series);
  const last = prices.series.at(-1)!;
  const marks = window.flatMap((p, i) => (p.is_roll_day ? [i] : []));
  return (
    <Panel
      title="TTF gas price"
      summary={<><span className="num">{formatEur(last.close)}</span> EUR/MWh</>}
      source={<>{prices.label} · close of <span className="num">{last.date}</span></>}
    >
      {mode === 'simple' ? (
        <p className="panel-lead">{pricePlain(last.close, last.date, change)}</p>
      ) : (
        <p className="panel-lead">
          <span className="num">{formatEur(last.close)}</span> EUR/MWh on <span className="num">{last.date}</span>
          {change && (
            <>
              , <span className="num">{formatSigned(change.change)}</span> (<span className="num">{formatSigned(change.pct, 1)}%</span>)
              on the day{change.acrossRoll && <span className="provisional"> · across a contract roll</span>}
            </>
          )}
        </p>
      )}
      <p className="panel-detail">
        <Term id="ttf">TTF</Term>: Europe's benchmark wholesale gas price, euros per megawatt-hour.
      </p>
      <Sparkline
        days={window.map((p) => p.date)}
        values={window.map((p) => p.close)}
        format={formatEur}
        unit="EUR/MWh"
        caption="Closes, last 90 days, EUR/MWh"
        label="TTF front-month closes"
        marks={marks}
        markLabel="roll day: new front-month contract"
      />
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------------------------
// Outages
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
  /** Trader view: the until/from column. Simple view leaves it out (the button's label still says it). */
  showWhen: boolean;
  onSelect: () => void;
}

/**
 * One outage: a button, because clicking it flies the map to the asset. Its accessible name is its visible text
 * (name, type, mcm/d, date: the columns the heading above names) plus "Show on the map", so a voice-control user
 * can say what they see (WCAG 2.5.3, label in name).
 */
function OutageRow({outage, name, when, showWhen, onSelect}: OutageRowProps) {
  const type = outage.status === 'Dismissed' ? 'Dismissed' : outage.type === 'unplanned' ? 'Unplanned' : 'Planned';
  return (
    <li>
      <button
        type="button"
        className={`outage-row${showWhen ? '' : ' compact'}${outage.status === 'Dismissed' ? ' dismissed' : ''}`}
        onClick={onSelect}
      >
        <RingKey outage={outage} />
        <span className="outage-name">
          {name} <span className="outage-type">{type}</span>
        </span>
        <span className="num outage-volume">{formatMcmd(outage.volume_mcmd)}</span>
        {showWhen && <span className="num outage-when">{when}</span>}
        <span className="visually-hidden">Show on the map</span>
      </button>
    </li>
  );
}

/** The line under the outage title: when Gassco last published, and a warning only if our check is overdue. */
export function outageFreshness(asOf: string, checkedAt: string | null | undefined, now: number) {
  const last = `Last Gassco message: ${formatShortUtc(asOf)}. Gassco publishes only when something changes.`;
  if (!isCheckOverdue(checkedAt, now)) return {last, warning: null};
  const warning = checkedAt
    ? `Outage check overdue: last successful check ${ageHours(checkedAt, now)} h ago (${formatShortUtc(checkedAt)}). The list may be out of date.`
    : 'No record of the last outage check: the list may be out of date.';
  return {last, warning};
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
  mode: ViewMode;
}

/** The freshness line with "message" as the glossary term (UMM). */
function withMessageTerm(line: string) {
  const at = line.indexOf('message');
  if (at < 0) return line;
  return (
    <>
      {line.slice(0, at)}
      <Term id="umm">message</Term>
      {line.slice(at + 'message'.length)}
    </>
  );
}

export function OutagesPanel(props: OutagesPanelProps) {
  const {asOf, meta, now, inForce, upcoming, dismissed, showDismissed, onShowDismissed, names, unplaced, onSelect, mode} = props;
  const trader = mode === 'trader';
  const total = inForce.reduce((sum, o) => sum + o.volume_mcmd, 0);
  const nameOf = (o: Outage) => names.get(o.topology_id) ?? o.asset_name;
  const row = (o: Outage, when: string) => (
    <OutageRow key={o.id} outage={o} name={nameOf(o)} when={when} showWhen={trader} onSelect={() => onSelect(o.topology_id)} />
  );
  const nowTime = formatUtcMs(now).slice(11);
  const freshness = outageFreshness(asOf, meta.outages_checked_at, now);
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
      {!trader && (
        <>
          <p className="panel-lead">{outagesPlain(inForce.length, total)}</p>
          <p className="panel-detail">
            Each is <Term id="planned-unplanned">planned or unplanned</Term>; select one to see it on the map.
          </p>
        </>
      )}
      <p className="panel-detail">{withMessageTerm(freshness.last)}</p>
      {freshness.warning && <p className="panel-warning" role="status">{freshness.warning}</p>}
      <h3>
        {/* "Now" is the reader's own clock: say so, next to the time it read. */}
        <span>In force now</span>
        {trader && <span className="num" title="Your computer's clock">{nowTime}, your clock</span>}
        <span className="column-head">{trader ? 'mcm/d · until' : 'mcm/d'}</span>
      </h3>
      {inForce.length ? (
        <ul className="outage-list">{inForce.map((o) => row(o, o.end.slice(0, 10)))}</ul>
      ) : (
        <p className="panel-empty">None in force.</p>
      )}
      <h3>
        <span>
          {trader ? <Term id="planned-unplanned">Planned</Term> : 'Planned'}, starting in the next {UPCOMING_DAYS} days
        </span>
        <span className="column-head">{trader ? 'mcm/d · from' : 'mcm/d'}</span>
      </h3>
      {upcoming.length ? (
        <ul className="outage-list">{upcoming.map((o) => row(o, formatUtc(o.start).slice(5, 16)))}</ul>
      ) : (
        <p className="panel-empty">None.</p>
      )}
      {trader && (
        <label className="toggle">
          <input type="checkbox" checked={showDismissed} onChange={(e) => onShowDismissed(e.target.checked)} />
          <span>
            Show dismissed (<span className="num">{dismissed.length}</span>)
          </span>
        </label>
      )}
      {trader && showDismissed && dismissed.length > 0 && (
        <ul className="outage-list">{dismissed.map((o) => row(o, o.end.slice(0, 10)))}</ul>
      )}
      {unplaced.length > 0 && <p className="panel-warning">Not on the map (no place for): {unplaced.join(', ')}</p>}
      {/* Phase 4's place: a button that exists but does nothing yet, and says so on hover and focus. */}
      <div className="simulate">
        <Definition term="Simulate an outage" buttonClassName="simulate-button" unavailable>
          {SIMULATE_COMING_SOON}
        </Definition>
      </div>
    </Panel>
  );
}

/** The "Simulate an outage" button's box (Phase 4 will replace the button). */
export const SIMULATE_COMING_SOON = 'Coming soon: switch off a field or pipeline and see storage and price effects';

// ------------------------------------------------------------------------------------------------------------
// What happens to the price? (Phase 3's slot)
// ------------------------------------------------------------------------------------------------------------

/**
 * An empty panel for Phase 3's event study. App.tsx shows it only when meta.json lists the event_study dataset
 * (data/public/event_study.json then exists). No estimate, no placeholder number: Phase 3 fills the body.
 */
export function EventStudyPanel({meta}: {meta: MetaFile}) {
  const entry = meta.datasets.event_study;
  return (
    <Panel title="What happens to the price?" summary={null} source={entry ? <>{entry.name}<AsOf timestamp={entry.as_of} /></> : null}>
      {null}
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
