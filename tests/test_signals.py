"""Offline checks for the signals and crossing-safety layer (avt.rail.signals): a synthetic main line with a passing
siding, a spur and one public crossing, built in UTM meters and converted to lon/lat like a real graph.json."""
import json
import math
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from avt.rail import corrections as CR  # noqa: E402
from avt.rail import guides as G  # noqa: E402
from avt.rail import signals as SG  # noqa: E402

EPSG = 32617
PROJ = G.Projector(EPSG)
X0, Y0 = 740000.0, 4310000.0


def ll(x, y):
    lo, la = PROJ.inv.transform(X0 + x, Y0 + y)
    return [round(lo, 7), round(la, 7)]


def edge(eid, a, b, pts, typ):
    pts = np.asarray(pts, float)
    dense = []
    for p, q in zip(pts[:-1], pts[1:]):
        n = max(1, int(np.hypot(*(q - p)) / 4))
        dense += [p + (q - p) * k / n for k in range(n)]
    dense.append(pts[-1])
    return {"id": eid, "a": a, "b": b, "pts": [ll(*p) for p in dense], "type": typ,
            "length_m": float(sum(np.hypot(*(q - p)) for p, q in zip(pts[:-1], pts[1:]))), "bridge": False}


def toy_graph():
    """Main line west-east 0..12000 m along y=0; siding y=4.5 from 5000 to 7000 (switches at 4950 / 7050);
    spur off the main at 9000 going north-east; public crossing at x=3000 (FRA 000001A)."""
    nodes = {"w": (0, 0), "s1": (4950, 0), "s2": (7050, 0), "sp": (9000, 0), "x1": (3000, 0), "e": (12000, 0),
             "spe": (9300, 60)}
    kinds = {"w": "end", "e": "end", "s1": "switch", "s2": "switch", "sp": "switch", "x1": "crossing", "spe": "end"}
    doc = {"nodes": [{"id": k, "lon": ll(*v)[0], "lat": ll(*v)[1], "kind": kinds[k]} for k, v in nodes.items()],
           "edges": [edge("m1", "w", "x1", [(0, 0), (3000, 0)], "main"),
                     edge("m2", "x1", "s1", [(3000, 0), (4950, 0)], "main"),
                     edge("m3", "s1", "s2", [(4950, 0), (7050, 0)], "main"),
                     edge("sd", "s1", "s2", [(4950, 0), (5000, 4.5), (7000, 4.5), (7050, 0)], "siding"),
                     edge("m4", "s2", "sp", [(7050, 0), (9000, 0)], "main"),
                     edge("m5", "sp", "e", [(9000, 0), (12000, 0)], "main"),
                     edge("sp1", "sp", "spe", [(9000, 0), (9060, 8), (9300, 60)], "spur")],
           "switches": [{"node": "s1", "trunk": "m2", "legs": ["m3", "sd"], "side": "L"},
                        {"node": "s2", "trunk": "m4", "legs": ["m3", "sd"], "side": "R"},
                        {"node": "sp", "trunk": "m4", "legs": ["m5", "sp1"], "side": "L"}],
           "crossings": [{"kind": "level", "lon": ll(3000, 0)[0], "lat": ll(3000, 0)[1], "edge": "m1", "node": "x1",
                          "road": "secondary", "fra": "000001A"}],
           "yards": [], "generator": {}, "built_utc": "x"}
    return doc


def fra(signaled="Yes", speed="45", gates="2", mp="10.00"):
    lo, la = ll(3000, 0)
    return [{"crossingid": "000001A", "crossingtype": "Public", "crossingposition": "At Grade", "crossingclosed": "No",
             "tracksignaled": signaled, "maximumtimetablespeed": speed, "countroadwaygatearms": gates,
             "countflashinglightpair": "4", "numberofbells": "1", "numbercrossbuckassemblies": "2",
             "numberofmaintracks": "1", "whistleban": "No", "railroadmilepostprefix": "Q",
             "railroadmilepostnumber": mp, "latitude": str(la), "longitude": str(lo), "revisiondate": "2026-01-01"}]


