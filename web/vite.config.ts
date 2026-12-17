import {defineConfig, loadEnv} from 'vite';
import react from '@vitejs/plugin-react';

// `base` is the URL path the site is served under. Locally it is "/". On GitHub Pages it will be the repo name,
// e.g. BASE_PATH=/north-sea-gas-monitor/ npm run build. The app fetches its data relative to it
// (import.meta.env.BASE_URL in src/data/load.ts), so the same build works under any sub-path.
export default defineConfig(({mode}) => {
  // Prefix '' loads every variable, from .env files in web/ and from the shell, not only VITE_* ones.
  const env = loadEnv(mode, '.', '');
  return {
    base: env.BASE_PATH || '/',
    plugins: [react()],
    build: {
      // deck.gl is one large chunk by nature (about 1.2 MB raw, 0.34 MB gzip in Phase 2.2). Vite's default warning
      // at 500 kB would fire on every build; warn instead if a chunk grows past 1.5 MB raw.
      chunkSizeWarningLimit: 1500,
    },
    // vitest: the unit tests in src/ only; web/e2e/ is Playwright's (npm run e2e).
    test: {include: ['src/**/*.test.{ts,tsx}']},
  };
});
