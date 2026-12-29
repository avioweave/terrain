"""Topological track graph: mapped tracks (OSM, plus FRA NARN where OSM has nothing) joined at their shared nodes,
confirmed or not by the detector, plus newly detected tracks spliced in at switches; switches with side and frog
angle, parallel groups, yards, crossovers, level crossings and bridges.

All geometry here is metric (the region's UTM CRS); `export` converts to WGS84 for the files.

Ids are stable across runs as long as the inputs do not change: mapped nodes are `o<osm node id>`, nodes placed by
this code are `x<east>_<north>` (rounded metres), edges are `<source way/arc>-<index>` or `d<east>_<north>` for a
detected track (rounded metres of its first point).
"""
import math
from collections import Counter, defaultdict

import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point

from .collect import resample, smooth_xy

CONFIRM_M = 2.5        # a mapped track counts as seen where a detection lies within this distance
NEW_MIN_M = 3.8        # a detection this far from every mapped track may be a new track (US track centers >= 13 ft)
NEW_MIN_LEN = 45.0
NEW_MIN_SCORE = 0.72
JOIN_REACH = 35.0      # how far a new track's end is extended to find the track it diverges from
PAR_MIN, PAR_MAX = 3.3, 6.8


def _len(xy):
    return float(np.sum(np.hypot(*np.diff(xy, axis=0).T))) if len(xy) > 1 else 0.0


def _unit(v):
    L = math.hypot(v[0], v[1])
    return (v[0] / L, v[1] / L) if L > 0 else (0.0, 0.0)


def xid(p):
    return f"x{int(round(p[0]))}_{int(round(p[1]))}"


class Graph:
    def __init__(self):
        self.nodes = {}       # id -> {xy, kind}
        self.edges = {}       # id -> {id, a, b, xy, ...}

    def add_node(self, nid, xy, **kw):
        if nid not in self.nodes:
            self.nodes[nid] = {"id": nid, "xy": (float(xy[0]), float(xy[1])), **kw}
        return nid

    def add_edge(self, eid, a, b, xy, **kw):
        self.edges[eid] = {"id": eid, "a": a, "b": b, "xy": np.asarray(xy, dtype="float64"), **kw}
        return eid

    def incident(self):
        inc = defaultdict(list)
        for e in self.edges.values():
            inc[e["a"]].append(e["id"])
            inc[e["b"]].append(e["id"])
        return inc

    def split(self, eid, p, nid=None, kind=None):
        """Split edge at the point on it nearest p; returns the node id (an existing end node if within 2 m)."""
        e = self.edges[eid]
        ln = LineString(e["xy"])
        d = ln.project(Point(p))
        q = ln.interpolate(d).coords[0]
        if d < 2.0:
            return e["a"]
        if d > ln.length - 2.0:
            return e["b"]
        nid = nid or xid(q)
        self.add_node(nid, q, kind=kind or "junction")
        cum = np.r_[0, np.cumsum(np.hypot(*np.diff(e["xy"], axis=0).T))]
        i = int(np.searchsorted(cum, d))
        left = np.vstack([e["xy"][:i], [q]])
        right = np.vstack([[q], e["xy"][i:]])
        base = {k: v for k, v in e.items() if k not in ("id", "a", "b", "xy")}
        del self.edges[eid]
        self.add_edge(eid + "a", e["a"], nid, left, **base)
        self.add_edge(eid + "b", nid, e["b"], right, **base)
        return nid

    def nearest_edge(self, p, maxd, exclude=()):
        best = None
        P = Point(p)
        for e in self.edges.values():
            if e["id"] in exclude:
                continue
            x0, y0 = e["xy"].min(axis=0)
            x1, y1 = e["xy"].max(axis=0)
            if p[0] < x0 - maxd or p[0] > x1 + maxd or p[1] < y0 - maxd or p[1] > y1 + maxd:
                continue
            d = LineString(e["xy"]).distance(P)
            if d <= maxd and (best is None or d < best[0]):
                best = (d, e["id"])
        return best


