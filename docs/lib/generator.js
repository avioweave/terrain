import { Heightfield } from './heightfield.js';
import { fbm2D, ridge2D } from './noise.js';

/**
 * Generate a procedural Heightfield of rolling hills and valleys using
 * layered fBm noise, optionally sharpened into ridgelines. Heights are in
 * meters; the noise is sampled in world space (divided by `featureScale`)
 * so terrain tiles sampled from the same seed line up seamlessly at their
 * shared edges (no visible seams between adjacent tiles/LOD patches).
 *
 * @param {object} opts
 * @param {number} opts.cols grid columns (samples along X)
 * @param {number} opts.rows grid rows (samples along Z)
 * @param {number} [opts.spacing=1] meters between samples
 * @param {number} [opts.originX=0] world-space X of sample [0,0]
 * @param {number} [opts.originZ=0] world-space Z of sample [0,0]
 * @param {number} [opts.seed=0] noise seed
 * @param {number} [opts.amplitude=40] max relief in meters
 * @param {number} [opts.featureScale=250] meters per noise unit (bigger = broader hills)
 * @param {number} [opts.octaves=5]
 * @param {number} [opts.ridge=0] 0 = smooth rolling hills, 1 = sharp ridgelines
 * @param {number} [opts.baseElevation=0] flat offset added to every sample
 * @returns {Heightfield}
 */
export function generateTerrain(opts = {}) {
  const {
    cols,
    rows,
    spacing = 1,
    originX = 0,
    originZ = 0,
    seed = 0,
    amplitude = 40,
    featureScale = 250,
    octaves = 5,
    ridge = 0,
    baseElevation = 0,
  } = opts;

  const hf = new Heightfield(cols, rows, spacing, { originX, originZ });
  const noiseOpts = { octaves, seed, lacunarity: 2.0, gain: 0.5 };

  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const [wx, wz] = hf.worldPos(i, j);
      const nx = wx / featureScale;
      const nz = wz / featureScale;
      const smooth = fbm2D(nx, nz, noiseOpts); // [0,1]
      const sharp = ridge2D(nx, nz, { ...noiseOpts, ridgePower: 2 }); // [0,1]
      const n = smooth * (1 - ridge) + sharp * ridge;
      // Recenter so the mean sits near 0: hills rise above, valleys dip below.
      hf.set(i, j, baseElevation + (n - 0.5) * 2 * amplitude);
    }
  }
  return hf;
}
