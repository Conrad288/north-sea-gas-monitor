// The glossary: every term a reader may not know, in plain words. TEXT ONLY: change the words here and nothing
// else needs to change (docs/frontend.md, "Changing the words"). Where a definition comes from a regulation or an
// operator, `source` says which; the site shows it under the definition.
//
// A term is used in the page as <Term id="gas-day">gas day</Term> (src/ui/Term.tsx): a dotted underline, the
// definition on hover and on keyboard focus. The "Glossary" button lists them all.

export interface GlossaryEntry {
  /** The term as the glossary lists it. */
  term: string;
  /** Other spellings of the term in the page, for lookup (glossaryLookup). */
  aliases?: string[];
  /** One to three short, plain sentences. */
  definition: string;
  /** Where the definition comes from, when it is a regulation's or an operator's. */
  source?: string;
}

export const GLOSSARY = {
  mcmd: {
    term: 'mcm/d',
    aliases: ['million cubic metres per day'],
    definition:
      'Million cubic metres of gas per day: how fast gas flows. Every flow on this site, nominated or measured, is in mcm/d.',
  },
  twh: {
    term: 'TWh',
    aliases: ['terawatt-hour', 'terawatt-hours'],
    definition:
      'Terawatt-hour, a billion kilowatt-hours: an amount of energy. Gas in storage is counted in TWh of energy, not in cubic metres.',
    source: 'GIE AGSI+ publishes storage in TWh.',
  },
  'gas-day': {
    term: 'gas day',
    definition:
      "The gas industry's day: from 06:00 to 06:00 the next morning, Central European time (05:00 to 05:00 UTC in " +
      'winter, 04:00 to 04:00 UTC in summer). It is named after the calendar day it starts on.',
    source: 'Regulation (EU) 2017/459, Article 3 (definition of "gas day").',
  },
  ttf: {
    term: 'TTF',
    aliases: ['Title Transfer Facility'],
    definition:
      "Title Transfer Facility: the Netherlands' virtual trading point for gas, whose price is Europe's benchmark. " +
      'This site shows the front-month futures contract (gas for delivery next month), in euros per megawatt-hour.',
    source: 'ICE Endex lists the Dutch TTF Natural Gas Futures contract.',
  },
  umm: {
    term: 'Outage message (UMM)',
    aliases: ['UMM', 'urgent market message', 'outage message', 'message'],
    definition:
      'An urgent market message: a public notice that a field, plant or pipeline will deliver less gas than normal, ' +
      'from when, until when and by how much. Gassco publishes them for the Norwegian gas system.',
    source: 'REMIT, Regulation (EU) No 1227/2011, Article 4 (publication of inside information).',
  },
  'planned-unplanned': {
    term: 'Planned vs unplanned',
    aliases: ['planned', 'unplanned', 'planned or unplanned'],
    definition:
      'Planned: maintenance announced in advance, with a start and an end. Unplanned: a fault or a trip, reported ' +
      'when it happens. On the map unplanned rings are brighter and thicker; the list names the type.',
    source: 'Gassco UMM, the "planned" or "unplanned" type of each message.',
  },
  gassled: {
    term: 'Gassled',
    definition:
      "The joint venture that owns most of Norway's gas export pipelines, processing plants and receiving " +
      'terminals. Gassco operates the system for the owners.',
    source: 'Gassco (gassco.no).',
  },
  'landing-point': {
    term: 'Landing point',
    aliases: ['landing points', 'exit'],
    definition:
      'Where an export pipeline comes ashore and hands the gas to the receiving country: Dornum and Emden ' +
      '(Germany), Zeebrugge (Belgium), Dunkerque (France), Easington and St Fergus (UK) and Nybro (Denmark, the ' +
      'start of Baltic Pipe to Poland).',
  },
  'nomination-measured': {
    term: 'Nomination vs measured flow',
    aliases: ['nomination', 'nominations', 'measured', 'measured flow'],
    definition:
      'Nomination: the gas shippers have scheduled for a gas day, which Gassco publishes and updates during the ' +
      'day. Measured flow: what actually flowed, as the receiving operators report it to ENTSOG a day or two later.',
    source: 'Gassco (nominations); ENTSOG Transparency Platform (physical flows).',
  },
  'storage-band': {
    term: 'Storage 5-year band',
    aliases: ['5-year average', '5-year range', '5-year band'],
    definition:
      'How full EU gas storage was on the same calendar day in each of the five years before: the grey band runs ' +
      'from the lowest to the highest, the grey line is their average. Below the band means emptier than in any of ' +
      'those years.',
    source: "Computed from GIE AGSI+ (this site's pipeline, storage.py).",
  },
} satisfies Record<string, GlossaryEntry>;

export type GlossaryId = keyof typeof GLOSSARY;

/** Every entry with its id, in the order above: the Glossary dialog's list. */
export const glossaryEntries = (): (GlossaryEntry & {id: GlossaryId})[] =>
  (Object.keys(GLOSSARY) as GlossaryId[]).map((id) => ({id, ...(GLOSSARY[id] as GlossaryEntry)}));

/**
 * The entry for a word as it appears in the page (any case; its term or an alias), or undefined. Lets a sentence
 * find its definition without knowing the id: glossaryLookup('Gas Day') is the "gas-day" entry.
 */
export function glossaryLookup(word: string): (GlossaryEntry & {id: GlossaryId}) | undefined {
  const wanted = word.trim().toLowerCase();
  return glossaryEntries().find(
    (entry) => entry.id === wanted || entry.term.toLowerCase() === wanted || entry.aliases?.some((a) => a.toLowerCase() === wanted),
  );
}