# ------------------------------------------------------------------------------------------------ mapped base graph
def mapped_graph(src, proj, tracks, area):
    """OSM railway=rail ways split at shared nodes and switch nodes; NARN lines OSM lacks are added and snapped."""
    g = Graph()
    osm_nodes = {}
    for f in src["osm_rail"]["features"]:
        p = f["properties"]
        if f["geometry"]["type"] == "Point":
            osm_nodes[p["osm_node"]] = p
    ways = [f for f in src["osm_rail"]["features"] if f["geometry"]["type"] == "LineString" and f["properties"].get("railway") == "rail"]
    pos, use = {}, Counter()
    for f in ways:
        xy = proj.fwd.transform(*np.array(f["geometry"]["coordinates"]).T)
        for nid, x, y in zip(f["properties"]["nodes"], *xy):
            pos[nid] = (x, y)
        for nid in set(f["properties"]["nodes"]):
            use[nid] += 1
    kinds = {t["tags"].get("osm_way"): t["kind"] for t in tracks if t["source"] == "osm"}
    for f in ways:
        p = f["properties"]
        # keep the inside run(s), as consecutive node runs (a run may be a single node between two boundary crossings)
        runs, cur = [], []
        nl = p["nodes"]
        for i, n in enumerate(nl):
            if area.contains(Point(pos[n])):
                cur.append(i)
            else:
                if len(cur) > 0:
                    runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        k = 0
        boundary = area.boundary
        for run in runs:
            # where the way leaves the modelled area, end the track exactly at the boundary (not at the last node inside,
            # which can be hundreds of metres short)
            head = tail = None
            if run[0] > 0:
                q = LineString([pos[nl[run[0] - 1]], pos[nl[run[0]]]]).intersection(boundary)
                if not q.is_empty:
                    head = (q.x, q.y) if q.geom_type == "Point" else q.geoms[0].coords[0]
            if run[-1] < len(nl) - 1:
                q = LineString([pos[nl[run[-1]]], pos[nl[run[-1] + 1]]]).intersection(boundary)
                if not q.is_empty:
                    tail = (q.x, q.y) if q.geom_type == "Point" else q.geoms[0].coords[0]
            ids = [nl[i] for i in run]
            cut = [0] + [i for i in range(1, len(ids) - 1) if use[ids[i]] > 1 or
                         osm_nodes.get(ids[i], {}).get("railway") == "switch"] + [len(ids) - 1]
            if len(ids) == 1:
                cut = [0, 0]
            pieces = list(zip(cut, cut[1:]))
            for pi, (a, b) in enumerate(pieces):
                seg = ids[a:b + 1]
                xy = [pos[n] for n in seg]
                na, nb = f"o{seg[0]}", f"o{seg[-1]}"
                if pi == 0 and head is not None:
                    xy = [head] + xy
                    na = f"b{p['osm_way']}h"
                    g.add_node(na, head, kind="end", border=True)
                if pi == len(pieces) - 1 and tail is not None:
                    xy = xy + [tail]
                    nb = f"b{p['osm_way']}t"
                    g.add_node(nb, tail, kind="end", border=True)
                xy = np.array(xy)
                if _len(xy) < 0.5:
                    continue
                for n, nid in ((seg[0], na), (seg[-1], nb)):
                    if nid.startswith("o"):
                        tg = osm_nodes.get(n, {})
                        g.add_node(nid, pos[n], kind={"switch": "switch", "buffer_stop": "end"}.get(tg.get("railway"), "junction"),
                                   osm_tagged=tg.get("railway"))
                g.add_edge(f"o{p['osm_way']}-{k}", na, nb, xy, kind=kinds.get(p["osm_way"], "main"),
                           mapped_by=[f"osm:way/{p['osm_way']}"], source="mapped",
                           bridge=p.get("bridge") in ("yes", "viaduct", "trestle", "aqueduct"),
                           bridge_structure=p.get("bridge:structure") or (p.get("bridge") if p.get("bridge") in ("trestle", "viaduct") else None),
                           tunnel=p.get("tunnel") in ("yes", "building_passage"), name=p.get("name"))
                k += 1
    # NARN lines OSM does not map (dedupe_narn marked the rest)
    for t in tracks:
        if t["source"] != "narn" or t.get("dup_of_osm") or t["kind"] == "other":
            continue
        xy = resample(np.array(t["geom"].coords), 5.0)
        ends = []
        for p in (xy[0], xy[-1]):
            hit = g.nearest_edge(p, 12.0)
            ends.append(g.split(hit[1], p) if hit else g.add_node(xid(p), p, kind="end"))
        g.add_edge(t["id"].replace(":", "") + "-0", ends[0], ends[1], xy, kind=t["kind"], mapped_by=[t["id"].replace("narn:", "narn:arc/")],
                   source="mapped", bridge=False, bridge_structure=None, tunnel=False, name=t["tags"].get("YARDNAME"))
    return g


