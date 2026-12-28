// The search's rules: a button opens into a box; left empty, or on Escape, it goes back to a button.
import {describe, expect, it} from 'vitest';
import {CLOSED, searchReducer, type SearchEvent, type SearchState} from './searchState';

const run = (events: SearchEvent[], from: SearchState = CLOSED) => events.reduce(searchReducer, from);

describe('the search that opens out of a button', () => {
  it('opens empty, with no list yet, and opening twice changes nothing', () => {
    const open = run([{type: 'expand'}]);
    expect(open).toEqual({expanded: true, query: '', listOpen: false, active: 0});
    expect(searchReducer({...open, query: 'troll'}, {type: 'expand'}).query).toBe('troll');
  });

  it('goes back to a button when left empty, spaces included, and stays open with a query', () => {
    expect(run([{type: 'expand'}, {type: 'blur'}])).toEqual(CLOSED);
    expect(run([{type: 'expand'}, {type: 'type', query: '  '}, {type: 'blur'}])).toEqual(CLOSED);
    expect(run([{type: 'expand'}, {type: 'type', query: 'troll'}, {type: 'blur'}])).toMatchObject({expanded: true, query: 'troll', listOpen: false});
  });

  it('Escape closes the list first, then the box; with nothing typed it closes the box at once', () => {
    const typed = run([{type: 'expand'}, {type: 'type', query: 'troll'}]);
    const once = searchReducer(typed, {type: 'escape', count: 3});
    expect(once).toMatchObject({expanded: true, query: 'troll', listOpen: false});
    expect(searchReducer(once, {type: 'escape', count: 3})).toEqual(CLOSED);
    expect(run([{type: 'expand'}, {type: 'escape', count: 0}])).toEqual(CLOSED);
    // Nothing matched, so no list shows: one Escape is enough.
    expect(searchReducer(run([{type: 'expand'}, {type: 'type', query: 'xyz'}]), {type: 'escape', count: 0})).toEqual(CLOSED);
  });

  it('Up and Down wrap through the results; typing starts again at the first', () => {
    const typed = run([{type: 'expand'}, {type: 'type', query: 'e'}]);
    expect(searchReducer(typed, {type: 'move', step: -1, count: 3}).active).toBe(2);
    expect(run([{type: 'move', step: 1, count: 3}, {type: 'move', step: 1, count: 3}, {type: 'move', step: 1, count: 3}], typed).active).toBe(0);
    expect(run([{type: 'move', step: 1, count: 3}, {type: 'type', query: 'eu'}], typed).active).toBe(0);
    // With the list closed, an arrow only opens it.
    expect(searchReducer({...typed, listOpen: false}, {type: 'move', step: 1, count: 3})).toMatchObject({listOpen: true, active: 0});
  });

  it('picking shows the name and closes the list', () => {
    expect(run([{type: 'expand'}, {type: 'type', query: 'dor'}, {type: 'pick', name: 'Dornum'}])).toMatchObject({expanded: true, query: 'Dornum', listOpen: false});
  });
});
