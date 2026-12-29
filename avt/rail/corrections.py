"""Manual corrections for the track graph: a GeoJSON FeatureCollection of hand-drawn or observed features that adds
missing track, confirms or deletes detected track, sets end-of-track bumpers, joins gaps and marks crossings,
bridges, yards and how much a track is used. Schema: docs/FORMAT-rail.md "Corrections input"; drawing tools (for
example avioweave/trace) export exactly this.

  python -m avt.rail.corrections check <file.geojson> [...]     validate only (exit 1 on errors)

Corrections are applied in `build_graph` after detection and splicing and before crossings, switches, yards and the
other analysis, so the analysis sees the corrected topology. Every feature is reported back (`applied` in graph.json)
with what it changed or why it could not be applied; nothing is silently dropped.

All geometry here is metric (the region's UTM CRS): `apply` takes a lon/lat -> x/y function.
"""
import hashlib
import json
import math
import sys

import numpy as np
from shapely.geometry import LineString, Point, Polygon

from .collect import resample

KINDS = ("track", "switch", "bumper", "crossing", "bridge", "yard", "signal", "wayside", "territory")
# kinds the track graph applies; signal / wayside / territory and crossing equipment are read by avt.rail.signals
GRAPH_KINDS = ("track", "switch", "bumper", "crossing", "bridge", "yard")
ACTIONS = {"track": ("auto", "confirm", "add", "delete", "join"), "switch": ("confirm",), "bumper": ("set",),
           "crossing": ("auto", "confirm", "add"), "bridge": ("set",), "yard": ("set",)}
ACTIONS.update({"signal": ("add", "confirm", "move", "delete"), "wayside": ("add", "confirm", "move", "delete"),
                "territory": ("set",)})
DEFAULT_ACTION = {"track": "auto", "switch": "confirm", "bumper": "set", "crossing": "auto", "bridge": "set", "yard": "set",
                  "signal": "add", "wayside": "add", "territory": "set"}
GEOM = {"track": ("LineString",), "switch": ("Point",), "bumper": ("Point",), "crossing": ("Point",),
        "bridge": ("LineString",), "yard": ("Polygon",)}
USAGE = ("active", "light", "disused", "unknown")
GEOM.update({"signal": ("Point",), "wayside": ("Point",), "territory": ("LineString",)})
SIGNAL_TYPES = ("home", "approach", "intermediate", "dwarf", "unknown")
WAYSIDE_TYPES = ("whistle_post", "milepost", "yard_limit", "derail", "switch_stand")
SIGNAL_SYSTEMS = ("ctc", "abs", "apb", "signaled", "dark", "unknown")
EQUIPMENT = ("gates", "flasher_pairs", "cantilevers", "bells", "crossbucks", "stop_signs", "yield_signs")
TRACK_TYPES = ("main", "branch", "siding", "yard", "spur", "crossover", "industry")
FOLLOW_TOL_M = 3.0      # an edge counts as followed by a drawn line where it lies within this distance (plus half the
                        # spread of `tracks` > 1); tracks 4-5 m apart stay separate
SNAP_M = 15.0           # points (switch, bumper, crossing) and line ends snap to graph features this close
TRACK_SPACING_M = 4.5   # parallel copies for an added line with tracks > 1
MIN_ADD_M = 10.0        # shorter uncovered pieces of an `auto` line are not added (drawing slop at the ends)


