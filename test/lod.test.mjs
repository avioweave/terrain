import { test } from 'node:test';
import assert from 'node:assert/strict';
import { generateTerrain } from '../src/generator.js';
import { decimateHeightfield, TerrainLOD } from '../src/lod.js';

test('decimateHeightfield with factor=1 is a clone, not a decimation', () => {
  const hf = generateTerrain({ cols: 17, rows: 17, spacing: 1, seed: 1 });
  const same = decimateHeightfield(hf, 1);
  assert.equal(same.cols, hf.cols);
  assert.equal(same.rows, hf.rows);
});

test('decimateHeightfield reduces resolution but keeps the same world extent', () => {
  const hf = generateTerrain({ cols: 65, rows: 65, spacing: 1, seed: 2 });
  const coarse = decimateHeightfield(hf, 4);
  assert.ok(coarse.cols < hf.cols);
  assert.ok(coarse.rows < hf.rows);
  assert.ok(Math.abs(coarse.width - hf.width) < 1e-9);
  assert.ok(Math.abs(coarse.depth - hf.depth) < 1e-9);
});

test('decimateHeightfield keeps edge vertices identical to the source (no cracks between tiers)', () => {
  const hf = generateTerrain({ cols: 33, rows: 33, spacing: 2, seed: 3 });
  const coarse = decimateHeightfield(hf, 4);
  assert.equal(coarse.get(0, 0), hf.get(0, 0));
  assert.equal(coarse.get(coarse.cols - 1, 0), hf.get(hf.cols - 1, 0));
  assert.equal(coarse.get(0, coarse.rows - 1), hf.get(0, hf.rows - 1));
  assert.equal(coarse.get(coarse.cols - 1, coarse.rows - 1), hf.get(hf.cols - 1, hf.rows - 1));
});

test('TerrainLOD picks finer tiers for closer distances', () => {
  const hf = generateTerrain({ cols: 65, rows: 65, spacing: 1, seed: 4 });
  const lod = new TerrainLOD(hf, [1, 2, 4, 8]);
  assert.equal(lod.levelForDistance(0), 0);
  assert.ok(lod.levelForDistance(10000) >= lod.levelForDistance(10));
});

test('TerrainLOD.heightfieldForDistance returns progressively coarser grids', () => {
  const hf = generateTerrain({ cols: 65, rows: 65, spacing: 1, seed: 5 });
  const lod = new TerrainLOD(hf, [1, 2, 4, 8]);
  const near = lod.heightfieldForDistance(0);
  const far = lod.heightfieldForDistance(100000);
  assert.ok(near.cols >= far.cols);
});
