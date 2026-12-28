// The map itself (Phase 4.8): "Back to Europe" appears only once Europe has left the view, works from the keyboard,
// and leaves the keyboard on the map.
import {expect, isPhone, open, shot, test} from './fixtures';

test('"Back to Europe" appears when Europe is out of view and brings it back', async ({page}, testInfo) => {
  test.skip(isPhone(testInfo), 'the same code on a phone; a mouse drag is a desktop gesture');
  await open(page, '#storage'); // Europe: zoomed out, so a drag goes further
  const map = page.locator('.map');
  await expect(map).toHaveAttribute('data-camera', 'europe', {timeout: 60_000});
  const back = page.getByRole('button', {name: 'Back to Europe'});
  await expect(back).toHaveCount(0);
  await shot(page, testInfo, 'map-lit');
  // Drag the globe until Europe has gone. One long step a drag: every step waits for a frame, slow in software WebGL.
  for (let i = 0; i < 8 && !(await back.count()); i++) {
    await page.mouse.move(330, 480);
    await page.mouse.down();
    await page.mouse.move(900, 480, {steps: 2});
    await page.mouse.up();
  }
  await expect(back).toBeVisible();
  await shot(page, testInfo, 'map-back-to-europe');
  await back.focus();
  await page.keyboard.press('Enter');
  await expect(back).toHaveCount(0);
  await expect(map).toHaveAttribute('data-camera', 'europe');
  await expect(map).toBeFocused();
});
