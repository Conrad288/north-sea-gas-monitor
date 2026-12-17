// The simulator in the browser (Phase 4.6): every preset renders a sentence and its link; Kollsnes (158.3 mcm/d) is
// outside the data, so the price block has no number and no band; inside the data (Nyhamna, 2 weeks) it has both;
// both list the closest real outages; a #sim= link round-trips through the inputs and a reload.
import {PRESETS, encodeScenario} from '../src/sim/scenario';
import {expect, go, hashOf, isPhone, open, shot, test} from './fixtures';

test('every preset renders a sentence, and its link', async ({page}, testInfo) => {
  test.skip(isPhone(testInfo), 'the same panel on a phone; the presets are clicked once, at desktop size');
  await open(page, '#simulate');
  for (const preset of PRESETS) {
    await page.locator('.sim-preset', {hasText: preset.label}).click();
    await expect.poll(() => hashOf(page), preset.id).toBe(encodeScenario(preset.scenario));
    const sentence = page.locator('.sim-sentence');
    await expect(sentence, preset.id).toHaveText(/^If .+ (were offline|ran .+ harder) for /);
    await expect(sentence).not.toHaveText(/\bwill\b/i);
    await expect(page.locator('.sim-preset[aria-pressed=true]')).toHaveText(preset.label);
  }
});

test('outside the data (Kollsnes 3 days): no number, no band; inside (Nyhamna 2 weeks): a band', async ({page}, testInfo) => {
  await open(page, '#sim=kollsnes&d=3');
  const price = page.locator('.sim-price');
  await expect(price).toHaveClass(/sim-price-outside/);
  await expect(price).toContainText(
    "Outside the data: the largest outage in the sample was 86 mcm/d (Kårstø, 23 Sep 2024). The model can't say what a 158.3 mcm/d outage would do.",
  );
  await expect(price.locator('.move-number')).toHaveCount(0);
  await expect(price).not.toContainText('95% band');
  await expect(price.locator('.sim-closest li')).toHaveCount(3);
  await expect(page.locator('.sim-flags')).toContainText('no price range is shown');
  await price.scrollIntoViewIfNeeded();
  await shot(page, testInfo, 'simulate-kollsnes-price');

  await go(page, '#sim=nyhamna&d=14');
  await expect(page.locator('.sim-sentence')).toContainText('Nyhamna');
  await expect(price).not.toHaveClass(/sim-price-outside/);
  await expect(price.locator('.move-number')).toContainText('%');
  await expect(price).toContainText('95% band');
  await expect(price.locator('.sim-closest li')).toHaveCount(3);
  await expect(price).not.toContainText('Outside the data');
});

test('a #sim= link round-trips through the inputs and a reload', async ({page}, testInfo) => {
  test.skip(isPhone(testInfo), 'the URL code is the same on a phone');
  await open(page, '#sim=nyhamna&d=14');
  await expect(page.locator('.sim-sentence')).toContainText('for 14 days');
  await page.getByLabel('For', {exact: true}).fill('5');
  await expect.poll(() => hashOf(page)).toBe('sim=nyhamna&d=5');
  await page.locator('.sim-settings summary').click();
  await page.getByLabel('EU landing points only').check();
  await expect.poll(() => hashOf(page)).toBe('sim=nyhamna&d=5&eu=1');
  await expect(page.locator('.sim-sentence')).toContainText(' EU storage would be ');
  await page.reload();
  await expect(page.locator('.sim-sentence')).toContainText('for 5 days', {timeout: 60_000});
  await expect(page.getByLabel('For', {exact: true})).toHaveValue('5');
  await expect(page.getByLabel('EU landing points only')).toBeChecked();
  expect(await hashOf(page)).toBe('sim=nyhamna&d=5&eu=1');
});
