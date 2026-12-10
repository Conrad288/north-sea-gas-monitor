// The simulator's place in the URL and its inputs from the live data. "#sim" opens the simulator with no asset
// chosen; "#sim=kollsnes&d=3" is a scenario (src/sim/scenario.ts encodes it). Leaving the hash empty is the live map.
import type {NominationsFile, SimulatorParamsFile} from '../../types/contracts';
import type {Nominations} from '../../sim/network';

/** True for "#sim", "#sim=..." and "#sim&...": the simulator is open. */
export const isSimHash = (hash: string): boolean => /^#sim(?:$|[=&])/.test(hash);

/** The asset id in a "#sim=..." hash, even one the simulator does not know (to say so). */
export const hashAssetId = (hash: string): string | null =>
  isSimHash(hash) ? new URLSearchParams(hash.slice(1)).get('sim') || null : null;

/**
 * Set the hash without reloading. "push" makes a new history entry (opening and leaving the simulator, so the Back
 * button returns); "replace" changes the current one (every slider move, so Back does not step through them).
 * pushState and replaceState fire no event of their own, so useHash is told with a hashchange event.
 */
export function writeHash(fragment: string, how: 'push' | 'replace'): void {
  const url = `${window.location.pathname}${window.location.search}${fragment ? `#${fragment}` : ''}`;
  if (how === 'push') window.history.pushState(null, '', url);
  else window.history.replaceState(null, '', url);
  window.dispatchEvent(new HashChangeEvent('hashchange'));
}

/**
 * Today's nominations by exit, from the nominations.json the map shows, so the simulator starts from the same numbers.
 * An exit nominations.json does not list keeps the simulator file's own snapshot (and is named, to say so).
 */
export function liveNominations(params: SimulatorParamsFile, nominations: NominationsFile): {values: Nominations; fromSnapshot: string[]} {
  const live = new Map(nominations.exits.map((exit) => [exit.id, exit.nomination_mcmd]));
  const fromSnapshot: string[] = [];
  const values: Nominations = {};
  for (const exit of params.exits) {
    const value = live.get(exit.id);
    if (value === undefined || value === null) {
      fromSnapshot.push(exit.name);
      values[exit.id] = exit.nomination_mcmd;
    } else values[exit.id] = value;
  }
  return {values, fromSnapshot};
}