def heal_gaps(g, tol=12.0, log=print):
    """Map data sometimes leaves a track end a few metres short of the track it joins (two OSM ways that should share a
    node). A loose end (not a buffer stop, not the region border) within tol of another track is joined to it; the
    join is recorded on the edge."""
    inc = g.incident()
    healed = 0
    for nid in list(g.nodes):
        n = g.nodes.get(nid)
        if n is None or len(inc.get(nid, [])) != 1 or n.get("border") or n.get("osm_tagged") == "buffer_stop":
            continue
        own = inc[nid][0]
        hit = g.nearest_edge(n["xy"], tol, exclude=(own,))
        if not hit:
            continue
        d, hid = hit
        # only close a gap that continues the track (a stub siding ending beside a parallel track is a real end)
        e = g.edges[own]
        xy = e["xy"] if e["a"] != nid else e["xy"][::-1]          # oriented toward the loose end
        k = max(0, len(xy) - 6)
        dv = _unit(xy[-1] - xy[k])
        tl = LineString(g.edges[hid]["xy"])
        q = tl.interpolate(tl.project(Point(n["xy"]))).coords[0]
        v = (q[0] - n["xy"][0], q[1] - n["xy"][1])
        if d > 2.0 and (v[0] * dv[0] + v[1] * dv[1]) < 0.7 * d:
            continue
        target = g.split(hid, n["xy"], kind="junction")
        if target == nid:
            continue
        e = g.edges[own]
        q = g.nodes[target]["xy"]
        if e["a"] == nid:
            e["a"] = target
            e["xy"] = np.vstack([[q], e["xy"]])
        else:
            e["b"] = target
            e["xy"] = np.vstack([e["xy"], [q]])
        e.setdefault("notes", []).append(f"joined across a {d:.1f} m gap in the map data")
        del g.nodes[nid]
        inc = g.incident()
        healed += 1
    log(f"healed {healed} map gaps (loose ends within {tol:.0f} m of a track)")
    return healed


# ------------------------------------------------------------------------------------------------ detections
def confirm(g, detected):
    """Per mapped edge: fraction of its length with a detection within CONFIRM_M; sets source/confidence."""
    if not detected:
        for e in g.edges.values():
            e["coverage"] = 0.0
        return None
    pts = np.vstack([d["xy"] for d in detected])
    tree = cKDTree(pts)
    for e in g.edges.values():
        xy = resample(e["xy"], 2.0)
        dist, _ = tree.query(xy, distance_upper_bound=CONFIRM_M)
        cov = float(np.mean(dist <= CONFIRM_M))
        e["coverage"] = round(cov, 3)
        e["source"] = "both" if cov >= 0.4 else "mapped"
        e["confidence"] = round(0.55 + 0.45 * cov, 2)
    return tree


ROAD_HALF_M = {"motorway": 8, "trunk": 7.5, "primary": 7, "secondary": 6, "tertiary": 5.5, "unclassified": 4.5,
               "residential": 4.5, "service": 3.5, "living_street": 4, "track": 3, "motorway_link": 5, "trunk_link": 5,
               "primary_link": 5, "secondary_link": 4.5, "tertiary_link": 4.5}


def road_mask(src, proj):
    """Union of OSM road surfaces (centerline buffered by a per-class half width + 1.5 m): lane lines and road edges
    look like tracks to the detector, so new tracks are never accepted on a road."""
    from shapely.geometry import shape
    from shapely.ops import unary_union
    from shapely.prepared import prep
    polys = []
    for f in src["osm_cross"]["features"]:
        p = f["properties"]
        if f["geometry"]["type"] != "LineString" or p.get("highway") not in ROAD_HALF_M:
            continue
        lanes = p.get("lanes")
        half = ROAD_HALF_M[p["highway"]]
        if lanes and str(lanes).isdigit():
            half = max(half, int(lanes) * 1.8 + 1.0)
        polys.append(proj.geom(shape(f["geometry"])).buffer(half + 1.5, cap_style=2))
    return prep(unary_union(polys)) if polys else None


