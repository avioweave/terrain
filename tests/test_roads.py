"""Offline tests for road outlines, color ramps, line runs, blob rules and the vector-tile layers (synthetic image,
no network).  run: python -m unittest discover -s tests"""
import gzip
import json
import math
import os
import tempfile
import unittest

import numpy as np
import rasterio.transform
from shapely import STRtree
from shapely.geometry import LineString, Point

from avt import markings as M
from avt import roads as R
from avt import roadtiles as T

RES = 0.3
FT = 0.3048


def synthetic_naip(width_m=7.0, shift_m=1.2, size_m=150.0, dash=True):
    """Grass with an east-west asphalt road (true center `shift_m` north of y=75 m), white edge lines and a yellow
    center line (dashed 10 ft / 30 ft or solid). Returns a Naip-like object in a local metric CRS."""
    n = int(size_m / RES)
    yy = size_m - (np.arange(n)[:, None] + 0.5) * RES      # map y of each row (north up)
    xx = (np.arange(n)[None, :] + 0.5) * RES
    d = np.broadcast_to(yy - (75.0 + shift_m), (n, n))     # signed distance from the road center (north +)
    xx = np.broadcast_to(xx, (n, n))
    bands = np.zeros((4, n, n), np.float32)
    grass = np.array([70, 95, 55, 170], np.float32)
    asphalt = np.array([95, 98, 100, 105], np.float32)
    bands[:] = grass[:, None, None]
    road = np.abs(d) <= width_m / 2
    bands[:, road] = asphalt[:, None]
    for edge in (width_m / 2 - 0.25, -(width_m / 2 - 0.25)):      # 4 in white edge lines, 0.25 m inside the edge
        m = np.abs(d - edge) < 0.06
        bands[:, m] = (bands[:, m] * 0.4 + np.array([235, 235, 230, 235])[:, None] * 0.6)
        m2 = (np.abs(d - edge) < 0.16) & ~m
        bands[:, m2] = (bands[:, m2] * 0.7 + np.array([235, 235, 230, 235])[:, None] * 0.3)
    yel = np.abs(d) < 0.2          # one pixel row (0.3 m) of 4 in paint mixed with asphalt
    if dash:
        yel &= ((xx % (40 * FT)) < 10 * FT)
    bands[:, yel] = bands[:, yel] * 0.45 + np.array([235, 185, 40, 200])[:, None] * 0.55
    nai = R.Naip.__new__(R.Naip)
    nai.bands = bands
    nai.transform = rasterio.transform.from_origin(0, size_m, RES, RES)
    nai.res = RES
    nai.h, nai.w = n, n
    nai.x0, nai.y0 = 0.0, size_m
    nai.crs = None
    return nai


def segment(line=None):
    line = line or LineString([(5, 75), (145, 75)])
    return {"fid": "w1", "osm_id": 1, "class": "tertiary", "kind": "highway", "line": line, "nominal_w": 7,
            "oneway": False, "lanes": None, "surface_tag": None, "bridge": False}


class GeometryTests(unittest.TestCase):
    def test_douglas_peucker_and_spline(self):
        t = np.linspace(0, math.pi, 200)
        pts = np.stack([t * 30, np.sin(t) * 10], axis=1)
        keep = R.douglas_peucker(pts, 0.3)
        self.assertLess(len(keep), 40)
        spline = R.catmull_rom(pts[keep], 0.5)
        dev = max(LineString(spline).distance(Point(p)) for p in pts)
        self.assertLess(dev, 0.6)
        # the spline passes through every control point
        for p in pts[keep]:
            self.assertLess(LineString(spline).distance(Point(p)), 1e-6)

    def test_normals_point_right(self):
        n, _ = R.normals(np.array([[0, 0], [0, 10.0]]))       # heading north -> right is east
        self.assertAlmostEqual(n[0][0], 1.0)


class RoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.naip = synthetic_naip()
        seg = segment()
        cls.res = R.extract_segment(cls.naip, seg, STRtree([seg["line"]]), [seg], 0)

    def test_width_and_recentering(self):
        r = self.res
        self.assertTrue(r["measured"])
        self.assertGreater(r["measured_frac"], 0.7)
        self.assertAlmostEqual(r["mean_width_m"], 7.0, delta=0.5)
        # OSM centerline was 1.2 m south of the real center; the fitted center must move north
        c, left, right = R.outline(r)
        self.assertAlmostEqual(float(np.median(c[:, 1])), 76.2, delta=0.35)
        self.assertLess(r["fit_max_m"], 0.61)

    def test_color_ramp(self):
        col = self.res["color"]
        self.assertEqual(col["step_m"], 5.0)
        rgb = col["median_rgb"]
        self.assertTrue(all(abs(a - b) <= 6 for a, b in zip(rgb, [95, 98, 100])), rgb)   # paint excluded
        self.assertEqual(len(col["runs"]), 1)

    def test_line_runs(self):
        runs = M.line_runs(self.res)
        styles = sorted(r["style"] for r in runs)
        self.assertIn("center-dashed-yellow", styles)
        self.assertEqual(styles.count("edge-solid-white"), 2)
        cy = [r for r in runs if r["style"] == "center-dashed-yellow"][0]
        self.assertAlmostEqual(cy["offset_m"], 0.0, delta=0.35)
        self.assertAlmostEqual(sum(cy["pattern"]), 40 * FT, delta=0.01)

    def test_solid_center_and_canopy(self):
        naip = synthetic_naip(dash=False)
        # a tree over part of the road: high NDVI at the center for 30 m
        c0, c1 = int(60 / RES), int(90 / RES)
        naip.bands[3, :, c0:c1] = np.where(naip.bands[0, :, c0:c1] < 200, 200, naip.bands[3, :, c0:c1])
        naip.bands[0, :, c0:c1] = 40
        seg = segment()
        r = R.extract_segment(naip, seg, STRtree([seg["line"]]), [seg], 0)
        self.assertGreater(r["occluded_frac"], 0.15)
        self.assertAlmostEqual(r["mean_width_m"], 7.0, delta=0.6)
        styles = [x["style"] for x in M.line_runs(r)]
        self.assertTrue(any(s in ("center-solid-yellow", "center-double-yellow") for s in styles), styles)


class BlobTests(unittest.TestCase):
    def test_blob_props(self):
        m = np.zeros((40, 40), bool)
        m[18:20, 5:35] = True             # a 9 m x 0.6 m east-west bar
        p = M.blob_props(m, (slice(0, 40), slice(0, 40)), RES, 0.0, 12.0)
        self.assertAlmostEqual(p["bearing"], 90, delta=2)
        self.assertGreater(p["elong"], 10)
        self.assertAlmostEqual(p["length"], 9.0, delta=0.4)

    def test_split_comb(self):
        """A row of stall lines joined by a row line is split into teeth at the right places."""
        from PIL import Image, ImageDraw
        n = 120
        for bearing in (60, 0):
            img = Image.new("1", (n, n), 0)
            d = ImageDraw.Draw(img)
            th = math.radians(bearing)
            ux, uy = math.sin(th), -math.cos(th)
            vx, vy = -uy, ux

            def P(u, v):
                return (n / 2 + (u * ux + v * vx) / RES, n / 2 + (u * uy + v * vy) / RES)
            d.line([P(-12, 0), P(12, 0)], fill=1, width=1)
            teeth = []
            for k in range(-4, 5):
                d.line([P(k * 2.7, 0), P(k * 2.7, 5.5)], fill=1, width=1)
                teeth.append(P(k * 2.7, 2.75))
            m = np.array(img)
            p = M.blob_props(m, (slice(0, n), slice(0, n)), RES, 0.0, n * RES)
            p.update(mask=m, mask_x0=0.0, mask_y0=n * RES)
            out = M.split_comb(p, RES)
            self.assertGreaterEqual(len(out), 6, bearing)
            for o in out:
                px = (o["x"] / RES - 0.5, (n * RES - o["y"]) / RES - 0.5)
                self.assertLess(min(math.dist(px, t) for t in teeth), 2.5)

    def test_stable_ids(self):
        self.assertEqual(M.stable_id("arrow-left", 10, 20), M.stable_id("arrow-left", 10, 20))
        self.assertNotEqual(M.stable_id("arrow-left", 10, 20), M.stable_id("arrow-left", 10, 21))


