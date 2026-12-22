// Above the fold at 1366x768 (Phase 4.5, docs/design.md "Navigation"): for each section, the lead sentence, the main
// number and the main chart (and the price outlook's, Phase 4.7) are inside the window without scrolling the panel, in both views. One page per view;
// the sections are reached by the URL hash.
import {expect, go, isPhone, open, outlookHasRange, shot, test} from './fixtures';

const SECTIONS = [
  {name: 'today', hash: '#today', lead: '.panel-lead', number: '.panel-summary', chart: 'figure.chart'},
  {name: 'storage', hash: '#storage', lead: '.panel-lead', number: '.panel-summary', chart: 'figure.chart'},
  {name: 'price', hash: '#price', lead: '.panel-lead', number: '.panel-summary', chart: 'figure.chart'},
  {name: 'price outlook', hash: '#price', lead: '.outlook-lead', number: '.outlook-lead .num', chart: '.outlook-fan'},
  {name: 'simulate, Kollsnes', hash: '#sim=kollsnes', lead: '.sim-sentence', number: null, chart: 'figure.chart'},
  {name: 'simulate, no asset yet', hash: '#simulate', lead: '.sim-top p', number: null, chart: '.sim-presets'},
  {name: 'about', hash: '#about', lead: '.about-lead', number: null, chart: '.about-keys'},
] as const;

for (const viewMode of ['simple', 'trader'] as const) {
  test.describe(`${viewMode} view`, () => {
    test.use({viewMode});
    test('every section: lead, number and chart above the fold', async ({page}, testInfo) => {
      test.skip(isPhone(testInfo), 'the fold is a 1366x768 rule');
      await open(page, '#today');
      for (const s of SECTIONS) {
        if (s.name === 'price outlook' && !outlookHasRange()) continue;
        await go(page, s.hash);
        const panel = page.locator('.tabpanel:not([hidden])');
        for (const selector of [s.lead, s.number, s.chart]) {
          if (!selector) continue;
          const element = panel.locator(selector).first();
          await expect(element, `${s.name}: ${selector}`).toBeVisible();
          const box = (await element.boundingBox())!;
          const where = `${s.name}: ${selector} at ${JSON.stringify(box)}`;
          expect(box.y, where).toBeGreaterThanOrEqual(0);
          expect(box.x, where).toBeGreaterThanOrEqual(0);
          expect(box.y + box.height, where).toBeLessThanOrEqual(768);
          expect(box.x + box.width, where).toBeLessThanOrEqual(1366);
        }
        expect(await panel.evaluate((el) => el.scrollTop), `${s.name}: the panel is not scrolled`).toBe(0);
        if (s.name === 'price outlook') await shot(page, testInfo, `fold-price-${viewMode}`);
      }
    });
  });
}