def new_tracks(g, detected, roads=None, log=print):
    """Runs of detections far from every mapped edge and off every road: candidate new tracks (smoothed, scored)."""
    mp = np.vstack([resample(e["xy"], 1.0) for e in g.edges.values()])
    mtree = cKDTree(mp)
    out = []
    for d in detected:
        dist, _ = mtree.query(d["xy"])
        far = dist >= NEW_MIN_M
        if roads is not None:
            far &= np.array([not roads.contains(Point(p)) for p in d["xy"]])
        i = 0
        while i < len(far):
            if not far[i]:
                i += 1
                continue
            j = i
            while j < len(far) and far[j]:
                j += 1
            xy, sc = d["xy"][i:j], d["score"][i:j]
            if _len(xy) >= NEW_MIN_LEN and float(np.mean(sc)) >= NEW_MIN_SCORE:
                off = dist[i:j]
                out.append({"xy": smooth_xy(xy), "score": sc, "offset_to_mapped": float(np.median(off))})
            i = j
    # a detection running 3-7 m beside a mapped edge that was itself NOT seen is most likely the mapped track drawn a
    # few metres off; count it as confirmation of that edge instead of a new track
    keep = []
    for t in out:
        if t["offset_to_mapped"] < 7.0:
            mid = t["xy"][len(t["xy"]) // 2]
            hit = g.nearest_edge(mid, 8.0)
            if hit and g.edges[hit[1]].get("coverage", 0) < 0.25:
                e = g.edges[hit[1]]
                e["coverage_offset"] = round(e.get("coverage_offset", 0) + _len(t["xy"]) / max(1.0, _len(e["xy"])), 3)
                e["source"] = "both"
                e["confidence"] = max(e.get("confidence", 0.55), 0.7)
                e.setdefault("notes", []).append("mapped line is a few metres off the track seen in the imagery")
                continue
        keep.append(t)
    log(f"new track candidates: {len(out)}, kept {len(keep)} (the rest read as offset mapped lines)")
    return keep


def splice(g, cands):
    """Add new tracks; connect each end to the track it diverges from (switch) or leave it as a track end."""
    added = []
    for t in sorted(cands, key=lambda t: -_len(t["xy"])):
        xy = t["xy"]
        eid = "d" + xid(xy[0])[1:]
        if eid in g.edges:
            continue
        ends = []
        for at_end in (False, True):
            p = xy[-1] if at_end else xy[0]
            dvec = _unit((xy[-1] - xy[-8]) if at_end else (xy[0] - xy[7])) if len(xy) > 8 else (0.0, 0.0)
            best = None
            for step in np.arange(0, JOIN_REACH + 0.1, 2.5):
                q = (p[0] + dvec[0] * step, p[1] + dvec[1] * step)
                hit = g.nearest_edge(q, 1.5 if step > 0 else 4.0, exclude=(eid,))
                if hit:
                    best = (step, hit[1], q)
                    break
            if best:
                step, hid, q = best
                he = g.edges[hid]
                # angle between this track and the one it joins (frog angle estimate)
                ln = LineString(he["xy"])
                s = ln.project(Point(q))
                a = np.array(ln.interpolate(max(0, s - 10)).coords[0])
                b = np.array(ln.interpolate(min(ln.length, s + 10)).coords[0])
                tv = _unit(b - a)
                ang = math.degrees(math.acos(min(1.0, abs(dvec[0] * tv[0] + dvec[1] * tv[1]))))
                if ang > 25 or ang < 1.2:
                    ends.append((g.add_node(xid(p), p, kind="end"), None))
                    continue
                # the points sit where the extended track actually meets the other one (not the nearest point to
                # where detection stopped, which can be tens of metres short at a shallow angle)
                ray = LineString([p, (p[0] + dvec[0] * 200, p[1] + dvec[1] * 200)])
                hitp = ray.intersection(ln)
                cands = [c.coords[0] for c in getattr(hitp, "geoms", [hitp]) if not c.is_empty and c.geom_type == "Point"]
                if cands:
                    q2 = min(cands, key=lambda c: math.dist(c, p))
                    if math.dist(q2, p) <= 150:
                        q, step = q2, math.dist(q2, p)
                nid = g.split(hid, q, kind="switch")
                g.nodes[nid]["kind"] = "switch"
                g.nodes[nid]["placed_by"] = "detected"
                g.nodes[nid]["frog_angle_deg_est"] = round(ang, 1)
                ends.append((nid, step))
            else:
                ends.append((g.add_node(xid(p), p, kind="end", placed_by="detected"), None))
        (na, sa), (nb, sb) = ends
        if sa is None and sb is None:
            # touches no track: kept for review only, never put in the graph (roads, paths and field edges look alike)
            for nid in (na, nb):
                if nid in g.nodes and not any(e["a"] == nid or e["b"] == nid for e in g.edges.values()):
                    del g.nodes[nid]
            g.unconnected = getattr(g, "unconnected", []) + [{"xy": xy, "score": float(np.mean(t["score"])), "length_m": _len(xy)}]
            continue
        full = xy
        if sa:
            full = np.vstack([[g.nodes[na]["xy"]], full])
        if sb:
            full = np.vstack([full, [g.nodes[nb]["xy"]]])
        if na == nb:
            continue
        g.add_edge(eid, na, nb, full, kind="detected", mapped_by=[], source="detected", review=True,
                   confidence=round(float(np.clip((np.mean(t["score"]) - 0.5) * 2, 0.2, 0.9)), 2),
                   bridge=False, bridge_structure=None, tunnel=False, name=None,
                   detection={"mean_score": round(float(np.mean(t["score"])), 3), "length_m": round(_len(xy), 1)})
        added.append(eid)
    return added


# ------------------------------------------------------------------------------------------------ analysis
def _leg_dir(g, eid, nid, reach=25.0):
    e = g.edges[eid]
    xy = e["xy"] if e["a"] == nid else e["xy"][::-1]
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    i = int(np.searchsorted(d, min(reach, d[-1])))
    i = min(i, len(xy) - 1)
    return _unit(xy[i] - xy[0])


def switches(g):
    """Classify nodes: switch (3 legs), diamond / double (4 legs), end (1 leg); switch trunk/legs, side, frog angle."""
    inc = g.incident()
    out = []
    for nid, n in g.nodes.items():
        legs = inc.get(nid, [])
        if len(legs) == 1:
            n["kind"] = "end"
        elif len(legs) == 2:
            if n.get("kind") == "switch":
                n["kind"] = "junction"
        elif len(legs) == 3:
            dirs = {e: _leg_dir(g, e, nid) for e in legs}
            # trunk = the leg most opposite to both others
            trunk = max(legs, key=lambda e: -sum(dirs[e][0] * dirs[o][0] + dirs[e][1] * dirs[o][1] for o in legs if o != e))
            others = [e for e in legs if e != trunk]
            t = dirs[trunk]
            st = max(others, key=lambda e: -(dirs[e][0] * t[0] + dirs[e][1] * t[1]))
            dv = [e for e in others if e != st][0]
            a, b = dirs[st], dirs[dv]
            ang = math.degrees(math.acos(max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1]))))
            side = "L" if (a[0] * b[1] - a[1] * b[0]) > 0 else "R"
            n["kind"] = "switch"
            sw = {"node": nid, "trunk": trunk, "legs": [st, dv], "side": side, "diverge_angle_deg": round(ang, 1),
                  "turnout_number_est": round(1 / (2 * math.tan(math.radians(max(ang, 0.5)) / 2)), 1),
                  "placed_by": n.get("placed_by", "mapped"), "osm_tagged": n.get("osm_tagged") == "switch"}
            out.append(sw)
        elif len(legs) >= 4:
            n["kind"] = "diamond" if len(legs) == 4 else "complex"
    return out