# ------------------------------------------------------------------------------------------------ validation
def validate(fc):
    """Errors (list of strings) for a corrections FeatureCollection; [] when valid."""
    errs = []
    if not isinstance(fc, dict) or fc.get("type") != "FeatureCollection" or not isinstance(fc.get("features"), list):
        return ["not a GeoJSON FeatureCollection"]
    ids = set()
    for i, f in enumerate(fc["features"]):
        where = f"feature {i}"
        p = (f or {}).get("properties") or {}
        g = (f or {}).get("geometry") or {}
        if p.get("id") is not None:
            where += f" ({p['id']})"
            if p["id"] in ids:
                errs.append(f"{where}: duplicate id")
            ids.add(p["id"])
        k = p.get("kind")
        if k not in KINDS:
            errs.append(f"{where}: kind must be one of {', '.join(KINDS)}")
            continue
        if g.get("type") not in GEOM[k]:
            errs.append(f"{where}: kind {k} needs geometry {' or '.join(GEOM[k])}, got {g.get('type')}")
        a = p.get("action", DEFAULT_ACTION[k])
        if a not in ACTIONS[k]:
            errs.append(f"{where}: action for {k} must be one of {', '.join(ACTIONS[k])}")
        if not p.get("source"):
            errs.append(f"{where}: source is required (who or what the feature comes from)")
        if not p.get("date"):
            errs.append(f"{where}: date is required (YYYY-MM-DD, when it was observed or traced)")
        c = p.get("confidence")
        if c is not None and not (isinstance(c, (int, float)) and 0 <= c <= 1):
            errs.append(f"{where}: confidence must be a number 0-1")
        t = p.get("tracks")
        if t is not None and not (isinstance(t, int) and 1 <= t <= 20):
            errs.append(f"{where}: tracks must be an integer 1-20")
        u = p.get("usage")
        if u is not None and u not in USAGE:
            errs.append(f"{where}: usage must be one of {', '.join(USAGE)}")
        ty = p.get("type")
        if k == "wayside":
            if ty not in WAYSIDE_TYPES:
                errs.append(f"{where}: wayside type must be one of {', '.join(WAYSIDE_TYPES)}")
        elif ty is not None and ty not in TRACK_TYPES:
            errs.append(f"{where}: type must be one of {', '.join(TRACK_TYPES)}")
        st = p.get("signal_type")
        if st is not None and st not in SIGNAL_TYPES:
            errs.append(f"{where}: signal_type must be one of {', '.join(SIGNAL_TYPES)}")
        if k == "territory" and p.get("signal_system") not in SIGNAL_SYSTEMS:
            errs.append(f"{where}: territory needs signal_system, one of {', '.join(SIGNAL_SYSTEMS)}")
        for q in EQUIPMENT:
            v = p.get(q)
            if v is not None and not (isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 16):
                errs.append(f"{where}: {q} must be an integer 0-16")
        if p.get("quiet_zone") is not None and not isinstance(p["quiet_zone"], bool):
            errs.append(f"{where}: quiet_zone must be true or false")
        for q in ("direction_deg", "speed_mph"):
            v = p.get(q)
            if v is not None and not (isinstance(v, (int, float)) and 0 <= v <= 360):
                errs.append(f"{where}: {q} must be a number (degrees 0-360 / mph)")
        if k in ("signal", "wayside") and p.get("action") in ("move",) and not (p.get("target") or p.get("from")):
            errs.append(f"{where}: move needs target (feature id) or from ([lon, lat] of the feature to move)")
        coords = g.get("coordinates")
        try:
            pts = [coords] if g.get("type") == "Point" else (coords[0] if g.get("type") == "Polygon" else coords)
            for q in pts:
                if not (-180 <= q[0] <= 180 and -90 <= q[1] <= 90):
                    raise ValueError
            if g.get("type") == "LineString" and len(pts) < 2:
                errs.append(f"{where}: a line needs at least 2 points")
        except (TypeError, ValueError, IndexError, KeyError):
            errs.append(f"{where}: bad coordinates (WGS84 lon, lat expected)")
    return errs


def load(paths):
    """Read and validate corrections files; returns (features, files) where files = [{sha256, features}]. Raises
    ValueError listing every error."""
    feats, files, errs = [], [], []
    for path in paths or []:
        raw = open(path, "rb").read()
        fc = json.loads(raw)
        e = validate(fc)
        errs += [f"{path}: {x}" for x in e]
        files.append({"sha256": hashlib.sha256(raw).hexdigest(), "features": len(fc.get("features", []))})
        for i, f in enumerate(fc.get("features", [])):
            f = dict(f)
            f["properties"] = dict(f.get("properties") or {})
            f["properties"].setdefault("id", f"c{len(files)}-{i + 1}")
            feats.append(f)
    if errs:
        raise ValueError("corrections file errors:\n  " + "\n  ".join(errs))
    return feats, files


# ------------------------------------------------------------------------------------------------ helpers
def _len(xy):
    return float(np.sum(np.hypot(*np.diff(xy, axis=0).T))) if len(xy) > 1 else 0.0


def _xid(p, prefix):
    return f"{prefix}{int(round(p[0]))}_{int(round(p[1]))}"


