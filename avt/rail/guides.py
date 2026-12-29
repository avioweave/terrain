"""Mapped tracks (OSM + FRA NARN) in a metric CRS, and the search axes the detector straightens the imagery along.

A *mapped track* is one line from a map source with a kind (main, branch, siding, yard, spur, industry, other).
An *axis* is a long smooth line the detector walks; tracks within `half_width(s)` metres of it are searched for in the
straightened image. Axes are chosen greedily (main lines first, then branches, then service tracks), and any part of a
lower-priority line that already lies inside a chosen corridor is dropped, so every mapped track is searched once.
"""
import json
import math

import numpy as np
import pyproj
from shapely import transform as shp_transform
from shapely.geometry import LineString, MultiLineString, Point, shape
from shapely.ops import linemerge, unary_union

OSM_KIND = {"siding": "siding", "yard": "yard", "spur": "spur", "crossover": "crossover"}
NARN_KIND = {"M": "main", "S": "siding", "Y": "yard", "I": "industry", "O": "other", "X": "other"}
PRIORITY = {"main": 0, "branch": 1, "siding": 2, "yard": 2, "crossover": 3, "spur": 3, "industry": 3, "other": 4}

BASE_HALF_WIDTH = 40.0     # metres each side of an axis
MAX_HALF_WIDTH = 150.0     # yards
AXIS_SMOOTH_M = 40.0


