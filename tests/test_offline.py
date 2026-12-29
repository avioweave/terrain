"""Offline checks (no network): classifier rules, downsampling, palette output, bbox math.

Run: python -m unittest discover -s tests
"""
import json
import math
import os
import tempfile
import unittest

import numpy as np
from PIL import Image

import avt
from avt import classify as C
from avt.fetch import bbox_from_center
from avt.render import palette_image, write_outputs


def patch(r, g, b, n, h=40, w=40):
    """A uniform 4-band patch (values 0..1)."""
    return np.stack([np.full((h, w), v, np.float32) for v in (r, g, b, n)])


class ClassifyTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(avt.__version__, "0.1.1")

    def test_twelve_materials(self):
        self.assertEqual(len(C.MATERIALS), 12)
        self.assertEqual(C.GRAVEL, 11)

    def test_bright_vegetation_is_grass(self):
        idx = C.classify(patch(0.30, 0.45, 0.25, 0.70))
        self.assertTrue((idx == C.GRASS).all())

    def test_dark_vegetation_is_forest(self):
        idx = C.classify(patch(0.10, 0.20, 0.10, 0.55))
        self.assertTrue((idx == C.FOREST).all())

    def test_smooth_vegetation_on_nlcd_crop_is_field(self):
        nlcd = np.full((40, 40), 82, np.uint8)
        idx = C.classify(patch(0.35, 0.45, 0.25, 0.70), nlcd=nlcd)
        self.assertTrue((idx == C.CROP).all())

    def test_large_dark_smooth_blob_is_water(self):
        img = patch(0.30, 0.45, 0.25, 0.70, 60, 60)
        img[:, 10:50, 10:50] = np.array([0.08, 0.10, 0.12, 0.04], np.float32)[:, None, None]
        idx = C.classify(img)
        self.assertEqual(idx[30, 30], C.WATER)
        self.assertEqual(idx[2, 2], C.GRASS)

    def test_osm_building_overrides_gray_pixels(self):
        img = patch(0.60, 0.60, 0.60, 0.55)
        bld = np.zeros((40, 40), bool)
        bld[10:30, 10:30] = True
        idx = C.classify(img, osm={"building": bld})
        self.assertEqual(idx[20, 20], C.LROOF)
        self.assertNotEqual(idx[2, 2], C.LROOF)

    def test_nodata_is_shadow(self):
        idx = C.classify(np.zeros((4, 20, 20), np.float32))
        self.assertTrue((idx == C.SHADOW).all())

    def test_majority_filter_removes_speckle(self):
        idx = np.full((9, 9), C.GRASS, np.uint8)
        idx[4, 4] = C.WATER
        self.assertTrue((C.majority_filter(idx) == C.GRASS).all())

    def test_mode_downsample(self):
        idx = np.zeros((4, 4), np.uint8)
        idx[:2, :2] = C.FOREST
        idx[0, 0] = C.ROAD
        out = C.mode_downsample(idx, 2)
        self.assertEqual(out.shape, (2, 2))
        self.assertEqual(out[0, 0], C.FOREST)


class OutputTests(unittest.TestCase):
    def test_palette_png_is_one_byte_per_pixel(self):
        idx = np.arange(12, dtype=np.uint8).repeat(10).reshape(12, 10)
        im = palette_image(idx)
        self.assertEqual(im.mode, "P")
        self.assertEqual(im.getpixel((0, 5)), 5)

    def test_write_outputs(self):
        rgbn = np.random.default_rng(1).random((4, 64, 64), dtype=np.float32)
        idx = C.classify(rgbn)
        with tempfile.TemporaryDirectory() as d:
            sizes = write_outputs("t", d, rgbn, idx, idx.shape, None, 100.0)
            for f in ("t_material_1m.png", "t_material_2m.png", "t_tint_4m.webp", "t_tint_8m.webp"):
                self.assertGreater(sizes["bytes"][f], 0)
            with Image.open(os.path.join(d, "t_material_2m.png")) as im:
                self.assertEqual(im.size, (32, 32))
            with open(os.path.join(d, "t_sizes.json")) as fh:
                self.assertEqual(json.load(fh)["county_km2"], 100.0)


class FetchMathTests(unittest.TestCase):
    def test_bbox_from_center_is_square_in_meters(self):
        w, s, e, n = bbox_from_center(40.0, -100.0, 2000)
        self.assertAlmostEqual((n - s) * 111320, 2000, delta=1)
        self.assertAlmostEqual((e - w) * 111320 * math.cos(math.radians(40)), 2000, delta=1)


if __name__ == "__main__":
    unittest.main()
