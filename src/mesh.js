// Three.js mesh building: turns a Heightfield into a real displaced
// BufferGeometry (vertices actually at their sampled elevation, not a flat
// plane with a height texture), with computed vertex normals for lighting.
// `three` is a peer dependency and only required by code that imports this
// module — heightfield.js / generator.js / rivers.js / corrections.js /
// lod.js have zero runtime dependencies.

import * as THREE from 'three';

/**
 * @param {import('./heightfield.js').Heightfield} heightfield
 * @param {object} [opts]
 * @param {boolean} [opts.centered=true] center the mesh on (0,0) in X/Z instead of
 *   the heightfield's own origin corner
 * @returns {THREE.BufferGeometry}
 */
export function heightfieldToGeometry(heightfield, opts = {}) {
  const { centered = true } = opts;
  const { cols, rows, spacing } = heightfield;
  const offsetX = centered ? -heightfield.width / 2 : 0;
  const offsetZ = centered ? -heightfield.depth / 2 : 0;

  const positions = new Float32Array(cols * rows * 3);
  const uvs = new Float32Array(cols * rows * 2);

  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const idx = j * cols + i;
      const [wx, wz] = heightfield.worldPos(i, j);
      positions[idx * 3 + 0] = wx + offsetX;
      positions[idx * 3 + 1] = heightfield.get(i, j);
      positions[idx * 3 + 2] = wz + offsetZ;
      uvs[idx * 2 + 0] = i / (cols - 1);
      uvs[idx * 2 + 1] = j / (rows - 1);
    }
  }

  const indices = [];
  for (let j = 0; j < rows - 1; j++) {
    for (let i = 0; i < cols - 1; i++) {
      const a = j * cols + i;
      const b = a + 1;
      const c = a + cols;
      const d = c + 1;
      indices.push(a, c, b, b, c, d);
    }
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  geometry.computeBoundingBox();
  geometry.computeBoundingSphere();
  return geometry;
}

/** Convenience: build a THREE.Mesh from a Heightfield with a given material. */
export function heightfieldToMesh(heightfield, material, opts = {}) {
  const geometry = heightfieldToGeometry(heightfield, opts);
  return new THREE.Mesh(geometry, material);
}
