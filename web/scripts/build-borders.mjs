// Builds the committed web/public/geo/borders-50m-europe.geojson from a Natural Earth file you downloaded yourself.
// Not part of `npm run build` (like build-geo.mjs). Source, version and checksum: web/public/geo/SOURCE.md.
//
// Usage (from web/, Node 22.18 or later, which runs the .ts import as it is):
//   node scripts/build-borders.mjs <ne_50m_admin_0_boundary_lines_land.geojson>
//
// Keeps the "International boundary" lines and, of those, only the stretches inside the map's spotlight: beyond it the
// base map is almost black, so a border there would be bytes nobody sees.
import {readFileSync, writeFileSync} from 'node:fs';
import {arcDistanceKm, SPOTLIGHT} from '../src/map/spotlight.ts';

const [source] = process.argv.slice(2);
if (!source) {
  console.error('usage: node scripts/build-borders.mjs <ne_50m_admin_0_boundary_lines_land.geojson>');
  process.exit(1);
}
const round = (value) => Math.round(value * 1000) / 1000; // 0.001 degree, as build-geo.mjs
const lines = [];
for (const {geometry, properties} of JSON.parse(readFileSync(source, 'utf8')).features) {
  if (properties.FEATURECLA !== 'International boundary (verify)') continue;
  for (const line of geometry.type === 'LineString' ? [geometry.coordinates] : geometry.coordinates) {
    let run = [];
    for (const point of line) {
      if (arcDistanceKm(point) <= SPOTLIGHT.darkKm) run.push([round(point[0]), round(point[1])]);
      else {
        if (run.length >= 2) lines.push(run);
        run = [];
      }
    }
    if (run.length >= 2) lines.push(run);
  }
}
const text = JSON.stringify({
  type: 'FeatureCollection',
  features: [{type: 'Feature', properties: {}, geometry: {type: 'MultiLineString', coordinates: lines}}],
});
writeFileSync(new URL('../public/geo/borders-50m-europe.geojson', import.meta.url), text);
console.log(`borders-50m-europe.geojson: ${lines.length} lines, ${text.length} bytes`);
