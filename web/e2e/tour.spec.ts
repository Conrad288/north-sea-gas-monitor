// The tour (Phase 2.5, 4.5): four cards on a first visit, each pointing at its tile and tab; Done closes it, removes
// every highlight and returns focus to "Take the tour".
import {expect, shot, test} from './fixtures';

test.use({tourSeen: false});

const CARDS = [
  {title: "Norway was the EU's top gas supplier in 2025", tiles: ['norway'], tabs: ['tab-today']},
  {title: 'Gas flows to 7 landing points', tiles: [], tabs: ['tab-today']},
  {title: 'When a field or plant goes offline', tiles: ['outages'], tabs: ['tab-today']},
  {title: 'Why traders care', tiles: ['storage', 'ttf'], tabs: ['tab-storage', 'tab-price', 'tab-simulate']},
];

test('four cards, each pointing at its tile and tab', async ({page}, testInfo) => {
  await page.goto('./');
  const tour = page.locator('.tour');
  await expect(tour).toBeVisible({timeout: 60_000}); // after the first frames of a fresh page
  for (const [i, card] of CARDS.entries()) {
    await expect(tour.locator('h2')).toHaveText(card.title);
    const tiles = await page.locator('.tile-item.tour-highlight .tile').evaluateAll((els) => els.map((el) => (el as HTMLElement).dataset.tile));
    const tabs = await page.locator('.tab.tour-highlight').evaluateAll((els) => els.map((el) => el.id));
    expect(tiles, `card ${i + 1} tiles`).toEqual(card.tiles);
    expect(tabs, `card ${i + 1} tabs`).toEqual(card.tabs);
    await shot(page, testInfo, `tour-${i + 1}`);
    await page.click('.tour-next');
  }
  await expect(tour).toHaveCount(0);
  await expect(page.locator('.tour-highlight')).toHaveCount(0);
  await expect(page.locator('.toolbar-button', {hasText: 'Take the tour'})).toBeFocused();
});
