"""Offline checks for the rail layer (no network, no imagery): detector on synthetic strips, graph topology, cell cut."""
import math
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from avt.rail import cells as CE  # noqa: E402
from avt.rail import collect as CL  # noqa: E402
from avt.rail import detect as Dt  # noqa: E402
from avt.rail import graph as GR  # noqa: E402
from avt.rail.corridor import DS, DU  # noqa: E402


def synthetic_strip(tracks, ns=500, half=20.0, seed=1):
    """tracks: list of functions u(s). Ballast bright (180) 4.8 m wide, tie band dark (110) 2.6 m, on grass."""
    rng = np.random.default_rng(seed)
    s = np.arange(ns) * DS
    u = np.arange(-half, half + 1e-6, DU)
    L = np.full((ns, len(u)), 95.0) + rng.normal(0, 6, (ns, len(u)))
    nir = np.full_like(L, 170.0)
    for f in tracks:
        for i, sv in enumerate(s):
            uc = f(sv)
            if uc is None:
                continue
            d = np.abs(u - uc)
            L[i, d < 2.4] = 180 + rng.normal(0, 5, int((d < 2.4).sum()))
            nir[i, d < 2.4] = 150
            L[i, d < 1.3] = 110 + rng.normal(0, 5, int((d < 1.3).sum()))
    img = np.zeros((4, ns, len(u)), np.uint8)
    for b in range(3):
        img[b] = np.clip(L, 1, 255)
    img[3] = np.clip(np.where(nir > 160, nir, L * 0.95), 1, 255)
    return img, s, u


class TestDetect(unittest.TestCase):
    def test_parallel_and_diverging_tracks(self):
        def div(sv):
            return 4.5 + max(0.0, sv - 150) * 0.08 if sv >= 60 else None
        img, s, u = synthetic_strip([lambda sv: 0.0, div])
        tr, S = Dt.detect_strip(img, s, u, Dt.bar_template())
        meds = sorted(float(np.median(t["u"])) for t in tr)
        self.assertTrue(any(abs(m) < 0.5 for m in meds), meds)
        near = [t for t in tr if abs(t["u"][0] - 4.5) < 1.0]
        self.assertTrue(near, meds)
        t = max(near, key=lambda t: t["s"][-1] - t["s"][0])
        # the diverging track drifts away at about the slope it was drawn with
        late = t["s"] > 200
        if late.any():
            fit = np.polyfit(t["s"][late], t["u"][late], 1)[0]
            self.assertAlmostEqual(fit, 0.08, delta=0.03)

    def test_grass_only_gives_nothing(self):
        img, s, u = synthetic_strip([])
        tr, _ = Dt.detect_strip(img, s, u, Dt.bar_template())
        self.assertEqual(tr, [])

    def test_template_learning_recovers_bar(self):
        img, s, u = synthetic_strip([lambda sv: 1.0])
        Lm, _, _ = Dt.bands(img)
        A = Dt._shear_mean(Lm, 0.0, Dt.LONG_HALF_ROWS)
        j0 = int(round((1.0 - u[0]) / DU))
        tmpl, n = Dt.learn_template([(A[r], j0 + (r % 5) - 2) for r in range(30, 470, 5)])
        self.assertGreaterEqual(n, 20)
        self.assertLess(tmpl[Dt.T_HALF], tmpl[Dt.T_HALF + 6])        # dark core, bright shoulders
        self.assertTrue(np.allclose(tmpl, tmpl[::-1]))


def line(p0, p1, n=50):
    return np.column_stack([np.linspace(p0[0], p1[0], n), np.linspace(p0[1], p1[1], n)])


