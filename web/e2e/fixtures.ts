// Shared set-up for the browser tests: every page starts with the tour already seen (unless a test says otherwise),
// reduced motion (camera moves are cuts, so nothing waits on a flight), and a list of page errors and console errors
// that must be empty when the test ends. `shot` saves a screenshot under e2e/output/screenshots/ (gitignored).
import {test as base, expect, type Page, type TestInfo} from '@playwright/test';
import {mkdirSync, readFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';

export const SCREENSHOTS = join(dirname(fileURLToPath(import.meta.url)), 'output', 'screenshots');

interface Options {
  /** Skip the tour on first load (default true). */
  tourSeen: boolean;
  /** Simple or Trader view (default Simple). */
  viewMode: 'simple' | 'trader';
}

export const test = base.extend<Options & {errors: string[]}>({
  tourSeen: [true, {option: true}],
  viewMode: ['simple', {option: true}],
  // Reduced motion unless a test asks for motion (test.use({contextOptions: {reducedMotion: 'no-preference'}})).
  contextOptions: async ({contextOptions}, use) => use({...contextOptions, reducedMotion: contextOptions.reducedMotion ?? 'reduce'}),
  errors: [async ({page}, use) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(`pageerror: ${e.message}`));
    page.on('console', (m) => {
      // luma.gl's notes about the software GL driver are not the site's errors.
      if (m.type() === 'error' && !/luma\.gl|GL Driver|GPU stall/i.test(m.text())) errors.push(`console: ${m.text()}`);
    });
    await use(errors);
    expect(errors, 'page and console errors').toEqual([]);
  }, {auto: true}],
  page: async ({page, tourSeen, viewMode}, use) => {
    await page.addInitScript(([seen, mode]) => {
      try {
        if (seen) localStorage.setItem('nsgm.tour-seen', '1');
        localStorage.setItem('nsgm.view-mode', mode);
      } catch {
        // storage blocked: the site works without it
      }
    }, [tourSeen, viewMode] as const);
    await use(page);
  },
});

export {expect};

export const isPhone = (testInfo: TestInfo): boolean => testInfo.project.name === 'phone';

/**
 * Open a URL hash on a fresh load and wait for the site (not only the page) to be there. Through about:blank, so a
 * page already on the site really loads again (a goto that changes only the hash would not).
 */
export async function open(page: Page, hash: string): Promise<void> {
  await page.goto('about:blank');
  await page.goto(`./${hash}`);
  // role=tabpanel, not .tabpanel: the skeleton that shows while the data loads has the same classes (Skeleton.tsx).
  await expect(page.locator('[role=tabpanel]:not([hidden])')).toBeVisible({timeout: 60_000});
  await expect(page.locator('.skeleton')).toHaveCount(0);
}

/** Move to another hash in the same page (no reload, so the globe is not set up again). */
export async function go(page: Page, hash: string): Promise<void> {
  await page.evaluate((h) => {
    location.hash = h;
  }, hash.replace(/^#/, ''));
  await expect.poll(() => hashOf(page)).toBe(hash.replace(/^#/, ''));
}

/** Save a screenshot as e2e/output/screenshots/<project>-<name>.png. */
export async function shot(page: Page, testInfo: TestInfo, name: string): Promise<string> {
  mkdirSync(SCREENSHOTS, {recursive: true});
  const path = join(SCREENSHOTS, `${testInfo.project.name}-${name}.png`);
  await page.screenshot({path});
  return path;
}

/**
 * Whether today's price_outlook.json has a range: on a contract's last trading day it has none until the next close
 * (docs/analysis.md), and the site then says so instead of drawing the fan.
 */
export const outlookHasRange = (): boolean => {
  const file = JSON.parse(readFileSync(new URL('../../data/public/price_outlook.json', import.meta.url), 'utf8')) as {fan: unknown[]};
  return file.fan.length > 0;
};

/** The URL hash without "#". */
export const hashOf = (page: Page): Promise<string> => page.evaluate(() => location.hash.replace(/^#/, ''));
