// Copies the pipeline's public data into the site: data/public/*.json and network.geojson -> web/public/data/.
// Runs before `npm run dev` and `npm run build` (the predev/prebuild scripts in package.json).
//
// Why a copy: Vite serves and bundles only what is inside web/, and data/public/ (written by the Python pipeline
// and the Actions bot) stays the single source of truth. web/public/data/ is a build copy and is gitignored.
// Fails loudly if a file is missing: a site built without its data would show nothing useful.
import {copyFileSync, existsSync, mkdirSync, readdirSync, rmSync} from 'node:fs';

const SOURCE = new URL('../../data/public/', import.meta.url);
const TARGET = new URL('../public/data/', import.meta.url);
// The files the site always fetches (src/data/load.ts). Missing one of these stops the build. Optional files
// (prices.json) are copied when present and fetched only when meta.json lists their dataset.
const REQUIRED = ['flows.json', 'meta.json', 'network.geojson', 'nominations.json', 'outages.json', 'storage.json'];

if (!existsSync(SOURCE)) {
  console.error(`copy-data: ${SOURCE.pathname} not found; run from the repository's web/ folder`);
  process.exit(1);
}
const files = readdirSync(SOURCE).filter((name) => name.endsWith('.json') || name === 'network.geojson');
const missing = REQUIRED.filter((name) => !files.includes(name));
if (missing.length) {
  console.error(`copy-data: missing in data/public/: ${missing.join(', ')}`);
  process.exit(1);
}

// Start from an empty folder, so a file deleted from data/public/ does not live on in the site.
rmSync(TARGET, {recursive: true, force: true});
mkdirSync(TARGET, {recursive: true});
for (const name of files) copyFileSync(new URL(name, SOURCE), new URL(name, TARGET));
console.log(`copy-data: ${files.length} files -> web/public/data/ (${files.join(', ')})`);