def _followed(g, line, tol):
    """{edge id: share of the edge's length within tol of line, running roughly parallel}."""
    out = {}
    L = LineString(line)
    x0, y0, x1, y1 = L.bounds
    for e in list(g.edges.values()):
        ex0, ey0 = e["xy"].min(axis=0)
        ex1, ey1 = e["xy"].max(axis=0)
        if ex1 < x0 - tol or ex0 > x1 + tol or ey1 < y0 - tol or ey0 > y1 + tol:
            continue
        xy = resample(e["xy"], 2.0)
        if len(xy) < 2:
            continue
        d = np.gradient(xy, axis=0)
        d /= np.maximum(1e-9, np.hypot(d[:, 0], d[:, 1]))[:, None]
        ok = 0
        for p, dv in zip(xy, d):
            P = Point(p)
            if L.distance(P) > tol:
                continue
            s = L.project(P)
            a = np.array(L.interpolate(max(0.0, s - 3)).coords[0])
            b = np.array(L.interpolate(min(L.length, s + 3)).coords[0])
            t = b - a
            n = math.hypot(*t)
            if n == 0 or abs(float(np.dot(dv, t / n))) > 0.9:
                ok += 1
        share = ok / len(xy)
        if share > 0:
            out[e["id"]] = share
    return out


def _uncovered_runs(g, line, tol, min_len):
    """Pieces of a drawn line farther than tol from every edge (each at least min_len long)."""
    xy = resample(np.asarray(line, float), 1.0)
    if not g.edges:
        return [xy] if _len(xy) >= min_len else []
    far = np.array([g.nearest_edge(tuple(p), tol) is None for p in xy])
    runs, i = [], 0
    while i < len(far):
        if not far[i]:
            i += 1
            continue
        j = i
        while j < len(far) and far[j]:
            j += 1
        # include one covered point on each side, so the run reaches back to the track it leaves/joins
        piece = xy[max(0, i - 1):min(len(xy), j + 1)]
        if _len(piece) >= min_len:
            runs.append(piece)
        i = j
    return runs


def _attach(g, p, reach, exclude=()):
    """Node for a new track end at p: an existing node within 2 m, else a split of the nearest edge within reach,
    else None."""
    for nid, n in g.nodes.items():
        if math.dist(n["xy"], p) <= 2.0:
            return nid
    hit = g.nearest_edge(p, reach, exclude=exclude)
    if not hit:
        return None
    return g.split(hit[1], p, kind="junction")


def _mark(e, props, action):
    e.setdefault("corrections", [])
    if props["id"] not in e["corrections"]:
        e["corrections"].append(props["id"])
    if action != "delete":
        e["observed"] = True
        e["review"] = False
        if props.get("confidence") is not None:
            e["confidence"] = round(max(float(e.get("confidence") or 0), float(props["confidence"])), 2)
        if props.get("usage"):
            e["usage"] = props["usage"]
        if props.get("type") and e.get("source") == "observer":
            e["kind"] = props["type"]


def _split_at_ends(g, line, tol):
    """Split edges that run past either end of a drawn line, so marking applies to the drawn stretch only."""
    L = LineString(line)
    for p in (tuple(line[0]), tuple(line[-1])):
        for e in list(g.edges.values()):
            if e["id"] not in g.edges:
                continue
            el = LineString(e["xy"])
            if el.distance(Point(p)) > tol:
                continue
            s = el.project(Point(p))
            if s < 5 or s > el.length - 5:
                continue
            # only where the edge runs along the line here (not a track crossing the line's end)
            a = np.array(el.interpolate(max(0, s - 3)).coords[0])
            b = np.array(el.interpolate(min(el.length, s + 3)).coords[0])
            u = L.project(Point(p))
            c = np.array(L.interpolate(max(0, u - 3)).coords[0])
            d = np.array(L.interpolate(min(L.length, u + 3)).coords[0])
            t1, t2 = b - a, d - c
            if np.hypot(*t1) and np.hypot(*t2) and abs(np.dot(t1, t2)) / (np.hypot(*t1) * np.hypot(*t2)) > 0.9:
                g.split(e["id"], el.interpolate(s).coords[0], kind="junction")


def _remove_edges(g, eids):
    for eid in eids:
        g.edges.pop(eid, None)
    inc = g.incident()
    for nid in [n for n in g.nodes if not inc.get(n)]:
        del g.nodes[nid]