def road():
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [ll(3000, -300), ll(3000, 300)]},
         "properties": {"highway": "secondary"}}]}


def feat(kind, gtype, coords, **p):
    return {"type": "Feature", "geometry": {"type": gtype, "coordinates": coords},
            "properties": {"kind": kind, "source": "test", "date": "2026-12-29", **p}}


def build(records=None, corrections=(), rules=None):
    rules = rules or SG.load_rules()
    b = SG.Builder(toy_graph(), PROJ, rules, records if records is not None else fra(), {"features": []}, road(),
                   area=None, log=lambda m: None)
    for i, f in enumerate(corrections):
        f["properties"].setdefault("id", f"c{i + 1}")
    rep = b.run(list(corrections))
    return b, rep


def of(b, kind, typ=None):
    return [f for f in b.features if f["kind"] == kind and (typ is None or f.get("type") == typ)]


class TestSignals(unittest.TestCase):
    def test_territory_from_fra(self):
        b, _ = build()
        self.assertEqual(b.terr["m3"]["system"], "signaled")
        self.assertEqual(b.terr["m3"]["source"], "fra")
        self.assertEqual(b.terr["m3"]["speed_mph"], 45)
        b2, _ = build(fra(signaled="No"))
        self.assertEqual(b2.terr["m3"]["system"], "dark")
        b3, _ = build([])
        self.assertEqual(b3.terr["m3"]["system"], "unknown")

    def test_unknown_territory_asserts_no_signals(self):
        b, _ = build([])
        self.assertEqual(of(b, "signal"), [])

    def test_homes_approach_and_blocks(self):
        b, _ = build()
        homes = of(b, "signal", "home")
        # 2 on the main at each siding end, plus 1 on the siding at each end
        self.assertEqual(len(homes), 6)
        main_homes = sorted(f["chainage_m"] for f in homes if f.get("path"))
        self.assertAlmostEqual(main_homes[0], 4950 - 60, delta=2)
        self.assertAlmostEqual(main_homes[-1], 7050 + 60, delta=2)
        D = SG.braking_m(45, b.rules)
        appr = [f for f in of(b, "signal", "approach") if f["_dir"] == 1 and f["chainage_m"] < 4950]
        self.assertTrue(appr)
        self.assertAlmostEqual(appr[0]["chainage_m"], 4890 - D, delta=60)
        # every signal stands to the right of the train it governs (single track)
        for f in of(b, "signal"):
            if f.get("path"):
                a = math.radians(f["direction_deg"])
                t = np.array([math.sin(a), math.cos(a)])
                xy, _ = b.net.at(b.net.paths[0], f["chainage_m"])
                off = float(np.dot(f["xy"] - xy, [t[1], -t[0]]))
                if f["side"] == "right":
                    self.assertGreater(off, 2.0, f["id"])
                else:      # the siding lies on the right: placed on the left
                    self.assertEqual(f["side"], "left", f["id"])
                    self.assertLess(off, -2.0, f["id"])
        # between the two ends of the passing siding only the home signals of the two control points
        inside = [f for f in of(b, "signal") if f.get("chainage_m") and 4950 < f["chainage_m"] < 7050]
        self.assertEqual(sorted(f["type"] for f in inside), ["home", "home"])
        # no signal within 40 m of the level crossing
        for f in of(b, "signal"):
            if f.get("chainage_m") is not None:
                self.assertGreater(abs(f["chainage_m"] - 3000), 39)
        # blocks on the open end are about the configured length
        lim = max(b.rules["signaled"]["block_target_m"], b.rules["signaled"]["no_intermediate_max_m"]) + 200
        for dirn in (1, -1):
            ch = sorted(f["chainage_m"] for f in of(b, "signal") if f.get("_dir") == dirn)
            self.assertTrue(all(g <= lim for g in np.diff(ch)), (dirn, ch))

    def test_next_signal_chain(self):
        b, _ = build()
        east = sorted([f for f in of(b, "signal") if f.get("_dir") == 1], key=lambda f: f["chainage_m"])
        for a, c in zip(east, east[1:]):
            self.assertEqual(a["next"], c["id"])

    def test_whistle_posts_derail_stand_mileposts(self):
        b, _ = build()
        wp = sorted(f["xy"][0] - X0 for f in of(b, "whistle_post"))
        self.assertEqual(len(wp), 2)
        self.assertAlmostEqual(wp[0], 3000 - 402, delta=2)
        self.assertAlmostEqual(wp[1], 3000 + 402, delta=2)
        self.assertEqual(len(of(b, "derail")), 1)
        self.assertEqual(of(b, "derail")[0]["edge"], "sp1")
        stands = of(b, "switch_stand")
        self.assertEqual([f["switch"] for f in stands], ["sp"])    # the siding switches are power switches
        # one FRA milepost is not enough to fit a scale: no mileposts
        self.assertEqual(of(b, "milepost"), [])

    def test_crossing_devices_confirmed_by_fra(self):
        b, _ = build()
        asm = of(b, "crossing_assembly")
        self.assertEqual(len(asm), 2)
        for f in asm:
            self.assertEqual(f["status"], "confirmed")
            self.assertEqual(f["position"], "rule")
            self.assertTrue(f["devices"]["gate"])
            self.assertTrue(f["devices"]["crossbuck"])
        self.assertEqual(sum(1 for f in asm if f["devices"].get("bell")), 1)
        # the two assemblies stand on opposite sides of the track and of the road
        ys = sorted(f["xy"][1] - Y0 for f in asm)
        self.assertLess(ys[0], -4)
        self.assertGreater(ys[1], 4)

    def test_unmatched_fra_record_attaches_to_nearby_crossing(self):
        d = toy_graph()
        d["crossings"][0]["fra"] = None
        b = SG.Builder(d, PROJ, SG.load_rules(), fra(), {"features": []}, road(), log=lambda m: None)
        b.run([])
        self.assertEqual(len(b.xings), 1)
        self.assertEqual(b.xings[0]["fra"], "000001A")
        self.assertEqual(b.xings[0]["equipment_status"], "confirmed")

    def test_inferred_crossing_without_fra(self):
        b, _ = build([])     # no FRA record at all
        x = [c for c in b.xings if c["in_graph"]][0]
        self.assertEqual(x["equipment_status"], "inferred")
        self.assertEqual(x["rule"], "XR-1")
        self.assertTrue(all(f["status"] == "inferred" for f in of(b, "crossing_assembly") if f["crossing"] == x["id"]))

    def test_dark_territory(self):
        b, _ = build(fra(signaled="No", speed="25"))
        self.assertEqual(of(b, "signal"), [])
        self.assertEqual(sorted(f["switch"] for f in of(b, "switch_stand")), ["s1", "s2", "sp"])
        self.assertEqual(len(of(b, "whistle_post")), 2)

    def test_corrections(self):
        b0, _ = build()
        home = sorted([f for f in of(b0, "signal", "home") if f.get("path")], key=lambda f: f["chainage_m"])[0]
        appr = [f for f in of(b0, "signal", "approach")][0]
        b, rep = build(corrections=[
            feat("signal", "Point", [home["lon"], home["lat"]], action="confirm"),
            feat("signal", "Point", ll(4000, -3), action="move", target=appr["id"], mount="bridge"),
            feat("wayside", "Point", ll(2500, 3.5), type="milepost", value="Q9"),
            feat("signal", "Point", ll(8000, -3), action="add", signal_type="intermediate"),
            feat("crossing", "Point", ll(3000, 0), gates=0, flasher_pairs=2),
        ])
        res = {r["id"]: r for r in rep}
        self.assertEqual(res["c1"]["result"], "confirmed")
        self.assertEqual(res["c2"]["result"], "moved")
        self.assertEqual(res["c3"]["result"], "added")
        self.assertEqual(res["c5"]["result"], "set")
        h = next(f for f in b.features if f["id"] == home["id"])
        self.assertEqual((h["status"], h["source"]), ("confirmed", "observer"))
        m = next(f for f in b.features if f["id"] == appr["id"])
        self.assertAlmostEqual(m["xy"][0] - X0, 4000, delta=1)
        self.assertEqual(m["mount"], "bridge")
        added = next(f for f in b.features if f["id"] == res["c4"]["feature"])
        self.assertAlmostEqual(added["direction_deg"], 90, delta=2)     # south of an east-west track -> eastbound (right-hand)
        asm = of(b, "crossing_assembly")
        self.assertTrue(all(not f["devices"].get("gate") for f in asm))
        self.assertTrue(all(f["source"] == "observer" for f in asm))
        # delete
        b2, rep2 = build(corrections=[feat("signal", "Point", [home["lon"], home["lat"]], action="delete")])
        self.assertEqual(rep2[0]["result"], "deleted")
        self.assertFalse(any(f["id"] == home["id"] for f in b2.features))

    def test_territory_correction(self):
        b, rep = build(corrections=[feat("territory", "LineString", [ll(-10, 0), ll(12010, 0)], signal_system="dark")])
        self.assertEqual(rep[0]["result"], "set")
        self.assertEqual(b.terr["m3"]["system"], "dark")
        self.assertEqual(of(b, "signal"), [])

    def test_validate_new_kinds(self):
        ok = {"type": "FeatureCollection", "features": [
            feat("signal", "Point", [-78.2, 38.9], signal_type="home", action="add"),
            feat("wayside", "Point", [-78.2, 38.9], type="whistle_post"),
            feat("territory", "LineString", [[-78.2, 38.9], [-78.21, 38.91]], signal_system="abs"),
            feat("crossing", "Point", [-78.2, 38.9], gates=2, flasher_pairs=4, quiet_zone=False)]}
        self.assertEqual(CR.validate(ok), [])
        bad = {"type": "FeatureCollection", "features": [
            feat("wayside", "Point", [-78.2, 38.9]),
            feat("territory", "LineString", [[-78.2, 38.9], [-78.21, 38.91]]),
            feat("signal", "Point", [-78.2, 38.9], signal_type="semaphore", action="move"),
            feat("crossing", "Point", [-78.2, 38.9], gates="two")]}
        errs = CR.validate(bad)
        for word in ("wayside type", "signal_system", "signal_type", "move needs", "gates"):
            self.assertTrue(any(word in e for e in errs), word)

    def test_graph_apply_ignores_signal_kinds(self):
        from avt.rail import graph as GR
        g = GR.Graph()
        g.add_node("a", (0, 0), kind="end")
        g.add_node("b", (100, 0), kind="end")
        g.add_edge("e", "a", "b", np.array([[0, 0], [100, 0]], float), kind="main")
        f = feat("signal", "Point", [50, 3], id="s1")
        self.assertEqual(CR.apply(g, [f], lambda x, y: (x, y), log=lambda m: None), [])

    def test_doc_and_cells(self):
        b, rep = build()
        doc = SG.to_doc(b, {"id": "toy"}, b.rules, [], rep, {"name": "test"})
        s = json.dumps(doc)
        self.assertNotIn("NaN", s)
        sm = doc["summary"]
        self.assertEqual(sm["features"]["signal:home"]["inferred"], 6)
        self.assertEqual(sm["crossings_by_equipment"]["gates+flashers"]["confirmed"], 1)
        doc["_edges"] = toy_graph()["edges"]
        with tempfile.TemporaryDirectory() as d:
            w = SG.write_cells(doc, d, z=11)
            self.assertTrue(w)
            from avt.rail import cells as CE
            info = CE.decode_check(os.path.join(d, w[0]["path"]))
            self.assertEqual(info["meta"]["layer"], "signals")
            self.assertEqual(sum(x["features"] for x in w), len(doc["features"]))


if __name__ == "__main__":
    unittest.main()
