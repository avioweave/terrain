import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Heightfield } from '../src/heightfield.js';
import { importCorrections, lonLatToLocal } from '../src/corrections.js';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const crookedRunPath = path.join(__dirname, '..', 'configs', 'corrections', 'raw', 'crooked-run-bridge.geojson');

test('lonLatToLocal maps the origin to (0,0)', () => {
  const [x, z] = lonLatToLocal(-78.18, 38.95, -78.18, 38.95);
  assert.ok(Math.abs(x) < 1e-6);
  assert.ok(Math.abs(z) < 1e-6);
});

test('lonLatToLocal: east is +X, north is -Z (three.js convention)', () => {
  const [xEast] = lonLatToLocal(-78.17, 38.95, -78.18, 38.95); // lon increases = east
  assert.ok(xEast > 0);
  const [, zNorth] = lonLatToLocal(-78.18, 38.96, -78.18, 38.95); // lat increases = north
  assert.ok(zNorth < 0);
});

test('importCorrections requires an origin', () => {
  const hf = new Heightfield(10, 10, 5);
  assert.throws(() => importCorrections(hf, { type: 'FeatureCollection', features: [] }, {}));
});

test('importCorrections pulls terrain toward a Point feature elevation', () => {
  const hf = new Heightfield(40, 40, 5, { originX: -100, originZ: -100 });
  hf.data.fill(200); // way off from the survey point on purpose
  const geojson = {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        properties: { elevation_m: 140, radius_m: 20 },
        geometry: { type: 'Point', coordinates: [-78.18, 38.95] },
      },
    ],
  };
  const summary = importCorrections(hf, geojson, { origin: { lon: -78.18, lat: 38.95 }, strength: 1 });
  assert.equal(summary.applied, 1);
  const [x, z] = lonLatToLocal(-78.18, 38.95, -78.18, 38.95);
  const corrected = hf.sampleWorld(x, z);
  assert.ok(Math.abs(corrected - 140) < 1, `expected ~140 at the correction point, got ${corrected}`);
});

test('importCorrections leaves terrain far outside any feature radius untouched', () => {
  const hf = new Heightfield(200, 200, 5, { originX: -500, originZ: -500 });
  hf.data.fill(77);
  const geojson = {
    type: 'FeatureCollection',
    features: [{ type: 'Feature', properties: { elevation_m: 1000, radius_m: 5 }, geometry: { type: 'Point', coordinates: [-78.18, 38.95] } }],
  };
  importCorrections(hf, geojson, { origin: { lon: -78.18, lat: 38.95 } });
  assert.equal(hf.get(0, 0), 77);
});

test('importCorrections skips features with no elevation property', () => {
  const hf = new Heightfield(10, 10, 5);
  const geojson = {
    type: 'FeatureCollection',
    features: [{ type: 'Feature', properties: { note: 'no elevation here' }, geometry: { type: 'Point', coordinates: [0, 0] } }],
  };
  const summary = importCorrections(hf, geojson, { origin: { lon: 0, lat: 0 } });
  assert.equal(summary.applied, 0);
  assert.equal(summary.skipped, 1);
});

test('the real Crooked Run field/survey GeoJSON test case imports cleanly', () => {
  const geojson = JSON.parse(readFileSync(crookedRunPath, 'utf8'));
  const hf = new Heightfield(400, 400, 5, { originX: -1000, originZ: -1000 });
  hf.data.fill(160); // plausible nearby ridge elevation, deliberately off from the creek
  const summary = importCorrections(hf, geojson, {
    origin: { lon: -78.1822222, lat: 38.956499 }, // Crooked Run's own GNIS point
    strength: 1,
  });
  assert.equal(summary.applied, 2); // the creek-bed Point + the bridge LineString
  assert.equal(summary.skipped, 0);
  // The creek point itself should now sit near its real sourced elevation.
  const creekHeight = hf.sampleWorld(0, 0);
  assert.ok(Math.abs(creekHeight - 139.9) < 1, `expected ~139.9 m at Crooked Run, got ${creekHeight}`);
});