def diamonds(g):
    inc = g.incident()
    out = []
    for nid, n in g.nodes.items():
        legs = inc.get(nid, [])
        if n["kind"] != "diamond":
            continue
        dirs = {e: _leg_dir(g, e, nid) for e in legs}
        rest, pairs = list(legs), []
        while len(rest) >= 2:
            a = rest.pop(0)
            b = min(rest, key=lambda e: dirs[a][0] * dirs[e][0] + dirs[a][1] * dirs[e][1])
            rest.remove(b)
            pairs.append([a, b])
        out.append({"node": nid, "pairs": pairs})
    return out


def parallel_groups(g, step=10.0):
    ids = list(g.edges)
    samp, owner, dirs = [], [], []
    for k, eid in enumerate(ids):
        xy = resample(g.edges[eid]["xy"], step)
        if len(xy) < 2:
            continue
        dv = np.gradient(xy, axis=0)
        dv /= np.maximum(1e-9, np.hypot(dv[:, 0], dv[:, 1]))[:, None]
        samp.append(xy)
        dirs.append(dv)
        owner += [k] * len(xy)
    P, D, O = np.vstack(samp), np.vstack(dirs), np.array(owner)
    tree = cKDTree(P)
    pair = Counter()
    for i, j in tree.query_pairs(PAR_MAX):
        if O[i] == O[j]:
            continue
        d = np.hypot(*(P[i] - P[j]))
        if d >= PAR_MIN and abs(np.dot(D[i], D[j])) > 0.985:
            pair[(min(O[i], O[j]), max(O[i], O[j]))] += 1
    parent = list(range(len(ids)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    spacing = defaultdict(list)
    for (a, b), c in pair.items():
        la, lb = _len(g.edges[ids[a]]["xy"]), _len(g.edges[ids[b]]["xy"])
        if c * step >= min(60.0, 0.5 * min(la, lb)):
            parent[find(a)] = find(b)
    groups = defaultdict(list)
    for k in range(len(ids)):
        groups[find(k)].append(ids[k])
    gid = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        gid += 1
        for eid in members:
            g.edges[eid]["parallel_group"] = f"p{gid}"
    return gid


def classify(g, sws):
    swn = {s["node"] for s in sws}
    for e in g.edges.values():
        if e["kind"] != "detected":
            continue
        L = _len(e["xy"])
        both = e["a"] in swn and e["b"] in swn
        if both and L < 120:
            e["kind"] = "crossover"
        elif both:
            e["kind"] = "siding"
        else:
            e["kind"] = "spur"
    # mapped short edges between two switches on different parallel tracks are crossovers too
    for e in g.edges.values():
        if e["kind"] in ("main", "branch", "siding") and e["a"] in swn and e["b"] in swn and _len(e["xy"]) < 90:
            others = [x for x in g.edges.values() if x["id"] != e["id"] and (x["a"] in (e["a"], e["b"]) or x["b"] in (e["a"], e["b"]))]
            if len({x.get("parallel_group") for x in others if x.get("parallel_group")}) >= 1 and len(others) >= 4:
                e["kind"] = "crossover" if e["kind"] != "main" or e.get("source") == "detected" else e["kind"]


def yards(g, min_tracks=4, min_points=15):
    """Yard zones: places where >= min_tracks tracks run side by side (distinct lateral offsets >= 3 m apart within
    15 m), or tracks mapped as yard; clustered within 40 m; clusters shorter than ~150 m are dropped."""
    pts, owner, dirs = [], [], []
    for e in g.edges.values():
        xy = resample(e["xy"], 10.0)
        if len(xy) < 2:
            continue
        dv = np.gradient(xy, axis=0)
        dv /= np.maximum(1e-9, np.hypot(dv[:, 0], dv[:, 1]))[:, None]
        pts.append(xy)
        dirs.append(dv)
        owner += [e["id"]] * len(xy)
    P, Dv = np.vstack(pts), np.vstack(dirs)
    tree = cKDTree(P)
    yard_pts = []
    for i, p in enumerate(P):
        if g.edges[owner[i]]["kind"] == "yard":
            yard_pts.append(i)
            continue
        nrm = np.array([-Dv[i][1], Dv[i][0]])
        offs = sorted(float(np.dot(P[j] - p, nrm)) for j in tree.query_ball_point(p, 15.0)
                      if abs(np.dot(Dv[i], Dv[j])) > 0.97 and abs(np.dot(P[j] - p, Dv[i])) < 8)
        distinct, last = 0, -1e9
        for o in offs:
            if o - last >= 3.0:
                distinct += 1
                last = o
        if distinct >= min_tracks:
            yard_pts.append(i)
    if not yard_pts:
        return []
    Y = P[yard_pts]
    yt = cKDTree(Y)
    parent = list(range(len(Y)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, j in yt.query_pairs(40.0):
        parent[find(i)] = find(j)
    cl = defaultdict(list)
    for i in range(len(Y)):
        cl[find(i)].append(i)
    out = []
    for k, members in enumerate(sorted(cl.values(), key=len, reverse=True)):
        xy = Y[members]
        if len(members) < min_points:
            continue
        hull = __import__("shapely.geometry", fromlist=["MultiPoint"]).MultiPoint([tuple(p) for p in xy]).convex_hull.buffer(15)
        edges = sorted({owner[yard_pts[i]] for i in members})
        names = Counter(g.edges[e].get("name") for e in edges if g.edges[e].get("name"))
        width_tracks = max(len({owner[j] for j in tree.query_ball_point(p, 14.0)}) for p in xy)
        yid = f"y{len(out) + 1}"
        for e in edges:
            g.edges[e]["yard"] = yid
        out.append({"id": yid, "name": names.most_common(1)[0][0] if names else None, "edges": edges,
                    "max_tracks_side_by_side": width_tracks, "area_m2": round(hull.area), "outline": hull})
    return out


# ------------------------------------------------------------------------------------------------ crossings / bridges
def crossings_and_bridges(g, src, proj):
    """Level crossings and bridges where tracks meet roads and water, from OSM, FRA crossings and NBI."""
    fra = []
    for f in src["crossings"]["features"]:
        p = f["properties"]
        x, y = proj.fwd.transform(p["LONGDD"], p["LATITUDE"]) if p.get("LONGDD") is not None else (None, None)
        if x is None:
            continue
        fra.append({"xy": (x, y), "pos": p.get("CrossingPosition"), "id": p.get("CrossingID"), "type": p.get("CrossingType"),
                    "street": p.get("STREET")})
    nbi = []
    for f in src["nbi"]["features"]:
        p = f["properties"]
        x, y = proj.fwd.transform(p["LONGDD"], p["LATDD"])
        nbi.append({"xy": (x, y), "on": p.get("SERVICE_ON_042A"), "under": p.get("SERVICE_UND_042B"),
                    "len": p.get("STRUCTURE_LEN_MT_049"), "kind": p.get("STRUCTURE_KIND_043A"), "type": p.get("STRUCTURE_TYPE_043B"),
                    "spans": p.get("MAIN_UNIT_SPANS_045"), "max_span": p.get("MAX_SPAN_LEN_MT_048"),
                    "id": p.get("STRUCTURE_NUMBER_008"), "carries": p.get("FACILITY_CARRIED_007"), "crosses": p.get("FEATURES_DESC_006A"),
                    "clear": p.get("VERT_CLR_UND_054B")})
    roads, waters = [], []
    for f in src["osm_cross"]["features"]:
        if f["geometry"]["type"] != "LineString":
            continue
        p = f["properties"]
        ln = proj.geom(__import__("shapely.geometry", fromlist=["shape"]).shape(f["geometry"]))
        if "highway" in p:
            roads.append((ln, p))
        elif p.get("waterway") or p.get("natural") == "water":
            waters.append((ln, p))
    xings, bridges = [], []
    for e in g.edges.values():
        ln = LineString(e["xy"])
        for rl, rp in roads:
            if rp.get("highway") in ("footway", "path", "steps", "cycleway", "corridor", "proposed", "construction"):
                continue
            inter = ln.intersection(rl)
            for q in getattr(inter, "geoms", [inter]):
                if q.is_empty or q.geom_type != "Point":
                    continue
                qa = (q.x, q.y)
                f_near = min(fra, key=lambda c: math.dist(c["xy"], qa)) if fra else None
                fd = math.dist(f_near["xy"], qa) if f_near else 1e9
                road_up = rp.get("bridge") in ("yes", "viaduct") or int(str(rp.get("layer", "0")).split(";")[0] or 0) > 0
                road_down = rp.get("tunnel") in ("yes", "building_passage") or int(str(rp.get("layer", "0")).split(";")[0] or 0) < 0
                if e.get("bridge") or road_down or (f_near and fd < 60 and f_near["pos"] == "RR Over"):
                    kind = "rail_over_road"
                elif road_up or (f_near and fd < 60 and f_near["pos"] == "RR Under"):
                    kind = "road_over_rail"
                elif f_near and fd < 40 and f_near["pos"] == "At Grade":
                    kind = "level"
                else:
                    kind = "level_unlisted" if rp.get("highway") not in ("motorway", "trunk", "motorway_link") else "road_over_rail"
                xings.append({"edge": e["id"], "xy": qa, "kind": kind, "road": rp.get("highway"), "road_name": rp.get("name"),
                              "fra": f_near["id"] if f_near and fd < 60 else None, "osm_way": rp.get("osm_way")})
        for wl, wp in waters:
            inter = ln.intersection(wl if wl.geom_type == "LineString" else wl)
            for q in getattr(inter, "geoms", [inter]):
                if q.is_empty or q.geom_type != "Point":
                    continue
                xings.append({"edge": e["id"], "xy": (q.x, q.y), "kind": "water", "water": wp.get("waterway") or "water",
                              "water_name": wp.get("name"), "osm_way": wp.get("osm_way")})
    # bridges: OSM-tagged bridge edges (runs of them), plus inferred spans at rail-over-road / river crossings
    for e in g.edges.values():
        if e.get("bridge"):
            bridges.append({"edges": [e["id"]], "xy": e["xy"], "evidence": ["observer"] if e.get("bridge_observed") else ["osm:bridge"],
                            "structure": e.get("bridge_structure")})
    for x in xings:
        if x["kind"] in ("rail_over_road",) or (x["kind"] == "water" and x.get("water") in ("river", "canal", "water")):
            e = g.edges[x["edge"]]
            if e.get("bridge"):
                continue          # already a tagged bridge edge
            half = 15.0 if x["kind"] == "rail_over_road" else 40.0
            ln = LineString(e["xy"])
            s = ln.project(Point(x["xy"]))
            seg = [ln.interpolate(t).coords[0] for t in np.linspace(max(0, s - half), min(ln.length, s + half), 9)]
            bridges.append({"edges": [e["id"]], "xy": np.array(seg), "evidence": [f"crossing:{x['kind']}"] +
                            ([f"fra:{x['fra']}"] if x.get("fra") else []), "structure": None, "inferred": True})
    # what each bridge crosses, NBI context, structure class
    for b in bridges:
        bl = LineString(b["xy"])
        b["length_m"] = round(bl.length, 1)
        over = [x for x in xings if x["edge"] in b["edges"] and bl.distance(Point(x["xy"])) < 5 and x["kind"] != "road_over_rail"]
        b["over"] = sorted({("road" if x["kind"].startswith(("rail_over", "level")) else x.get("water", "water")) for x in over}) or ["unknown"]
        b["over_names"] = sorted({x.get("road_name") or x.get("water_name") for x in over if x.get("road_name") or x.get("water_name")})
        st = (b.get("structure") or "").lower()
        if st in ("trestle",):
            cls = "trestle"
        elif st in ("truss",):
            cls = "truss"
        elif st in ("beam", "girder", "simple-suspension") or st == "viaduct":
            cls = "girder" if st != "viaduct" else "viaduct"
        else:
            cls = "bridge"
        b["class"] = cls
        b["class_evidence"] = "osm:bridge:structure" if cls != "bridge" else "none (structure not recorded in any source)"
    # roads over the rail with NBI context (for clearance): nearest NBI record with service under = railroad
    for x in xings:
        if x["kind"] == "road_over_rail":
            cand = [n for n in nbi if n["under"] in ("2", "4", "7", "8") and math.dist(n["xy"], x["xy"]) < 80]
            if cand:
                n = min(cand, key=lambda n: math.dist(n["xy"], x["xy"]))
                x["nbi"] = n["id"]
                x["clearance_m"] = n["clear"] if n["clear"] and n["clear"] < 99 else None
    for b in bridges:
        if not b.get("inferred"):
            for eid in b["edges"]:
                e = g.edges[eid]
                for nid, k in ((e["a"], "bridge_start"), (e["b"], "bridge_end")):
                    if g.nodes[nid]["kind"] in ("junction", "end"):
                        g.nodes[nid]["kind"] = k
            continue
        # split the edge at both ends of the inferred span; the middle piece is the bridge
        p0, p1 = b["xy"][0], b["xy"][-1]
        hit = g.nearest_edge(p0, 1.0)
        if not hit:
            continue
        na = g.split(hit[1], p0, kind="bridge_start")
        hit = g.nearest_edge(p1, 1.0)
        if not hit:
            continue
        nb = g.split(hit[1], p1, kind="bridge_end")
        mid = [e for e in g.edges.values() if {e["a"], e["b"]} == {na, nb}]
        b["edges"] = [m["id"] for m in mid]
        for m in mid:
            m["bridge"] = True
            m["bridge_inferred"] = True
        for nid, k in ((na, "bridge_start"), (nb, "bridge_end")):
            if g.nodes[nid]["kind"] == "junction":
                g.nodes[nid]["kind"] = k
    # level crossings become graph nodes (the sim sounds the horn and drops gates there)
    for x in xings:
        if not x["kind"].startswith("level"):
            continue
        hit = g.nearest_edge(x["xy"], 1.0)
        if not hit:
            continue
        nid = g.split(hit[1], x["xy"], kind="crossing")
        if g.nodes[nid]["kind"] in ("junction", "crossing"):
            g.nodes[nid]["kind"] = "crossing"
            g.nodes[nid]["fra"] = x.get("fra")
            g.nodes[nid]["listed"] = x["kind"] == "level"
        x["node"] = nid
    for x in xings:
        hit = g.nearest_edge(x["xy"], 2.0)
        x["edge"] = hit[1] if hit else None
    for b in bridges:
        b["edges"] = [eid for eid in b["edges"] if eid in g.edges] or \
            [h[1] for h in [g.nearest_edge(tuple(b["xy"][len(b["xy"]) // 2]), 2.0)] if h]
    return xings, bridges
