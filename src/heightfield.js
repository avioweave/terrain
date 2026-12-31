// Heightfield: a regular grid of elevation samples plus world-space
// extent/origin, the one shared data structure every other module in this
// library reads and writes (generator, rivers, corrections, LOD, mesh).

export class Heightfield {
  /**
   * @param {number} cols number of samples along X (>=2)
   * @param {number} rows number of samples along Z (>=2)
   * @param {number} spacing meters between adjacent samples
   * @param {{originX?: number, originZ?: number}} [opts] world-space origin of sample [0,0]
   */
  constructor(cols, rows, spacing = 1, opts = {}) {
    if (cols < 2 || rows < 2) throw new RangeError('Heightfield needs at least a 2x2 grid');
    this.cols = cols | 0;
    this.rows = rows | 0;
    this.spacing = spacing;
    this.originX = opts.originX ?? 0;
    this.originZ = opts.originZ ?? 0;
    this.data = new Float32Array(this.cols * this.rows);
  }

  get width() {
    return (this.cols - 1) * this.spacing;
  }

  get depth() {
    return (this.rows - 1) * this.spacing;
  }

  index(i, j) {
    return j * this.cols + i;
  }

  inBounds(i, j) {
    return i >= 0 && i < this.cols && j >= 0 && j < this.rows;
  }

  get(i, j) {
    if (!this.inBounds(i, j)) return 0;
    return this.data[this.index(i, j)];
  }

  set(i, j, h) {
    if (!this.inBounds(i, j)) return;
    this.data[this.index(i, j)] = h;
  }

  add(i, j, dh) {
    if (!this.inBounds(i, j)) return;
    this.data[this.index(i, j)] += dh;
  }

  /** World X/Z of grid cell (i, j). */
  worldPos(i, j) {
    return [this.originX + i * this.spacing, this.originZ + j * this.spacing];
  }

  /** Nearest grid cell for a world X/Z (clamped to the grid). */
  gridCell(x, z) {
    const i = Math.round((x - this.originX) / this.spacing);
    const j = Math.round((z - this.originZ) / this.spacing);
    return [Math.min(Math.max(i, 0), this.cols - 1), Math.min(Math.max(j, 0), this.rows - 1)];
  }

  /** Bilinear height sample at a continuous world X/Z. Clamps to the grid edge. */
  sampleWorld(x, z) {
    let fx = (x - this.originX) / this.spacing;
    let fz = (z - this.originZ) / this.spacing;
    fx = Math.min(Math.max(fx, 0), this.cols - 1);
    fz = Math.min(Math.max(fz, 0), this.rows - 1);
    const i0 = Math.floor(fx);
    const j0 = Math.floor(fz);
    const i1 = Math.min(i0 + 1, this.cols - 1);
    const j1 = Math.min(j0 + 1, this.rows - 1);
    const tx = fx - i0;
    const tz = fz - j0;
    const h00 = this.get(i0, j0);
    const h10 = this.get(i1, j0);
    const h01 = this.get(i0, j1);
    const h11 = this.get(i1, j1);
    const hx0 = h00 + (h10 - h00) * tx;
    const hx1 = h01 + (h11 - h01) * tx;
    return hx0 + (hx1 - hx0) * tz;
  }

  minMax() {
    let min = Infinity;
    let max = -Infinity;
    for (let k = 0; k < this.data.length; k++) {
      const v = this.data[k];
      if (v < min) min = v;
      if (v > max) max = v;
    }
    return [min, max];
  }

  clone() {
    const hf = new Heightfield(this.cols, this.rows, this.spacing, { originX: this.originX, originZ: this.originZ });
    hf.data.set(this.data);
    return hf;
  }
}
