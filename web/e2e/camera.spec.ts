// Where the map opens (Phase 4.6): a section opened by its link gets its own view from the start, so #storage and
// #price land on Europe with no stop over the North Sea; with motion they fly there, under reduced motion they jump.
// The map element's data-camera names the last camera target (GlobeMap.tsx); an init script logs every value.
import type {Page} from '@playwright/test';
import {expect, isPhone, test} from './fixtures';

const CASES = [
  {hash: '#storage', view: 'europe', motion: 'reduce'},
  {hash: '#storage', view: 'europe', motion: 'no-preference'},
  {hash: '#price', view: 'europe', motion: 'reduce'},
  {hash: '#today', view: 'north-sea', motion: 'reduce'},
] as const;

async function logCamera(page: Page) {
  await page.addInitScript(() => {
    const log: string[] = [];
    (window as unknown as {cameraLog: string[]}).cameraLog = log;
    window.setInterval(() => {
      const kind = document.querySelector('.map')?.getAttribute('data-camera');
      if (kind && log[log.length - 1] !== kind) log.push(kind);
    }, 20);
  });
}

for (const c of CASES) {
  test.describe(`${c.hash}, motion ${c.motion}`, () => {
    test.use({contextOptions: {reducedMotion: c.motion}});
    test(`opens on ${c.view}`, async ({page}, testInfo) => {
      test.skip(isPhone(testInfo), 'the same code on a phone; checked once, at desktop size');
      await logCamera(page);
      await page.goto(`./${c.hash}`);
      await expect(page.locator('.map')).toHaveAttribute('data-camera', c.view, {timeout: 60_000});
      await page.waitForTimeout(c.motion === 'reduce' ? 300 : 3000); // past the opening flight
      const log = await page.evaluate(() => (window as unknown as {cameraLog: string[]}).cameraLog);
      expect(log.filter((kind) => kind !== 'opening'), 'every camera target since the page opened').toEqual([c.view]);
    });
  });
}
