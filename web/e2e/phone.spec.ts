// The phone (390x844): the bottom sheet at peek shows the lead and ends on a clean line (Phase 4.6), a tap cycles
// peek → half → full, a drag snaps back, a new section raises the sheet and moves the map; screenshots at peek and half
// for Today, Storage and Simulate (Kollsnes). One page; sections by the URL hash.
import type {Page} from '@playwright/test';
import {expect, go, isPhone, open, shot, test} from './fixtures';

/** The sheet's height name, its px, which of the open section's blocks its bottom edge cuts through, the handle. */
const sheetState = (page: Page) =>
  page.evaluate(() => {
    const side = document.querySelector<HTMLElement>('.side')!;
    const panel = side.querySelector<HTMLElement>('.tabpanel:not([hidden])')!;
    const s = side.getBoundingClientRect();
    const cut: string[] = [];
    const blocks = panel.querySelectorAll<HTMLElement>(
      ':scope > .panel > details > summary, :scope > .panel > details > .panel-body > *, :scope > .panel > .panel-source',
    );
    for (const el of blocks) {
      const r = el.getBoundingClientRect();
      if (r.height > 0 && r.top < s.bottom - 1 && r.bottom > s.bottom + 1) cut.push(`${el.tagName.toLowerCase()}.${el.className}`);
    }
    const lead = panel.querySelector<HTMLElement>('.panel-lead, .about-lead, .sim-top p')?.getBoundingClientRect();
    return {
      height: side.className.match(/sheet-(\w+)/)?.[1],
      px: Math.round(s.height),
      cut,
      leadInside: lead ? lead.height > 0 && lead.top >= s.top && lead.bottom <= s.bottom : false,
      handle: document.querySelector('.sheet-handle')?.getAttribute('aria-label'),
    };
  });

/** Tap the handle until the sheet is at this height (the cycle is peek → half → full → peek). */
async function tapTo(page: Page, height: 'peek' | 'half' | 'full') {
  for (let i = 0; i < 3 && (await sheetState(page)).height !== height; i++) {
    await page.tap('.sheet-handle');
    await page.waitForTimeout(300);
  }
  await expect.poll(async () => (await sheetState(page)).height).toBe(height);
}

test.beforeEach(({}, testInfo) => {
  test.skip(!isPhone(testInfo), 'the sheet is the phone layout');
});

test('peek ends on a clean line and shows the lead; half; screenshots', async ({page}, testInfo) => {
  await open(page, '#today');
  for (const [name, hash] of [['today', '#today'], ['storage', '#storage'], ['simulate-kollsnes', '#sim=kollsnes&d=3']] as const) {
    await go(page, hash);
    await tapTo(page, 'peek');
    const peek = await sheetState(page);
    expect(peek.cut, `${name}: blocks cut by the sheet edge at peek`).toEqual([]);
    expect(peek.px, name).toBeLessThanOrEqual(184);
    if (name !== 'simulate-kollsnes') expect(peek.leadInside, `${name}: the lead at peek`).toBe(true);
    await shot(page, testInfo, `${name}-peek`);
    await tapTo(page, 'half');
    await page.waitForTimeout(500); // the camera re-centres above the sheet (400 ms)
    await shot(page, testInfo, `${name}-half`);
  }
});

test('the simulation banner does not overlap the headline or the map key (Phase 4.7)', async ({page}, testInfo) => {
  // Three widths, because the headline wraps differently; one page.
  await open(page, '#sim=kollsnes&d=3');
  const banner = page.locator('.sim-banner');
  await expect(banner).toContainText('Kollsnes offline');
  for (const width of [360, 390, 430]) {
    await page.setViewportSize({width, height: 844});
    const b = (await banner.boundingBox())!;
    for (const other of ['.headline', '.legend-fold > summary', '.topbar', '.side']) {
      const o = (await page.locator(other).boundingBox())!;
      const apart = b.y + b.height <= o.y || o.y + o.height <= b.y || b.x + b.width <= o.x || o.x + o.width <= b.x;
      expect(apart, `${width} px: banner ${JSON.stringify(b)}, ${other} ${JSON.stringify(o)}`).toBe(true);
    }
    expect(b.x + b.width, `${width} px: inside the screen`).toBeLessThanOrEqual(width);
    if (width === 390) await shot(page, testInfo, 'simulate-banner');
  }
});

test('"View as table" is clear of the sheet at peek and half, and hidden at full', async ({page}, testInfo) => {
  await open(page, '#price');
  const button = page.getByRole('button', {name: 'View as table'});
  for (const [hash, name] of [['#price', 'price'], ['#storage', 'storage']] as const) {
    await go(page, hash);
    for (const height of ['peek', 'half'] as const) {
      await tapTo(page, height);
      // Polled: the sheet's height is animated without reduced motion, and peek is measured after a section opens.
      await expect.poll(async () => {
        const b = (await button.boundingBox())!;
        const side = (await page.locator('.side').boundingBox())!;
        return Math.round(side.y - (b.y + b.height));
      }, `${name}, ${height}: px between the button and the sheet`).toBeGreaterThanOrEqual(4);
      // On top at its own four corners and centre: nothing covers it.
      expect(await button.evaluate((el) => {
        const r = el.getBoundingClientRect();
        return [[r.left + 3, r.top + 3], [r.right - 3, r.top + 3], [r.left + 3, r.bottom - 3], [r.right - 3, r.bottom - 3], [r.left + r.width / 2, r.top + r.height / 2]]
          .every(([x, y]) => document.elementFromPoint(x!, y!) === el);
      }), `${name}, ${height}: the whole button can be tapped`).toBe(true);
      if (name === 'price') await shot(page, testInfo, `view-as-table-${height}`);
    }
  }
  await button.tap();
  await expect(page.locator('dialog[open]')).toBeVisible();
  await page.keyboard.press('Escape');
  await tapTo(page, 'full');
  await expect(button).toBeHidden();
});

test('a tap cycles the heights, a drag snaps, a new section raises the sheet and moves the map', async ({page}) => {
  await open(page, '');
  const first = await sheetState(page);
  expect([first.height, first.handle]).toEqual(['peek', 'Section panel: lead only. Show more']);
  await page.tap('.sheet-handle');
  await expect.poll(async () => (await sheetState(page)).handle).toBe('Section panel: half height. Show all');
  await page.tap('.sheet-handle');
  await expect.poll(async () => (await sheetState(page)).handle).toBe('Section panel: full height. Show the map');
  expect((await sheetState(page)).leadInside).toBe(true);
  // Drag the handle 550 px down: it snaps to peek.
  const h = (await page.locator('.sheet-handle').boundingBox())!;
  await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2);
  await page.mouse.down();
  for (let i = 1; i <= 10; i++) await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2 + i * 55);
  await page.mouse.up();
  await expect.poll(async () => (await sheetState(page)).height).toBe('peek');
  // A new section from the tab bar: the sheet rises to half and the map goes to Europe.
  await page.tap('#tab-storage');
  await expect.poll(async () => (await sheetState(page)).height).toBe('half');
  await expect(page.locator('.map')).toHaveAttribute('data-camera', 'europe');
});