class TestGraph(unittest.TestCase):
    def build(self):
        g = GR.Graph()
        g.add_node("A", (0, 0), kind="end")
        g.add_node("B", (1000, 0), kind="end")
        g.add_edge("m", "A", "B", line((0, 0), (1000, 0), 200), kind="main", source="mapped", mapped_by=["osm:way/1"],
                   bridge=False, bridge_structure=None, tunnel=False, name=None, coverage=1.0)
        return g

    def test_splice_creates_switch_with_side_and_angle(self):
        g = self.build()
        # a track that leaves the main at x=300 to the left at ~5.7 degrees (a No. 10 turnout), detected from 20 m out
        ang = math.radians(5.72)
        xy = np.array([(300 + d * math.cos(ang), d * math.sin(ang)) for d in np.arange(20, 220, 1.8)])
        added = GR.splice(g, [{"xy": xy, "score": np.full(len(xy), 0.9)}])
        self.assertEqual(len(added), 1)
        sws = GR.switches(g)
        self.assertEqual(len(sws), 1)
        sw = sws[0]
        self.assertEqual(sw["side"], "L")
        self.assertAlmostEqual(sw["diverge_angle_deg"], 5.7, delta=1.0)
        self.assertAlmostEqual(sw["turnout_number_est"], 10, delta=2.5)
        node = g.nodes[sw["node"]]
        self.assertAlmostEqual(node["xy"][0], 300, delta=4)
        # the switch splits the main: trunk + straight leg are main pieces, the diverging leg is the new track
        self.assertTrue(sw["legs"][1].startswith("d"))

    def test_unconnected_detection_stays_out_of_graph(self):
        g = self.build()
        xy = line((100, 300), (400, 300), 160)
        added = GR.splice(g, [{"xy": xy, "score": np.full(len(xy), 0.9)}])
        self.assertEqual(added, [])
        self.assertEqual(len(g.unconnected), 1)
        self.assertEqual(set(g.edges), {"m"})

    def test_heal_gap_continues_track_but_keeps_stub_ends(self):
        g = self.build()
        # a branch drawn 6 m short of the main it joins (heading straight at it): joined
        g.add_node("C", (500, 300), kind="end")
        g.add_node("D", (500, 6), kind="end")
        g.add_edge("br", "C", "D", line((500, 300), (500, 6), 60), kind="branch", source="mapped", mapped_by=[],
                   bridge=False, bridge_structure=None, tunnel=False, name=None)
        # a stub siding ending 4.5 m beside the main, parallel to it: a real end, left alone
        g.add_node("E", (100, -4.5), kind="end")
        g.add_node("F", (250, -4.5), kind="end")
        g.add_edge("st", "E", "F", line((100, -4.5), (250, -4.5), 40), kind="siding", source="mapped", mapped_by=[],
                   bridge=False, bridge_structure=None, tunnel=False, name=None)
        self.assertEqual(GR.heal_gaps(g, log=lambda m: None), 1)
        self.assertNotIn("D", g.nodes)
        joined = g.edges["br"]["b"]
        self.assertAlmostEqual(g.nodes[joined]["xy"][0], 500, delta=1)
        self.assertIn("E", g.nodes)
        self.assertIn("F", g.nodes)

    def test_parallel_groups_and_siding(self):
        g = self.build()
        # a passing siding 4.5 m to the right, joined at both ends
        xy = np.vstack([line((150, -0.4), (250, -4.5), 30), line((250, -4.5), (750, -4.5), 200), line((750, -4.5), (850, -0.4), 30)])
        GR.splice(g, [{"xy": CL.resample(xy), "score": np.full(len(CL.resample(xy)), 0.9)}])
        sws = GR.switches(g)
        self.assertEqual(len(sws), 2)
        GR.parallel_groups(g)
        GR.classify(g, sws)
        sid = [e for e in g.edges.values() if e["source"] == "detected"]
        self.assertEqual(len(sid), 1)
        self.assertEqual(sid[0]["kind"], "siding")
        self.assertIsNotNone(sid[0].get("parallel_group"))
        self.assertEqual({s["side"] for s in sws}, {"R", "L"})   # facing from each end the siding is on opposite hands


