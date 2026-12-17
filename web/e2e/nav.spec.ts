// The hash router and the keys (Phase 4.5): tiles, number keys, the WAI-ARIA tab keys, Back / Forward / reload, typing
// in a field, the simulator keeping its scenario, old links, a dialog swallowing the keys, the tile as-of, the skip
// link. The Phase 4.5 "nav smoke" check, as assertions.
import {expect, hashOf, isPhone, open, test} from './fixtures';

const selectedTab = (page: import('@playwright/test').Page) => page.locator('[role=tab][aria-selected=true]');

test('tiles, keys, tabs and history move between sections', async ({page}, testInfo) => {
  test.skip(isPhone(testInfo), 'keyboard and tiles at desktop size');
  await open(page, '');
  await expect(selectedTab(page)).toHaveText(/Today/);
  await page.click('[data-tile=storage]');
  expect(await hashOf(page)).toBe('storage');
  await expect(selectedTab(page)).toHaveText(/Storage/);
  await page.keyboard.press('3');
  expect(await hashOf(page)).toBe('price');
  await page.focus('#tab-price');
  await page.keyboard.press('ArrowRight');
  expect(await hashOf(page)).toBe('simulate');
  await expect(page.locator('#tab-simulate')).toBeFocused();
  await page.keyboard.press('End');
  expect(await hashOf(page)).toBe('about');
  await page.keyboard.press('Home');
  expect(await hashOf(page)).toBe('today');
  await page.goBack();
  await expect.poll(() => hashOf(page)).toBe('about');
  await page.goBack();
  await expect.poll(() => hashOf(page)).toBe('simulate');
  await page.goForward();
  await expect.poll(() => hashOf(page)).toBe('about');
  await page.reload();
  await expect(selectedTab(page)).toHaveText(/About/);
});

test('typing in a field types, and the simulator keeps its scenario', async ({page}, testInfo) => {
  test.skip(isPhone(testInfo), 'keyboard at desktop size');
  await open(page, '#simulate');
  const input = page.locator('.tabpanel:not([hidden]) input').first();
  await input.focus();
  await page.keyboard.type('1 2');
  await expect(input).toHaveValue('1 2');
  expect(await hashOf(page)).toBe('simulate'); // "1" and "2" did not switch sections
  await page.keyboard.press('Escape');
  await page.locator('.sim-preset').first().click();
  expect(await hashOf(page)).toBe('sim=kollsnes&d=3');
  await page.click('#tab-today');
  expect(await hashOf(page)).toBe('today');
  await page.click('#tab-simulate');
  expect(await hashOf(page)).toBe('sim=kollsnes&d=3');
  await page.click('text=← Back to live');
  expect(await hashOf(page)).toBe('today');
});

test('old links still work: #methods and #sim=', async ({page}) => {
  await page.goto('./#methods');
  await expect(page.locator('h1').first()).toHaveText(/What happens to the price\?/);
  await open(page, '#sim=kollsnes&d=3');
  await expect(selectedTab(page)).toHaveText(/Simulate/);
  await expect(page.locator('.sim-sentence')).toHaveText(/^If Kollsnes were offline for 3 days/);
});

test('a dialog keeps the number keys; a tile shows its source and as-of; the skip link', async ({page}, testInfo) => {
  test.skip(isPhone(testInfo), 'hover and keys at desktop size');
  await open(page, '#about');
  await page.click('text=Glossary');
  await page.keyboard.press('2');
  expect(await hashOf(page)).toBe('about');
  await page.keyboard.press('Escape');
  await page.hover('[data-tile=ttf]');
  const asOf = page.locator('[data-tile=ttf] + .tile-asof');
  await expect(asOf).toBeVisible();
  await expect(asOf).toContainText('TTF front-month');
  await open(page, '#storage');
  await page.keyboard.press('Tab');
  await expect(page.locator('.skip-link')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('#panel-storage')).toBeFocused();
});