# ------------------------------------------------------------------------------------------------ per kind
def _track(g, f, xy, props, rep):
    action = props.get("action", "auto")
    ntr = int(props.get("tracks", 1))
    tol = float(props.get("tolerance_m", FOLLOW_TOL_M + TRACK_SPACING_M * (ntr - 1) / 2))
    if action == "delete":
        fol = _followed(g, xy, tol)
        gone = sorted(eid for eid, s in fol.items() if s >= 0.7)
        _remove_edges(g, gone)
        rep.update(result="deleted" if gone else "nothing to delete", edges=gone)
        return
    added = []
    if action in ("auto", "confirm"):
        _split_at_ends(g, xy, tol)
        fol = _followed(g, xy, tol)
        hit = sorted(eid for eid, s in fol.items() if s >= 0.5)
        for eid in hit:
            _mark(g.edges[eid], props, action)
        rep["edges"] = hit
        # tracks side by side along the line (median over stations of the number of followed edges nearby)
        if hit:
            st = resample(np.asarray(xy, float), 10.0)
            counts = []
            for p in st:
                counts.append(sum(1 for eid in hit if LineString(g.edges[eid]["xy"]).distance(Point(p)) <= tol))
            rep["tracks_found"] = int(np.median(counts)) if counts else 0
            if rep["tracks_found"] < ntr:
                rep.setdefault("warnings", []).append(f"expected {ntr} tracks side by side, the graph has {rep['tracks_found']}; "
                                                       "draw each missing track as its own line with action add")
    if action in ("auto", "add", "join"):
        runs = [np.asarray(resample(np.asarray(xy, float), 1.0))] if action in ("add", "join") else \
            _uncovered_runs(g, xy, tol, MIN_ADD_M)
        for run in runs:
            lines = [run]
            if ntr > 1 and action != "join":
                ls = LineString(run)
                lines = []
                for k in range(ntr):
                    off = (k - (ntr - 1) / 2) * TRACK_SPACING_M
                    c = ls if off == 0 else ls.offset_curve(off)
                    if c.geom_type == "LineString" and c.length > 1:
                        lines.append(np.array(c.coords))
            for ln in lines:
                eid = _xid(ln[0], "c")
                k = 0
                while eid in g.edges:
                    k += 1
                    eid = _xid(ln[0], "c") + f"-{k}"
                reach = SNAP_M * (2.5 if action == "join" else 1.0)
                na = _attach(g, tuple(ln[0]), reach)
                nb = _attach(g, tuple(ln[-1]), reach)
                if action == "join" and (na is None or nb is None):
                    rep.setdefault("warnings", []).append("join: an end is not within reach of a track; not added")
                    continue
                if na is None:
                    na = g.add_node(_xid(ln[0], "x"), ln[0], kind="end", placed_by="observer")
                if nb is None:
                    nb = g.add_node(_xid(ln[-1], "x"), ln[-1], kind="end", placed_by="observer")
                if na == nb:
                    continue
                full = np.vstack([[g.nodes[na]["xy"]], ln[1:-1], [g.nodes[nb]["xy"]]]) if len(ln) > 2 else \
                    np.array([g.nodes[na]["xy"], g.nodes[nb]["xy"]])
                g.add_edge(eid, na, nb, full, kind=props.get("type", "spur"), mapped_by=[], source="observer",
                           confidence=round(float(props.get("confidence", 0.8)), 2), review=False, bridge=False,
                           bridge_structure=None, tunnel=False, name=props.get("name"))
                _mark(g.edges[eid], props, action)
                added.append(eid)
        rep["added"] = added
    n = len(rep.get("edges", [])) + len(added)
    rep["result"] = ("confirmed" if rep.get("edges") else "") + ("+added" if added else "") if n else "no track along the line"
    rep["result"] = rep["result"].lstrip("+")


def _node_near(g, p, kinds, reach):
    best = None
    for nid, n in g.nodes.items():
        if kinds and n.get("kind") not in kinds:
            continue
        d = math.dist(n["xy"], p)
        if d <= reach and (best is None or d < best[0]):
            best = (d, nid)
    return best