def decode_layer_names_and_ids(tile):
    """Tiny MVT reader: layer names and each feature's string props (enough to check the writer)."""
    def varint(b, i):
        v = s = 0
        while True:
            c = b[i]
            i += 1
            v |= (c & 0x7F) << s
            s += 7
            if c < 0x80:
                return v, i

    def fields(b):
        i, out = 0, []
        while i < len(b):
            k, i = varint(b, i)
            f, wt = k >> 3, k & 7
            if wt == 0:
                v, i = varint(b, i)
            elif wt == 1:
                v, i = b[i:i + 8], i + 8
            elif wt == 2:
                n, i = varint(b, i)
                v, i = b[i:i + n], i + n
            else:
                raise ValueError(wt)
            out.append((f, wt, v))
        return out
    layers = {}
    for f, _, v in fields(tile):
        if f != 3:
            continue
        lf = fields(v)
        name = [x[2].decode() for x in lf if x[0] == 1][0]
        keys = [x[2].decode() for x in lf if x[0] == 3]
        vals = []
        for x in lf:
            if x[0] == 4:
                vf = fields(x[2])[0]
                vals.append(vf[2].decode() if vf[0] == 1 else vf[2])
        feats = []
        for x in lf:
            if x[0] != 2:
                continue
            ff = fields(x[2])
            tags = [t for t in ff if t[0] == 2][0][2]
            ti, tl = 0, []
            while ti < len(tags):
                v, ti = varint(tags, ti)
                tl.append(v)
            feats.append({keys[tl[k]]: vals[tl[k + 1]] for k in range(0, len(tl), 2)})
        layers[name] = feats
    return layers


class TestCells(unittest.TestCase):
    def doc(self):
        # an edge from a switch in one z11 cell to an end in the next cell east (x boundary at -78.046875 at z11)
        return {"nodes": [{"id": "s1", "lon": -78.06, "lat": 38.95, "kind": "switch"},
                          {"id": "e1", "lon": -78.03, "lat": 38.95, "kind": "end"}],
                "edges": [{"id": "x1", "a": "s1", "b": "e1", "pts": [[-78.06, 38.95], [-78.03, 38.95]], "type": "main",
                           "source": "both", "confidence": 0.9, "review": False}]}

    def test_cut_portals_and_nodes(self):
        cells = CE.cut_cells(self.doc(), 11)
        self.assertEqual(len(cells), 2)
        portals = [n["id"] for c in cells.values() for n in c["nodes"] if n["kind"] == "portal"]
        self.assertEqual(portals, ["x1~1", "x1~1"])                         # same id from both sides
        real = [n["id"] for c in cells.values() for n in c["nodes"] if n["kind"] != "portal"]
        self.assertEqual(sorted(real), ["e1", "s1"])                         # each graph node exactly once
        pieces = sorted((p["piece"], p["from"], p["to"]) for c in cells.values() for _, p in c["edges"])
        self.assertEqual(pieces, [(0, "s1", "x1~1"), (1, "x1~1", "e1")])

    def test_write_and_read_back(self):
        from pmtiles.reader import MmapSource, Reader
        import gzip
        with tempfile.TemporaryDirectory() as d:
            w = CE.write_cells(self.doc(), d, 11)
            self.assertEqual(len(w), 2)
            for rec in w:
                with open(os.path.join(d, rec["path"]), "rb") as f:
                    r = Reader(MmapSource(f))
                    h = r.header()
                    self.assertEqual((h["min_zoom"], h["max_zoom"]), (11, 11))
                    c = rec["cell"]
                    tile = gzip.decompress(r.get(11, c["x"], c["y"]))
                    layers = decode_layer_names_and_ids(tile)
                    self.assertEqual(set(layers), {"rail_edges", "rail_nodes"})
                    self.assertEqual(layers["rail_edges"][0]["edge"], "x1")
                    self.assertTrue(rec["path"].startswith(f"cells/z11/{c['x']}/{c['y']}/rail.pmtiles"))


class TestJoin(unittest.TestCase):
    def test_join_collinear_pieces_only(self):
        a = {"xy": line((0, 0), (50, 0), 20), "score": np.ones(20)}
        b = {"xy": line((60, 0.3), (120, 0.3), 20), "score": np.ones(20)}
        c = {"xy": line((60, 15), (120, 30), 20), "score": np.ones(20)}     # not collinear: stays separate
        out = CL.join([a, b, c])
        self.assertEqual(len(out), 2)


if __name__ == "__main__":
    unittest.main()


def feat(kind, geom_type, coords, **props):
    p = {"kind": kind, "source": "test", "date": "2026-12-29", "id": props.pop("id", kind)}
    p.update(props)
    return {"type": "Feature", "geometry": {"type": geom_type, "coordinates": coords}, "properties": p}


