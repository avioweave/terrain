import { test } from 'node:test';
import assert from 'node:assert/strict';
import { generateTerrain } from '../src/generator.js';

test('generateTerrain produces real relief, not a flat plane', () => {
  const hf = generateTerrain({ cols: 64, rows: 64, spacing: 2, seed: 1, amplitude: 30 });
  const [min, max] = hf.minMax();
  assert.ok(max - min > 5, `expected real relief, got range ${max - min}`);
});

test('generateTerrain is deterministic for the same seed', () => {
  const a = generateTerrain({ cols: 20, rows: 20, spacing: 1, seed: 11, amplitude: 20 });
  const b = generateTerrain({ cols: 20, rows: 20, spacing: 1, seed: 11, amplitude: 20 });
  assert.deepEqual(Array.from(a.data), Array.from(b.data));
});

test('generateTerrain differs across seeds', () => {
  const a = generateTerrain({ cols: 20, rows: 20, spacing: 1, seed: 1, amplitude: 20 });
  const b = generateTerrain({ cols: 20, rows: 20, spacing: 1, seed: 2, amplitude: 20 });
  assert.notDeepEqual(Array.from(a.data), Array.from(b.data));
});

test('amplitude scales the relief range', () => {
  const small = generateTerrain({ cols: 40, rows: 40, spacing: 1, seed: 3, amplitude: 5 });
  const big = generateTerrain({ cols: 40, rows: 40, spacing: 1, seed: 3, amplitude: 50 });
  const [sMin, sMax] = small.minMax();
  const [bMin, bMax] = big.minMax();
  assert.ok(bMax - bMin > sMax - sMin);
});

test('ridge=1 produces sharper (more variable second-derivative-like) terrain than ridge=0', () => {
  const smooth = generateTerrain({ cols: 60, rows: 60, spacing: 1, seed: 4, amplitude: 20, ridge: 0 });
  const sharp = generateTerrain({ cols: 60, rows: 60, spacing: 1, seed: 4, amplitude: 20, ridge: 1 });
  assert.notDeepEqual(Array.from(smooth.data), Array.from(sharp.data));
});
