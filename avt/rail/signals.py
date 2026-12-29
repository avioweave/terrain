"""Railroad signals and crossing safety for the track graph: every public fact first, then rule-based inference.

  python -m avt.rail.signals build <config> <package dir> [--rules configs/rail-signals/<rules>.json]
                                   [--corrections FILE ...] [--refresh]

Reads `<package>/rail/graph.json` (written by `avt.rail.run write`), the cached guide sources, the full FRA
Highway-Rail Crossing Inventory and OpenStreetMap railway detail nodes, and writes

  <package>/rail/signals.json                     every feature + territory per edge + crossings + summary counts
  <package>/rail/signals.geojson                  the same features for viewers
  <package>/cells/z11/<x>/<y>/signals.pmtiles     one archive per cell (layers rail_signals, rail_territory)

Each feature says whether it is **confirmed** (a public record, an OSM tag or a manual correction says it exists) or
**inferred** (placed by a rule), with `source`, `rule`, `confidence` (low / medium / high), the `inputs` it used and a
short `why`. Positions of confirmed crossing devices are still placed by rule (`position: "rule"`): the FRA inventory
counts devices per crossing, it does not survey them. Rules: docs/SIGNALS.md. Format: docs/FORMAT-rail.md "signals".
"""
import argparse
import hashlib
import heapq
import json
import math
import os
import sys
import time

import numpy as np
from shapely.geometry import LineString, Point, shape

from . import cells as CE
from . import corrections as CR
from . import guides as G
from . import sources as S

MPH = 0.44704
MILE = 1609.344
DEFAULT_RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             "configs", "rail-signals", "na-freight-generic.json")
REFERENCES = [
    {"id": "49CFR236", "what": "49 CFR Part 236 (signal and train control systems: block signal and interlocking "
     "requirements, signal location relative to the track it governs)", "link": "https://www.ecfr.gov/current/title-49/part-236"},
    {"id": "49CFR222", "what": "49 CFR Part 222 (use of locomotive horns at public highway-rail grade crossings; "
     "quiet zones; horn sounded 15-20 s before a public crossing, not more than 1/4 mile ahead)",
     "link": "https://www.ecfr.gov/current/title-49/part-222"},
    {"id": "49CFR234", "what": "49 CFR Part 234 (grade crossing safety: warning system maintenance, inventory "
     "reporting, emergency notification signs)", "link": "https://www.ecfr.gov/current/title-49/part-234"},
    {"id": "MUTCD8", "what": "FHWA MUTCD Part 8 (traffic control for railroad and light rail transit grade crossings: "
     "crossbucks, stop/yield at passive crossings, flashing-light signals, gates, advance warning signs)",
     "link": "https://mutcd.fhwa.dot.gov/"},
    {"id": "practice", "what": "General North American practice (home signals at control points, approach signals a "
     "braking distance ahead, intermediate signals 1-3 miles apart, signals to the right of the track they govern, "
     "dwarf signals for low-speed moves, derails on spurs). Described in our own words; no rulebook text is copied."},
]
SIG_KINDS = ("signal", "wayside", "territory")
WAYSIDE_TYPES = ("whistle_post", "milepost", "yard_limit", "derail", "switch_stand")
SIGNAL_TYPES = ("home", "approach", "intermediate", "dwarf", "unknown")
SYSTEMS = ("ctc", "abs", "apb", "signaled", "dark", "unknown")
EQUIP_KEYS = ("gates", "flasher_pairs", "cantilevers", "bells", "crossbucks", "stop_signs", "yield_signs")


def load_rules(path=None):
    rules = json.load(open(path or DEFAULT_RULES))
    raw = json.dumps(rules, sort_keys=True).encode()
    rules["_sha256"] = hashlib.sha256(raw).hexdigest()
    return rules


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def braking_m(speed_mph, rules):
    """Rule-of-thumb distance a heavy freight train needs to stop from speed: v^2 / 2a + reaction time, clamped."""
    b = rules["braking"]
    v = (speed_mph or b["default_speed_mph"]) * MPH
    d = v * v / (2 * b["decel_mps2"]) + v * b["reaction_s"]
    return float(min(b["max_m"], max(b["min_m"], round(d / 50) * 50)))


def bearing(dx, dy):
    return round((math.degrees(math.atan2(dx, dy)) + 360) % 360, 1)


# ------------------------------------------------------------------------------------------------ network
class Net:
    """The exported track graph in metric coordinates, plus straight-through running paths."""

    def __init__(self, doc, proj):
        self.proj = proj
        self.nodes, self.edges = {}, {}
        for n in doc["nodes"]:
            x, y = proj.fwd.transform(n["lon"], n["lat"])
            self.nodes[n["id"]] = {**n, "xy": np.array([x, y])}
        for e in doc["edges"]:
            xs, ys = proj.fwd.transform([p[0] for p in e["pts"]], [p[1] for p in e["pts"]])
            xy = np.column_stack([xs, ys])
            # pin the ends to the node positions (pts are resampled)
            xy[0], xy[-1] = self.nodes[e["a"]]["xy"], self.nodes[e["b"]]["xy"]
            self.edges[e["id"]] = {**e, "xy": xy, "line": LineString(xy)}
        self.inc = {}
        for e in self.edges.values():
            self.inc.setdefault(e["a"], []).append(e["id"])
            self.inc.setdefault(e["b"], []).append(e["id"])
        self.switches = {s["node"]: s for s in doc.get("switches", [])}

    def other(self, eid, nid):
        e = self.edges[eid]
        return e["b"] if e["a"] == nid else e["a"]

    def leave_dir(self, eid, nid, reach=20.0):
        """Unit vector leaving node nid along edge eid."""
        e = self.edges[eid]
        L = e["line"]
        if e["a"] == nid:
            p0, p1 = L.interpolate(0), L.interpolate(min(reach, L.length))
        else:
            p0, p1 = L.interpolate(L.length), L.interpolate(max(0.0, L.length - reach))
        v = np.array([p1.x - p0.x, p1.y - p0.y])
        n = np.hypot(*v)
        return v / n if n > 0 else np.array([1.0, 0.0])

    def point_on_edge(self, eid, nid, d):
        """(xy, unit tangent pointing away from nid) at distance d from node nid along edge eid (clamped)."""
        e = self.edges[eid]
        L = e["line"]
        d = min(max(d, 0.0), L.length)
        s = d if e["a"] == nid else L.length - d
        p = L.interpolate(s)
        q = L.interpolate(min(L.length, s + 3)) if e["a"] == nid else L.interpolate(max(0.0, s - 3))
        r = L.interpolate(max(0.0, s - 3)) if e["a"] == nid else L.interpolate(min(L.length, s + 3))
        v = np.array([q.x - r.x, q.y - r.y])
        n = np.hypot(*v)
        return np.array([p.x, p.y]), (v / n if n > 0 else np.array([1.0, 0.0]))

    def build_paths(self, types, store=True):
        """Chains of running track (types) through nodes, pairing at each node the two running edges that continue
        each other most straight (deflection under 35 degrees). Each path: {id, steps [(eid, forward)], line, s_nodes}."""
        run = {eid for eid, e in self.edges.items() if e["type"] in types}
        pair = {}
        for nid, es in self.inc.items():
            rs = [x for x in es if x in run]
            best = []
            for i in range(len(rs)):
                for j in range(i + 1, len(rs)):
                    c = float(np.dot(self.leave_dir(rs[i], nid), self.leave_dir(rs[j], nid)))
                    if c < -0.82:
                        best.append((c, rs[i], rs[j]))
            used = set()
            for c, a, b in sorted(best):
                if a in used or b in used:
                    continue
                used |= {a, b}
                pair[(nid, a)] = b
                pair[(nid, b)] = a
        seen, paths = set(), []
        for e0 in sorted(run):
            if e0 in seen:
                continue
            # walk back to a chain start from e0's a end
            cur, nid, guard = e0, self.edges[e0]["a"], 0
            while (nid, cur) in pair and guard < 10000:
                nxt = pair[(nid, cur)]
                if nxt == e0:
                    break
                nid = self.other(nxt, nid)
                cur = nxt
                guard += 1
            # cur is the first edge; nid is its outer end
            steps, start = [], nid
            node = start
            while cur not in seen:
                seen.add(cur)
                fwd = self.edges[cur]["a"] == node
                steps.append((cur, fwd))
                node = self.other(cur, node)
                if (node, cur) not in pair:
                    break
                cur = pair[(node, cur)]
            xy, s_nodes, s = [], {start: 0.0}, 0.0
            for eid, fwd in steps:
                pts = self.edges[eid]["xy"] if fwd else self.edges[eid]["xy"][::-1]
                xy += list(pts if not xy else pts[1:])
                s += self.edges[eid]["line"].length
                s_nodes[self.edges[eid]["b"] if fwd else self.edges[eid]["a"]] = s
            if len(xy) < 2:
                continue
            ln = LineString(xy)
            # node chainages measured on the joined line
            s_nodes = {n: ln.project(Point(self.nodes[n]["xy"])) for n in s_nodes}
            paths.append({"id": f"p{len(paths) + 1}", "steps": steps, "line": ln, "s_nodes": s_nodes,
                          "edges": [st[0] for st in steps], "start": start, "end": node})
        if store:
            self.paths = paths
            self.path_of_edge = {eid: p for p in paths for eid in p["edges"]}
        return paths

    def at(self, path, s):
        """(xy, unit tangent in increasing chainage) on a path."""
        L = path["line"]
        s = min(max(s, 0.0), L.length)
        p = L.interpolate(s)
        a, b = L.interpolate(max(0.0, s - 4)), L.interpolate(min(L.length, s + 4))
        v = np.array([b.x - a.x, b.y - a.y])
        n = np.hypot(*v)
        return np.array([p.x, p.y]), (v / n if n > 0 else np.array([1.0, 0.0]))

    def edge_at(self, path, s):
        acc = 0.0
        for eid, _ in path["steps"]:
            ln = self.edges[eid]["line"].length
            if s <= acc + ln + 1e-6:
                return eid
            acc += ln
        return path["steps"][-1][0]

    def locate(self, xy, maxd=40.0, paths=None):
        """(path, chainage, distance) of the nearest running path (or of `paths`) to xy, or None."""
        best = None
        P = Point(xy)
        for p in (paths if paths is not None else self.paths):
            d = p["line"].distance(P)
            if d <= maxd and (best is None or d < best[2]):
                best = (p, p["line"].project(P), d)
        return best

    def nearest_edge(self, xy, maxd=40.0, exclude=()):
        P = Point(xy)
        best = None
        for eid, e in self.edges.items():
            if eid in exclude:
                continue
            d = e["line"].distance(P)
            if d <= maxd and (best is None or d < best[0]):
                best = (d, eid)
        return best


