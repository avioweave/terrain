"""Road surfaces from OSM centerlines + NAIP: real paved edges, spline-simplified outlines, color ramps, lots/aprons.

Inputs per box (the pilot crop from `avt.pipeline`): the NAIP GeoTIFF at native resolution (0.3 m in Virginia 2025),
the box's Overpass extract (highways, parking) plus an aeroway extract, and the image-only material classes (1 m).

Method (docs/ROADS.md has the numbers):
1. Every drivable OSM way (and runway/taxiway) is resampled into stations 1 m apart. At each station a profile
   perpendicular to the centerline is sampled every 0.15 m out to +-(nominal width + 4 m).
2. Edge: walk outward from the center while the surface stays "the same pavement" as the center (low NDVI, not much
   brighter, not much more colorful); gaps up to 0.6 m (paint, a manhole, part of a car) are bridged. Stations under
   tree canopy (center NDVI high) or inside a junction (another road's centerline close by) are not measured.
3. Half-widths are smoothed (rolling 70th percentile over 15 m: parked cars only ever make a road look narrower),
   the center is re-centered between the measured edges, and the centerline is simplified with Douglas-Peucker
   (0.3 m, refit at 0.15 m if needed) and represented as a centripetal Catmull-Rom spline through the remaining
   points, with left/right half-widths at each control point. The fit error against the measured center is reported.
4. Color: every 5 m along the segment, the median color of interior pavement pixels after dropping paint (bright),
   shadow (dark) and car (colorful) outliers; stored as a run-length ramp of change points.
5. Lots and aprons: OSM amenity=parking / aeroway=apron polygons refined with the image-only pavement classes
   (1 m), Douglas-Peucker 0.5 m and two rounds of Chaikin smoothing; if the refined area is implausible the OSM
   polygon is kept and flagged.
"""
import json
import math
import os
import time

import numpy as np
import pyproj
import rasterio
import rasterio.features
import rasterio.transform
import requests
from scipy import ndimage
from shapely import STRtree
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, mapping, shape
from shapely.ops import transform as shp_transform, unary_union

from .vector import OVERPASS, USER_AGENT

# nominal paved width (m) used for the search window and as a fallback when nothing could be measured
NOMINAL_WIDTH_M = {"motorway": 12, "trunk": 11, "primary": 10, "secondary": 8, "tertiary": 7, "residential": 6,
                   "unclassified": 6, "service": 4, "living_street": 5, "motorway_link": 6, "trunk_link": 6,
                   "primary_link": 6, "secondary_link": 6, "tertiary_link": 6,
                   # aeroways: FAA NASR lists Front Royal (FRR) runway 28/10 at 75 ft; taxiway default 25 ft
                   "runway": 22.9, "taxiway": 7.6, "taxilane": 7.6}
SKIP_SERVICE = {"driveway"}           # private driveways: too narrow/short to be worth outlines, and residential
STATION_M = 1.0
STEP_M = 0.15
GAP_M = 0.6
DP_TOL_M = 0.3
DP_TOL_FINE_M = 0.15
COLOR_STEP_M = 5.0
COLOR_CHANGE = 10.0                   # RGB distance that starts a new run in the color ramp
PAVEMENT_CLASSES = (6, 7, 8)          # asphalt road, asphalt lot, concrete (avt.classify ids)


# ---------------------------------------------------------------------------------------------------------- data

def fetch_aeroways(bbox, cache):
    """Overpass extract of aeroway runway/taxiway/taxilane/apron ways (ODbL), cached as JSON."""
    if os.path.exists(cache):
        return json.load(open(cache))
    w, s, e, n = bbox
    q = f"""[out:json][timeout:60];
(way["aeroway"~"^(runway|taxiway|taxilane|apron)$"]({s},{w},{n},{e}););
out geom;"""
    last = None
    for url in OVERPASS * 2:
        try:
            r = requests.post(url, headers={"User-Agent": USER_AGENT}, data={"data": q}, timeout=90)
            r.raise_for_status()
            data = r.json()
            json.dump(data, open(cache, "w"))
            return data
        except Exception as ex:  # noqa: BLE001
            last = ex
            time.sleep(15)
    raise RuntimeError(f"overpass (aeroways) failed: {last}")


