// The guided tour's logic: four cards filled from today's data (the words are in src/content/tour.ts), where the
// camera goes for each, and whether to start it on its own (first visit). Pure, tested in tourSteps.test.ts.
import type {NominationsFile, Outage, Position, PricesFile, StoragePoint} from '../../types/contracts';
import type {FocusTarget} from '../../map/camera';
import type {SectionId} from '../nav/route';
import type {TileId} from '../nav/tiles';
import {TOUR_TEXT} from '../../content/tour';
import {countryName} from '../../content/countries';
import {formatDay, formatEur, formatMcmd} from '../../format';
import {storageSentence} from '../panels/storage';
import {readKey, writeKey, type KeyValueStore} from '../storage';

/** A page a card's claim comes from, linked on the card's "Source" line. */
export interface TourSource {
  label: string;
  url: string;
}

export interface TourStep {
  title: string;
  /** Short paragraphs. */
  body: string[];
  /** The pages behind a claim that is not from the site's own data (card 1); none on the other cards. */
  sources?: TourSource[];
  /** Where the camera goes for this card (a cut instead of a flight under reduced motion). */
  camera: FocusTarget;
  /** The tiles and tabs this card is about, outlined while it shows (Phase 4.5); its last line names them. */
  points: {tiles: TileId[]; tabs: SectionId[]};
}

export interface TourInput {
  nominations: NominationsFile;
  /** The latest storage day. */
  storage: StoragePoint;
  prices: PricesFile | null;
  /** Outages in force now (outages.ts inForceList). */
  inForce: Outage[];
  /** Map positions by topology_id (layers.ts MapData.anchors): an outage without one cannot be shown. */
  anchors: Map<string, Position>;
  /** Feature names by topology_id. */
  names: Map<string, string>;
}

/** Replace each {key} with its value; a key without a value stays as written, so a test can find it. */
export const fillTemplate = (template: string, values: Record<string, string | number>): string =>
  template.replace(/\{(\w+)\}/g, (whole, key: string) => (key in values ? String(values[key]) : whole));

/** The {placeholders} left in a text (should be none once filled). */
export const unfilledPlaceholders = (text: string): string[] => text.match(/\{\w+\}/g) ?? [];

/** Today's nominations at the landing points, summed by country, largest first: "Germany 134.5, UK 68.5, ...". */
export function nominationsByCountry(nominations: NominationsFile): {byCountry: string; count: number; countryCount: number} {
  const points = nominations.exits.filter((exit) => exit.kind === 'landing_point');
  const totals = new Map<string, number>();
  for (const exit of points) totals.set(exit.country ?? '', (totals.get(exit.country ?? '') ?? 0) + exit.nomination_mcmd);
  const byCountry = [...totals]
    .sort((a, b) => b[1] - a[1])
    .map(([code, total]) => `${countryName(code) || 'Other'} ${formatMcmd(total)}`)
    .join(', ');
  return {byCountry, count: points.length, countryCount: totals.size};
}

/**
 * The outage card's outage: the first in force, in the panel's order (most important first), that has a place on
 * the map; null when none is in force.
 */
export const tourOutage = (inForce: Outage[], anchors: Map<string, Position>): Outage | null =>
  inForce.find((outage) => anchors.has(outage.topology_id)) ?? null;

/** The four cards, filled from the data. */
export function buildTourSteps(input: TourInput): TourStep[] {
  const {nominations, storage, prices, inForce, anchors, names} = input;
  const text = TOUR_TEXT;
  const fill = (lines: string[], values: Record<string, string | number>) => lines.map((line) => fillTemplate(line, values));

  const landing = nominationsByCountry(nominations);
  const outage = tourOutage(inForce, anchors);
  const lastClose = prices?.series.at(-1);

  return [
    {
      title: text.network.title,
      body: [...fill(text.network.body, {today: formatMcmd(nominations.ncs_total_mcmd)}), text.where.network],
      sources: text.network.sources,
      camera: {kind: 'north-sea'},
      points: {tiles: ['norway'], tabs: ['today']},
    },
    {
      title: fillTemplate(text.landing.title, landing),
      body: [...fill(text.landing.body, landing), text.where.landing],
      camera: {kind: 'landing-points'},
      points: {tiles: [], tabs: ['today']},
    },
    outage
      ? {
          title: text.outage.title,
          body: fill(text.outage.body, {
            name: names.get(outage.topology_id) ?? outage.asset_name,
            volume: formatMcmd(outage.volume_mcmd),
            type: outage.type,
            until: formatDay(outage.end),
          }).concat(text.where.outage),
          camera: {kind: 'position', position: anchors.get(outage.topology_id)!},
          points: {tiles: ['outages'], tabs: ['today']},
        }
      : {
          title: text.noOutage.title,
          body: [...text.noOutage.body, text.where.outage],
          camera: {kind: 'north-sea'},
          points: {tiles: ['outages'], tabs: ['today']},
        },
    {
      title: text.traders.title,
      body: [
        fillTemplate(text.traders.body[0]!, {storage: storageSentence(storage)}),
        ...(lastClose ? [fillTemplate(text.traders.price, {close: formatEur(lastClose.close), date: formatDay(lastClose.date)})] : []),
        ...text.traders.body.slice(1),
        text.traders.closing,
        lastClose ? text.where.traders : text.where.tradersNoPrice,
      ],
      camera: {kind: 'europe'},
      points: {tiles: lastClose ? ['storage', 'ttf'] : ['storage'], tabs: lastClose ? ['storage', 'price', 'simulate'] : ['storage', 'simulate']},
    },
  ];
}

/** The next card's index, or null after the last card (the tour ends). */
export const nextStep = (step: number, count: number): number | null => (step + 1 < count ? step + 1 : null);

/** The previous card's index; the first card stays the first. */
export const previousStep = (step: number): number => Math.max(0, step - 1);

/** "Step 2 of 4". */
export const stepLabel = (step: number, count: number): string =>
  fillTemplate(TOUR_TEXT.stepCount, {step: step + 1, count});

export const TOUR_SEEN_KEY = 'nsgm.tour-seen';

/**
 * Start the tour on its own? Yes on a first visit: nothing stored yet. When storage is unavailable every visit
 * looks like a first one, so the tour starts each time; it is one "Skip tour" away.
 */
export const shouldAutoStartTour = (store: KeyValueStore | null): boolean => readKey(store, TOUR_SEEN_KEY) === null;

/** Remember that the tour was seen (finished or skipped); false when storage is unavailable. */
export const markTourSeen = (store: KeyValueStore | null): boolean => writeKey(store, TOUR_SEEN_KEY, '1');