def utm_epsg(lon, lat):
    """NAD83 / UTM zone EPSG for a US longitude (NAIP's own CRS family)."""
    return 26900 + int((lon + 180) // 6) + 1


class Projector:
    def __init__(self, epsg):
        self.epsg = epsg
        self.fwd = pyproj.Transformer.from_crs(4326, epsg, always_xy=True)
        self.inv = pyproj.Transformer.from_crs(epsg, 4326, always_xy=True)

    def geom(self, g):
        return shp_transform(g, lambda xy: np.column_stack(self.fwd.transform(xy[:, 0], xy[:, 1])))

    def to_lonlat(self, xy):
        xy = np.asarray(xy, dtype="float64")
        lon, lat = self.inv.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([lon, lat])


def _lines(g):
    if g.is_empty:
        return []
    if isinstance(g, LineString):
        return [g]
    if isinstance(g, MultiLineString):
        return list(g.geoms)
    return [x for x in getattr(g, "geoms", []) if isinstance(x, LineString)]


def mapped_tracks(src, proj, area=None):
    """List of dicts {id, source, kind, geom (metric LineString), tags} from OSM and NARN."""
    out = []
    for f in src["osm_rail"]["features"]:
        p = f["properties"]
        if f["geometry"]["type"] != "LineString" or p.get("railway") not in ("rail", "disused"):
            continue
        g = proj.geom(shape(f["geometry"]))
        if area is not None:
            g = g.intersection(area)
        kind = OSM_KIND.get(p.get("service"), "branch" if p.get("usage") == "branch" else "main" if p.get("usage") == "main" else
                            ("spur" if p.get("usage") == "industrial" else "main"))
        for k, ln in enumerate(_lines(g)):
            if ln.length < 2:
                continue
            out.append({"id": f"osm:{p['osm_way']}" + (f".{k}" if k else ""), "source": "osm", "kind": kind, "geom": ln,
                        "disused": p.get("railway") == "disused",
                        "bridge": p.get("bridge") in ("yes", "viaduct", "trestle") or p.get("bridge:structure") is not None,
                        "tags": {k2: p[k2] for k2 in ("service", "usage", "bridge", "bridge:structure", "name", "layer",
                                                      "tunnel", "osm_way") if k2 in p},
                        "nodes": p.get("nodes", [])})
    for f in src["narn_lines"]["features"]:
        p = f["properties"]
        g = shape(f["geometry"])
        g = proj.geom(g)
        if area is not None:
            g = g.intersection(area)
        for k, ln in enumerate(_lines(g)):
            if ln.length < 2:
                continue
            out.append({"id": f"narn:{p['FRAARCID']}" + (f".{k}" if k else ""), "source": "narn",
                        "kind": NARN_KIND.get(p.get("NET"), "other"), "geom": ln, "disused": p.get("NET") in ("X",),
                        "bridge": False, "tags": {"NET": p.get("NET"), "TRACKS": p.get("TRACKS"), "YARDNAME": p.get("YARDNAME"),
                                                  "SUBDIV": p.get("SUBDIV"), "RROWNER1": p.get("RROWNER1")}})
    return out


def smooth_line(ln, step=2.0, win_m=AXIS_SMOOTH_M):
    """Resample every `step` m and smooth with a moving average of `win_m` (ends pinned)."""
    L = ln.length
    n = max(2, int(L / step) + 1)
    pts = np.array([ln.interpolate(d).coords[0] for d in np.linspace(0, L, n)])
    w = int(win_m / step) | 1
    if len(pts) > w and w > 1:
        pad = w // 2
        k = np.ones(w) / w
        sm = np.empty_like(pts)
        for c in range(2):
            ap = np.concatenate([2 * pts[0, c] - pts[pad:0:-1, c], pts[:, c], 2 * pts[-1, c] - pts[-2:-pad - 2:-1, c]])
            sm[:, c] = np.convolve(ap, k, mode="valid")
        pts = sm
    return pts


class Axis:
    """A smoothed polyline with stations every `step` m, unit tangents/normals (normal = left) and a half width."""

    def __init__(self, aid, pts, step=2.0):
        self.id = aid
        d = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
        n = max(2, int(d[-1] / step) + 1)
        s = np.linspace(0, d[-1], n)
        self.s = s
        self.xy = np.column_stack([np.interp(s, d, pts[:, 0]), np.interp(s, d, pts[:, 1])])
        t = np.gradient(self.xy, axis=0)
        t /= np.maximum(1e-9, np.hypot(t[:, 0], t[:, 1]))[:, None]
        self.t = t
        self.nrm = np.column_stack([-t[:, 1], t[:, 0]])
        self.length = float(s[-1])
        self.half = np.full(n, BASE_HALF_WIDTH)
        self.line = LineString(self.xy)

    def at(self, s):
        """Point, tangent, normal at arc lengths s (arrays)."""
        s = np.clip(np.asarray(s, dtype="float64"), 0, self.length)
        x = np.interp(s, self.s, self.xy[:, 0])
        y = np.interp(s, self.s, self.xy[:, 1])
        tx = np.interp(s, self.s, self.t[:, 0])
        ty = np.interp(s, self.s, self.t[:, 1])
        L = np.maximum(1e-9, np.hypot(tx, ty))
        tx, ty = tx / L, ty / L
        return np.column_stack([x, y]), np.column_stack([tx, ty]), np.column_stack([-ty, tx])

    def to_xy(self, s, u):
        p, _, nr = self.at(s)
        return p + nr * np.asarray(u, dtype="float64")[:, None]

    def curvature_radius(self):
        a = np.unwrap(np.arctan2(self.t[:, 1], self.t[:, 0]))
        k = np.abs(np.gradient(a, self.s))
        return 1.0 / np.maximum(k, 1e-6)

    def to_json(self):
        return {"id": self.id, "length": round(self.length, 1), "half_width": [round(float(h), 1) for h in self.half[::25]]}

    def su(self, geom, step=1.0):
        """(s, u) of points every `step` m along geom, in this axis' frame (u > 0 = left); only points whose foot lies
        inside the axis (not past its ends) and within the local half width."""
        L = geom.length
        n = max(2, int(L / step) + 1)
        pts = np.array([geom.interpolate(d).coords[0] for d in np.linspace(0, L, n)])
        s = np.array([self.line.project(Point(p)) for p in pts])
        p0, _, nr = self.at(s)
        u = np.einsum("ij,ij->i", pts - p0, nr)
        ok = (s > 0.5) & (s < self.length - 0.5) & (np.abs(u) < np.interp(s, self.s, self.half))
        return s[ok], u[ok]


def _merge(g):
    ls = _lines(g)
    if len(ls) <= 1:
        return g
    return linemerge(MultiLineString(ls))


def build_axes(tracks, min_len=120.0):
    """Greedy axes: highest-priority, longest merged lines first; parts already inside a corridor are skipped."""
    by_pri = {}
    for t in tracks:
        if t["disused"]:
            continue
        by_pri.setdefault(PRIORITY.get(t["kind"], 4), []).append(t["geom"])
    axes, covered = [], None
    for pri in sorted(by_pri):
        lines = sorted(_lines(_merge(unary_union(by_pri[pri]))), key=lambda ln: -ln.length)
        for ln in lines:
            part = ln if covered is None else ln.difference(covered)
            for piece in _lines(_merge(part)):
                for pc in [piece]:
                    if pc.length < min_len:
                        continue
                    ax = Axis(f"a{len(axes)}", smooth_line(pc))
                    axes.append(ax)
                    buf = ax.line.buffer(BASE_HALF_WIDTH * 0.6, cap_style=2)
                    covered = buf if covered is None else covered.union(buf)
    return axes


def widen_for_yards(axes, tracks):
    """Half width per station: wide enough to hold every roughly-parallel mapped track within MAX_HALF_WIDTH (+20 m),
    and no wider than 0.8 x the local curve radius (so the straightened strip never folds over)."""
    for ax in axes:
        need = np.full(len(ax.s), BASE_HALF_WIDTH)
        near = [t for t in tracks if t["geom"].distance(ax.line) < MAX_HALF_WIDTH]
        for t in near:
            g = t["geom"]
            n = max(2, int(g.length / 5) + 1)
            for d in np.linspace(0, g.length, n):
                p = g.interpolate(d)
                s = ax.line.project(p)
                q = ax.line.interpolate(s)
                off = p.distance(q)
                if off >= MAX_HALF_WIDTH - 20 or off <= BASE_HALF_WIDTH - 20:
                    continue
                i = min(len(ax.s) - 1, int(round(s / (ax.s[1] - ax.s[0]))))
                pa = g.interpolate(max(0, d - 5)).coords[0]
                pb = g.interpolate(min(g.length, d + 5)).coords[0]
                v = np.array(pb) - np.array(pa)
                if np.hypot(*v) < 1 or abs(np.dot(v / np.hypot(*v), ax.t[i])) < 0.94:
                    continue          # not parallel: a crossing or diverging line, it gets its own axis
                lo, hi = max(0, i - 15), min(len(ax.s), i + 16)
                need[lo:hi] = np.maximum(need[lo:hi], off + 20)
        rad = ax.curvature_radius()
        ax.half = np.minimum(np.minimum(need, MAX_HALF_WIDTH), np.maximum(15.0, 0.8 * rad))
    return axes


def dedupe_narn(tracks, tol=8.0, frac=0.7):
    """Drop NARN lines that OSM already maps (most of their length within tol m of an OSM track)."""
    osm = unary_union([t["geom"] for t in tracks if t["source"] == "osm"])
    out = []
    for t in tracks:
        if t["source"] == "narn" and not osm.is_empty:
            inside = t["geom"].intersection(osm.buffer(tol)).length
            if inside >= frac * t["geom"].length:
                t = {**t, "dup_of_osm": True}
        out.append(t)
    return out