class Naip:
    """Native-resolution NAIP crop with cheap per-point sampling (bilinear) of R, G, B, NIR."""

    def __init__(self, tif):
        with rasterio.open(tif) as src:
            # kept as uint8 (1 byte per pixel and band): a 2 km box at 0.15 m is 4 x 13,000 x 13,000
            self.bands = src.read()                          # (4, H, W), 0..255
            self.crs = src.crs
            self.transform = src.transform
            self.res = src.res[0]
        self.h, self.w = self.bands.shape[1:]
        self.x0, self.y0 = self.transform.c, self.transform.f

    def to_px(self, x, y):
        return (np.asarray(x) - self.x0) / self.res - 0.5, (self.y0 - np.asarray(y)) / self.res - 0.5

    def coarser(self, res=0.3):
        """A block-averaged copy at about `res` m (or self when already that coarse). The edge walk and the line-run
        thresholds were tuned on 0.3 m NAIP, where a 4-6 in line blurs over two or three profile samples; on 6 in or
        3 in imagery the same line hits one sample and one wobble of the fitted center loses it. Outlines and line
        runs therefore read a 0.3 m copy; the paint blobs (symbols, bars, stall lines) use the full resolution."""
        f = int(round(res / self.res))
        if f <= 1:
            return self
        c = object.__new__(Naip)
        b = self.bands
        H, W = (b.shape[1] // f) * f, (b.shape[2] // f) * f
        c.bands = b[:, :H, :W].reshape(4, H // f, f, W // f, f).mean(axis=(2, 4)).round().astype(np.uint8)
        c.crs, c.res = self.crs, self.res * f
        c.transform = rasterio.transform.from_origin(self.x0, self.y0, c.res, c.res)
        c.h, c.w = c.bands.shape[1:]
        c.x0, c.y0 = self.x0, self.y0
        return c

    def sample(self, x, y):
        """Bands at map points (any shape) -> float32 (4, *shape), NaN outside the crop."""
        c, r = self.to_px(x, y)
        coords = np.vstack([np.ravel(r), np.ravel(c)])
        out = np.stack([ndimage.map_coordinates(self.bands[b], coords, output=np.float32, order=1,
                                                mode="constant", cval=np.nan) for b in range(4)])
        return out.reshape((4,) + np.shape(x))


def features(rgbn):
    """rgbn (4, ...) 0..255 -> dict of L (luma), ndvi, chroma, yellow."""
    r, g, b, n = rgbn
    L = 0.299 * r + 0.587 * g + 0.114 * b
    with np.errstate(invalid="ignore", divide="ignore"):
        ndvi = (n - r) / (n + r + 1e-6)
    chroma = np.max(rgbn[:3], axis=0) - np.min(rgbn[:3], axis=0)
    yellow = (r + g) / 2 - b
    return {"L": L, "ndvi": ndvi, "chroma": chroma, "yellow": yellow}


def osm_segments(osm, aero, crs):
    """Drivable OSM ways + runway/taxiway ways as projected LineStrings with class and tags."""
    to_crs = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    segs = []
    for src, key in ((osm, "highway"), (aero, "aeroway")):
        for el in src.get("elements", []):
            t = el.get("tags", {})
            cls = t.get(key)
            if el.get("type") != "way" or cls not in NOMINAL_WIDTH_M or "geometry" not in el:
                continue
            if t.get("area") == "yes" or t.get("tunnel") in ("yes", "building_passage") or t.get("covered") == "yes":
                continue
            if t.get("service") in SKIP_SERVICE or t.get("access") == "private" and cls == "service":
                continue
            pts = [(g["lon"], g["lat"]) for g in el["geometry"]]
            if len(pts) < 2:
                continue
            line = shp_transform(to_crs, LineString(pts))
            if line.length < 8:
                continue
            nominal = NOMINAL_WIDTH_M[cls]
            if t.get("width"):
                try:
                    nominal = float(str(t["width"]).split()[0])
                except ValueError:
                    pass
            elif t.get("lanes") and key == "highway":
                try:
                    nominal = max(nominal, 3.3 * int(t["lanes"]))
                except ValueError:
                    pass
            segs.append({"fid": f"{'w' if key == 'highway' else 'a'}{el['id']}", "osm_id": el["id"], "class": cls,
                         "kind": key, "line": line, "nominal_w": nominal, "oneway": t.get("oneway") == "yes",
                         "lanes": t.get("lanes"), "surface_tag": t.get("surface"), "bridge": t.get("bridge") == "yes",
                         "service": t.get("service")})
    return segs


def osm_areas(osm, aero, crs):
    to_crs = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    areas = []
    for src, kind in ((osm, "parking"), (aero, "apron")):
        for el in src.get("elements", []):
            t = el.get("tags", {})
            if el.get("type") != "way" or "geometry" not in el:
                continue
            if not ((kind == "parking" and t.get("amenity") == "parking") or (kind == "apron" and t.get("aeroway") == "apron")):
                continue
            if t.get("parking") in ("underground", "multi-storey", "rooftop"):
                continue
            pts = [(g["lon"], g["lat"]) for g in el["geometry"]]
            if len(pts) < 4 or pts[0] != pts[-1]:
                continue
            poly = shp_transform(to_crs, Polygon(pts)).buffer(0)
            if poly.area < 50:
                continue
            areas.append({"fid": f"{'p' if kind == 'parking' else 'r'}{el['id']}", "osm_id": el["id"], "kind": kind,
                          "osm_poly": poly, "surface_tag": t.get("surface")})
    return areas


# ---------------------------------------------------------------------------------------------------------- geometry

def resample_line(line, step):
    n = max(2, int(math.ceil(line.length / step)) + 1)
    s = np.linspace(0, line.length, n)
    pts = np.array([line.interpolate(v).coords[0] for v in s])
    return s, pts


def normals(pts):
    """Unit right-hand normals (to the right of travel) of a polyline (N, 2), map coords (x east, y north)."""
    d = np.gradient(pts, axis=0)
    d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-12
    return np.stack([d[:, 1], -d[:, 0]], axis=1), d


def rolling(values, win, fn):
    out = np.full_like(values, np.nan)
    h = win // 2
    for i in range(len(values)):
        w = values[max(0, i - h):i + h + 1]
        w = w[~np.isnan(w)]
        if len(w) >= max(2, win // 4):
            out[i] = fn(w)
    return out


def fill_nan(v):
    v = v.copy()
    ok = ~np.isnan(v)
    if ok.sum() == 0:
        return v
    v[~ok] = np.interp(np.flatnonzero(~ok), np.flatnonzero(ok), v[ok])
    return v


def douglas_peucker(pts, tol):
    keep = np.zeros(len(pts), bool)
    keep[[0, -1]] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        p, q = pts[a], pts[b]
        d = q - p
        L = np.hypot(*d)
        seg = pts[a + 1:b] - p
        dist = np.abs(seg[:, 0] * d[1] - seg[:, 1] * d[0]) / L if L > 1e-9 else np.hypot(seg[:, 0], seg[:, 1])
        k = int(np.argmax(dist))
        if dist[k] > tol:
            keep[a + 1 + k] = True
            stack += [(a, a + 1 + k), (a + 1 + k, b)]
    return np.flatnonzero(keep)


def catmull_rom(ctrl, step=0.5, alpha=0.5):
    """Centripetal Catmull-Rom spline through control points (N, 2), sampled about every `step` meters."""
    P = np.asarray(ctrl, float)
    if len(P) < 3:
        L = np.hypot(*(P[-1] - P[0]))
        t = np.linspace(0, 1, max(2, int(L / step) + 1))[:, None]
        return P[0] + (P[-1] - P[0]) * t
    ext = np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]])
    out = [P[0]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        t0 = 0.0
        t1 = t0 + max(np.hypot(*(p1 - p0)), 1e-6) ** alpha
        t2 = t1 + max(np.hypot(*(p2 - p1)), 1e-6) ** alpha
        t3 = t2 + max(np.hypot(*(p3 - p2)), 1e-6) ** alpha
        n = max(1, int(math.ceil(np.hypot(*(p2 - p1)) / step)))
        for t in np.linspace(t1, t2, n + 1)[1:]:
            a1 = (t1 - t) / (t1 - t0) * p0 + (t - t0) / (t1 - t0) * p1
            a2 = (t2 - t) / (t2 - t1) * p1 + (t - t1) / (t2 - t1) * p2
            a3 = (t3 - t) / (t3 - t2) * p2 + (t - t2) / (t3 - t2) * p3
            b1 = (t2 - t) / (t2 - t0) * a1 + (t - t0) / (t2 - t0) * a2
            b2 = (t3 - t) / (t3 - t1) * a2 + (t - t1) / (t3 - t1) * a3
            out.append((t2 - t) / (t2 - t1) * b1 + (t - t1) / (t2 - t1) * b2)
    return np.array(out)


def arclength(pts):
    return np.concatenate([[0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])


def chaikin(coords, rounds=2):
    pts = np.asarray(coords)[:-1]
    for _ in range(rounds):
        q = 0.75 * pts + 0.25 * np.roll(pts, -1, axis=0)
        r = 0.25 * pts + 0.75 * np.roll(pts, -1, axis=0)
        pts = np.empty((2 * len(q), 2))
        pts[0::2], pts[1::2] = q, r
    return np.vstack([pts, pts[:1]])


# ---------------------------------------------------------------------------------------------------------- roads

def profiles(naip, pts, nrm, half_w):
    """Sample perpendicular profiles: offsets (K,), bands (4, N, K) and features dict of (N, K)."""
    off = np.arange(-half_w, half_w + 1e-9, STEP_M)
    X = pts[:, 0:1] + nrm[:, 0:1] * off[None, :]
    Y = pts[:, 1:2] + nrm[:, 1:2] * off[None, :]
    bands = naip.sample(X, Y)
    return off, bands, features(bands)


def find_edges(off, F, center_k, bands=None):
    """Per station: (left half-width, right half-width, center stats) from the pavement walk; NaN if occluded."""
    N, K = F["L"].shape
    gap = int(round(GAP_M / STEP_M))
    lefts, rights = np.full(N, np.nan), np.full(N, np.nan)
    c0, c1 = center_k - int(1.0 / STEP_M), center_k + int(1.0 / STEP_M) + 1
    Lc = np.nanmedian(F["L"][:, c0:c1], axis=1)
    Cc = np.nanmedian(F["chroma"][:, c0:c1], axis=1)
    Nc = np.nanmedian(F["ndvi"][:, c0:c1], axis=1)
    # smooth the reference along the road so one car or one shadow does not set it
    Lr = fill_nan(rolling(Lc, 15, np.median)) if np.any(~np.isnan(Lc)) else Lc
    Cr = fill_nan(rolling(Cc, 15, np.median)) if np.any(~np.isnan(Cc)) else Cc
    occluded = (Nc > 0.25) | np.isnan(Nc)
    same = ((F["ndvi"] < np.maximum(0.12, Nc[:, None] + 0.08)) & (F["L"] < Lr[:, None] + 45)
            & (F["chroma"] < Cr[:, None] + 25))
    # yellow center paint (a double yellow blurs over ~1 m of samples) never ends the road
    if bands is not None:
        same |= (F["ndvi"] < 0.15) & (F["yellow"] > np.nanmedian(F["yellow"]) + 12) & (bands[1] - bands[2] > 20)
    for i in range(N):
        if occluded[i]:
            continue
        row = same[i]
        for direction, store in ((-1, lefts), (1, rights)):
            k, last, miss = center_k, center_k, 0
            while 0 <= k < K:
                if row[k]:
                    last, miss = k, 0
                else:
                    miss += 1
                    if miss > gap:
                        break
                k += direction
            if 0 < last < K - 1:
                store[i] = abs(off[last]) + STEP_M / 2
    return lefts, rights, {"L": Lr, "chroma": Cr, "ndvi": Nc, "occluded": occluded}


def junction_mask(seg, s_pts, tree, segs, idx):
    """Stations within another road's reach (junction areas) are not measured."""
    mask = np.zeros(len(s_pts), bool)
    near = tree.query(seg["line"].buffer(seg["nominal_w"] + 15))
    for j in near:
        if j == idx:
            continue
        o = segs[j]
        reach = o["nominal_w"] / 2 + seg["nominal_w"] / 2 + 3
        d = np.array([o["line"].distance(Point(p)) for p in s_pts])
        mask |= d < reach
    return mask


def extract_segment(naip, seg, tree, segs, idx):
    s, pts = resample_line(seg["line"], STATION_M)
    nrm, tan = normals(pts)
    half = seg["nominal_w"] * 1.1 + 4
    off, bands, F = profiles(naip, pts, nrm, half)
    center_k = int(np.argmin(np.abs(off)))
    L, R, ref = find_edges(off, F, center_k, bands)
    junc = junction_mask(seg, pts, tree, segs, idx)
    L[junc], R[junc] = np.nan, np.nan
    cap = seg["nominal_w"] * 1.25 + 1.5
    for v in (L, R):
        v[(v < 0.9) | (v > cap)] = np.nan
    valid = ~np.isnan(L) & ~np.isnan(R)
    measured_frac = float(valid.mean())
    res = {"fid": seg["fid"], "osm_id": seg["osm_id"], "class": seg["class"], "kind": seg["kind"],
           "oneway": seg.get("oneway", False), "service": seg.get("service"),
           "nominal_w": seg["nominal_w"], "length_m": round(float(seg["line"].length), 1),
           "measured_frac": round(measured_frac, 3), "junction_frac": round(float(junc.mean()), 3),
           "occluded_frac": round(float(ref["occluded"].mean()), 3)}
    if valid.sum() >= max(5, 0.15 * len(s)):
        Ls = fill_nan(rolling(np.where(valid, L, np.nan), 15, lambda w: np.percentile(w, 70)))
        Rs = fill_nan(rolling(np.where(valid, R, np.nan), 15, lambda w: np.percentile(w, 70)))
        offset = fill_nan(rolling(np.where(valid, (R - L) / 2, np.nan), 25, np.median))
        offset = np.clip(np.nan_to_num(offset, nan=0.0), -3, 3)
        hw = (Ls + Rs) / 2
        if np.isnan(hw).all():
            hw = np.full(len(s), seg["nominal_w"] / 2)
            res["measured"] = False
        else:
            hw = np.nan_to_num(hw, nan=float(np.nanmedian(hw)))
            res["measured"] = True
    else:
        hw = np.full(len(s), seg["nominal_w"] / 2)
        offset = np.zeros(len(s))
        res["measured"] = False
    center = pts + nrm * offset[:, None]
    # spline fit
    for tol in (DP_TOL_M, DP_TOL_FINE_M):
        keep = douglas_peucker(center, tol)
        spline = catmull_rom(center[keep], 0.5)
        dev = np.array([LineString(spline).distance(Point(p)) for p in center[::2]])
        if dev.max() <= 2 * tol or tol == DP_TOL_FINE_M:
            break
    ctrl = center[keep]
    sc = s[keep]
    hwc = np.array([np.median(hw[max(0, k - 5):k + 6]) for k in keep])
    res.update(ctrl=ctrl, hw=hwc, dp_tol_m=tol, fit_rms_m=round(float(np.sqrt((dev ** 2).mean())), 3),
               fit_max_m=round(float(dev.max()), 3), mean_width_m=round(float(2 * np.median(hw)), 2),
               # kept for color and markings: per-station data on the refined center
               _s=s, _center=center, _nrm=nrm, _tan=tan, _hw=hw, _off=off, _offset=offset,
               _bands=bands, _F=F, _valid=valid, _ref=ref, _junc=junc)
    res["color"] = color_ramp(res)
    return res


def outline(res, step=0.5):
    """Left/right edges (densified) from the spline and the control half-widths; returns (center, left, right)."""
    c = catmull_rom(res["ctrl"], step)
    sc = arclength(c)
    s_ctrl = arclength(np.asarray(res["ctrl"]))
    # control points lie on the spline, so map control arclength proportionally onto spline arclength
    s_ctrl = s_ctrl / max(s_ctrl[-1], 1e-9) * sc[-1]
    hw = np.interp(sc, s_ctrl, res["hw"])
    n, _ = normals(c)
    return c, c - n * hw[:, None], c + n * hw[:, None]


def surface_polygon(res, step=0.5):
    c, left, right = outline(res, step)
    p = Polygon(np.vstack([left, right[::-1]])).buffer(0)
    if isinstance(p, MultiPolygon):
        p = max(p.geoms, key=lambda g: g.area)
    return p


# ---------------------------------------------------------------------------------------------------------- color

def color_ramp(res):
    """Median pavement color every COLOR_STEP_M along the segment, outliers dropped; run-length change points."""
    s, off, bands, F = res["_s"], res["_off"], res["_bands"], res["_F"]
    hw, offset = res["_hw"], res["_offset"]
    inner = np.abs(off[None, :] - offset[:, None]) < np.maximum(hw[:, None] - 0.5, 0.6)
    pav = inner & (F["ndvi"] < 0.15) & ~res["_ref"]["occluded"][:, None]
    L = F["L"]
    seg_med = np.nanmedian(L[pav]) if pav.any() else np.nan
    seg_mad = np.nanmedian(np.abs(L[pav] - seg_med)) if pav.any() else np.nan
    if np.isnan(seg_med):
        return {"step_m": COLOR_STEP_M, "runs": [], "surface": "unknown"}
    keep = pav & (L > 0.6 * seg_med) & (L < seg_med + max(25, 3 * seg_mad)) & \
        (F["chroma"] < np.nanmedian(F["chroma"][pav]) + 20) & (F["yellow"] < np.nanmedian(F["yellow"][pav]) + 20)
    nbin = max(1, int(math.ceil(s[-1] / COLOR_STEP_M)))
    cols = []
    for b in range(nbin):
        rows = (s >= b * COLOR_STEP_M) & (s < (b + 1) * COLOR_STEP_M)
        m = keep[rows]
        if m.sum() < 15:
            cols.append(None)
            continue
        rgb = [float(np.median(bands[ch][rows][m])) for ch in range(3)]
        cols.append([int(round(v)) for v in rgb])
    # fill gaps with neighbors, then run-length encode change points (RGB distance >= 6)
    known = [c for c in cols if c]
    if not known:
        return {"step_m": COLOR_STEP_M, "runs": [], "surface": "unknown"}
    last = known[0]
    for i, c in enumerate(cols):
        if c is None:
            cols[i] = last
        else:
            last = c
    # 3-bin running median (15 m) so one dirty patch does not start a new run; new run at RGB distance >= 10
    arr = np.array(cols, float)
    sm = np.array([np.median(arr[max(0, i - 1):i + 2], axis=0) for i in range(len(arr))]).round().astype(int)
    cols = sm.tolist()
    runs = [[0.0, cols[0]]]
    for i, c in enumerate(cols[1:], 1):
        if math.dist(c, runs[-1][1]) >= COLOR_CHANGE:
            runs.append([round(i * COLOR_STEP_M, 1), c])
    med = np.median(np.array(known), axis=0)
    return {"step_m": COLOR_STEP_M, "runs": runs, "median_rgb": [int(v) for v in med], "surface": "unknown",
            "bins": nbin, "measured_bins": sum(1 for c in known)}


def classify_surfaces(results):
    """Surface guess per segment RELATIVE to the box: NAIP brightness differs between image strips (the pilot's
    downtown strip is ~50 % brighter than the airport's), so absolute thresholds fail. Ratios to the median road
    luminance of the box: < 0.8 fresh asphalt, < 1.12 asphalt, < 1.3 faded asphalt, else concrete (if not colorful)."""
    lums = []
    for r in results:
        c = r["color"].get("median_rgb")
        if c:
            lums.append(0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2])
    if not lums:
        return
    ref = float(np.median(lums))
    for r in results:
        c = r["color"].get("median_rgb")
        if not c:
            continue
        q = (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / ref
        chroma = max(c) - min(c)
        r["color"]["surface"] = ("asphalt-fresh" if q < 0.8 else "asphalt" if q < 1.12 else
                                 "asphalt-faded" if q < 1.3 or chroma > 25 else "concrete")
        r["color"]["lum_ratio"] = round(q, 2)


# ---------------------------------------------------------------------------------------------------------- areas

def refine_area(area, imgonly, transform_1m, crs):
    """Refine an OSM lot/apron polygon with image-only pavement classes (1 m)."""
    poly = area["osm_poly"]
    win = poly.buffer(6)
    H, W = imgonly.shape
    region = rasterio.features.rasterize([(mapping(win), 1)], out_shape=(H, W), transform=transform_1m,
                                         dtype="uint8").astype(bool)
    pav = np.isin(imgonly, PAVEMENT_CLASSES) & region
    pav = ndimage.binary_closing(ndimage.binary_opening(pav, np.ones((2, 2))), np.ones((3, 3)))
    inside = rasterio.features.rasterize([(mapping(poly), 1)], out_shape=(H, W), transform=transform_1m,
                                         dtype="uint8").astype(bool)
    lab, n = ndimage.label(pav)
    if n == 0:
        return dict(area, poly=poly, refined=False, reason="no pavement pixels")
    overlap = ndimage.sum(inside, lab, range(1, n + 1))
    keep_ids = [i + 1 for i, v in enumerate(overlap) if v >= 0.2 * max(overlap.max(), 1)]
    m = np.isin(lab, keep_ids).astype("uint8")
    geoms = [shape(g) for g, v in rasterio.features.shapes(m, mask=m.astype(bool), transform=transform_1m) if v == 1]
    if not geoms:
        return dict(area, poly=poly, refined=False, reason="vectorize failed")
    g = unary_union(geoms).simplify(0.5)
    polys = [g] if isinstance(g, Polygon) else list(getattr(g, "geoms", []))
    smooth = []
    for p in polys:
        if p.area < 20:
            continue
        ext = chaikin(np.asarray(p.exterior.coords))
        holes = [chaikin(np.asarray(h.coords)) for h in p.interiors if Polygon(h).area > 15]
        smooth.append(Polygon(ext, holes).buffer(0))
    if not smooth:
        return dict(area, poly=poly, refined=False, reason="all parts tiny")
    refined = unary_union(smooth)
    ratio = refined.area / poly.area
    if not 0.5 <= ratio <= 1.6:
        return dict(area, poly=poly, refined=False, reason=f"area ratio {ratio:.2f}")
    return dict(area, poly=refined, refined=True, area_ratio=round(ratio, 2))


# ---------------------------------------------------------------------------------------------------------- driver

def extract_box(name, datadir, imgonly_path=None, log=print):
    """Run road extraction for one pilot box. Returns dict(segments=[...], areas=[...], crs, naip)."""
    meta = json.load(open(f"{datadir}/{name}.meta.json"))
    osm = json.load(open(f"{datadir}/{name}.osm.json"))
    aero = fetch_aeroways(meta["bbox_wgs84"], f"{datadir}/{name}.aeroway.json")
    naip_full = Naip(f"{datadir}/{name}.tif")
    naip = naip_full.coarser(0.3)            # outlines + line runs at 0.3 m; blobs use naip_full (returned below)
    segs = osm_segments(osm, aero, naip.crs)
    tree = STRtree([s["line"] for s in segs])
    out = []
    t0 = time.time()
    for i, seg in enumerate(segs):
        # only the part inside the crop (with a margin) is measured
        box = Polygon([(naip.x0, naip.y0), (naip.x0 + naip.w * naip.res, naip.y0),
                       (naip.x0 + naip.w * naip.res, naip.y0 - naip.h * naip.res), (naip.x0, naip.y0 - naip.h * naip.res)])
        inner = seg["line"].intersection(box.buffer(-3))
        if inner.is_empty:
            continue
        parts = [inner] if isinstance(inner, LineString) else [g for g in getattr(inner, "geoms", [])
                                                              if isinstance(g, LineString)]
        for k, part in enumerate(parts):
            if part.length < 8:
                continue
            sub = dict(seg, line=part)
            if len(parts) > 1:
                sub["fid"] = f"{seg['fid']}.{k}"
            out.append(extract_segment(naip, sub, tree, segs, i))
    classify_surfaces(out)
    log(f"{name}: {len(out)} segments in {time.time() - t0:.0f} s")
    areas = []
    if imgonly_path and os.path.exists(imgonly_path):
        imgonly = np.load(imgonly_path)
        tr1 = rasterio.transform.from_origin(math.ceil(naip.x0), math.floor(naip.y0), 1.0, 1.0)
        for a in osm_areas(osm, aero, naip.crs):
            areas.append(refine_area(a, imgonly, tr1, naip.crs))
    return {"name": name, "segments": out, "areas": areas, "crs": naip.crs.to_string(), "naip": naip_full, "meta": meta}


def public_segment(res):
    """JSON-safe summary of one segment (no per-station arrays)."""
    keys = ("fid", "osm_id", "class", "kind", "nominal_w", "length_m", "measured", "measured_frac", "junction_frac",
            "occluded_frac", "dp_tol_m", "fit_rms_m", "fit_max_m", "mean_width_m", "color")
    d = {k: res[k] for k in keys if k in res}
    d["ctrl"] = [[round(float(x), 2), round(float(y), 2)] for x, y in res["ctrl"]]
    d["hw"] = [round(float(v), 2) for v in res["hw"]]
    return d
