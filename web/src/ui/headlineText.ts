// The headline's words and numbers, and its definition. Pure, tested in headlineText.test.ts; Headline.tsx lays them out.
//
// Two numbers, two sources, said apart (docs/design.md, "Headline"):
// - TODAY: Gassco's exit nominations for the gas day in progress, its "Sum Exit Nominations NCS" as published
//   (every exit: the six landing points of the Norway total, St Fergus, SEGAL and "other"). Live, updated through
//   the day.
// - MEASURED: ENTSOG's physical flow at the six landing points of the Norway total, a day or two behind.
// They are not the same set of exits, so the definition gives the like-for-like figure too: today's nominations at
// the same six points (nominations.json norway_total_mcmd).
import type {FlowsFile, NominationsFile} from '../types/contracts';
import {formatMcmd, formatOsloTime} from '../format';

export interface HeadlineContent {
  /** "328.8": Gassco's NCS sum for today. */
  today: string;
  /** "Gassco nominations, gas day 2026-12-09, updated 16:13 Oslo". */
  context: string;
  /** "Measured (ENTSOG): 320.9 mcm/d on gas day 2026-12-08". */
  measured: string;
  /** What "nominations" means here, and how the two numbers relate. */
  definition: string;
}

export function headlineContent(nominations: NominationsFile, flows: FlowsFile): HeadlineContent {
  const sixToday = formatMcmd(nominations.norway_total_mcmd);
  return {
    today: formatMcmd(nominations.ncs_total_mcmd),
    context: `Gassco nominations, gas day ${nominations.gas_day}, updated ${formatOsloTime(nominations.updated_at)}`,
    measured: `Measured (ENTSOG): ${formatMcmd(flows.norway_total_mcmd)} mcm/d on gas day ${flows.latest_gas_day}`,
    definition:
      'Nominations: the gas shippers have scheduled for delivery at each Norwegian export exit on this gas day ' +
      '(06:00 to 06:00 CET), as Gassco publishes it and updates it through the day. The headline is Gassco\'s total for all exits, ' +
      'St Fergus, SEGAL and "other" included. "Measured" is the flow ENTSOG reports a day or two later at the six ' +
      `landing points of the Norway total; the same six points are nominated at ${sixToday} mcm/d today.`,
  };
}
