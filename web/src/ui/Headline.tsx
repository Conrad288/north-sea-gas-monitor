// The headline: today's Gassco nominations (live), and under it the latest measured flow (ENTSOG). The words and
// the definition come from headlineText.ts. Simple view: the unit in words, no gas day, no measured line.
import type {FlowsFile, NominationsFile} from '../types/contracts';
import {formatOsloTime} from '../format';
import {headlineContent} from './headlineText';
import {Definition} from './Definition';
import {Term} from './Term';
import type {ViewMode} from './viewMode';

interface HeadlineProps {
  nominations: NominationsFile;
  flows: FlowsFile;
  mode: ViewMode;
}

export function Headline({nominations, flows, mode}: HeadlineProps) {
  const {today, measured, definition} = headlineContent(nominations, flows);
  const updated = formatOsloTime(nominations.updated_at);
  return (
    <div className="headline">
      <h1>
        Norway → Europe gas today: <span className="num">{today}</span> <Term id="mcmd">mcm/d</Term>{' '}
        {mode === 'simple' ? (
          <span className="headline-context">
            (million cubic metres a day, <Definition term="scheduled by shippers">{definition}</Definition>; updated{' '}
            {updated} time)
          </span>
        ) : (
          <span className="headline-context">
            (<Definition term="Gassco nominations">{definition}</Definition>, <Term id="gas-day">gas day</Term>{' '}
            {nominations.gas_day}, updated {updated})
          </span>
        )}
      </h1>
      {mode === 'trader' && (
        <p className="headline-measured">
          <Term id="nomination-measured">Measured</Term>
          {measured.slice('Measured'.length)}
        </p>
      )}
    </div>
  );
}
