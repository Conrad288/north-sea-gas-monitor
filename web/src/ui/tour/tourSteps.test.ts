import {describe, expect, it} from 'vitest';
import {
  buildTourSteps,
  fillTemplate,
  markTourSeen,
  nextStep,
  nominationsByCountry,
  previousStep,
  shouldAutoStartTour,
  stepLabel,
  TOUR_SEEN_KEY,
  unfilledPlaceholders,
  type TourInput,
} from './tourSteps';
import {inForceList} from '../../map/outages';
import {prepareMapData} from '../../map/layers';
import {flows, land, network, nominations, NOW, outages, prices, storage} from '../../test/fixtures';
import type {KeyValueStore} from '../storage';

const mapData = prepareMapData({land50m: land, land10mNorthSea: land, borders: land, network, flows, nominations});
const input: TourInput = {
  nominations,
  storage: storage.series.at(-1)!,
  prices,
  inForce: inForceList(outages.records, NOW),
  anchors: mapData.anchors,
  names: mapData.names,
};

describe('tour steps', () => {
  const steps = buildTourSteps(input);

  it('has four cards, every placeholder filled', () => {
    expect(steps).toHaveLength(4);
    for (const step of steps) {
      expect(unfilledPlaceholders(step.title)).toEqual([]);
      for (const paragraph of step.body) expect(unfilledPlaceholders(paragraph)).toEqual([]);
    }
  });

  it('card 1: the network, with today\'s nominations total, at the North Sea view', () => {
    expect(steps[0]!.title).toBe("Norway was the EU's top gas supplier in 2025");
    expect(steps[0]!.body[0]).toBe(
      "Almost one third of all EU gas imports came from Norway, and 52.1% (by value) of the EU's imports of gas not " +
        'shipped as LNG.',
    );
    expect(steps[0]!.body[1]).toContain('125.3 mcm/d');
    expect(steps[0]!.camera).toEqual({kind: 'north-sea'});
  });

  it("card 1 cites its two sources; the cards built from the site's own data cite none", () => {
    expect(steps[0]!.sources?.map((s) => s.url)).toEqual([
      'https://www.consilium.europa.eu/en/infographics/eu-gas-supply/',
      'https://ec.europa.eu/eurostat/web/products-eurostat-news/w/ddn-20260325-3',
    ]);
    expect(steps.slice(1).map((s) => s.sources)).toEqual([undefined, undefined, undefined]);
  });

  it('card 2: the landing points, nominations summed by country, largest first', () => {
    expect(nominationsByCountry(nominations)).toEqual({byCountry: 'Germany 70.1, UK 43.8', count: 3, countryCount: 2});
    expect(steps[1]!.title).toBe('Gas flows to 3 landing points');
    expect(steps[1]!.body[0]).toBe('The pipelines come ashore in 2 countries. Nominated for today, mcm/d: Germany 70.1, UK 43.8.');
    expect(steps[1]!.camera).toEqual({kind: 'landing-points'});
  });

  it('card 3: the first outage in force (the panel\'s order) and the camera on it', () => {
    // In force at NOW, most important first: troll-unplanned (6), the Area D group (2), starts-now (20), troll-planned.
    expect(steps[2]!.body[0]).toBe('Troll: 6.0 mcm/d of capacity offline until 10 Dec 2026 (unplanned).');
    expect(steps[2]!.camera).toEqual({kind: 'position', position: mapData.anchors.get('troll')});
  });

  it('card 3 with nothing in force: says so, and stays on the North Sea', () => {
    const quiet = buildTourSteps({...input, inForce: []});
    expect(quiet[2]!.body[0]).toMatch(/^No outage is in force right now/);
    expect(quiet[2]!.camera).toEqual({kind: 'north-sea'});
  });

  it('card 3 skips an outage the map cannot place', () => {
    const unplaced = {...input.inForce[0]!, topology_id: 'nowhere'};
    const steps2 = buildTourSteps({...input, inForce: [unplaced, ...input.inForce.slice(1)]});
    expect(steps2[2]!.body[0]).toMatch(/^Gassled area D: 2\.0 mcm\/d/);
  });

  it('card 4: storage against normal, the last TTF close, the one line on prices, no forecast', () => {
    expect(steps[3]!.body).toEqual([
      'EU gas storage: 60.1% full, 19.8 pts below the 5-year average.',
      "TTF, Europe's benchmark gas price, closed at 79.44 EUR/MWh on 8 Dec 2026.",
      'Less gas than usual going into storage ahead of winter usually means higher prices.',
      'This site shows what has been published. It makes no forecast.',
      'The EU storage and TTF tiles open the Storage and Price tabs. Simulate takes an asset offline to see what would follow.',
    ]);
    expect(steps[3]!.camera).toEqual({kind: 'europe'});
    expect(steps[3]!.points).toEqual({tiles: ['storage', 'ttf'], tabs: ['storage', 'price', 'simulate']});
  });

  it('card 4 without price data leaves the price line out', () => {
    const noPrices = buildTourSteps({...input, prices: null});
    expect(noPrices[3]!.body).toHaveLength(4);
    expect(noPrices[3]!.body.join(' ')).not.toContain('TTF');
    expect(noPrices[3]!.body.join(' ')).not.toContain('Price tab');
    expect(noPrices[3]!.points).toEqual({tiles: ['storage'], tabs: ['storage', 'simulate']});
  });

  it('every card ends by naming the tab or tile it points at, and points at one', () => {
    for (const step of steps) {
      expect(step.points.tiles.length + step.points.tabs.length).toBeGreaterThan(0);
      expect(step.body.at(-1)).toMatch(/tab|tile/);
    }
  });
});

describe('tour navigation', () => {
  it('steps forward to the last card, then ends', () => {
    expect(nextStep(0, 4)).toBe(1);
    expect(nextStep(2, 4)).toBe(3);
    expect(nextStep(3, 4)).toBeNull();
  });

  it('steps back, but not before the first card', () => {
    expect(previousStep(3)).toBe(2);
    expect(previousStep(0)).toBe(0);
  });

  it('labels the card', () => {
    expect(stepLabel(2, 4)).toBe('Step 3 of 4');
  });

  it('fills placeholders and leaves unknown ones visible', () => {
    expect(fillTemplate('{a} and {b}', {a: 1})).toBe('1 and {b}');
    expect(unfilledPlaceholders('1 and {b}')).toEqual(['{b}']);
  });
});

describe('tour on a first visit', () => {
  const memory = (): KeyValueStore => {
    const data = new Map<string, string>();
    return {getItem: (key) => data.get(key) ?? null, setItem: (key, value) => void data.set(key, value)};
  };

  it('starts on a first visit and not after it was seen', () => {
    const store = memory();
    expect(shouldAutoStartTour(store)).toBe(true);
    expect(markTourSeen(store)).toBe(true);
    expect(store.getItem(TOUR_SEEN_KEY)).toBe('1');
    expect(shouldAutoStartTour(store)).toBe(false);
  });

  it('starts every time when storage is unavailable, without throwing', () => {
    const broken: KeyValueStore = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
    };
    expect(shouldAutoStartTour(null)).toBe(true);
    expect(shouldAutoStartTour(broken)).toBe(true);
    expect(markTourSeen(broken)).toBe(false);
  });
});