# ------------------------------------------------------------------------------------------------ public facts
def fra_index(records):
    return {r["crossingid"]: r for r in records if r.get("crossingid")}


def fra_open_at_grade(r):
    return r.get("crossingposition") == "At Grade" and r.get("crossingclosed") != "Yes"


def counties_of(ntad_fc, area_ll):
    out = set()
    for f in ntad_fc.get("features", []):
        p = f["properties"]
        if p.get("STATENAME") and p.get("COUNTYNAME") and p.get("LONGDD") is not None:
            if area_ll.contains(Point(p["LONGDD"], p["LATITUDE"])):
                out.add((p["STATENAME"], p["COUNTYNAME"]))
    return out


def fra_devices(r):
    """Warning devices the FRA inventory lists for a crossing (counts per crossing, not positions)."""
    return {"gates": _int(r.get("countroadwaygatearms")),
            "flasher_pairs": _int(r.get("countflashinglightpair")),
            "flasher_masts": _int(r.get("countmastmountedflashinglight")),
            "cantilevers": _int(r.get("countcantileveroverlane")) + _int(r.get("countcantilevernolane")),
            "bells": _int(r.get("numberofbells")),
            "crossbucks": _int(r.get("numbercrossbuckassemblies")),
            "stop_signs": _int(r.get("numberstopsigns")),
            "yield_signs": _int(r.get("numberyieldsigns")),
            "advance_warning_signs": _int(r.get("advancewarnings")),
            "ens_sign": r.get("enssigndisplayed") == "Yes",
            "gate_configuration": r.get("gateconfiguration"),
            "train_detection": r.get("traindetection1")}


def fra_summary(r):
    """Public, non-identifying FRA facts copied onto a crossing record."""
    keep = ("crossingid", "crossingtype", "crossingposition", "crossingclosed", "reasondescription", "revisiondate",
            "railroadcode", "railroadsubdivision", "railroadmilepostprefix", "railroadmilepostnumber",
            "maximumtimetablespeed", "numberofmaintracks", "numberofsidingtracks", "numberofyardtracks",
            "numberofindustrytracks", "totaldaylightthrutrains", "totalnighttimethrutrains", "totalswitchingtrains",
            "movementsperday", "tracksignaled", "whistleban", "highwaypaved", "countyname", "url")
    return {k: r[k] for k in keep if r.get(k) not in (None, "")}


def osm_rail_nodes(fc, proj, area):
    out = []
    for f in fc.get("features", []):
        if f["geometry"]["type"] != "Point":
            continue
        lo, la = f["geometry"]["coordinates"]
        x, y = proj.fwd.transform(lo, la)
        if area is not None and not area.contains(Point(x, y)):
            continue
        out.append({"xy": np.array([x, y]), "tags": f["properties"], "osm": f["properties"].get("osm_node")})
    return out


