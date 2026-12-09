// The headline: today's Gassco nominations (live), and under it the latest measured flow (ENTSOG). The words and
// the definition come from headline.ts.
import type {FlowsFile, NominationsFile} from '../types/contracts';
import {headlineContent} from './headlineText';
import {Definition} from './Definition';

interface HeadlineProps {
  nominations: NominationsFile;
  flows: FlowsFile;
}

export function Headline({nominations, flows}: HeadlineProps) {
  const {today, context, measured, definition} = headlineContent(nominations, flows);
  return (
    <header className="headline">
      <h1>
        Norway → Europe gas today: <span className="num">{today}</span> mcm/d{' '}
        <span className="headline-context">
          (<Definition term={context.split(',')[0]}>{definition}</Definition>
          {context.slice(context.indexOf(','))})
        </span>
      </h1>
      <p className="headline-measured">{measured}</p>
    </header>
  );
}