class TileTests(unittest.TestCase):
    def test_cells_and_stitching(self):
        """A road crossing a z16 tile edge is clipped into pieces that share one feature id; dashed line pieces
        carry their start arclength (ground meters)."""
        import mapbox_vector_tile
        from pmtiles.reader import MmapSource, Reader
        from pmtiles.tile import zxy_to_tileid
        # a 600 m east-west road near Front Royal, Virginia, in UTM 17N
        x0, y = 738000.0, 4311400.0
        ctrl = [[x0 + k * 50, y] for k in range(13)]
        res = {"crs": "EPSG:26917",
               "segments": [{"fid": "w42", "class": "tertiary", "ctrl": ctrl, "hw": [3.5] * 13, "measured": True,
                             "mean_width_m": 7.0, "color": {"runs": [[0.0, [90, 95, 99]], [300.0, [120, 124, 126]]],
                                                            "surface": "asphalt"}}],
               "areas": [], "instances": [{"fid": 7, "catalog_id": "arrow-left", "x": x0 + 100, "y": y - 1.8,
                                           "bearing": 90.0, "color": "mutcd_white", "confidence": 0.8}],
               "line_runs": [{"fid": 9, "segment": "w42", "style": "center-dashed-yellow", "color": "mutcd_yellow",
                              "points": [[x0, y], [x0 + 600, y]], "pattern": [3.048, 9.144], "phase_m": 0.0,
                              "confidence": 0.9}]}
        with tempfile.TemporaryDirectory() as d:
            cells = T.build_layers([res], d, {"generator": "test"})
            self.assertTrue(cells)
            for cell, layers in cells.items():
                self.assertEqual(set(layers), {"roads", "markings"})
            fid = T.feature_id("w42")
            pieces, s0s = 0, []
            for cell, layers in cells.items():
                with open(os.path.join(d, layers["roads"]["file"]), "rb") as fh:
                    r = Reader(MmapSource(fh))
                    meta = r.metadata()
                    self.assertIn("vector_layers", meta)
                    self.assertIn("OpenStreetMap", meta["attribution"])
                    # docs/FORMAT.md: path from the tile id alone, required map-package keys
                    c = meta["cell"]
                    self.assertEqual(layers["roads"]["file"], f"z11/{c['x']}/{c['y']}/roads.pmtiles")
                    self.assertEqual((meta["layer"], meta["format_version"], c["z"]), ("roads", 1, 11))
                for (z, tx, ty) in self._tiles(d, layers["roads"]["file"]):
                    if z != 16:
                        continue
                    data = self._tile(d, layers["roads"]["file"], z, tx, ty)
                    t = mapbox_vector_tile.decode(gzip.decompress(data))
                    for f in t.get("road_center", {}).get("features", []):
                        if f["id"] == fid:
                            pieces += 1
                for (z, tx, ty) in self._tiles(d, layers["markings"]["file"]):
                    data = self._tile(d, layers["markings"]["file"], z, tx, ty)
                    t = mapbox_vector_tile.decode(gzip.decompress(data))
                    for f in t.get("marking_line", {}).get("features", []):
                        s0s.append(f["properties"]["s0"])
            self.assertGreaterEqual(pieces, 2, "the road should cross at least one z16 tile edge")
            s0s.sort()
            self.assertEqual(s0s[0], 0.0)
            self.assertTrue(all(0 <= v <= 601 for v in s0s))
            self.assertGreater(s0s[-1], 50)

    @staticmethod
    def _tiles(d, fn):
        from pmtiles.reader import MmapSource, Reader, all_tiles
        with open(os.path.join(d, fn), "rb") as fh:
            return [zxy for zxy, _ in all_tiles(MmapSource(fh))]

    @staticmethod
    def _tile(d, fn, z, x, y):
        from pmtiles.reader import MmapSource, Reader
        with open(os.path.join(d, fn), "rb") as fh:
            return Reader(MmapSource(fh)).get(z, x, y)

    def test_cell_name(self):
        name = T.cell_name(578, 783)
        self.assertTrue(name.startswith("n38.") and "_w078." in name and name.endswith("z11-578-783"), name)


if __name__ == "__main__":
    unittest.main()
