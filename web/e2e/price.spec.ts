// The Price section (Phase 4.7): the outlook is a labelled range with its fan, in both views; the calculator shows no
// number and no band outside the data, as the simulator; the methods page has the outlook's section. One page load
// per project; the views are switched with the site's own buttons.
import {expect, go, isPhone, open, outlookHasRange, shot, test} from './fixtures';

test('the outlook is a labelled range; the calculator has no band outside the data', async ({page}, testInfo) => {
  await open(page, '#price');
  if (isPhone(testInfo)) {
    // The sheet at full height, so the block fits on the screen.
    const handle = page.locator('.sheet-handle');
    for (let i = 0; i < 2 && !(await handle.getAttribute('aria-label'))?.includes('full height'); i++) {
      await handle.tap();
      await page.waitForTimeout(300);
    }
    await expect(handle).toHaveAttribute('aria-label', /full height/);
  }
  const outlook = page.getByRole('region', {name: 'Price outlook'});
  await expect(outlook).toContainText('a range, not a prediction or advice');
  const range = outlookHasRange();
  await expect(outlook.locator('.outlook-lead')).toContainText(range ? 'This is a range, not a forecast of direction.' : 'No range for the');
  await expect(outlook.locator('.outlook-ranges tbody tr')).toHaveCount(2);
  await expect(outlook.locator('.fan-band')).toHaveCount(range ? 3 : 0);
  await expect(outlook).toContainText('unofficial');
  await expect(outlook).not.toContainText(/\bwill\b/i);
  await outlook.scrollIntoViewIfNeeded();
  await shot(page, testInfo, 'price-outlook-simple');

  const study = page.getByRole('region', {name: 'What happens to the price?'});
  const move = study.locator('.study-move');
  await expect(move.locator('.move-number')).toContainText('95% band');
  await study.getByLabel('Outage size').fill('120');
  await expect(move).toContainText(
    "Outside the data: the largest outage in the sample was 86 mcm/d (Kårstø, 23 Sep 2024). The model can't say what a 120 mcm/d outage would do.",
  );
  await expect(move.locator('.move-number')).toHaveCount(0);
  await expect(move).not.toContainText('95% band');
  await expect(move).not.toContainText('an illustration');
  await expect(move.locator('.sim-closest li')).toHaveCount(3);
  await move.scrollIntoViewIfNeeded();
  await shot(page, testInfo, 'price-calculator-outside');
  await study.getByLabel('Outage size').fill('40');
  await expect(move.locator('.move-number')).toContainText('95% band');
  await study.getByLabel('EU storage vs its 5-year average').fill('-40');
  await expect(move).toContainText('Outside the data: in the sample, EU storage was between');
  await expect(move.locator('.move-number')).toHaveCount(0);

  await page.getByRole('button', {name: 'Trader'}).click();
  await expect(outlook).toContainText('λ = 0.94');
  await expect(outlook.locator('.outlook-ranges thead th')).toHaveCount(4);
  await outlook.locator('.more-detail > summary').click();
  await expect(outlook.locator('.more-detail-body')).toContainText('Kupiec p');
  await expect(outlook.locator('.more-detail-body')).toContainText('The storage challenger');
  await outlook.scrollIntoViewIfNeeded();
  await shot(page, testInfo, 'price-outlook-trader');

  await go(page, '#methods');
  const methods = page.getByRole('region', {name: 'Price outlook'});
  await expect(methods.locator('.outlook-backtest tbody tr')).toHaveCount(6);
  await expect(methods.locator('.outlook-challenger tbody tr')).toHaveCount(2);
  await methods.scrollIntoViewIfNeeded();
  await shot(page, testInfo, 'methods-outlook');
});
