import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Heightfield } from '../src/heightfield.js';
import { carveRiver } from '../src/rivers.js';

function flatField(cols, rows, spacing, elevation) {
  const hf = new Heightfield(cols, rows, spacing);
  hf.data.fill(elevation);
  return hf;
}

test('carveRiver lowers the terrain strictly below the surrounding ground along the path', () => {
  const hf = flatField(60, 20, 1, 100);
  const path = [{ x: 0, z: 10 }, { x: 59, z: 10 }];
  carveRiver(hf, path, { width: 6, depth: 4, bankWidth: 10 });
  const centerHeight = hf.sampleWorld(30, 10);
  assert.ok(centerHeight < 100, `expected channel bed below 100, got ${centerHeight}`);
  assert.ok(100 - centerHeight >= 1.5, `expected a real cut, got drop of ${100 - centerHeight}`);
});

test('carveRiver never raises terrain (only cuts down)', () => {
  const hf = flatField(40, 40, 1, 50);
  const path = [{ x: 5, z: 5 }, { x: 35, z: 35 }];
  const before = hf.clone();
  carveRiver(hf, path, { width: 5, depth: 3, bankWidth: 8 });
  for (let k = 0; k < hf.data.length; k++) {
    assert.ok(hf.data[k] <= before.data[k] + 1e-9, `cell ${k} rose from ${before.data[k]} to ${hf.data[k]}`);
  }
});

test('carveRiver leaves terrain far from the path untouched', () => {
  const hf = flatField(60, 60, 1, 77);
  const path = [{ x: 0, z: 0 }, { x: 5, z: 0 }];
  carveRiver(hf, path, { width: 4, depth: 3, bankWidth: 6 });
  assert.equal(hf.get(59, 59), 77);
});

test('bed elevation is monotonically non-increasing downstream even over bumpy terrain', () => {
  // Build uneven ground so a naive "cut depth below local ground" carve could
  // go uphill in spots; carveRiver must still produce a monotonic bed.
  const hf = new Heightfield(80, 5, 1);
  for (let i = 0; i < 80; i++) {
    const bump = i % 10 < 5 ? 2 : -2; // sawtooth terrain
    for (let j = 0; j < 5; j++) hf.set(i, j, 50 + bump);
  }
  const path = [];
  for (let x = 0; x <= 79; x += 2) path.push({ x, z: 2 });
  const { bedLevel } = carveRiver(hf, path, { width: 3, depth: 2, bankWidth: 4, minDrop: 0.05 });
  let prev = Infinity;
  for (let x = 0; x <= 79; x += 4) {
    const bed = bedLevel(x, 2);
    if (bed == null) continue;
    assert.ok(bed <= prev + 1e-9, `bed rose from ${prev} to ${bed} at x=${x}`);
    prev = bed;
  }
});

test('waterLevel sits above bedLevel, so a water surface would never dip below its own bed', () => {
  const hf = flatField(40, 10, 1, 100);
  const path = [{ x: 0, z: 5 }, { x: 39, z: 5 }];
  const { waterLevel, bedLevel } = carveRiver(hf, path, { width: 6, depth: 4, bankWidth: 6 });
  assert.ok(waterLevel(20, 5) > bedLevel(20, 5));
});

test('a water plane at waterLevel never pokes above the carved bank lip (no z-fighting at the edge)', () => {
  const hf = flatField(60, 20, 1, 100);
  const path = [{ x: 0, z: 10 }, { x: 59, z: 10 }];
  const { waterLevel } = carveRiver(hf, path, { width: 6, depth: 4, bankWidth: 10 });
  const w = waterLevel(30, 10);
  // Ground just outside the channel (at the bank edge) must be at/above the water level.
  const groundAtBankEdge = hf.sampleWorld(30, 10 + 3.1); // just past halfWidth=3
  assert.ok(groundAtBankEdge >= w, `bank edge ${groundAtBankEdge} is below water level ${w}`);
});