# ------------------------------------------------------------------------------------------------ builder
class Builder:
    def __init__(self, doc, proj, rules, fra_records, osm_detail, osm_cross, area=None, log=print):
        self.doc, self.proj, self.rules, self.log = doc, proj, rules, log
        self.net = Net(doc, proj)
        self.net.build_paths(rules["territory"]["running_types"])
        if area is not None:      # only records inside the region (the graph's padded area)
            def inside(r):
                try:
                    return area.contains(Point(proj.fwd.transform(float(r["longitude"]), float(r["latitude"]))))
                except (KeyError, TypeError, ValueError):
                    return True    # no position: keep (matched by id only)
            fra_records = [r for r in fra_records if inside(r)]
        self.fra = fra_index(fra_records)
        self.osm_nodes = osm_rail_nodes(osm_detail, proj, area)
        self.roads = []
        for f in (osm_cross or {}).get("features", []):
            if f["geometry"]["type"] == "LineString" and "highway" in f["properties"]:
                self.roads.append((proj.geom(shape(f["geometry"])), f["properties"]))
        self.features, self.ids = [], set()
        self.notes = []

    # ---------------------------------------------------------------- helpers
    def ll(self, xy):
        lo, la = self.proj.inv.transform(float(xy[0]), float(xy[1]))
        return round(lo, 7), round(la, 7)

    def add(self, kind, xy, **props):
        base = f"{props.get('type') or kind}-{int(round(xy[0]))}_{int(round(xy[1]))}"
        fid, k = base, 0
        while fid in self.ids:
            k += 1
            fid = f"{base}-{k}"
        self.ids.add(fid)
        lo, la = self.ll(xy)
        f = {"id": fid, "kind": kind, "lon": lo, "lat": la, "xy": np.asarray(xy, float), **props}
        self.features.append(f)
        return f

    def side_place(self, xy, t, offset, own_edges=()):
        """Position to the right of travel direction t; left if another track lies on the right; over the tracks
        (signal bridge / cantilever) if both sides are taken. Returns (xy, side, rule note)."""
        c = self.rules["common"]
        right = np.array([t[1], -t[0]])
        taken = {"right": False, "left": False}
        for side, sgn in (("right", 1), ("left", -1)):
            for k in (2.0, 4.0, c["adjacent_track_m"]):
                q = xy + right * sgn * k
                hit = self.net.nearest_edge(q, 1.6, exclude=own_edges)
                if hit:
                    taken[side] = True
                    break
        if not taken["right"]:
            return xy + right * offset, "right", None
        if not taken["left"]:
            return xy - right * offset, "left", "another track on the right: placed on the left"
        return xy, "over", "tracks on both sides: on a signal bridge or cantilever over the track"

    # ---------------------------------------------------------------- territory
    def territory(self, overrides=()):
        """Signal system per edge from FRA 'track signaled' at the crossings on it (two nearest crossings along the
        track by network distance), plus timetable speed and the evidence. Overrides: manual `territory` lines."""
        T = self.rules["territory"]
        net = self.net
        # sources: graph crossing nodes with an open at-grade FRA record
        srcs = []
        for x in self.doc["crossings"]:
            r = self.fra.get(x.get("fra") or "")
            if not r or not x.get("node") or x["kind"] not in ("level", "level_unlisted"):
                continue
            if r.get("crossingposition") != "At Grade":
                continue
            srcs.append((x["node"], r))
        # FRA open at-grade crossings the graph has no crossing for: snap to the nearest edge as extra sources
        have = {x.get("fra") for x in self.doc["crossings"] if x.get("fra")}
        self.unmatched_fra = []
        for cid, r in self.fra.items():
            if cid in have or not fra_open_at_grade(r) or not r.get("latitude"):
                continue
            xy = np.array(self.proj.fwd.transform(float(r["longitude"]), float(r["latitude"])))
            hit = net.nearest_edge(xy, 60.0)
            self.unmatched_fra.append({"fra": cid, "xy": xy, "edge": hit[1] if hit else None,
                                       "dist_m": round(hit[0], 1) if hit else None, "record": r})
        # multi-label Dijkstra: up to 2 distinct sources per node
        best = {}
        pq = []
        for nid, r in srcs:
            heapq.heappush(pq, (0.0, nid, r["crossingid"]))
        for u in self.unmatched_fra:
            if u["edge"]:
                e = net.edges[u["edge"]]
                s = e["line"].project(Point(u["xy"]))
                heapq.heappush(pq, (s, e["a"], u["fra"]))
                heapq.heappush(pq, (e["line"].length - s, e["b"], u["fra"]))
        while pq:
            d, nid, cid = heapq.heappop(pq)
            lab = best.setdefault(nid, [])
            if any(c == cid for _, c in lab) or len(lab) >= 2 or d > T["max_extend_m"]:
                continue
            lab.append((d, cid))
            for eid in net.inc.get(nid, []):
                nb = net.other(eid, nid)
                heapq.heappush(pq, (d + net.edges[eid]["line"].length, nb, cid))
        terr = {}
        for eid, e in net.edges.items():
            cand = {}
            for nid in (e["a"], e["b"]):
                for d, cid in best.get(nid, []):
                    dd = d + e["line"].length / 2
                    if cid not in cand or dd < cand[cid]:
                        cand[cid] = dd
            near = sorted(cand.items(), key=lambda kv: kv[1])[:2]
            rec = {"edge": eid, "system": "unknown", "source": "none", "confidence": None, "speed_mph": None,
                   "evidence": "no FRA crossing record within %d m along the track" % T["max_extend_m"]}
            if near:
                r0 = self.fra[near[0][0]]
                sig = r0.get("tracksignaled")
                vals = [self.fra[c].get("tracksignaled") for c, _ in near]
                rec["system"] = "signaled" if sig == "Yes" else "dark" if sig == "No" else "unknown"
                rec["source"] = "fra"
                rec["confidence"] = "high" if len(set(vals)) == 1 and len(vals) == 2 else "medium"
                sp = _int(r0.get("maximumtimetablespeed")) if r0.get("maximumtimetablespeed") is not None else None
                rec["speed_mph"] = sp
                rec["subdivision"] = r0.get("railroadsubdivision")
                rec["railroad"] = r0.get("railroadcode")
                rec["evidence"] = "; ".join(
                    f"FRA {c} track signaled={self.fra[c].get('tracksignaled', '?')}, timetable "
                    f"{self.fra[c].get('maximumtimetablespeed', '?')} mph, {d / 1000:.1f} km along the track"
                    for c, d in near)
                if sp is not None and sp <= T["out_of_service_speed_mph"] and r0.get("reasondescription") == "No Train Traffic":
                    rec["out_of_service"] = True
            terr[eid] = rec
        force = T.get("force")
        for eid, rec in terr.items():
            if force:
                rec.update(system=force, source="rules", confidence="low",
                           evidence=f"rules file forces '{force}' for the whole region")
            elif rec["system"] == "unknown" and T.get("unknown_mode", "none") != "none":
                rec.update(system=T["unknown_mode"], source="rules", confidence="low",
                           evidence=rec["evidence"] + f"; assumed '{T['unknown_mode']}' by the rules file")
        for ov in overrides:
            for eid in ov["edges"]:
                terr[eid].update(system=ov["system"], source="observer", confidence="high", correction=ov["id"],
                                 evidence=f"manual correction {ov['id']}")
                if ov.get("speed_mph") is not None:
                    terr[eid]["speed_mph"] = ov["speed_mph"]
        self.terr = terr
        return terr

    def is_signaled(self, eid):
        return self.terr[eid]["system"] in ("ctc", "abs", "apb", "signaled")

    def is_dark(self, eid):
        return self.terr[eid]["system"] == "dark"

    def speed(self, eid):
        sp = self.terr[eid].get("speed_mph")
        return sp if sp else self.rules["braking"]["default_speed_mph"]

    # ---------------------------------------------------------------- crossings
    def crossings(self):
        """One record per level crossing (graph + FRA crossings the graph lacks) with equipment and status."""
        C = self.rules["crossing"]
        out = []
        items = []
        for x in self.doc["crossings"]:
            if x["kind"] not in ("level", "level_unlisted"):
                continue
            xy = np.array(self.proj.fwd.transform(x["lon"], x["lat"]))
            items.append({"xy": xy, "fra": x.get("fra"), "edge": x.get("edge"), "node": x.get("node"),
                          "road": x.get("road"), "graph": True, "kind": x["kind"]})
        for u in self.unmatched_fra:
            # a graph crossing without an FRA id close by is the same crossing (positions differ by tens of meters)
            near = [it for it in items if not it["fra"]]
            best = min(near, key=lambda it: float(np.hypot(*(it["xy"] - u["xy"]))), default=None)
            if best is not None and np.hypot(*(best["xy"] - u["xy"])) < 60:
                best["fra"] = u["fra"]
                best["fra_offset_m"] = round(float(np.hypot(*(best["xy"] - u["xy"]))), 1)
                best["fra_matched_here"] = True
                continue
            if not u["edge"]:
                self.notes.append(f"FRA {u['fra']} (open, at grade) lies more than 60 m from every track; not placed")
                continue
            e = self.net.edges[u["edge"]]
            p = e["line"].interpolate(e["line"].project(Point(u["xy"])))
            items.append({"xy": np.array([p.x, p.y]), "fra": u["fra"], "edge": u["edge"], "node": None, "road": None,
                          "graph": False, "kind": "level", "fra_offset_m": u["dist_m"]})
        # one road over several tracks is one crossing: the graph has a crossing per track (same FRA id, or unlisted
        # crossings a few meters apart); merge them, keep the tracks
        merged = []
        for it in items:
            for m in merged:
                same = (it["fra"] and it["fra"] == m["fra"] and np.hypot(*(it["xy"] - m["xy"])) < 60) or \
                       (not it["fra"] and not m["fra"] and np.hypot(*(it["xy"] - m["xy"])) < 25)
                if same:
                    m["members"].append(it)
                    m["xy"] = np.mean([q["xy"] for q in m["members"]], axis=0)
                    break
            else:
                merged.append({**it, "members": [it]})
        for m in merged:
            # the crossing's own track: the highest-ranked track type among the members
            rank = {"main": 0, "branch": 1, "siding": 2, "crossover": 3, "yard": 4, "industry": 5, "spur": 6}
            best = min(m["members"], key=lambda q: rank.get(self.net.edges[q["edge"]]["type"] if q["edge"] in self.net.edges else "", 9))
            m["edge"], m["node"] = best["edge"], best["node"]
            m["tracks_crossed"] = len(m["members"])
            m["nodes"] = [q["node"] for q in m["members"] if q["node"]]
        items = merged
        for it in items:
            r = self.fra.get(it["fra"] or "")
            e = self.net.edges.get(it["edge"]) if it["edge"] else None
            track_type = e["type"] if e else None
            road_ln, road_p = self.road_at(it["xy"])
            rclass = (road_p or {}).get("highway") or it["road"]
            rec = {"id": f"xing-{int(round(it['xy'][0]))}_{int(round(it['xy'][1]))}", "xy": it["xy"],
                   "fra": it["fra"], "edge": it["edge"], "node": it["node"], "track_type": track_type,
                   "road_class": rclass, "in_graph": it["graph"], "tracks_crossed": it["tracks_crossed"],
                   "nodes": it["nodes"] or None}
            if it.get("fra_offset_m") is not None:
                rec["fra_offset_m"] = it["fra_offset_m"]
            if it.get("fra_matched_here"):
                rec["fra_match"] = "nearest unmatched FRA record within 60 m (matched in the signals stage)"
            public = None
            if r:
                rec["fra_record"] = fra_summary(r)
                public = r.get("crossingtype") == "Public"
                if r.get("crossingclosed") == "Yes":
                    rec.update(status="closed", equipment_status="none", equipment={}, source="fra", confidence="high",
                               why=f"FRA lists the crossing as closed ({r.get('reasondescription', 'no reason given')})")
                    out.append(rec)
                    continue
                if r.get("crossingposition") != "At Grade":
                    rec.update(status="grade_separated", equipment_status="none", equipment={}, source="fra",
                               confidence="high", why=f"FRA position: {r.get('crossingposition')}")
                    out.append(rec)
                    continue
                dev = fra_devices(r)
                rec.update(status="open", public=public, equipment=dev, equipment_status="confirmed", source="fra",
                           confidence="high", rule="FRA-inventory",
                           why=f"FRA inventory record revised {str(r.get('revisiondate', ''))[:10]}",
                           quiet_zone=r.get("whistleban") == "Yes")
                if not any(dev[k] for k in EQUIP_KEYS) and r.get("signsorsignals") != "No":
                    rec["note"] = "FRA lists no device counts for this crossing"
            else:
                public = rclass in C["public_road_classes"]
                for rule in C["infer"]:
                    w = rule["when"]
                    if "public" in w and w["public"] != public:
                        continue
                    if "track" in w and track_type not in w["track"]:
                        continue
                    dev = {k: 0 for k in EQUIP_KEYS}
                    dev.update(rule["devices"])
                    rec.update(status="open", public=public, equipment=dev, equipment_status="inferred",
                               source="inferred", confidence=rule["confidence"], rule=rule["id"],
                               why=rule["why"] + " (no FRA inventory record matches this crossing)")
                    break
                else:
                    rec.update(status="open", public=public, equipment={}, equipment_status="unknown", source="none",
                               confidence=None, why="no FRA record and no inference rule matched")
            rec["inputs"] = [x for x in (f"FRA {it['fra']}" if r else None, f"OSM road class {rclass}" if rclass else None,
                                         f"track type {track_type}" if track_type else None) if x]
            rec["road_bearing"] = self.road_bearing(road_ln, it["xy"], e)
            out.append(rec)
        self.xings = out
        return out

    def road_at(self, xy, maxd=15.0):
        P = Point(xy)
        best = None
        for ln, p in self.roads:
            if p.get("highway") in ("footway", "path", "steps", "cycleway", "proposed", "construction"):
                continue
            d = ln.distance(P)
            if d <= maxd and (best is None or d < best[0]):
                best = (d, ln, p)
        return (best[1], best[2]) if best else (None, None)

    def road_bearing(self, road_ln, xy, e):
        if road_ln is not None:
            s = road_ln.project(Point(xy))
            a, b = road_ln.interpolate(max(0.0, s - 8)), road_ln.interpolate(min(road_ln.length, s + 8))
            v = np.array([b.x - a.x, b.y - a.y])
            if np.hypot(*v) > 0:
                return {"deg": bearing(*v), "from": "osm road"}
        if e is not None:
            s = e["line"].project(Point(xy))
            a, b = e["line"].interpolate(max(0.0, s - 8)), e["line"].interpolate(min(e["line"].length, s + 8))
            v = np.array([-(b.y - a.y), b.x - a.x])
            return {"deg": bearing(*v), "from": "assumed square to the track"}
        return {"deg": 0.0, "from": "unknown"}

    def crossing_devices(self):
        """Per-approach device assemblies (one each side of the track, right of the approaching traffic)."""
        C = self.rules["crossing"]
        for x in self.xings:
            if x.get("status") != "open" or not x.get("equipment"):
                continue
            dev = x["equipment"]
            brg = math.radians(x["road_bearing"]["deg"])
            r = np.array([math.sin(brg), math.cos(brg)])
            hw = C["road_half_width_m"].get(x.get("road_class") or "default", C["road_half_width_m"]["default"])
            fr = x.get("fra_record", {})
            ntr = max(x.get("tracks_crossed") or 1, _int(fr.get("numberofmaintracks")) + _int(fr.get("numberofsidingtracks")) +
                      _int(fr.get("numberofyardtracks")) + _int(fr.get("numberofindustrytracks")))
            back = C["device_track_offset_m"] + (ntr - 1) * C["track_spacing_m"] / 2
            for k, sgn in enumerate((1, -1)):
                travel = r * sgn                       # direction road traffic moves on this approach
                right = np.array([travel[1], -travel[0]])
                pos = x["xy"] - travel * back + right * (hw + C["device_road_offset_m"])
                d = {"crossbuck": dev.get("crossbucks", 0) > k or dev.get("gates", 0) > 0 or dev.get("flasher_pairs", 0) > 0,
                     "flashers": int(math.ceil(dev.get("flasher_pairs", 0) / 2)) if k == 0 else dev.get("flasher_pairs", 0) // 2,
                     "gate": dev.get("gates", 0) > k,
                     "exit_gate": dev.get("gates", 0) > 2 + k,
                     "bell": dev.get("bells", 0) > k,
                     "cantilever": dev.get("cantilevers", 0) > k,
                     "stop_sign": dev.get("stop_signs", 0) > k,
                     "yield_sign": dev.get("yield_signs", 0) > k,
                     "ens_sign": bool(dev.get("ens_sign"))}
                d = {kk: v for kk, v in d.items() if v}
                if not d:
                    continue
                st = "confirmed" if x["equipment_status"] == "confirmed" else "inferred"
                self.add("crossing_assembly", pos, type="crossing_assembly", crossing=x["id"], fra=x.get("fra"),
                         devices=d, facing_deg=bearing(*(-travel)), direction_deg=bearing(*travel), status=st,
                         position="rule", source=x["source"], rule=x.get("rule"), confidence=x.get("confidence"),
                         inputs=x.get("inputs", []) + [f"road bearing {x['road_bearing']['from']}"],
                         why=(x["why"] + "; placed right of the approaching traffic, "
                              f"{back:.1f} m before the track centerline (MUTCD Part 8 layout, position not surveyed)"))
                if dev.get("advance_warning_signs", 0) > k:
                    pa = x["xy"] - travel * (back + C["advance_warning_m"]) + right * (hw + C["device_road_offset_m"])
                    self.add("advance_warning", pa, type="advance_warning", crossing=x["id"], fra=x.get("fra"),
                             facing_deg=bearing(*(-travel)), direction_deg=bearing(*travel), status=st,
                             position="rule", source=x["source"], rule="ADV-1", confidence="medium",
                             inputs=[f"FRA {x.get('fra')} advance warning signs"],
                             why=f"FRA lists advance warning signs; placed {C['advance_warning_m']} m before the "
                                 "crossing (position not surveyed)")

    # ---------------------------------------------------------------- signals
    def control_points(self):
        """Switches on running track in signaled territory, classified controlled (home signals) or hand-thrown."""
        S_ = self.rules["signaled"]
        net = self.net
        cps = []
        for nid, sw in net.switches.items():
            legs = [sw["trunk"]] + list(sw["legs"])
            if any(l not in net.edges for l in legs):
                continue
            path = None
            for l in legs:
                if l in net.path_of_edge:
                    path = net.path_of_edge[l]
                    break
            if path is None or nid not in path["s_nodes"]:
                continue
            if not any(self.is_signaled(l) for l in legs if l in net.path_of_edge):
                continue
            off = [l for l in legs if l not in path["edges"]]
            div = off[0] if off else sw["legs"][1]
            dtype = net.edges[div]["type"]
            cps.append({"node": nid, "path": path, "s": path["s_nodes"][nid], "div": div, "div_type": dtype,
                        "controlled": dtype in S_["controlled_leg_types"]})
        return cps

    def signals(self):
        S_ = self.rules["signaled"]
        c = self.rules["common"]
        net = self.net
        cps = self.control_points()
        self.hand_thrown_signaled = [cp for cp in cps if not cp["controlled"]]
        level_s = {}       # path id -> chainages of level crossings (signals keep clear of them)
        for x in self.xings:
            if x.get("status") in ("open", "closed"):
                loc = net.locate(x["xy"], 8.0)
                if loc:
                    level_s.setdefault(loc[0]["id"], []).append(loc[1])
        for p in net.paths:
            mine = sorted([cp for cp in cps if cp["path"] is p and cp["controlled"]], key=lambda c_: c_["s"])
            # signaled stretches of this path
            spans, cur, acc = [], None, 0.0
            for eid, _ in p["steps"]:
                ln = net.edges[eid]["line"].length
                if self.is_signaled(eid) and not self.terr[eid].get("out_of_service"):
                    cur = [acc, acc + ln] if cur is None else [cur[0], acc + ln]
                elif cur is not None:
                    spans.append(cur)
                    cur = None
                acc += ln
            if cur is not None:
                spans.append(cur)
            for a, b in spans:
                self._signal_span(p, a, b, [cp for cp in mine if a - 1 <= cp["s"] <= b + 1], level_s.get(p["id"], []))
        # home/dwarf signals on diverging legs of controlled switches
        for cp in cps:
            if not cp["controlled"]:
                continue
            leg = cp["div"]
            if leg in net.path_of_edge:      # the diverging route is itself a running path: handled there
                continue
            e = net.edges[leg]
            if e["type"] == "crossover":
                continue                      # inside the control point: covered by the homes on both tracks
            d = min(S_["home_offset_m"], e["line"].length * 0.6)
            xy, t = net.point_on_edge(leg, cp["node"], d)
            travel = -t                       # trains on the leg move toward the switch
            dwarf = e["type"] in S_["dwarf_leg_types"]
            pos, side, note = self.side_place(xy, travel, c["side_offset_m"] * (0.6 if dwarf else 1), (leg,))
            self.add("signal", pos, type="dwarf" if dwarf else "home", direction_deg=bearing(*travel),
                     facing_deg=bearing(*(-travel)), side=side, mount="dwarf" if dwarf else ("bridge" if side == "over" else "mast"),
                     heads=1, aspects=["stop", "restricting"] if dwarf else ["stop", "restricting", "approach", "clear"],
                     edge=leg, protects=[cp["node"]], status="inferred", position="rule",
                     source="inferred", rule="SIG-HOME-LEG" if not dwarf else "SIG-DWARF",
                     confidence="medium" if not dwarf else "low",
                     inputs=[f"switch {cp['node']}", f"leg type {e['type']}", self.terr[cp['path']['edges'][0]]["evidence"][:120]],
                     why=(("dwarf" if dwarf else "home") + f" signal governing moves from the {e['type']} track out "
                          f"through the switch, {d:.0f} m before the points" + (f"; {note}" if note else "")))

    def _signal_span(self, p, a, b, cps, xs):
        """Home, approach and intermediate signals along one signaled stretch [a, b] of path p."""
        S_ = self.rules["signaled"]
        c = self.rules["common"]
        net = self.net
        off = S_["home_offset_m"]
        groups = []
        for cp in cps:
            if groups and cp["s"] - groups[-1][-1]["s"] <= S_["cp_merge_m"]:
                groups[-1].append(cp)
            else:
                groups.append([cp])
        homes = []           # (chainage, direction +1/-1, group)
        for g in groups:
            s0, s1 = g[0]["s"] - off, g[-1]["s"] + off
            homes.append((max(a, s0), +1, g))
            homes.append((min(b, s1), -1, g))
            for s, dirn in ((max(a, s0), +1), (min(b, s1), -1)):
                self._place_signal(p, s, dirn, "home", [cp["node"] for cp in g], xs,
                                   rule="SIG-HOME", confidence="medium", heads=2,
                                   aspects=["stop", "restricting", "approach", "clear", "diverging"],
                                   why=f"home signal at the control point ({len(g)} switch{'es' if len(g) > 1 else ''}), "
                                       f"{off:.0f} m before the first points a train meets", shift=False)
        # gaps between groups (and the open ends of the stretch)
        bounds = [(a, None)] + [(None, g) for g in groups] + [(b, None)]
        edges = []
        cur = a
        prev_g = None
        for g in groups:
            edges.append((cur, g[0]["s"] - off, prev_g, g))
            cur = g[-1]["s"] + off
            prev_g = g
        edges.append((cur, b, prev_g, None))
        del bounds
        for lo, hi, g_lo, g_hi in edges:
            G_ = hi - lo
            if G_ <= 50:
                continue
            mid = (lo + hi) / 2
            D = braking_m(self.speed(net.edge_at(p, mid)), self.rules)
            sp = self.speed(net.edge_at(p, mid))
            inp = [f"timetable speed {sp} mph -> braking distance {D:.0f} m", self.terr[net.edge_at(p, mid)]["evidence"][:160]]
            if g_lo is None and g_hi is None:
                # signaled track with no control point in the region: intermediate pairs every block length
                if G_ < S_["block_target_m"]:
                    self.notes.append(f"path {p['id']}: {G_:.0f} m of signaled track with no control point, shorter "
                                      "than one block: no signals placed")
                    continue
                n = max(1, int(round(G_ / S_["block_target_m"])))
                for k in range(n):
                    s = lo + (k + 0.5) * G_ / n
                    self._pair(p, s, xs, "SIG-IBS-OPEN", "low", inp,
                               f"intermediate block signals about every {S_['block_target_m'] / MILE:.1f} mi on signaled "
                               "track with no control point in the region")
                continue
            if g_lo is not None and g_hi is not None and G_ <= S_["no_intermediate_max_m"]:
                # control points this close (a passing siding's two ends, a junction next to a siding): no signals in
                # between; each control point's home signal gives the approach indication for the next one
                if G_ < S_["short_gap_factor"] * D:
                    self.notes.append(f"path {p['id']}: control points {G_:.0f} m apart (< braking distance {D:.0f} m at "
                                      f"{sp} mph): the approach indication would have to come two signals back")
                continue
            pa = hi - D if g_hi is not None else None      # approach to the home at hi (+ direction)
            ma = lo + D if g_lo is not None else None      # approach to the home at lo (- direction)
            if g_lo is None or g_hi is None:
                # open end of the signaled stretch (region edge): a signal pair a braking distance from the outer home
                # (approach signal toward it, block signal away from it), then pairs one block apart out to the edge
                start = pa if g_lo is None else ma
                step = -S_["block_target_m"] if g_lo is None else S_["block_target_m"]
                if lo + 50 < start < hi - 50:
                    self._pair(p, start, xs, "SIG-APPROACH-OPEN", "low", inp,
                               f"approach signal a braking distance ({D:.0f} m at {sp} mph) before the home signal, paired "
                               "with the block signal for the other direction", typ="approach")
                    s = start + step
                    while lo + 50 < s < hi - 50:
                        self._pair(p, s, xs, "SIG-IBS", "low", inp,
                                   f"intermediate block signals about every {S_['block_target_m'] / MILE:.1f} mi toward "
                                   "the edge of the region (blocks continue beyond it)")
                        s += step
                continue
            if pa is not None and ma is not None and pa - ma < S_["merge_approach_m"]:
                self._pair(p, mid, xs, "SIG-APPROACH-PAIR", "low", inp,
                           f"one signal location between control points {G_:.0f} m apart: approach signal for both "
                           f"directions (braking distance {D:.0f} m)", typ="approach")
                continue
            if pa is not None and pa > lo:
                self._place_signal(p, pa, +1, "approach", [], xs, rule="SIG-APPROACH", confidence="low", heads=1,
                                   aspects=["stop-and-proceed", "approach", "clear"], inputs=inp,
                                   why=f"approach signal a braking distance ({D:.0f} m at {sp} mph) before the home signal")
            if ma is not None and ma < hi:
                self._place_signal(p, ma, -1, "approach", [], xs, rule="SIG-APPROACH", confidence="low", heads=1,
                                   aspects=["stop-and-proceed", "approach", "clear"], inputs=inp,
                                   why=f"approach signal a braking distance ({D:.0f} m at {sp} mph) before the home signal")
            # intermediates in the middle stretch
            m_lo = ma if ma is not None else lo
            m_hi = pa if pa is not None else hi
            M = m_hi - m_lo
            n = int(math.ceil(M / S_["block_target_m"])) - 1
            for k in range(1, n + 1):
                s = m_lo + k * M / (n + 1)
                self._pair(p, s, xs, "SIG-IBS", "low", inp,
                           f"intermediate block signals: {n} pair(s) evenly between the approach signals "
                           f"({M / (n + 1) / MILE:.1f} mi blocks)")

    def _pair(self, p, s, xs, rule, conf, inputs, why, typ="intermediate"):
        s = self._clear_of(p, s, xs)
        for dirn in (+1, -1):
            self._place_signal(p, s, dirn, typ, [], xs, rule=rule, confidence=conf, heads=1,
                               aspects=["stop-and-proceed", "approach", "clear"], inputs=inputs, why=why, shift=False)

    def _clear_of(self, p, s, xs):
        """Move a chainage off level crossings and bridges (search outward in 10 m steps)."""
        S_ = self.rules["signaled"]
        net = self.net

        def bad(v):
            if any(abs(v - x) < S_["avoid_crossing_m"] for x in xs):
                return True
            return bool(net.edges[net.edge_at(p, v)].get("bridge"))
        if not bad(s):
            return s
        for k in range(1, int(S_["avoid_shift_max_m"] / 10) + 1):
            for v in (s - 10 * k, s + 10 * k):
                if 0 < v < p["line"].length and not bad(v):
                    return v
        return s

    def _place_signal(self, p, s, dirn, typ, protects, xs, rule, confidence, heads, aspects, why, inputs=None, shift=True):
        c = self.rules["common"]
        net = self.net
        if shift:
            s = self._clear_of(p, s, xs)
        xy, t = net.at(p, s)
        travel = t * dirn
        eid = net.edge_at(p, s)
        pos, side, note = self.side_place(xy, travel, c["side_offset_m"], (eid,))
        f = self.add("signal", pos, type=typ, direction_deg=bearing(*travel), facing_deg=bearing(*(-travel)),
                     side=side, mount="bridge" if side == "over" else "mast", heads=heads, aspects=aspects, edge=eid,
                     path=p["id"], chainage_m=round(s, 1), protects=protects or None, status="inferred",
                     position="rule", source="inferred", rule=rule, confidence=confidence,
                     inputs=inputs or [self.terr[eid]["evidence"][:160]],
                     why=why + (f"; {note}" if note else ""))
        f["_dir"] = dirn
        return f

    # ---------------------------------------------------------------- wayside signs and derails
    def wayside(self):
        c = self.rules["common"]
        D_ = self.rules["dark"]
        net = self.net
        # whistle posts: public open at-grade crossings outside quiet zones, each track direction
        for x in self.xings:
            if x.get("status") != "open":
                continue
            if x.get("quiet_zone"):
                continue
            if not x.get("public") and not c["whistle_private"]:
                continue
            if x["equipment_status"] != "confirmed" and not x.get("public"):
                continue
            loc = net.locate(x["xy"], 8.0)
            if not loc:      # on a side track: walk along whatever track it is
                if not hasattr(self, "_all_paths"):
                    self._all_paths = net.build_paths(sorted({e["type"] for e in net.edges.values()}), store=False)
                loc = net.locate(x["xy"], 8.0, self._all_paths)
            if not loc:
                self.notes.append(f"crossing {x['id']}: not on any track path; no whistle posts placed")
                continue
            p, s0, _ = loc
            fra_txt = f"FRA {x['fra']} public, whistle ban: {x.get('fra_record', {}).get('whistleban', 'not listed')}" if x.get("fra") else "public road class (no FRA record)"
            for dirn in (+1, -1):
                s = s0 - dirn * c["whistle_post_m"]
                if not (0 <= s <= p["line"].length):
                    continue
                xy, t = net.at(p, s)
                travel = t * dirn
                pos, side, note = self.side_place(xy, travel, c["side_offset_m"], (net.edge_at(p, s),))
                self.add("whistle_post", pos, type="whistle_post", crossing=x["id"], fra=x.get("fra"),
                         direction_deg=bearing(*travel), facing_deg=bearing(*(-travel)), side=side, edge=net.edge_at(p, s),
                         status="inferred", position="rule", source="inferred", rule="WP-1",
                         confidence="medium" if x.get("fra") else "low", inputs=[fra_txt],
                         why=f"horn required at public crossings (49 CFR 222): whistle post {c['whistle_post_m']} m "
                             "(1/4 mile) before the crossing" + (f"; {note}" if note else ""))
        # mileposts from FRA crossing mileposts along each running path
        self.mileposts()
        # derails and hand-thrown switch stands
        for nid, sw in net.switches.items():
            legs = [sw["trunk"]] + list(sw["legs"])
            if any(l not in net.edges for l in legs):
                continue
            types = {l: net.edges[l]["type"] for l in legs}
            for leg in legs[1:] + legs[:1]:
                if types[leg] in c["derail_leg_types"] and any(types[o] in ("main", "branch", "siding") for o in legs if o != leg):
                    e = net.edges[leg]
                    d = min(c["derail_offset_m"], e["line"].length * 0.7)
                    xy, t = net.point_on_edge(leg, nid, d)
                    self.add("derail", xy, type="derail", edge=leg, switch=nid, status="inferred", position="rule",
                             source="inferred", rule="DR-1", confidence="low",
                             inputs=[f"switch {nid}", f"leg type {types[leg]}",
                                     f"joins {', '.join(sorted({types[o] for o in legs if o != leg}))}"],
                             why=f"derail on the {types[leg]} track {d:.0f} m from the points, keeping cars from rolling "
                                 "out onto the through track (common practice; whether it exists is not recorded)")
            div_types = {types[sw["legs"][1]], types[sw["legs"][0]]}
            on_running = any(l in net.path_of_edge for l in legs)
            sig = any(self.is_signaled(l) for l in legs if l in net.path_of_edge)
            dark = any(self.is_dark(l) for l in legs if l in net.path_of_edge)
            hand = bool(div_types & set(c["hand_thrown_leg_types"])) or not on_running or (dark and not sig)
            if sig and not (div_types & set(c["hand_thrown_leg_types"])) and on_running:
                hand = False
            unknown = on_running and not sig and not dark and not (div_types & set(c["hand_thrown_leg_types"]))
            if not hand or unknown:
                continue
            node = net.nodes[nid]
            dleg = sw["legs"][1]
            v = net.leave_dir(dleg, nid)
            tt = net.leave_dir(sw["trunk"], nid)
            right = np.array([tt[1], -tt[0]])
            sgn = -1 if np.dot(right, v) > 0 else 1        # stand on the side away from the diverging track
            pos = node["xy"] + right * sgn * c["switch_stand_offset_m"]
            self.add("switch_stand", pos, type="switch_stand", switch=nid, status="inferred", position="rule",
                     source="inferred", rule="SW-HAND", confidence="medium" if div_types & set(c["hand_thrown_leg_types"]) else "low",
                     inputs=[f"switch {nid}", f"leg types {sorted(div_types)}",
                             f"territory {self.terr[sw['trunk']]['system']}"],
                     why="hand-thrown switch stand with a target, on the side away from the diverging track "
                         "(spur/yard switches, and every switch in dark territory)")
        # yard limit signs (dark territory only)
        if D_.get("yard_limit_signs"):
            for y in self.doc.get("yards", []):
                ss = []
                for eid in y["edges"]:
                    e = net.edges.get(eid)
                    if not e:
                        continue
                    for q in (e["xy"][0], e["xy"][-1]):
                        loc = net.locate(q, 60.0)
                        if loc:
                            ss.append((loc[0]["id"], loc[1], loc[0]))
                if not ss:
                    continue
                pid = max({s[0] for s in ss}, key=lambda k: sum(1 for s in ss if s[0] == k))
                vals = [s[1] for s in ss if s[0] == pid]
                p = [s[2] for s in ss if s[0] == pid][0]
                eid_mid = net.edge_at(p, (min(vals) + max(vals)) / 2)
                if not self.is_dark(eid_mid):
                    continue
                for s, dirn in ((min(vals) - D_["yard_limit_extend_m"], +1), (max(vals) + D_["yard_limit_extend_m"], -1)):
                    if not (0 <= s <= p["line"].length):
                        continue
                    xy, t = net.at(p, s)
                    travel = t * dirn
                    pos, side, note = self.side_place(xy, travel, c["side_offset_m"], (net.edge_at(p, s),))
                    self.add("yard_limit", pos, type="yard_limit", yard=y["id"], direction_deg=bearing(*travel),
                             facing_deg=bearing(*(-travel)), side=side, status="inferred", position="rule",
                             source="inferred", rule="YL-1", confidence="low",
                             inputs=[f"yard {y['id']}", self.terr[eid_mid]["evidence"][:160]],
                             why=f"yard limit sign {D_['yard_limit_extend_m']} m beyond the yard on a line the FRA "
                                 "lists as not signaled")

    def mileposts(self):
        c = self.rules["common"]
        net = self.net
        anchors = {}
        for x in self.xings:
            fr = x.get("fra_record") or {}
            if not fr.get("railroadmilepostnumber"):
                continue
            loc = net.locate(x["xy"], 8.0)
            if not loc:
                continue
            try:
                mp = float(fr["railroadmilepostnumber"])
            except ValueError:
                continue
            anchors.setdefault((loc[0]["id"], fr.get("railroadmilepostprefix", "")), []).append((loc[1], mp, fr["crossingid"], loc[0]))
        self.milepost_fits = []
        for (pid, prefix), a in anchors.items():
            if len(a) < 2:
                continue
            p = a[0][3]
            s = np.array([v[0] for v in a])
            m = np.array([v[1] for v in a])
            if np.ptp(s) < 500:
                continue
            A = np.vstack([s, np.ones_like(s)]).T
            (b, k), *_ = np.linalg.lstsq(A, m, rcond=None)
            scale = abs(b) * MILE
            res = float(np.max(np.abs(A @ np.array([b, k]) - m)))
            fit = {"path": pid, "prefix": prefix, "anchors": len(a), "fra": sorted(v[2] for v in a),
                   "miles_per_mile": round(scale, 3), "max_residual_mi": round(res, 3)}
            self.milepost_fits.append(fit)
            if not (0.8 <= scale <= 1.25) or res > 0.25:
                fit["used"] = False
                self.notes.append(f"mileposts {prefix} on {pid}: FRA mileposts do not fit a straight scale "
                                  f"({scale:.2f} track-mi per mi, residual {res:.2f} mi); none placed")
                continue
            fit["used"] = True
            lo = max(0.0, s.min() - c["milepost_extend_m"])
            hi = min(p["line"].length, s.max() + c["milepost_extend_m"])
            m_lo, m_hi = sorted((b * lo + k, b * hi + k))
            for mpn in range(int(math.ceil(m_lo)), int(math.floor(m_hi)) + 1):
                sv = (mpn - k) / b
                inside = s.min() <= sv <= s.max()
                xy, t = net.at(p, sv)
                dirn = 1 if b > 0 else -1           # direction of increasing mileposts
                travel = t * dirn
                pos, side, note = self.side_place(xy, travel, c["milepost_side_offset_m"], (net.edge_at(p, sv),))
                self.add("milepost", pos, type="milepost", value=f"{prefix}{mpn}" if prefix else str(mpn), number=mpn,
                         prefix=prefix or None, direction_deg=bearing(*travel), side=side, edge=net.edge_at(p, sv),
                         status="inferred", position="rule", source="inferred",
                         rule="MP-1" if inside else "MP-1x", confidence="medium" if inside else "low",
                         inputs=[f"{len(a)} FRA crossing mileposts on this line ({', '.join(fit['fra'][:4])}...)",
                                 f"fit {scale:.3f} track-mi per mi, residual {res:.2f} mi"],
                         why=("milepost interpolated between FRA crossing mileposts" if inside else
                              "milepost extrapolated beyond the last FRA crossing milepost") +
                             "; side of the track not recorded")

    # ---------------------------------------------------------------- OSM facts
    def osm_facts(self):
        """OSM-mapped signals, mileposts and derails: confirmed existence, recorded position. A nearby inferred
        feature of the same kind is replaced (its rule-derived attributes kept where OSM has none)."""
        kinds = {"signal": "signal", "milestone": "milepost", "derail": "derail"}
        self.osm_used = []
        for n in self.osm_nodes:
            k = kinds.get(n["tags"].get("railway"))
            if not k:
                continue
            hit = self.net.nearest_edge(n["xy"], 25.0)
            if not hit:
                continue
            tg = n["tags"]
            best = None
            for f in self.features:
                if f["kind"] == k and f["status"] == "inferred":
                    d = float(np.hypot(*(f["xy"] - n["xy"])))
                    if d < 150 and (best is None or d < best[0]):
                        best = (d, f)
            inputs = [f"OSM node {n['osm']}: " + ", ".join(f"{kk}={vv}" for kk, vv in tg.items() if kk not in ("osm_node",))]
            if best:
                f = best[1]
                lo, la = self.ll(n["xy"])
                f.update(lon=lo, lat=la, xy=n["xy"], status="confirmed", position="recorded", source="osm",
                         osm_node=n["osm"], confidence="medium", inputs=inputs + f.get("inputs", []),
                         why=f"OSM maps a {k} here; type and facing from rule {f['rule']} (OSM has no detail tags)"
                         if k == "signal" and not any(kk.startswith("railway:signal") for kk in tg) else f"OSM maps a {k} here")
                f["rule"] = (f["rule"] or "") + "+OSM"
            else:
                e = self.net.edges[hit[1]]
                s = e["line"].project(Point(n["xy"]))
                a, b = e["line"].interpolate(max(0.0, s - 4)), e["line"].interpolate(min(e["line"].length, s + 4))
                t = np.array([b.x - a.x, b.y - a.y])
                t = t / max(1e-9, np.hypot(*t))
                # which way it faces is not tagged: right-hand rule from which side of the track it stands on
                q = e["line"].interpolate(s)
                rel = n["xy"] - np.array([q.x, q.y])
                travel = t if np.dot(rel, np.array([t[1], -t[0]])) >= 0 else -t
                props = dict(type="unknown" if k == "signal" else k, edge=hit[1], status="confirmed",
                             position="recorded", source="osm", osm_node=n["osm"], rule="OSM",
                             confidence="medium", inputs=inputs, direction_deg=bearing(*travel),
                             facing_deg=bearing(*(-travel)),
                             why=f"OSM maps a {k} here; it has no detail tags, so its type is unknown and the "
                                 "direction it governs is guessed from the side of the track it stands on")
                if k == "milepost" and tg.get("railway:position"):
                    props["value"] = tg["railway:position"]
                if k == "signal":
                    props.update(heads=1, mount="mast", aspects=["stop", "approach", "clear"])
                self.add(k, n["xy"], **props)
            self.osm_used.append(n["osm"])

    # ---------------------------------------------------------------- corrections
    def apply_corrections(self, feats):
        """kind=signal / wayside (add, confirm, move, delete) and crossing equipment properties."""
        reps = []
        to_xy = lambda lo, la: np.array(self.proj.fwd.transform(lo, la))  # noqa: E731
        for f in feats:
            p = f["properties"]
            k = p["kind"]
            act = p.get("action") or CR.DEFAULT_ACTION.get(k)
            rep = {"id": p["id"], "kind": k, "action": act, "source": p.get("source"), "date": p.get("date"),
                   "evidence": p.get("evidence")}
            g = f["geometry"]
            if k == "crossing":
                eq = {kk: p[kk] for kk in EQUIP_KEYS if p.get(kk) is not None}
                if not eq and p.get("quiet_zone") is None:
                    continue
                xy = to_xy(*g["coordinates"][:2])
                best = min(self.xings, key=lambda x: float(np.hypot(*(x["xy"] - xy))), default=None)
                tol = float(p.get("tolerance_m", 25))
                if best is None or np.hypot(*(best["xy"] - xy)) > tol:
                    rep["result"] = "no crossing within reach (add it first: kind crossing, action add)"
                else:
                    dev = dict(best.get("equipment") or {})
                    before = {kk: dev.get(kk) for kk in eq}
                    dev.update(eq)
                    best.update(equipment=dev, equipment_status="confirmed", source="observer", confidence="high",
                                rule="CORRECTION", status="open" if best.get("status") != "closed" else best["status"],
                                why=f"manual correction {p['id']} ({p.get('source')}, {p.get('date')})")
                    if p.get("quiet_zone") is not None:
                        best["quiet_zone"] = bool(p["quiet_zone"])
                    best.setdefault("corrections", []).append(p["id"])
                    rep.update(result="set", crossing=best["id"], before=before)
                reps.append(rep)
                continue
            if k not in ("signal", "wayside"):
                continue
            kind = "signal" if k == "signal" else p.get("type")
            target = None
            tid = p.get("target")
            ref = p.get("from") or (g["coordinates"] if g["type"] == "Point" else None)
            if tid:
                target = next((x for x in self.features if x["id"] == tid), None)
                if target is None:
                    rep.setdefault("warnings", []).append(f"target {tid} not found (rules changed?); nearest match used")
            if target is None and act in ("confirm", "move", "delete") and ref:
                rxy = to_xy(*ref[:2])
                tol = float(p.get("tolerance_m", 60))
                cands = [x for x in self.features if x["kind"] == kind and
                         (k != "signal" or not p.get("signal_type") or x.get("type") == p["signal_type"] or act != "confirm")]
                best = min(cands, key=lambda x: float(np.hypot(*(x["xy"] - rxy))), default=None)
                if best is not None and np.hypot(*(best["xy"] - rxy)) <= tol:
                    target = best
            if act == "delete":
                if target is None:
                    rep["result"] = "nothing to delete within reach"
                else:
                    self.features.remove(target)
                    self.deleted.append({"id": target["id"], "kind": target["kind"], "rule": target.get("rule"),
                                         "correction": p["id"]})
                    rep.update(result="deleted", feature=target["id"])
                reps.append(rep)
                continue
            if act in ("confirm", "move"):
                if target is None:
                    rep["result"] = "no matching feature within reach (use action add)"
                    reps.append(rep)
                    continue
                if act == "move":
                    xy = to_xy(*g["coordinates"][:2])
                    lo, la = self.ll(xy)
                    rep["moved_m"] = round(float(np.hypot(*(target["xy"] - xy))), 1)
                    target.update(xy=xy, lon=lo, lat=la, position="observed")
                self._observed(target, p)
                rep.update(result="moved" if act == "move" else "confirmed", feature=target["id"])
                reps.append(rep)
                continue
            # add
            xy = to_xy(*g["coordinates"][:2])
            hit = self.net.nearest_edge(xy, 30.0)
            props = {"type": p.get("signal_type", "unknown") if k == "signal" else p["type"], "edge": hit[1] if hit else None}
            if p.get("direction_deg") is not None:
                props["direction_deg"] = float(p["direction_deg"])
                dir_note = "direction from the correction"
            elif hit:
                e = self.net.edges[hit[1]]
                s = e["line"].project(Point(xy))
                q, r_ = e["line"].interpolate(max(0.0, s - 4)), e["line"].interpolate(min(e["line"].length, s + 4))
                t = np.array([r_.x - q.x, r_.y - q.y])
                t /= max(1e-9, np.hypot(*t))
                c_ = e["line"].interpolate(s)
                rel = xy - np.array([c_.x, c_.y])
                props["direction_deg"] = bearing(*(t if np.dot(rel, np.array([t[1], -t[0]])) >= 0 else -t))
                dir_note = "direction guessed from the side of the track (right-hand rule)"
            else:
                dir_note = "no track within 30 m"
            if props.get("direction_deg") is not None:
                props["facing_deg"] = round((props["direction_deg"] + 180) % 360, 1)
            if k == "signal":
                props.update(heads=int(p.get("heads", 1)), mount=p.get("mount", "mast"),
                             aspects=p.get("aspects") or ["stop", "approach", "clear"])
            if p.get("value") is not None:
                props["value"] = str(p["value"])
            nf = self.add(kind, xy, status="confirmed", position="observed", source="observer", rule="CORRECTION",
                          confidence="high", inputs=[f"manual correction {p['id']}"],
                          why=f"added by manual correction {p['id']} ({p.get('source')}, {p.get('date')}); {dir_note}",
                          **props)
            nf["corrections"] = [p["id"]]
            rep.update(result="added", feature=nf["id"])
            reps.append(rep)
        return reps

    def _observed(self, f, p):
        f["status"] = "confirmed"
        f["source"] = "observer"
        f["confidence"] = "high"
        f.setdefault("corrections", []).append(p["id"])
        f["why"] = f"confirmed by manual correction {p['id']} ({p.get('source')}, {p.get('date')}); was: {f.get('why', '')}"
        if p.get("signal_type"):
            f["type"] = p["signal_type"]
        if p.get("direction_deg") is not None:
            f["direction_deg"] = float(p["direction_deg"])
            f["facing_deg"] = round((float(p["direction_deg"]) + 180) % 360, 1)
        if p.get("heads") is not None:
            f["heads"] = int(p["heads"])
        if p.get("mount"):
            f["mount"] = p["mount"]
            if p["mount"] == "bridge":
                f["side"] = "over"
        if p.get("evidence"):
            f["evidence"] = p["evidence"]
        if p.get("value") is not None:
            f["value"] = str(p["value"])

    # ---------------------------------------------------------------- chaining (next signal per direction)
    def chain(self):
        by_path = {}
        for f in self.features:
            if f["kind"] == "signal" and f.get("path"):
                by_path.setdefault(f["path"], []).append(f)
        for fs in by_path.values():
            for dirn in (+1, -1):
                d = sorted([f for f in fs if f.get("_dir") == dirn], key=lambda f: f["chainage_m"] * dirn)
                for a, b in zip(d, d[1:]):
                    a["next"] = b["id"]

    def run(self, corrections=()):
        terr_ov = []
        for f in corrections:
            p = f["properties"]
            if p["kind"] != "territory":
                continue
            xy = np.array([self.proj.fwd.transform(*q[:2]) for q in f["geometry"]["coordinates"]])
            fol = CR._followed(_GraphShim(self.net), xy, float(p.get("tolerance_m", 8.0)))
            terr_ov.append({"id": p["id"], "system": p["signal_system"], "speed_mph": p.get("speed_mph"),
                            "edges": sorted(e for e, s in fol.items() if s >= 0.5)})
        self.territory(terr_ov)
        self.crossings()
        self.deleted = []
        # equipment corrections first (they change devices), then placement
        rep_x = self.apply_corrections([f for f in corrections if f["properties"]["kind"] == "crossing"])
        self.crossing_devices()
        self.signals()
        self.wayside()
        self.osm_facts()
        rep_s = self.apply_corrections([f for f in corrections if f["properties"]["kind"] in ("signal", "wayside")])
        self.chain()
        rep_t = [{"id": o["id"], "kind": "territory", "action": "set", "result": "set" if o["edges"] else "no track along the line",
                  "edges": o["edges"], "signal_system": o["system"]} for o in terr_ov]
        return rep_x + rep_s + rep_t


