// Find an asset (Phase 4.5): "/" focuses the search, typing lists results, Enter picks and the card opens with what
// the site knows; a schematic link leads to its pipeline; "Simulate this" opens the simulator on the asset.
import {expect, hashOf, isPhone, open, shot, test} from './fixtures';

test('search, card and "Simulate this"', async ({page}, testInfo) => {
  await open(page, '#storage');
  const search = page.locator('#asset-search');
  if (isPhone(testInfo)) await page.getByRole('button', {name: /^Find an asset/}).tap();
  else await page.keyboard.press('/');
  await expect(search).toBeFocused();
  await page.keyboard.type('dorn');
  const options = page.locator('#asset-results [role=option]');
  await expect(options.first()).toHaveText('Dornum landing point');
  await page.keyboard.press('Enter');
  const card = page.locator('.asset-card');
  await expect(card).toBeVisible();
  await expect(card).toContainText('Dornum');
  await expect(card).toContainText('Nominated today');
  await expect(card).toContainText('Simulate this');
  expect(await hashOf(page)).toBe('storage'); // picking an asset does not change the section
  await shot(page, testInfo, 'asset-card');

  await search.fill('');
  await search.focus();
  await page.keyboard.type('europipe ii to dornum');
  await expect(options).toHaveText(['Europipe II pipeline']); // the schematic link leads to its pipeline

  await search.fill('');
  await search.focus();
  await page.keyboard.type('kolls');
  await page.keyboard.press('Enter');
  await expect(card).toContainText('Kollsnes');
  await expect(card).toContainText('158.3 mcm/d');
  await card.locator('.simulate-button').click();
  await expect.poll(() => hashOf(page)).toBe('sim=kollsnes&d=3');
  await expect(page.locator('[role=tab][aria-selected=true]')).toHaveText(/Simulate/);
  await expect(card).toHaveCount(0);
  await expect(page.locator('.sim-sentence')).toHaveText(/^If Kollsnes were offline/);
});