class TestCorrections(unittest.TestCase):
    """Manual corrections (avt.rail.corrections) on a metric toy graph (identity coordinate transform)."""

    def setUp(self):
        from avt.rail import corrections as CR
        self.CR = CR
        self.g = TestGraph.build(None)

    def apply(self, *feats):
        return self.CR.apply(self.g, list(feats), lambda x, y: (x, y), log=lambda m: None)

    def test_validate_schema(self):
        ok = {"type": "FeatureCollection", "features": [
            feat("track", "LineString", [[-78.16, 38.99], [-78.161, 38.991]], tracks=2, usage="light", confidence=0.8),
            feat("bumper", "Point", [-78.169, 38.994], id="b1")]}
        self.assertEqual(self.CR.validate(ok), [])
        bad = {"type": "FeatureCollection", "features": [
            feat("track", "Point", [-78.16, 38.99], usage="sometimes"),
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]}, "properties": {"kind": "bumper"}}]}
        errs = self.CR.validate(bad)
        self.assertTrue(any("geometry" in e for e in errs))
        self.assertTrue(any("usage" in e for e in errs))
        self.assertTrue(any("source is required" in e for e in errs))

    def test_add_spur_with_switch_and_bumper(self):
        # a spur drawn from the main at x=400 out to the side, ending at a bumper
        r = self.apply(feat("track", "LineString", [[400, 0], [500, 10], [700, 40]], id="t1", usage="disused", type="spur"),
                       feat("bumper", "Point", [703, 41], id="b1"))
        t1 = r[0]
        self.assertEqual(t1["result"], "added")
        eid = t1["added"][0]
        e = self.g.edges[eid]
        self.assertEqual(e["source"], "observer")
        self.assertEqual(e["usage"], "disused")
        sws = GR.switches(self.g)
        self.assertEqual(len(sws), 1)
        self.assertEqual(sws[0]["legs"][1], eid)
        self.assertEqual(r[1]["result"], "set")
        self.assertTrue(self.g.nodes[r[1]["node"]]["bumper"])

    def test_confirm_and_delete(self):
        ang = math.radians(5.72)
        xy = np.array([(300 + d * math.cos(ang), d * math.sin(ang)) for d in np.arange(20, 220, 1.8)])
        added = GR.splice(self.g, [{"xy": xy, "score": np.full(len(xy), 0.9)}])
        self.assertEqual(len(added), 1)
        r = self.apply(feat("track", "LineString", [[50, 1], [950, 1]], id="ok", usage="active"),
                       feat("track", "LineString", xy[::10].tolist(), id="gone", action="delete"))
        by = {x["id"]: x for x in r}
        self.assertEqual(by["gone"]["edges"], added)
        self.assertNotIn(added[0], self.g.edges)
        self.assertEqual(by["ok"]["result"], "confirmed")
        for eid in by["ok"]["edges"]:
            self.assertTrue(self.g.edges[eid]["observed"])
            self.assertEqual(self.g.edges[eid]["usage"], "active")
        # the switch the deleted track hung on is now a plain junction
        self.assertEqual(GR.switches(self.g), [])

    def test_join_closes_gap(self):
        self.g.add_node("C", (1060, 0), kind="end")
        self.g.add_node("D", (1400, 0), kind="end")
        self.g.add_edge("n", "C", "D", line((1060, 0), (1400, 0), 50), kind="main", source="mapped", mapped_by=[],
                        bridge=False, bridge_structure=None, tunnel=False, name=None)
        r = self.apply(feat("track", "LineString", [[1000, 0], [1060, 0]], id="j", action="join"))
        self.assertEqual(r[0]["result"], "added")
        inc = self.g.incident()
        self.assertEqual(len(inc["B"]), 2)
        self.assertEqual(len(inc["C"]), 2)

    def test_tracks_count_warning(self):
        r = self.apply(feat("track", "LineString", [[100, 0], [900, 0]], id="two", tracks=2))
        self.assertEqual(r[0]["tracks_found"], 1)
        self.assertIn("warnings", r[0])
