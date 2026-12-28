// The top bar's search as a state machine, without React or the page, so its rules can be tested (searchState.test.ts):
// a button that opens into a box, and goes back to a button when it is empty and left, or on Escape.

export interface SearchState {
  /** The box is open (else only the button shows). */
  expanded: boolean;
  query: string;
  /** The list of results is open. */
  listOpen: boolean;
  /** The highlighted result. */
  active: number;
}

export const CLOSED: SearchState = {expanded: false, query: '', listOpen: false, active: 0};

export type SearchEvent =
  | {type: 'expand'}
  | {type: 'type'; query: string}
  /** Up (-1) or Down (1) among `count` results. */
  | {type: 'move'; step: 1 | -1; count: number}
  | {type: 'pick'; name: string}
  | {type: 'blur'}
  /** `count`: results showing. The first Escape closes the list, the next clears the box and closes it. */
  | {type: 'escape'; count: number};

export function searchReducer(state: SearchState, event: SearchEvent): SearchState {
  switch (event.type) {
    case 'expand':
      return state.expanded ? state : {...CLOSED, expanded: true};
    case 'type':
      return {expanded: true, query: event.query, listOpen: true, active: 0};
    case 'move':
      if (!state.listOpen || event.count === 0) return {...state, listOpen: true};
      return {...state, active: (state.active + event.step + event.count) % event.count};
    case 'pick':
      return {...state, query: event.name, listOpen: false};
    case 'blur':
      return state.query.trim() === '' ? CLOSED : {...state, listOpen: false};
    case 'escape':
      return state.listOpen && event.count > 0 ? {...state, listOpen: false} : CLOSED;
  }
}
