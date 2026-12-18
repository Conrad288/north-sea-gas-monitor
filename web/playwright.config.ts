// The browser checks (Phase 4.6d, docs/frontend.md "Browser tests"): Playwright, Chromium only, against the
// production build served by `vite preview`. `npm run e2e` builds first; this config starts the preview server.
// Screenshots and traces go to e2e/output/ (gitignored).
import {defineConfig, devices} from '@playwright/test';

const PORT = 4180; // not vite's 4173/5173, so a preview or dev server left running does not get in the way
const CI = Boolean(process.env.CI);

export default defineConfig({
  testDir: 'e2e',
  outputDir: 'e2e/output/test-results',
  fullyParallel: true,
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  // CI: 2 workers per job, and ci.yml splits the suite into 2 shards (2 jobs side by side). The globe is drawn in
  // software, so browsers compete for the CPU: 4 workers on one 4-vCPU runner ran past the job's 10 min limit, and 2
  // workers in one job took 6.8 min.
  workers: CI ? 2 : undefined,
  // A fresh page compiles the globe's shaders in software first (about 10 s on a laptop): tests load as few pages as
  // they can and move between sections by the URL hash.
  timeout: 120_000,
  expect: {timeout: 20_000},
  reporter: CI ? [['list'], ['github']] : [['list']],
  use: {
    baseURL: `http://localhost:${PORT}/`,
    // No GPU on CI runners: deck.gl draws with WebGL through SwiftShader, which Chromium allows only with this flag.
    // Not --use-angle=swiftshader as well: with it every frame took about 2.4 s instead of 35 ms (measured
    // 2026-12-17), and every click waits for frames.
    launchOptions: {args: ['--enable-unsafe-swiftshader']},
    navigationTimeout: 60_000,
    actionTimeout: 20_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {name: 'desktop', use: {...devices['Desktop Chrome'], viewport: {width: 1366, height: 768}}},
    {
      name: 'phone',
      // Device scale 1, not a phone's 2 or 3: the layout is the same, and software WebGL draws a quarter of the pixels.
      use: {...devices['Desktop Chrome'], viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true, deviceScaleFactor: 1},
    },
  ],
  webServer: {
    command: `npx vite preview --port ${PORT} --strictPort`,
    url: `http://localhost:${PORT}/`,
    reuseExistingServer: !CI,
    timeout: 60_000,
  },
});
