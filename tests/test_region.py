"""Offline checks for the region pyramid (avt.region): tile math, coverage ranges, nodata-aware majority, PNG ids,
and a tiny end-to-end cut with fake work rasters (no network).

Run: python -m unittest discover -s tests
"""
import json
import os
import tempfile
import unittest

import numpy as np
from PIL import Image

from avt import classify as C
from avt import region as Rg


class TileMath(unittest.TestCase):
    def test_lonlat_tile_roundtrip(self):
        x, y = Rg.lonlat_to_tile(-78.1905, 38.9176, 15)
        self.assertEqual((x, y), (9266, 12532))
        w, s, e, n = Rg.tile_lonlat_bounds(15, x, y)
        self.assertTrue(w <= -78.1905 <= e and s <= 38.9176 <= n)

    def test_tile_bounds_square(self):
        w, s, e, n = Rg.tile_bounds(15, 9266, 12532)
        self.assertAlmostEqual(e - w, n - s, places=6)

    def test_coverage_ranges(self):
        cov = Rg.coverage_ranges([(3, 1), (4, 1), (6, 1), (2, 2)])
        self.assertEqual(cov, {"1": [[3, 4], [6, 6]], "2": [[2, 2]]})


class Pyramid(unittest.TestCase):
    def test_mode_down_keeps_nodata_and_never_averages(self):
        a = np.array([[2, 2, 255, 255], [2, 6, 255, 255], [6, 6, 1, 1], [6, 1, 1, 1]], np.uint8)
        out = Rg.mode_down(a, 2)
        self.assertEqual(out.tolist(), [[2, 255], [6, 1]])

    def test_png_index_is_class_id(self):
        with tempfile.TemporaryDirectory() as d:
            a = (np.arange(64, dtype=np.uint8) % 12).reshape(8, 8)
            a[0, 0] = Rg.NODATA
            p = os.path.join(d, "t.png")
            Rg.write_class_png(p, a)
            im = Image.open(p)
            self.assertEqual(im.mode, "P")
            self.assertTrue((np.array(im) == a).all())
            self.assertEqual(im.info.get("transparency"), Rg.NODATA)

    def test_legend_matches_classifier(self):
        lg = Rg.legend_entries()
        self.assertEqual([c["name"] for c in lg[:12]], [m[0] for m in C.MATERIALS])
        self.assertEqual(lg[-1]["id"], 255)

    def test_cut_builds_a_pyramid_and_skips_uniform_tiles(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = {"id": "t", "cache": d, "work_zoom": 15, "work_px": 64,
                   "pyramid": {"tile_px": 16, "min_zoom": 13, "region_zoom": 16}}
            tiles = [(100, 200), (101, 200)]
            json.dump({"tiles": tiles}, open(Rg.cpath(cfg, "tiles.json"), "w"))
            a = np.full((64, 64), C.FOREST, np.uint8)
            a[:32, :32] = C.GRASS          # one z16 quarter grass, three forest: forest ones are uniform
            np.savez_compressed(Rg.cpath(cfg, "work", "15", "100_200.npz"), cls=a,
                                tint=np.zeros((8, 8, 3), np.uint8), tint_valid=np.ones((8, 8), bool))
            b = np.full((64, 64), C.WATER, np.uint8)
            np.savez_compressed(Rg.cpath(cfg, "work", "15", "101_200.npz"), cls=b,
                                tint=np.zeros((8, 8, 3), np.uint8), tint_valid=np.ones((8, 8), bool))
            stats, _ = Rg.cut(cfg)
            # z16: the grass quarter is uniform too (it is a full z16 tile of grass) -> every z16 tile is uniform
            self.assertEqual(len(stats[16]["written"]), 0)
            self.assertEqual(stats[16]["uniform_skipped"], 8)
            # z15: tile 100 mixes grass + forest (written), tile 101 is all water (skipped)
            self.assertEqual(stats[15]["written"], [(100, 200)])
            # z13 is the min zoom: always written
            self.assertEqual(len(stats[13]["written"]), 1)
            z15 = np.array(Image.open(os.path.join(d, "t", "cut", "tiles", "15", "100", "200.png")))
            self.assertEqual(z15[0, 0], C.GRASS)
            self.assertEqual(z15[-1, -1], C.FOREST)
            z13 = np.array(Image.open(os.path.join(d, "t", "cut", "tiles", "13", "25", "50.png")))
            self.assertTrue(set(np.unique(z13)) <= {C.GRASS, C.FOREST, C.WATER, Rg.NODATA})


if __name__ == "__main__":
    unittest.main()
