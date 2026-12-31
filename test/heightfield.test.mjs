import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Heightfield } from '../src/heightfield.js';

test('get/set round-trips and out-of-bounds reads return 0', () => {
  const hf = new Heightfield(4, 4, 2);
  hf.set(1, 1, 5);
  assert.equal(hf.get(1, 1), 5);
  assert.equal(hf.get(99, 99), 0);
});

test('width/depth reflect spacing and grid size', () => {
  const hf = new Heightfield(5, 3, 10);
  assert.equal(hf.width, 40);
  assert.equal(hf.depth, 20);
});

test('worldPos honors origin', () => {
  const hf = new Heightfield(3, 3, 1, { originX: 100, originZ: -50 });
  assert.deepEqual(hf.worldPos(0, 0), [100, -50]);
  assert.deepEqual(hf.worldPos(2, 2), [102, -48]);
});

test('sampleWorld bilinear-interpolates between four corners', () => {
  const hf = new Heightfield(2, 2, 10);
  hf.set(0, 0, 0);
  hf.set(1, 0, 10);
  hf.set(0, 1, 0);
  hf.set(1, 1, 10);
  assert.equal(hf.sampleWorld(5, 0), 5); // halfway between 0 and 10
  assert.equal(hf.sampleWorld(0, 0), 0);
  assert.equal(hf.sampleWorld(10, 10), 10);
});

test('sampleWorld clamps outside the grid instead of extrapolating', () => {
  const hf = new Heightfield(2, 2, 10);
  hf.set(0, 0, 3);
  hf.set(1, 0, 3);
  hf.set(0, 1, 3);
  hf.set(1, 1, 3);
  assert.equal(hf.sampleWorld(-500, -500), 3);
  assert.equal(hf.sampleWorld(500, 500), 3);
});

test('minMax reports the real extremes', () => {
  const hf = new Heightfield(3, 3, 1);
  hf.set(0, 0, -5);
  hf.set(2, 2, 12);
  const [min, max] = hf.minMax();
  assert.equal(min, -5);
  assert.equal(max, 12);
});

test('clone is a deep copy', () => {
  const hf = new Heightfield(3, 3, 1);
  hf.set(1, 1, 7);
  const copy = hf.clone();
  copy.set(1, 1, 99);
  assert.equal(hf.get(1, 1), 7);
  assert.equal(copy.get(1, 1), 99);
});

test('constructor rejects degenerate grids', () => {
  assert.throws(() => new Heightfield(1, 5, 1));
  assert.throws(() => new Heightfield(5, 1, 1));
});
