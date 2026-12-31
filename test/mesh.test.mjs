import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { generateTerrain } from '../src/generator.js';
import { carveRiver } from '../src/rivers.js';
import { heightfieldToGeometry, heightfieldToMesh } from '../src/mesh.js';

test('heightfieldToGeometry produces the expected vertex and index counts', () => {
  const hf = generateTerrain({ cols: 10, rows: 8, spacing: 1, seed: 1 });
  const geom = heightfieldToGeometry(hf);
  assert.equal(geom.attributes.position.count, 10 * 8);
  assert.equal(geom.index.count, (10 - 1) * (8 - 1) * 6);
});

test('heightfieldToGeometry bakes real elevation into vertex Y, not a flat plane', () => {
  const hf = generateTerrain({ cols: 40, rows: 40, spacing: 2, seed: 2, amplitude: 25 });
  const geom = heightfieldToGeometry(hf);
  const positions = geom.attributes.position.array;
  let minY = Infinity;
  let maxY = -Infinity;
  for (let i = 1; i < positions.length; i += 3) {
    if (positions[i] < minY) minY = positions[i];
    if (positions[i] > maxY) maxY = positions[i];
  }
  assert.ok(maxY - minY > 5, `expected real relief in the mesh, got ${maxY - minY}`);
});

test('a river-carved mesh has vertices below the surrounding terrain along the channel (no coplanar water plane)', () => {
  const hf = generateTerrain({ cols: 60, rows: 60, spacing: 2, seed: 3, amplitude: 1 }); // near-flat base
  const path = [{ x: 0, z: 0 }, { x: 59 * 2, z: 59 * 2 }];
  carveRiver(hf, path, { width: 8, depth: 5, bankWidth: 10 });
  const geom = heightfieldToGeometry(hf, { centered: false });
  const positions = geom.attributes.position.array;
  // Find a vertex near the path center and one far from it, compare heights.
  let centerY = null;
  let farY = null;
  for (let v = 0; v < positions.length / 3; v++) {
    const x = positions[v * 3 + 0];
    const z = positions[v * 3 + 2];
    if (Math.abs(x - z) < 2 && centerY === null) centerY = positions[v * 3 + 1];
    if (x > 100 && z < 10 && farY === null) farY = positions[v * 3 + 1];
  }
  assert.ok(centerY !== null && farY !== null);
  assert.ok(farY - centerY > 1.5, `expected the channel to sit visibly below untouched ground, got diff ${farY - centerY}`);
});

test('heightfieldToMesh returns a real THREE.Mesh with a geometry and the given material', () => {
  const hf = generateTerrain({ cols: 8, rows: 8, spacing: 1, seed: 1 });
  const material = new THREE.MeshStandardMaterial();
  const mesh = heightfieldToMesh(hf, material);
  assert.ok(mesh instanceof THREE.Mesh);
  assert.equal(mesh.material, material);
  assert.ok(mesh.geometry.attributes.position.count > 0);
});
