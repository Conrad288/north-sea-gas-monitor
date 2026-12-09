// The one-line headline: the measured Norway total, its gas day, its source and how new it is.
import type {FlowsFile, MetaFile} from '../types/contracts';
import {formatMcmd, formatUtc} from '../format';

interface HeadlineProps {
  flows: FlowsFile;
  meta: MetaFile;
}

export function Headline({flows, meta}: HeadlineProps) {
  const included = flows.points.filter((p) => p.in_norway_total);
  const excluded = flows.points.filter((p) => !p.in_norway_total).map((p) => p.name);
  // meta.json's as_of: when the flows data ends (the end of the latest gas day), not when the page loaded.
  const asOf = meta.datasets.flows?.as_of;
  return (
    <header className="headline">
      <h1>
        Norway → Europe gas: <span className="num">{formatMcmd(flows.norway_total_mcmd)}</span> mcm/d
        <span className="headline-day"> on gas day {flows.latest_gas_day}</span>
      </h1>
      <p>
        Sum of {included.length} landing points
        {/* Why a point is left out is in its tooltip (flows.json `note`), not repeated here. */}
        {excluded.length > 0 && <>; {excluded.join(', ')} not in the total</>}
        {' · '}Source: ENTSOG{asOf && <> · as of <span className="num">{formatUtc(asOf)}</span></>}
      </p>
    </header>
  );
}
