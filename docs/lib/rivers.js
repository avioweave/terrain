// River carving: this cuts an actual channel INTO the heightfield mesh
// along a path (lowering vertex heights with a V/U-shaped cross-section and
// smoothed banks) instead of sitting a separate flat water plane on top of
// unmodified terrain. A flat river-surface mesh rendered at a fixed Y above
// unmodified ground is exactly the bug class this guards against: wherever
// the ground noise rises above that fixed Y, the water plane and the
// terrain mesh occupy the same depth-buffer range and z-fight. Carving
// guarantees the ground is strictly below the water surface everywhere
// along the channel, by construction.

import { Heightfield } from './heightfield.js';

/**
 * @param {{x:number, z:number}[]} points polyline of the river centerline, in world space,
 *   ideally ordered upstream -> downstream
 * @param {number} spacingHint sample spacing to resample the polyline at (meters)
 */
function resamplePolyline(points, spacingHint) {
  if (points.length < 2) return points.slice();
  const out = [points[0]];
  for (let k = 1; k < points.length; k++) {
    const a = out[out.length - 1];
    const b = points[k];
    const dx = b.x - a.x;
    const dz = b.z - a.z;
    const dist = Math.hypot(dx, dz);
    const steps = Math.max(1, Math.round(dist / spacingHint));
    for (let s = 1; s <= steps; s++) {
      const t = s / steps;
      out.push({ x: a.x + dx * t, z: a.z + dz * t });
    }
  }
  return out;
}

/**
 * Carve a river channel into a Heightfield along a path.
 *
 * @param {Heightfield} heightfield modified in place
 * @param {{x:number, z:number}[]} path river centerline, world space, upstream -> downstream
 * @param {object} [opts]
 * @param {number} [opts.width=8] channel width (bank to bank) in meters
 * @param {number} [opts.depth=3] how far below the surrounding terrain the bed sits, in meters
 * @param {number} [opts.bankWidth=12] extra meters each side over which the bank blends back to original terrain
 * @param {number} [opts.minDrop=0.02] minimum extra drop per meter along the path, enforcing a
 *   monotonically-downhill bed (never uphill) so water would actually flow downstream
 * @param {number} [opts.freeboard=0.15] meters the final bank lip is kept above the water
 *   surface immediately next to the channel, so a water plane rendered at bed+depth never
 *   pokes through the bank edge
 * @returns {{waterLevel: (x:number, z:number) => number|null, bedLevel: (x:number, z:number) => number|null}}
 *   helpers to query the carved river's water/bed elevation near a point (null outside the channel+banks)
 */
export function carveRiver(heightfield, path, opts = {}) {
  const {
    width = 8,
    depth = 3,
    bankWidth = 12,
    minDrop = 0.02,
    freeboard = 0.15,
  } = opts;

  const pts = resamplePolyline(path, heightfield.spacing * 0.75);
  const halfWidth = width / 2;
  const influence = halfWidth + bankWidth;

  // Walk the path once to record a strictly-decreasing bed elevation (based
  // on the ORIGINAL terrain height at each path sample, enforcing minDrop),
  // so the channel always flows downhill even if the noise terrain doesn't.
  const bedAtPoint = new Array(pts.length);
  let prevBed = Infinity;
  for (let k = 0; k < pts.length; k++) {
    const p = pts[k];
    const groundHere = heightfield.sampleWorld(p.x, p.z);
    let bed = groundHere - depth;
    if (bed > prevBed - minDrop) bed = prevBed - minDrop;
    bedAtPoint[k] = bed;
    prevBed = bed;
  }

  // For every grid cell near the path, find the nearest path sample and
  // blend the carved cross-section in based on perpendicular distance.
  const minX = Math.min(...pts.map((p) => p.x)) - influence;
  const maxX = Math.max(...pts.map((p) => p.x)) + influence;
  const minZ = Math.min(...pts.map((p) => p.z)) - influence;
  const maxZ = Math.max(...pts.map((p) => p.z)) + influence;
  const [i0, j0] = heightfield.gridCell(minX, minZ);
  const [i1, j1] = heightfield.gridCell(maxX, maxZ);

  for (let j = Math.min(j0, j1); j <= Math.max(j0, j1); j++) {
    for (let i = Math.min(i0, i1); i <= Math.max(i0, i1); i++) {
      const [wx, wz] = heightfield.worldPos(i, j);
      let bestDist = Infinity;
      let bestBed = null;
      for (let k = 0; k < pts.length; k++) {
        const dx = wx - pts[k].x;
        const dz = wz - pts[k].z;
        const d = Math.hypot(dx, dz);
        if (d < bestDist) {
          bestDist = d;
          bestBed = bedAtPoint[k];
        }
      }
      if (bestDist > influence || bestBed === null) continue;

      const original = heightfield.get(i, j);
      let target;
      // Bank edge sits a full `depth` above the bed (matching the surrounding
      // ground level the bed was cut from), so a water surface rendered at
      // bed+depth-freeboard always has freeboard meters of dry bank below it
      // right at the channel edge — never above the bank lip.
      const bankEdge = bestBed + depth;
      if (bestDist <= halfWidth) {
        // Inside the channel: a shallow V/U bed rising from centerline to bank edge.
        const t = bestDist / halfWidth; // 0 center -> 1 at bank edge
        target = bestBed + t * t * depth;
      } else {
        // Bank blend: smoothstep from the bank-edge height back to the original terrain.
        const t = (bestDist - halfWidth) / bankWidth; // 0 at bank edge -> 1 at full influence
        const s = t * t * (3 - 2 * t);
        target = bankEdge + (original - bankEdge) * s;
      }
      // Never raise terrain above what it already was (carving only cuts down).
      heightfield.set(i, j, Math.min(original, target));
    }
  }

  const waterLevel = (x, z) => {
    let bestDist = Infinity;
    let bestBed = null;
    for (let k = 0; k < pts.length; k++) {
      const d = Math.hypot(x - pts[k].x, z - pts[k].z);
      if (d < bestDist) {
        bestDist = d;
        bestBed = bedAtPoint[k];
      }
    }
    if (bestBed === null || bestDist > halfWidth) return null;
    return bestBed + depth - freeboard;
  };
  const bedLevel = (x, z) => {
    let bestDist = Infinity;
    let bestBed = null;
    for (let k = 0; k < pts.length; k++) {
      const d = Math.hypot(x - pts[k].x, z - pts[k].z);
      if (d < bestDist) {
        bestDist = d;
        bestBed = bedAtPoint[k];
      }
    }
    if (bestBed === null || bestDist > halfWidth) return null;
    return bestBed;
  };

  return { waterLevel, bedLevel };
}