class _GraphShim:
    """Just enough of avt.rail.graph.Graph for corrections._followed."""

    def __init__(self, net):
        self.edges = {eid: {"id": eid, "xy": e["xy"]} for eid, e in net.edges.items()}


# ------------------------------------------------------------------------------------------------ output
def summarize(b):
    feats = b.features
    by = {}
    for f in feats:
        key = f["kind"] if f["kind"] != "signal" else f"signal:{f.get('type')}"
        d = by.setdefault(key, {"confirmed": 0, "inferred": 0})
        d[f["status"]] += 1
    xs = b.xings
    eq = {}
    for x in xs:
        if x.get("status") != "open":
            key = x.get("status")
            eq.setdefault(key, {"confirmed": 0, "inferred": 0, "unknown": 0})
            eq[key]["confirmed"] += 1
            continue
        dev = x.get("equipment") or {}
        if dev.get("gates"):
            t = "gates+flashers" if dev.get("flasher_pairs") else "gates"
        elif dev.get("flasher_pairs"):
            t = "flashers"
        elif dev.get("stop_signs"):
            t = "crossbucks+stop" if dev.get("crossbucks") else "stop signs"
        elif dev.get("yield_signs"):
            t = "crossbucks+yield" if dev.get("crossbucks") else "yield signs"
        elif dev.get("crossbucks"):
            t = "crossbucks"
        else:
            t = "no devices listed"
        d = eq.setdefault(t, {"confirmed": 0, "inferred": 0, "unknown": 0})
        d[x.get("equipment_status") if x.get("equipment_status") in d else "unknown"] += 1
    terr = {}
    for eid, t in b.terr.items():
        e = b.net.edges[eid]
        d = terr.setdefault(t["system"], {"edges": 0, "km": 0.0, "running_km": 0.0})
        d["edges"] += 1
        d["km"] = round(d["km"] + e["line"].length / 1000, 2)
        if e["type"] in b.rules["territory"]["running_types"]:
            d["running_km"] = round(d["running_km"] + e["line"].length / 1000, 2)
    return {"features": by, "crossings_by_equipment": eq,
            "crossings": {"total": len(xs), "in_graph": sum(1 for x in xs if x["in_graph"]),
                          "added_from_fra": sum(1 for x in xs if not x["in_graph"]),
                          "with_fra_record": sum(1 for x in xs if x.get("fra_record")),
                          "fra_open_at_grade": sum(1 for r in b.fra.values() if fra_open_at_grade(r)),
                          "fra_open_at_grade_unplaced": sum(1 for u in b.unmatched_fra if not u["edge"])},
            "territory": terr, "confirmed": sum(1 for f in feats if f["status"] == "confirmed"),
            "inferred": sum(1 for f in feats if f["status"] == "inferred")}


