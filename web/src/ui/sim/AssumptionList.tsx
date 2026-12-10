// The simulator's assumptions, straight from simulator_params.json: in the panel (id, value, source) and in full on
// the methods page ("How the simulator works"), so the two can never disagree.
import type {Assumption} from '../../types/contracts';

export function AssumptionList({assumptions, compact = false}: {assumptions: Assumption[]; compact?: boolean}) {
  return (
    <dl className={`sim-assumptions${compact ? ' compact' : ''}`}>
      {assumptions.map((a) => (
        <div key={a.id} className="sim-assumption">
          <dt>
            <span className="num sim-assumption-id">{a.id}</span> {a.label}
          </dt>
          <dd>
            <span className="sim-assumption-value">{a.value}</span>
            {!compact && <span className="sim-assumption-detail"> {a.detail}</span>}
            <span className="sim-assumption-source">
              {' '}Source:{' '}
              {a.source_url ? <a href={a.source_url} rel="noreferrer" target="_blank">{a.source}</a> : a.source}
            </span>
          </dd>
        </div>
      ))}
    </dl>
  );
}
