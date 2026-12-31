// LOD tiers: precompute a few decimated resolutions of a Heightfield so a
// renderer can swap to a cheaper mesh as a tile recedes from the camera,
// without having to regenerate noise or re-run river carving per frame.

import { Heightfield } from './heightfield.js';

/**
 * Build a decimated copy of a heightfield by sampling every `factor`-th
 * grid cell (factor=1 keeps full resolution). Edge rows/cols are always
 * kept so adjacent tiles/LOD levels still share the exact same border
 * vertices (no cracks between LOD tiers).
 */
export function decimateHeightfield(heightfield, factor) {
  if (factor <= 1) return heightfield.clone();
  const lastI = heightfield.cols - 1;
  const lastJ = heightfield.rows - 1;
  const cols = Math.floor(lastI / factor) + 1;
  const rows = Math.floor(lastJ / factor) + 1;
  // Ensure the far edge is included even if it doesn't land on a multiple of factor.
  const iCoords = [];
  for (let i = 0; i < cols; i++) iCoords.push(Math.min(i * factor, lastI));
  if (iCoords[iCoords.length - 1] !== lastI) iCoords.push(lastI);
  const jCoords = [];
  for (let j = 0; j < rows; j++) jCoords.push(Math.min(j * factor, lastJ));
  if (jCoords[jCoords.length - 1] !== lastJ) jCoords.push(lastJ);

  const out = new Heightfield(iCoords.length, jCoords.length, heightfield.spacing * factor, {
    originX: heightfield.originX,
    originZ: heightfield.originZ,
  });
  for (let j = 0; j < jCoords.length; j++) {
    for (let i = 0; i < iCoords.length; i++) {
      out.set(i, j, heightfield.get(iCoords[i], jCoords[j]));
    }
  }
  return out;
}

/**
 * A set of LOD tiers for one heightfield tile: tiers[0] is full detail,
 * each subsequent tier is coarser. Pick a tier by camera distance with
 * `levelForDistance`.
 */
export class TerrainLOD {
  /**
   * @param {import('./heightfield.js').Heightfield} heightfield full-resolution source
   * @param {number[]} [factors=[1,2,4,8]] decimation factor per tier (must start at 1)
   * @param {number[]} [distances] far-edge distance (meters) for each tier before switching
   *   to the next coarser one; defaults to spacing-scaled steps
   */
  constructor(heightfield, factors = [1, 2, 4, 8], distances) {
    this.factors = factors;
    this.tiers = factors.map((f) => decimateHeightfield(heightfield, f));
    this.distances =
      distances ?? factors.map((f, idx) => (idx === factors.length - 1 ? Infinity : 150 * Math.pow(2, idx) * (heightfield.spacing * f) ** 0));
    // Default distance bands: 0-150m tier0, 150-300 tier1, 300-600 tier2, 600+ tier3...
    if (!distances) {
      this.distances = factors.map((_, idx) => (idx === factors.length - 1 ? Infinity : 150 * Math.pow(2, idx)));
    }
  }

  levelForDistance(distance) {
    for (let lvl = 0; lvl < this.distances.length; lvl++) {
      if (distance <= this.distances[lvl]) return lvl;
    }
    return this.distances.length - 1;
  }

  heightfieldForDistance(distance) {
    return this.tiers[this.levelForDistance(distance)];
  }
}