def _point(g, f, p, props, rep):
    k = props["kind"]
    reach = float(props.get("tolerance_m", SNAP_M))
    if k == "switch":
        inc = g.incident()
        best = None
        for nid, n in g.nodes.items():
            if len(inc.get(nid, [])) >= 3:
                d = math.dist(n["xy"], p)
                if d <= reach and (best is None or d < best[0]):
                    best = (d, nid)
        if best:
            n = g.nodes[best[1]]
            n.setdefault("corrections", []).append(props["id"])
            n["observed"] = True
            rep.update(result="confirmed", node=best[1], offset_m=round(best[0], 1))
        else:
            rep.update(result="no switch within reach (draw the diverging track as a line with action add)")
        return
    if k == "bumper":
        inc = g.incident()
        best = None
        for nid, n in g.nodes.items():
            if len(inc.get(nid, [])) == 1 and not n.get("border"):
                d = math.dist(n["xy"], p)
                if d <= reach and (best is None or d < best[0]):
                    best = (d, nid)
        if best:
            n = g.nodes[best[1]]
            n["bumper"] = True
            n["kind"] = "end"
            n.setdefault("corrections", []).append(props["id"])
            n["observed"] = True
            rep.update(result="set", node=best[1], offset_m=round(best[0], 1))
        else:
            rep.update(result="no track end within reach (extend the track with a line first)")
        return
    if k == "crossing":
        action = props.get("action", "auto")
        best = _node_near(g, p, ("crossing",), reach)
        if best and action in ("auto", "confirm"):
            n = g.nodes[best[1]]
            n.setdefault("corrections", []).append(props["id"])
            n["observed"] = True
            rep.update(result="confirmed", node=best[1], offset_m=round(best[0], 1))
            return
        if action == "confirm":
            rep.update(result="no crossing within reach")
            return
        hit = g.nearest_edge(p, reach)
        if not hit:
            rep.update(result="no track within reach")
            return
        nid = g.split(hit[1], p, kind="crossing")
        n = g.nodes[nid]
        if n.get("kind") in ("junction", "crossing"):
            n["kind"] = "crossing"
        n["listed"] = False
        n["placed_by"] = "observer"
        n.setdefault("corrections", []).append(props["id"])
        n["observed"] = True
        rep.update(result="added", node=nid)


def _bridge(g, f, xy, props, rep):
    tol = float(props.get("tolerance_m", FOLLOW_TOL_M))
    L = LineString(xy)
    hit = []
    for p in (xy[0], xy[-1]):
        h = g.nearest_edge(tuple(p), tol)
        if h:
            g.split(h[1], tuple(p), kind="junction")
    for eid, s in _followed(g, xy, tol).items():
        e = g.edges[eid]
        if s >= 0.6 and _len(e["xy"]) <= L.length + 2 * tol:
            e["bridge"] = True
            e["bridge_observed"] = True
            if props.get("structure"):
                e["bridge_structure"] = props["structure"]
            e.setdefault("corrections", []).append(props["id"])
            hit.append(eid)
    rep.update(result="set" if hit else "no track along the line", edges=sorted(hit))


def _yard(g, f, ring, props, rep):
    poly = Polygon(ring)
    hit = []
    for e in g.edges.values():
        xy = resample(e["xy"], 5.0)
        inside = np.mean([poly.contains(Point(p)) for p in xy]) if len(xy) else 0
        if inside >= 0.5:
            e["kind"] = "yard"
            if props.get("name"):
                e["name"] = props["name"]
            e.setdefault("corrections", []).append(props["id"])
            e["observed"] = True
            hit.append(e["id"])
    rep.update(result="set" if hit else "no track inside", edges=sorted(hit))


ORDER = {"track": 0, "bridge": 1, "yard": 2, "switch": 3, "crossing": 4, "bumper": 5}


def apply(g, feats, to_xy, log=print):
    """Apply corrections to graph g in place. Deletions first (so a re-drawn track replaces a wrong one), then
    additions/confirmations, then point features. Returns one report dict per feature."""
    reps = []

    def key(f):
        p = f["properties"]
        return (0 if p.get("action") == "delete" else 1, ORDER[p["kind"]])
    feats = [f for f in feats if f["properties"]["kind"] in GRAPH_KINDS]   # the rest belong to avt.rail.signals
    for f in sorted(feats, key=key):
        p = f["properties"]
        gm = f["geometry"]
        rep = {"id": p["id"], "kind": p["kind"], "action": p.get("action", DEFAULT_ACTION[p["kind"]]),
               "source": p.get("source"), "date": p.get("date"), "evidence": p.get("evidence"),
               "confidence": p.get("confidence")}
        if p.get("usage"):
            rep["usage"] = p["usage"]
        if gm["type"] == "Point":
            _point(g, f, to_xy(*gm["coordinates"][:2]), p, rep)
        elif gm["type"] == "Polygon":
            _yard(g, f, [to_xy(*q[:2]) for q in gm["coordinates"][0]], p, rep)
        else:
            xy = np.array([to_xy(*q[:2]) for q in gm["coordinates"]], float)
            (_bridge if p["kind"] == "bridge" else _track)(g, f, xy, p, rep)
        log(f"correction {p['id']} {p['kind']}/{rep['action']}: {rep.get('result')}")
        reps.append({k: v for k, v in rep.items() if v is not None})
    return reps


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2 or argv[0] != "check":
        print(__doc__)
        return 2
    bad = 0
    for path in argv[1:]:
        errs = validate(json.load(open(path)))
        for e in errs:
            print(f"{path}: {e}")
        bad += len(errs)
        if not errs:
            print(f"{path}: ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
