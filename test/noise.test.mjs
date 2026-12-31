import { test } from 'node:test';
import assert from 'node:assert/strict';
import { hash2, valueNoise2D, fbm2D, ridge2D } from '../src/noise.js';

test('hash2 is deterministic for the same inputs', () => {
  assert.equal(hash2(3, 7, 42), hash2(3, 7, 42));
});

test('hash2 differs across seeds (not guaranteed every pair, but these do)', () => {
  assert.notEqual(hash2(3, 7, 1), hash2(3, 7, 2));
});

test('valueNoise2D is continuous-ish: integer lattice points equal the raw hash', () => {
  assert.equal(valueNoise2D(2, 5, 9), hash2(2, 5, 9));
});

test('valueNoise2D stays in [0,1]', () => {
  for (let i = 0; i < 200; i++) {
    const v = valueNoise2D(i * 0.37, i * 1.91, 3);
    assert.ok(v >= 0 && v <= 1, `got ${v}`);
  }
});

test('fbm2D is deterministic and bounded', () => {
  const a = fbm2D(1.23, 4.56, { seed: 7, octaves: 4 });
  const b = fbm2D(1.23, 4.56, { seed: 7, octaves: 4 });
  assert.equal(a, b);
  assert.ok(a >= 0 && a <= 1);
});

test('fbm2D with more octaves is not identical to fewer (adds detail)', () => {
  const a = fbm2D(10.5, -3.25, { seed: 1, octaves: 1 });
  const b = fbm2D(10.5, -3.25, { seed: 1, octaves: 6 });
  assert.notEqual(a, b);
});

test('ridge2D stays in [0,1] and is deterministic', () => {
  const a = ridge2D(3.3, -1.1, { seed: 5 });
  const b = ridge2D(3.3, -1.1, { seed: 5 });
  assert.equal(a, b);
  assert.ok(a >= 0 && a <= 1);
});
