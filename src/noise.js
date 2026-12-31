// Deterministic seeded value noise + fractal Brownian motion (fBm).
// Self-contained (no external deps) so the heightfield/terrain core has
// zero runtime dependencies; three.js is only needed by mesh.js.

/** 32-bit integer hash -> float in [0,1). Deterministic across runs/platforms. */
export function hash2(x, y, seed = 0) {
  let h = Math.imul(x | 0, 374761393) ^ Math.imul(y | 0, 668265263) ^ Math.imul(seed | 0, 2246822519);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  h ^= h >>> 16;
  return ((h >>> 0) % 1000000) / 1000000;
}

function smoothstep(t) {
  return t * t * (3 - 2 * t);
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

/** Bilinear-interpolated value noise at continuous (x, y), seeded. Range ~[0,1]. */
export function valueNoise2D(x, y, seed = 0) {
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const x1 = x0 + 1;
  const y1 = y0 + 1;
  const sx = smoothstep(x - x0);
  const sy = smoothstep(y - y0);
  const n00 = hash2(x0, y0, seed);
  const n10 = hash2(x1, y0, seed);
  const n01 = hash2(x0, y1, seed);
  const n11 = hash2(x1, y1, seed);
  const ix0 = lerp(n00, n10, sx);
  const ix1 = lerp(n01, n11, sx);
  return lerp(ix0, ix1, sy);
}

/**
 * Fractal Brownian motion: sums `octaves` layers of value noise at
 * increasing frequency and decreasing amplitude. Returns roughly [0,1].
 */
export function fbm2D(x, y, { octaves = 5, lacunarity = 2.0, gain = 0.5, seed = 0, frequency = 1 } = {}) {
  let amplitude = 1;
  let freq = frequency;
  let sum = 0;
  let norm = 0;
  for (let o = 0; o < octaves; o++) {
    sum += amplitude * valueNoise2D(x * freq, y * freq, seed + o * 101);
    norm += amplitude;
    amplitude *= gain;
    freq *= lacunarity;
  }
  return norm > 0 ? sum / norm : 0;
}

/** Ridge noise (1 - |2n-1|)^power — sharper ridgelines for hills/mountains. */
export function ridge2D(x, y, opts = {}) {
  const n = fbm2D(x, y, opts);
  const r = 1 - Math.abs(2 * n - 1);
  const power = opts.ridgePower ?? 1;
  return Math.pow(r, power);
}