def to_doc(b, cfg, rules, corr_files, applied, generator):
    def clean(f):
        return {k: (v if not isinstance(v, np.floating) else float(v)) for k, v in f.items()
                if not k.startswith("_") and k != "xy" and v is not None}
    xs = []
    for x in b.xings:
        lo, la = b.ll(x["xy"])
        r = {k: v for k, v in x.items() if k != "xy" and v is not None}
        r.update(lon=lo, lat=la)
        xs.append(r)
    terr = [dict(v) for v in b.terr.values()]
    return {"format": "avioweave-rail-signals", "format_version": 1,
            "region": {"id": cfg["id"], "name": cfg.get("name")}, "crs": "EPSG:4326",
            "graph": {"generator": b.doc.get("generator"), "built_utc": b.doc.get("built_utc")},
            "rules": {"id": rules["id"], "name": rules["name"], "sha256": rules["_sha256"],
                      "values": {k: v for k, v in rules.items() if not k.startswith("_")}},
            "features": [clean(f) for f in b.features], "crossings": xs, "territory": terr,
            "milepost_fits": getattr(b, "milepost_fits", []), "deleted": getattr(b, "deleted", []),
            "notes": b.notes, "summary": summarize(b), "references": REFERENCES,
            "sources": S.SAFETY_SOURCES + [s for s in S.SOURCES if "NAIP" not in s["name"]],
            "corrections": {"files": corr_files, "applied": applied},
            "generator": generator, "built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def write_cells(doc, outdir, z=11, generator=None):
    """cells/z<z>/<x>/<y>/signals.pmtiles: layers rail_signals (points) and rail_territory (edge lines)."""
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import Writer
    cells = {}
    for f in doc["features"]:
        c = CE.tile_of(f["lon"], f["lat"], z)
        props = {}
        for k, v in f.items():
            if k in ("lon", "lat"):
                continue
            if isinstance(v, (list, dict)):
                v = json.dumps(v, separators=(",", ":"))
            props[k] = v
        cells.setdefault(c, {"pts": [], "lines": []})["pts"].append(((f["lon"], f["lat"]), props))
    edges = {e["id"]: e for e in doc.get("_edges", [])}
    for t in doc["territory"]:
        e = edges.get(t["edge"])
        if not e:
            continue
        props = {k: v for k, v in t.items() if isinstance(v, (str, int, float, bool))}
        tiles = {CE.tile_of(lo, la, z) for lo, la in e["pts"]}
        for c in tiles:
            w, s, ee, n = CE.tile_lonlat_bounds(z, *c)
            pts = [(lo, la) for lo, la in e["pts"] if w - 0.01 <= lo <= ee + 0.01 and s - 0.01 <= la <= n + 0.01]
            if len(pts) >= 2:
                cells.setdefault(c, {"pts": [], "lines": []})["lines"].append((pts, props))
    written = []
    for (x, y), c in sorted(cells.items()):
        pf = [(1, [CE._to_tile(z, x, y, lo, la)], props) for (lo, la), props in c["pts"]]
        lf = [(2, [CE._to_tile(z, x, y, lo, la) for lo, la in pts], props) for pts, props in c["lines"]]
        tile = CE.encode_layer("rail_signals", pf) + CE.encode_layer("rail_territory", lf)
        data = gzip_bytes(tile)
        rel = CE.cell_path(z, x, y, "signals")
        path = os.path.join(outdir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        w, s, e, nn = CE.tile_lonlat_bounds(z, x, y)
        meta = {"name": CE.cell_base(z, x, y) + ".signals", "format": "pbf", "map_format": "avioweave-map-package",
                "format_version": 1, "layer": "signals", "layer_version": 1, "encoding": "mvt",
                "cell": {"z": z, "x": x, "y": y, "kind": "cell", "bounds_wgs84": [w, s, e, nn], "sw_corner": [s, w],
                         "name": CE.cell_base(z, x, y)},
                "zoom_range": [z, z], "region": doc.get("region"),
                "vector_layers": [{"id": "rail_signals", "fields": {}}, {"id": "rail_territory", "fields": {}}],
                "extent": CE.EXTENT, "license": "ODbL-1.0",
                "attribution": "\u00a9 OpenStreetMap contributors; US DOT FRA crossing inventory and NTAD; inferred "
                "features placed by avioweave-terrain rules",
                "sources": doc.get("sources", []), "rules": {k: doc.get("rules", {}).get(k) for k in ("id", "sha256")},
                "generator": generator or {}, "built_utc": doc.get("built_utc")}
        with open(path + ".tmp", "wb") as f:
            wr = Writer(f)
            wr.write_tile(zxy_to_tileid(z, x, y), data)
            wr.finalize({"tile_type": TileType.MVT, "tile_compression": Compression.GZIP,
                         "min_lon_e7": int(w * 1e7), "min_lat_e7": int(s * 1e7), "max_lon_e7": int(e * 1e7),
                         "max_lat_e7": int(nn * 1e7), "min_zoom": z, "max_zoom": z, "center_zoom": z,
                         "center_lon_e7": int((w + e) / 2 * 1e7), "center_lat_e7": int((s + nn) / 2 * 1e7)}, meta)
        os.replace(path + ".tmp", path)
        written.append({"path": rel, "cell": {"z": z, "x": x, "y": y, "name": CE.cell_base(z, x, y)},
                        "features": len(pf), "territory": len(lf), "bytes": os.path.getsize(path)})
    return written


def gzip_bytes(b):
    import gzip
    return gzip.compress(b, mtime=0)


# ------------------------------------------------------------------------------------------------ CLI
def build(cfg, outdir, rules_path=None, corrections=(), refresh=False, log=print):
    from .run import boundary, git_info
    rules = load_rules(rules_path or cfg.get("signal_rules"))
    doc = json.load(open(os.path.join(outdir, "rail", "graph.json")))
    area_ll = boundary(cfg)
    src = S.fetch_all(area_ll.buffer(0.02).bounds, cfg["cache"])
    counties = counties_of(src["crossings"], area_ll)
    safety = S.fetch_safety(area_ll.buffer(0.02).bounds, cfg["cache"], counties, refresh=refresh)
    c = area_ll.centroid
    proj = G.Projector(cfg.get("epsg") or G.utm_epsg(c.x, c.y))
    area = proj.geom(area_ll).buffer(cfg.get("pad_m", 800))
    cpaths = [os.path.expanduser(p) for p in list(cfg.get("corrections") or []) + list(corrections)]
    feats, files = CR.load(cpaths)
    b = Builder(doc, proj, rules, safety["fra_inventory"], safety["osm_detail"], src.get("osm_cross"), area, log=log)
    applied = b.run([f for f in feats if f["properties"]["kind"] in SIG_KINDS or f["properties"]["kind"] == "crossing"])
    gen = git_info()
    out = to_doc(b, cfg, rules, files, applied, gen)
    os.makedirs(os.path.join(outdir, "rail"), exist_ok=True)
    p = os.path.join(outdir, "rail", "signals.json")
    json.dump(out, open(p + ".tmp", "w"), separators=(",", ":"))
    os.replace(p + ".tmp", p)
    gj = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [f["lon"], f["lat"]]},
           "properties": {k: v for k, v in f.items() if k not in ("lon", "lat")}} for f in out["features"]]
    json.dump({"type": "FeatureCollection", "features": gj}, open(os.path.join(outdir, "rail", "signals.geojson"), "w"))
    out["_edges"] = doc["edges"]
    written = write_cells(out, outdir, z=cfg.get("cell_zoom", 11), generator=gen)
    out.pop("_edges")
    shas = os.path.join(outdir, "rail", "signals.sha256")
    with open(shas, "w") as f:
        for rel in ["rail/signals.json", "rail/signals.geojson"] + [w["path"] for w in written]:
            f.write(hashlib.sha256(open(os.path.join(outdir, rel), "rb").read()).hexdigest() + "  " + rel + "\n")
    json.dump({"summary": out["summary"], "cells": written, "notes": out["notes"]},
              open(os.path.join(outdir, "rail", "signals-report.json"), "w"), indent=1)
    log(f"signals: {json.dumps(out['summary'])}; {len(written)} cell archives")
    return out


def main(argv=None):
    from .run import load_config
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["build"])
    ap.add_argument("config")
    ap.add_argument("out", nargs="?", default="out/rail-package")
    ap.add_argument("--rules", help="signal rules JSON (default configs/rail-signals/na-freight-generic.json)")
    ap.add_argument("--corrections", action="append", default=[])
    ap.add_argument("--refresh", action="store_true", help="re-fetch the FRA inventory and OSM detail nodes")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    build(cfg, a.out, a.rules, a.corrections, a.refresh)


if __name__ == "__main__":
    sys.exit(main())
