// One URL state for the whole site (Phase 4.5): which section is open, the methods page, or a simulation. Pure,
// tested in route.test.ts; App.tsx reads it from the hash (useHash) and writes it with writeHash.
//
//   #today, #storage, #price, #simulate, #about   a section
//   #methods                                      the methods page (instead of the map)
//   #sim, #sim=kollsnes&d=3                       Phase 4's simulator links: the Simulate section, with that scenario
//   "" or anything else                           Today
//
// Old links keep working: "#methods" and every "#sim..." link mean what they meant before. Back and forward move
// between sections, because opening a section pushes a history entry.
import {METHODS_HASH} from '../methodsHash';
import {isSimHash} from '../sim/simState';
import type {FocusTarget} from '../../map/camera';

export const SECTIONS = ['today', 'storage', 'price', 'simulate', 'about'] as const;
export type SectionId = (typeof SECTIONS)[number];

/** Tab labels, in tab order. Keys 1-5 open them in this order. */
export const SECTION_LABELS: Record<SectionId, string> = {
  today: 'Today',
  storage: 'Storage',
  price: 'Price',
  simulate: 'Simulate',
  about: 'About',
};

export type Route =
  | {view: 'methods'}
  /** `sim`: the "#sim..." hash exactly as written (the simulator decodes it), or null for "#simulate". */
  | {view: 'site'; section: SectionId; sim: string | null};

export const DEFAULT_ROUTE: Route = {view: 'site', section: 'today', sim: null};

const isSection = (value: string): value is SectionId => (SECTIONS as readonly string[]).includes(value);

/**
 * The route a hash asks for. `available` lists the sections the site has (Price only with price data or the event
 * study): a hash for one it does not have opens Today, like any unknown hash.
 */
export function parseHash(hash: string, available: readonly SectionId[] = SECTIONS): Route {
  if (hash === METHODS_HASH) return {view: 'methods'};
  if (isSimHash(hash)) return available.includes('simulate') ? {view: 'site', section: 'simulate', sim: hash} : DEFAULT_ROUTE;
  const name = hash.replace(/^#/, '');
  return isSection(name) && available.includes(name) ? {view: 'site', section: name, sim: null} : DEFAULT_ROUTE;
}

/** The hash for a route: parseHash(routeHash(r)) gives r back. */
export function routeHash(route: Route): string {
  if (route.view === 'methods') return METHODS_HASH;
  if (route.section === 'simulate' && route.sim) return route.sim;
  return `#${route.section}`;
}

/** The sections this site has, in tab order: Price needs prices.json or the event study. */
export const availableSections = (hasPriceData: boolean): SectionId[] =>
  SECTIONS.filter((id) => id !== 'price' || hasPriceData);

/**
 * Where the map goes when a section opens (map/camera.ts FocusTarget): Today the North Sea, Storage and Price all of
 * Europe; null = stay (Simulate moves the camera itself when an asset is picked; About is not about a place).
 */
export const SECTION_CAMERA: Record<SectionId, FocusTarget | null> = {
  today: {kind: 'north-sea'},
  storage: {kind: 'europe'},
  price: {kind: 'europe'},
  simulate: null,
  about: null,
};
