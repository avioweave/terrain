"""Offline tests for the VBMP crop step, the low-memory paint background and the imagery credit line.
run: python -m unittest discover -s tests"""
import json
import os
import tempfile
import unittest

import numpy as np
import rasterio
import rasterio.transform

from avt import markings as M
from avt import roadtiles as T
from avt import vbmp


class BlockMedian(unittest.TestCase):
    def test_strips_match_whole_raster(self):
        rng = np.random.default_rng(1)
        a = rng.normal(100, 20, (203, 157)).astype(np.float32)
        mask = rng.random((203, 157)) > 0.3
        mask[:40, :50] = False                     # an empty corner takes its neighbors' value
        block = 10
        H, W = a.shape
        hb, wb = -(-H // block), -(-W // block)
        want = np.full((hb, wb), np.nan, np.float32)
        for i in range(hb):
            for j in range(wb):
                v = a[i * block:(i + 1) * block, j * block:(j + 1) * block][mask[i * block:(i + 1) * block,
                                                                              j * block:(j + 1) * block]]
                if v.size:
                    want[i, j] = np.median(v)
        got = M._block_median_grid(a, mask, block, strip_blocks=3)
        ok = ~np.isnan(want)
        np.testing.assert_allclose(got[ok], want[ok], rtol=1e-6)
        b = a.copy()
        M._subtract_block_median(b, mask, block)
        np.testing.assert_allclose(b, a - M._block_median(a, mask, block), atol=1e-4)


class Attribution(unittest.TestCase):
    def test_imagery_credit(self):
        self.assertIn("NAIP", T.attribution_for([{"naip": {"year": 2025}}]))
        a = T.attribution_for([{"naip": {"source": "vbmp", "year": 2026}}])
        self.assertIn("VGIN", a)
        self.assertNotIn("NAIP", a)


class PackagedSymbols(unittest.TestCase):
    def test_resolution_gate(self):
        self.assertIn("crosswalk-continental", T.PACKAGED_SYMBOLS)
        self.assertLessEqual(T.SYMBOL_MAX_RES_M["isa-blue-box"], 0.2)


class Crop(unittest.TestCase):
    def test_tile_lands_on_grid(self):
        """A synthetic 4-band State Plane tile, average-resampled onto a UTM grid at a coarser resolution."""
        with tempfile.TemporaryDirectory() as d:
            tiles = os.path.join(d, "tiles")
            os.makedirs(tiles)
            # Front Royal area in EPSG:2924 (VA North, US ft): a 500 x 500 ft tile at 1 ft, bands = constants
            tr = rasterio.transform.from_origin(11571250, 7017500, 1.0, 1.0)
            data = np.stack([np.full((500, 500), v, np.uint8) for v in (10, 20, 30, 40)])
            with rasterio.open(os.path.join(tiles, "DO_N17_TEST_11.2026.tif"), "w", driver="GTiff", height=500,
                               width=500, count=4, dtype="uint8", crs="EPSG:2924", transform=tr) as t:
                t.write(data)
            # grid: a 60 m square inside the tile, UTM 17N
            from rasterio.warp import transform_bounds
            l, b, r, tp = transform_bounds("EPSG:2924", "EPSG:26917", 11571250, 7017000, 11571750, 7017500)
            cx, cy = (l + r) / 2, (b + tp) / 2
            gtr = rasterio.transform.from_origin(cx - 30, cy + 30, 0.3, 0.3)
            grid = os.path.join(d, "grid.tif")
            with rasterio.open(grid, "w", driver="GTiff", height=200, width=200, count=4, dtype="uint8",
                               crs="EPSG:26917", transform=gtr) as g:
                g.write(np.zeros((4, 200, 200), np.uint8))
            meta = vbmp.crop("box", [tiles], grid, 0.6, os.path.join(d, "out"), log=lambda *a: None)
            self.assertEqual(meta["shape"], [4, 100, 100])
            self.assertEqual(meta["source"], "vbmp")
            self.assertEqual(meta["year"], 2026)
            self.assertEqual(meta["nodata_fraction"], 0.0)
            with rasterio.open(os.path.join(d, "out", "box.tif")) as o:
                self.assertEqual(o.crs.to_epsg(), 26917)
                self.assertEqual([int(np.median(o.read(k + 1))) for k in range(4)], [10, 20, 30, 40])
            with open(os.path.join(d, "out", "box.meta.json")) as f:
                saved = json.load(f)
            self.assertIn("VGIN", saved["credit"])

    def test_index_layers_cover_flight_years(self):
        self.assertEqual(vbmp.INDEX_LAYERS[2026], 19)
        self.assertEqual(vbmp.INDEX_LAYERS[2022], 15)


if __name__ == "__main__":
    unittest.main()
