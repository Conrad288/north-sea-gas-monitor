// The interface's small interactions (Phase 4.8, docs/design.md "Motion"): the search opens and closes, the pill follows
// the arrow keys, "Copy link" confirms, and nothing jumps while the page loads. Only the loading test has motion on:
// with the particles moving in software WebGL (no GPU on CI) the page is too busy to answer a key within the time limit.
import type {Page} from '@playwright/test';
import {expect, isPhone, open, test} from './fixtures';

const pillOffset = (page: Page) =>
  page.evaluate(() => {
    const pill = document.querySelector('.tabs .pill')!.getBoundingClientRect();
    const tab = document.querySelector('[role=tab][aria-selected=true]')!.getBoundingClientRect();
    return Math.max(Math.abs(pill.left - tab.left), Math.abs(pill.width - tab.width));
  });

test.describe('with motion', () => {
  test.use({contextOptions: {reducedMotion: 'no-preference'}});

  test('nothing jumps on load: cumulative layout shift under 0.1', async ({page}) => {
    await page.addInitScript(() => {
      const w = window as unknown as {shifts: {value: number; nodes: string[]}[]};
      w.shifts = [];
      new PerformanceObserver((list) => {
        for (const e of list.getEntries() as unknown as {value: number; hadRecentInput: boolean; sources?: {node?: Element}[]}[]) {
          if (!e.hadRecentInput) w.shifts.push({value: e.value, nodes: (e.sources ?? []).map((s) => String((s.node as Element | undefined)?.className))});
        }
      }).observe({type: 'layout-shift', buffered: true});
    });
    // Slow data files, so the skeleton is really there first.
    await page.route('**/data/*.json', async (route) => {
      await new Promise((done) => setTimeout(done, 400));
      await route.continue();
    });
    await page.goto('./#today');
    await expect(page.locator('.skeleton')).toBeVisible();
    await expect(page.locator('.panel-lead').first()).toBeVisible();
    await expect(page.locator('.headline h1')).toBeVisible({timeout: 60_000});
    await expect(page.locator('.skeleton')).toHaveCount(0);
    await page.waitForTimeout(1000);
    const shifts = await page.evaluate(() => (window as unknown as {shifts: {value: number; nodes: string[]}[]}).shifts);
    expect(shifts.reduce((sum, s) => sum + s.value, 0), JSON.stringify(shifts)).toBeLessThan(0.1);
  });
});

test('the pill follows the arrow keys; the search opens and closes', async ({page}, testInfo) => {
  test.skip(isPhone(testInfo), 'keys at desktop size');
  await open(page, '#today');
  await page.focus('#tab-today');
  for (const key of ['ArrowRight', 'ArrowRight', 'End', 'ArrowLeft', 'Home']) {
    await page.keyboard.press(key);
    await expect.poll(() => pillOffset(page), key).toBeLessThan(1);
  }

  const box = page.locator('#asset-search');
  const button = page.getByRole('button', {name: /^Find an asset/});
  await expect(box).toHaveCount(0);
  // "/" opens it, empty; Escape closes it and leaves the focus on the button.
  await page.keyboard.press('/');
  await expect(box).toBeFocused();
  await expect(box).toHaveValue('');
  await page.keyboard.press('Escape');
  await expect(box).toHaveCount(0);
  await expect(button).toBeFocused();
  // Enter opens it too; left empty, it closes; left with a query, it stays.
  await page.keyboard.press('Enter');
  await expect(box).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(box).toHaveCount(0);
  await button.click();
  await page.keyboard.type('troll');
  await expect(page.locator('#asset-results')).toBeVisible();
  await page.keyboard.press('Tab');
  await expect(box).toHaveValue('troll');
  await box.focus();
  await page.keyboard.press('Escape');
  await expect(box).toHaveCount(0);
});

test('"Copy link" copies the scenario and says so for a moment', async ({page, context, baseURL}, testInfo) => {
  test.skip(isPhone(testInfo), 'the same button on a phone');
  await context.grantPermissions(['clipboard-read', 'clipboard-write'], {origin: new URL(baseURL!).origin});
  await open(page, '#sim=nyhamna&d=14');
  const button = page.locator('.copy-link');
  const before = (await button.boundingBox())!;
  await button.click();
  await expect(button.locator('.shown')).toHaveText('Link copied ✓');
  await expect(page.locator('.copy-link + [aria-live]')).toHaveText('Link copied');
  expect((await button.boundingBox())!.width).toBeCloseTo(before.width, 0);
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('#sim=nyhamna&d=14');
  await expect(button.locator('.shown')).toHaveText('Copy link');
});

test('reduced motion: nothing on the page animates', async ({page}) => {
  await open(page, '#sim=nyhamna&d=14');
  await expect(page.locator('.sim-sentence')).toBeVisible({timeout: 60_000});
  await page.locator('.sim-preset').first().click();
  await page.locator('#tab-storage').click();
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
  await expect.poll(() => pillOffset(page)).toBeLessThan(1);
});
