// The guided tour's words: four short cards. TEXT ONLY: change the words here and nothing else needs to change
// (docs/frontend.md, "Changing the words").
//
// {name} placeholders are filled from today's data by src/ui/tour/tourSteps.ts; the comment on each card lists the ones
// it can use. A card with a placeholder that is not listed would show the placeholder itself, and tourSteps.test.ts
// fails. Keep every claim to what the site's data shows or a cited source: no forecasts.

export const TOUR_TEXT = {
  /** Shown on each card: "Step 1 of 4". */
  stepCount: 'Step {step} of {count}',
  buttons: {next: 'Next', back: 'Back', done: 'Done', skip: 'Skip tour', start: 'Take the tour'},

  /** Card 1, the network. Placeholders: {today} (all exits, mcm/d). */
  network: {
    title: "Norway is Europe's largest gas supplier by pipeline",
    body: [
      'Shippers have scheduled {today} mcm/d (million cubic metres a day) to leave Norway through these pipelines today.',
      'Bright lines are the main export pipelines; faint ones bring gas in from the fields.',
    ],
  },

  /** Card 2, the landing points. Placeholders: {count}, {countryCount}, {byCountry} ("Germany 134.5, UK 68.5, ..."). */
  landing: {
    title: 'Gas flows to {count} landing points',
    body: [
      'The pipelines come ashore in {countryCount} countries. Nominated for today, mcm/d: {byCountry}.',
      'A bigger dot means more gas. Nybro in Denmark is the start of Baltic Pipe to Poland.',
    ],
  },

  /** Card 3, an outage in force. Placeholders: {name}, {volume} (mcm/d), {type} (planned/unplanned), {until}. */
  outage: {
    title: 'When a field or plant goes offline',
    body: [
      '{name}: {volume} mcm/d of capacity offline until {until} ({type}).',
      'Planned outages are maintenance announced in advance; unplanned ones are faults, reported when they happen.',
      "The orange ring's size shows how much is offline.",
    ],
  },
  /** Card 3 when nothing is in force. No placeholders. */
  noOutage: {
    title: 'When a field or plant goes offline',
    body: [
      'No outage is in force right now. When one is, an orange ring marks the field or plant and the list names it.',
      'Planned outages are maintenance announced in advance; unplanned ones are faults, reported when they happen.',
    ],
  },

  /**
   * Card 4, why it matters. Placeholders: {storage} (the storage sentence, e.g. "60.1% full, 19.8 pts below the
   * 5-year average."), and in `price` (left out when there is no price data) {close}, {date}.
   */
  traders: {
    title: 'Why traders care',
    body: ['EU gas storage: {storage}', 'Less gas than usual going into storage ahead of winter usually means higher prices.'],
    price: "TTF, Europe's benchmark gas price, closed at {close} EUR/MWh on {date}.",
    closing: 'This site shows what has been published. It makes no forecast.',
  },
};
