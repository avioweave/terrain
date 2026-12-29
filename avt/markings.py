"""Painted markings on pavement: parametric line runs along fitted roads, and symbol instances matched to the
shared shape catalog (avioweave-decals).

Resolution honesty: NAIP here is 0.3 m. A 4-6 in (10-15 cm) line covers a third to half of a pixel; it still shows
because white or yellow paint is much brighter than asphalt, but its width cannot be measured, and a double yellow
line (two 4 in lines, a 4 in gap) is one or two pixels wide: we report it from the paint profile width and flag the
call as low confidence. Symbols of about 1.5 m (ISA symbol, bike symbol) are about 5 px: only their blue square, or
their outline as a blob, can be seen.

Catalog matching: each leftover paint blob is matched against catalog items (rotation, scale, soft IoU of blurred
masks, see avioweave_decals.match). Above threshold and margin -> a reference {catalog_id, position, bearing, scale,
color, confidence}. Otherwise the blob is described (rotation-normalized 24 x 24 grid) and kept as an unmatched
candidate; candidates from all boxes are clustered and clusters with several members are written to a review list
as proposed new catalog entries. Nothing is ever added to the catalog automatically.
"""
import math
import zlib

import numpy as np
import rasterio.features
from scipy import ndimage
from shapely import STRtree
from shapely.geometry import LineString, Point, mapping
from shapely.ops import unary_union

from .roads import catmull_rom, douglas_peucker, features, fill_nan, rolling, surface_polygon

SYMBOL_CANDIDATES = ["arrow-through", "arrow-left", "arrow-right", "arrow-through-left", "arrow-through-right",
                     "arrow-uturn-left", "word-stop", "word-only", "word-block"]
# Yield triangles (2 x 3 px) and the bicycle symbol (3 x 6 px) are below what 0.3 m imagery can identify.
PERIOD_DASH_M = 40 * 0.3048          # MUTCD 3A.06 broken line: 10 ft on / 30 ft off
STATION_STEP = 1.0                    # profiles are 1 m apart (avt.roads.STATION_M)


def stable_id(*parts):
    return int(zlib.crc32(":".join(str(p) for p in parts).encode()) & 0x7FFFFFFF)


def angle_diff(a, b, period=180):
    d = abs((a - b) % period)
    return min(d, period - d)


# ---------------------------------------------------------------------------------------------------- line runs

def _runs_of(mask):
    """[(start, end)] index ranges where a boolean array is True."""
    m = np.concatenate([[False], mask, [False]]).astype(int)
    d = np.diff(m)
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def line_runs(res):
    """Detect longitudinal lines in one road segment from its 1 m perpendicular profiles."""
    if res["class"] == "runway":
        return []                           # runway markings come from FAA data in the sim
    if not res.get("measured") and res["kind"] != "aeroway":
        return []
    F, off, offset, hw = res["_F"], res["_off"], res["_offset"], res["_hw"]
    ref = res["_ref"]
    # taxiway lines run straight through junctions and across the apron, so aeroways keep junction stations
    usable = ~ref["occluded"] & (~res["_junc"] if res["kind"] == "highway" else True)
    if usable.sum() < 15:
        return []
    rel = off[None, :] - offset[:, None]
    # stay off the curb: the measured edge is where pavement stops, and a bright curb or sidewalk starts right there
    inside = np.abs(rel) < hw[:, None] - 0.1
    c = len(off) // 2
    Lc = fill_nan(rolling(np.nanmedian(F["L"][:, c - 6:c + 7], axis=1), 15, np.median))
    Yc = fill_nan(rolling(np.nanmedian(F["yellow"][:, c - 6:c + 7], axis=1), 15, np.median))
    dL = F["L"] - Lc[:, None]
    dY = F["yellow"] - Yc[:, None]
    # one paint mask for peak finding; the color is decided per detected line from the median yellowness of its
    # hits (faded yellow paint mixed into a 0.3 m pixel is only ~5-10 units yellower than the asphalt beside it)
    # white: brighter and not colorful; yellow: yellower than the road AND green above blue (red cars fail that)
    gb = res["_bands"][1] - res["_bands"][2]
    paint = inside & (F["ndvi"] < 0.15) & (((dL > 25) & (F["chroma"] < ref["chroma"][:, None] + 40)) |
                                          ((dY > 12) & (gb > 20)))
    runs = []
    step = off[1] - off[0]
    bins = np.arange(-hw.max() - 0.6, hw.max() + 0.6, step)
    taxiway = res["class"] in ("taxiway", "taxilane")
    for _ in (0,):
        hist = np.zeros(len(bins))
        for i in np.flatnonzero(usable):
            k = np.flatnonzero(paint[i])
            if len(k):
                idx = np.clip(np.searchsorted(bins, rel[i, k]), 0, len(bins) - 1)
                hist[np.unique(idx)] += 1
        pres = ndimage.uniform_filter1d(hist, 3) * 3 / usable.sum()     # fraction of stations with paint in +-1 bin
        peaks = [k for k in range(1, len(bins) - 1) if pres[k] >= 0.15 and pres[k] == pres[max(0, k - 5):k + 6].max()]
        chosen = []
        for k in sorted(peaks, key=lambda k: -pres[k]):
            if all(abs(bins[k] - bins[j]) > 0.9 for j in chosen):
                chosen.append(k)
        for k in chosen:
            o = float(bins[k])
            half = pres[k] / 2
            fw = k
            while fw + 1 < len(pres) and pres[fw + 1] >= half:
                fw += 1
            bw = k
            while bw - 1 >= 0 and pres[bw - 1] >= half:
                bw -= 1
            fwhm = (fw - bw + 1) * step
            near = paint & (np.abs(rel - o) <= 0.4)      # the fitted center still wanders by a few tenths
            hit = near.any(axis=1) & usable
            ymed = float(np.median(dY[near & usable[:, None]])) if (near & usable[:, None]).any() else 0.0
            color = "mutcd_yellow" if (taxiway or ymed >= 5) else "mutcd_white"
            fill = hit[usable].mean()
            on = [b - a for a, b in _runs_of(hit)]
            on_med = float(np.median(on)) if on else 0.0
            # paint width per station: the contiguous paint run through the sample nearest the line
            widths = []
            for i in np.flatnonzero(hit):
                kk = int(np.argmin(np.abs(rel[i] - o)))
                if not paint[i, kk]:
                    cand = np.flatnonzero(near[i])
                    if not len(cand):
                        continue
                    kk = int(cand[0])
                a = b = kk
                while a - 1 >= 0 and paint[i, a - 1]:
                    a -= 1
                while b + 1 < paint.shape[1] and paint[i, b + 1]:
                    b += 1
                widths.append((b - a + 1) * step)
            wmed = float(np.median(widths)) if widths else 0.0
            dbg = {"o": round(o, 2), "pres": round(float(pres[k]), 3), "fwhm": round(fwhm, 2), "fill": round(float(fill), 3),
                   "on_med": on_med, "ymed": round(ymed, 1), "width": round(wmed, 2)}
            res.setdefault("_line_debug", []).append(dbg)
            if wmed > 0.9 or fwhm > 3.0:
                dbg["reject"] = "wide"
                continue                    # wider than paint: parked cars, a curb, a patch
            # broken lines repeat every 40 ft (12.2 m); cars and patches do not
            per = int(round(PERIOD_DASH_M / STATION_STEP))
            hu = hit[usable] if usable.any() else hit
            rep = float((hu[:-per] & hu[per:]).sum()) / max(1.0, float(hu[:-per].sum())) if len(hu) > per else 0.0
            dbg["rep"] = round(rep, 2)
            if fill >= 0.5 or (fill >= 0.3 and on_med >= 6):
                pattern = None              # solid (partly hidden by cars or shadow)
            elif fill >= 0.12 and 1.8 <= on_med <= 5.0 and rep >= 0.35:
                pattern = [10 * 0.3048, 30 * 0.3048]
            elif fill >= 0.12 and on_med < 1.8 and rep >= 0.2:
                pattern = [3 * 0.3048, 9 * 0.3048]
            else:
                dbg["reject"] = "pattern"
                continue
            # extents: smooth presence, break at gaps longer than 15 m
            span = 13 if pattern else 5
            pres_s = ndimage.maximum_filter1d(hit.astype(np.uint8), span) > 0
            pres_s &= usable | ndimage.maximum_filter1d(hit.astype(np.uint8), 31).astype(bool)
            pieces = [(a, b) for a, b in _runs_of(pres_s) if (b - a) >= (20 if pattern else 10)]
            near_edge = abs(o) > np.median(hw) - 1.0
            near_center = abs(o) < 1.5
            if color == "mutcd_yellow" and not taxiway and not near_center:
                if res.get("oneway") and o < 0 and near_edge:
                    style, color_out = "edge-solid-yellow", color      # left edge of a one-way roadway
                else:
                    dbg["reject"] = "yellow-off-center"
                    continue                # yellow away from the center of a two-way road: curb paint or soil
            elif color == "mutcd_yellow":
                if taxiway:
                    style, color_out = "taxiway-centerline" if near_center else "taxiway-edge", "faa_yellow"
                elif pattern:
                    style, color_out = "center-dashed-yellow", color
                elif wmed >= 0.55:
                    style, color_out = "center-double-yellow", color
                else:
                    style, color_out = "center-solid-yellow", color
            else:
                color_out = color
                if pattern and pattern[0] < 2:
                    style = "lane-dotted-white"
                elif pattern:
                    style = "lane-dashed-white"
                elif near_edge:
                    style = "edge-solid-white"
                else:
                    style = "lane-solid-white"
            for pi, (a, b) in enumerate(pieces):
                pts = res["_center"][a:b] + res["_nrm"][a:b] * o
                keep = douglas_peucker(pts, 0.15)
                geom = catmull_rom(pts[keep], 1.0)
                phase = 0.0
                if pattern:
                    starts = [aa for aa, bb in _runs_of(hit[a:b])]
                    if starts:
                        per = sum(pattern)
                        phase = float(np.median([(st * 1.0) % per for st in starts]))
                conf = min(1.0, 0.4 + float(pres[k])) * (0.6 if style == "center-double-yellow" else 1.0)
                runs.append({"fid": stable_id(res["fid"], style, round(o, 1), pi), "segment": res["fid"],
                             "style": style, "color": color_out, "offset_m": round(o, 2),
                             "s0": float(res["_s"][a]), "s1": float(res["_s"][b - 1]), "pattern": pattern,
                             "phase_m": round(phase, 2), "presence": round(float(pres[k]), 3),
                             "fill": round(float(fill), 3), "fwhm_m": round(fwhm, 2), "paint_width_m": round(wmed, 2),
                             "confidence": round(conf, 2),
                             "yellowness": round(ymed, 1),
                             "points": [[round(float(x), 2), round(float(y), 2)] for x, y in geom]})
    return runs


# ---------------------------------------------------------------------------------------------------- 2-D paint

def _block_median_grid(a, mask, block, strip_blocks=16):
    """Median of `a` over `mask` in block x block cells -> (ceil(H/block), ceil(W/block)) float32; empty cells take
    the nearest filled cell. Works a strip of cells at a time, so memory stays small for big rasters."""
    import warnings
    H, W = a.shape
    hb, wb = math.ceil(H / block), math.ceil(W / block)
    med = np.full((hb, wb), np.nan, np.float32)
    for i0 in range(0, hb, strip_blocks):
        i1 = min(hb, i0 + strip_blocks)
        r0, r1 = i0 * block, min(H, i1 * block)
        pad = np.full(((i1 - i0) * block, wb * block), np.nan, np.float32)
        pad[:r1 - r0, :W] = np.where(mask[r0:r1], a[r0:r1], np.nan)
        cells = pad.reshape(i1 - i0, block, wb, block).transpose(0, 2, 1, 3).reshape(i1 - i0, wb, -1)
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med[i0:i1] = np.nanmedian(cells, axis=2)
    nan = np.isnan(med)
    if nan.all():
        return np.zeros((hb, wb), np.float32)
    if nan.any():
        idx = ndimage.distance_transform_edt(nan, return_distances=False, return_indices=True)
        med = med[tuple(idx)]
    return med


def _block_median(a, mask, block):
    """Full-size raster of the block medians (see _block_median_grid)."""
    H, W = a.shape
    med = _block_median_grid(a, mask, block)
    return np.repeat(np.repeat(med, block, 0), block, 1)[:H, :W]


def _subtract_block_median(a, mask, block):
    """a -= its block median, in place, one block row at a time (no full-size temporary)."""
    H, W = a.shape
    med = _block_median_grid(a, mask, block)
    for i in range(med.shape[0]):
        r0, r1 = i * block, min(H, (i + 1) * block)
        a[r0:r1] -= np.repeat(med[i], block)[:W][None, :]


BG_BLOCK_M = 3.0          # pavement background = median of 3 m blocks (10 px at 0.3 m)


def paint_raster(naip, polys, rows=2048):
    """Paint masks (white, yellow, blue) on the union of paved polygons, at the imagery's resolution.

    Works in row bands so a 2 km box at 0.15 m (13,000 px square) fits in a few GB: only luma and yellowness are kept
    as full float32 rasters (for the block-median background)."""
    pav = rasterio.features.rasterize([(mapping(p), 1) for p in polys if not p.is_empty],
                                      out_shape=(naip.h, naip.w), transform=naip.transform, dtype="uint8").astype(bool)
    H, W = naip.h, naip.w
    L = np.empty((H, W), np.float32)
    Y = np.empty((H, W), np.float32)
    lowveg = np.empty((H, W), bool)       # ndvi < 0.15
    lowveg2 = np.empty((H, W), bool)      # ndvi < 0.10
    gray = np.empty((H, W), bool)         # chroma < 60
    gmb = np.empty((H, W), bool)          # green - blue > 20 (yellow paint, not red cars)
    blue_c = np.empty((H, W), bool)       # blue - (r + g) / 2 > 25
    for y0 in range(0, H, rows):
        sl = slice(y0, min(H, y0 + rows))
        F = features(naip.bands[:, sl].astype(np.float32))
        L[sl], Y[sl] = F["L"], F["yellow"]
        lowveg[sl], lowveg2[sl] = F["ndvi"] < 0.15, F["ndvi"] < 0.1
        gray[sl] = F["chroma"] < 60
        r, g, b = (naip.bands[k, sl].astype(np.float32) for k in range(3))
        gmb[sl] = g - b > 20
        blue_c[sl] = b - (r + g) / 2 > 25
        del F, r, g, b
    base = pav & lowveg
    block = max(4, int(round(BG_BLOCK_M / naip.res)))
    _subtract_block_median(L, base, block)    # L becomes dL, Y becomes dY, in place
    _subtract_block_median(Y, base, block)
    del base
    paint = pav & lowveg & (((L > 28) & gray) | ((Y > 12) & gmb))
    blue = pav & blue_c & lowveg2
    del L, gray, gmb, blue_c, lowveg2
    return {"pav": pav, "paint": paint & ~blue, "blue": blue, "dY": Y}


def blob_props(lab_slice, sl, res_m, x0, y0):
    ys, xs = np.nonzero(lab_slice)
    ys = ys + sl[0].start
    xs = xs + sl[1].start
    e = x0 + (xs + 0.5) * res_m
    n = y0 - (ys + 0.5) * res_m
    ce, cn = float(e.mean()), float(n.mean())
    if len(xs) >= 3:
        cov = np.cov(np.vstack([e - ce, n - cn]))
        w, v = np.linalg.eigh(cov)
        major = v[:, 1]
        bearing = math.degrees(math.atan2(major[0], major[1])) % 180
        u = (e - ce) * major[0] + (n - cn) * major[1]
        t = -(e - ce) * major[1] + (n - cn) * major[0]
        length = float(u.max() - u.min()) + res_m
        width = float(t.max() - t.min()) + res_m
    else:
        bearing, length, width = 0.0, res_m * len(xs), res_m
    area = len(xs) * res_m ** 2
    return {"x": ce, "y": cn, "bearing": bearing, "length": length, "width": width, "area": area,
            "elong": length / max(width, res_m), "fill": area / max(length * width, 1e-6), "n": len(xs)}


def split_comb(p, res_m):
    """A row of parking stall lines joined by a painted row line forms one comb-shaped blob. Rotate it so the long
    axis is horizontal, drop the rows that are mostly paint (the row line), rotate the remaining teeth back and return
    them as stall-line blobs {x, y, bearing, length, width}."""
    m = p["mask"].astype(np.uint8)
    h, w = m.shape
    pad = int(max(h, w) * 0.5) + 2
    big = np.pad(m, pad)
    ang = p["bearing"] - 90                   # brings the long (row) axis to horizontal (checked in tests)
    rot = ndimage.rotate(big, ang, order=0, reshape=False)
    rows = rot.sum(axis=1)
    span = (rot.sum(axis=0) > 0).sum()
    line_rows = rows > 0.25 * max(span, 1)
    k = max(3, int(round(0.9 / res_m)))                             # 3 px at 0.3 m
    line_rows = ndimage.binary_dilation(line_rows, np.ones(k))      # a slanted thin line spreads over 2-3 rows
    rot[line_rows] = 0
    rot = ndimage.binary_closing(rot, np.ones((k, 1))).astype(np.uint8)
    lab, n = ndimage.label(rot, structure=np.ones((3, 3)))
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab)):
        ys, xs = np.nonzero(lab[sl] == i + 1)
        if len(ys) * res_m ** 2 < 0.36:                             # 4 px at 0.3 m
            continue
        length = (ys.max() - ys.min() + 1) * res_m
        width = (xs.max() - xs.min() + 1) * res_m
        if not (3.5 <= length <= 7.5 and width <= 0.9):
            continue
        back = ndimage.rotate((lab == i + 1).astype(np.uint8), -ang, order=0, reshape=False)
        yy, xx = np.nonzero(back)
        if not len(yy):
            continue
        ce = p["mask_x0"] + (xx.mean() - pad + 0.5) * res_m
        cn = p["mask_y0"] - (yy.mean() - pad + 0.5) * res_m
        out.append({"x": float(ce), "y": float(cn), "bearing": (p["bearing"] + 90) % 180, "length": length,
                    "width": width, "segment": p.get("segment")})
    return out


def stripes(mask, res_m, road_bearing):
    """Parallel bars inside one blob, counted across the road: continental and ladder crosswalks (bars joined by the
    two transverse lines of a ladder, or touching at 0.3 m) come out of the paint mask as one comb-shaped blob.
    Returns (number of bars, median bar spacing m, extent across m, extent along m)."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 10:
        return 0, 0.0, 0.0, 0.0
    e, n = xs * res_m, -ys * res_m
    th = math.radians(road_bearing)
    across = e * math.cos(th) - n * math.sin(th)
    along = e * math.sin(th) + n * math.cos(th)
    across -= across.min()
    nb = int(across.max() / res_m) + 1
    hist = np.bincount(np.minimum((across / res_m).astype(int), nb - 1), minlength=nb).astype(float)
    hist = ndimage.uniform_filter1d(hist, 2)
    on = hist > 0.5 * np.percentile(hist[hist > 0], 90)
    runs = _runs_of(on)
    centers = [(a + b) / 2 * res_m for a, b in runs if (b - a) * res_m >= 0.15]
    if len(centers) < 3:
        return len(centers), 0.0, float(across.max()), float(along.max() - along.min())
    gaps = np.diff(centers)
    return len(centers), float(np.median(gaps)), float(across.max()), float(along.max() - along.min())


LADDER_MIN_REL_LUMA = 1.2    # crosswalk blob luma / median pavement luma of the box


def _pavement_luma(naip, pav, step=7):
    """Median luma of the paved pixels of the box (every `step`-th row and column)."""
    b = naip.bands[:3, ::step, ::step].astype(np.float32)
    L = 0.299 * b[0] + 0.587 * b[1] + 0.114 * b[2]
    m = pav[::step, ::step]
    return float(np.median(L[m])) if m.any() else float(np.median(L))


def _blob_luma(naip, mask, sl):
    b = naip.bands[:3, sl[0], sl[1]].astype(np.float32)
    L = 0.299 * b[0] + 0.587 * b[1] + 0.114 * b[2]
    return float(np.median(L[mask]))


BLUE_MIN_REL_LUMA = 0.6   # blue paint luma / surrounding pavement luma (shadows and dark blue cars are below)


def _relative_luma(naip, pav, p, ring_m=3.0):
    """Median luma of a blob divided by the median luma of the pavement within ring_m around it."""
    r0 = int(round((naip.y0 - p["mask_y0"]) / naip.res))
    c0 = int(round((p["mask_x0"] - naip.x0) / naip.res))
    h, w = p["mask"].shape
    g = int(ring_m / naip.res)
    R0, C0 = max(0, r0 - g), max(0, c0 - g)
    R1, C1 = min(naip.h, r0 + h + g), min(naip.w, c0 + w + g)
    bands = naip.bands[:3, R0:R1, C0:C1].astype(np.float32)
    L = 0.299 * bands[0] + 0.587 * bands[1] + 0.114 * bands[2]
    blob = np.zeros(L.shape, bool)
    blob[r0 - R0:r0 - R0 + h, c0 - C0:c0 - C0 + w] = p["mask"]
    ring = pav[R0:R1, C0:C1] & ~ndimage.binary_dilation(blob, iterations=2)
    if blob.sum() == 0 or ring.sum() < 20:
        return 1.0
    return float(np.median(L[blob]) / max(np.median(L[ring]), 1.0))


LOTLIKE_SERVICE = {"parking_aisle", "drive-through"}
# road importance: a blob lying along a road of the same or higher rank is that road's line, not a cross marking
NOMINAL_RANK = {"motorway": 6, "trunk": 5, "primary": 4, "secondary": 3, "tertiary": 2, "motorway_link": 3,
                "trunk_link": 3, "primary_link": 3, "secondary_link": 2, "tertiary_link": 2, "unclassified": 1,
                "residential": 1, "living_street": 1, "service": 0, "taxiway": 2, "taxilane": 1, "runway": 3}


def detect_blobs(naip, results, areas, cat, matcher, runs=(), log=print):
    """Paint blobs -> rule-based instances (stop bars, crosswalks, stall lines, hold lines) + catalog matches +
    unmatched candidates."""
    road_polys = {r["fid"]: surface_polygon(r).buffer(0.5) for r in results}
    runway = unary_union([p for r in results if r["class"] == "runway" for p in [road_polys[r["fid"]]]]) \
        if any(r["class"] == "runway" for r in results) else None
    area_polys = [a["poly"] for a in areas]
    pm = paint_raster(naip, list(road_polys.values()) + area_polys)
    any_paint = pm["paint"] | pm["blue"]
    lab, n = ndimage.label(any_paint, structure=np.ones((3, 3)))
    slices = ndimage.find_objects(lab)
    centers = [r for r in results]
    tree = STRtree([LineString(r["_center"]) for r in centers])
    lot_tree = STRtree(area_polys) if area_polys else None
    run_lines = [LineString(r["points"]) for r in runs if len(r["points"]) >= 2]
    run_tree = STRtree(run_lines) if run_lines else None
    stats = {"blobs": n, "noise": 0, "runway": 0, "vehicle_like": 0, "aircraft_like": 0, "longitudinal": 0,
             "too_big": 0, "taxiway_unmatched": 0}
    bars, symbols, stalls, ladders = [], [], [], []
    pav_L = _pavement_luma(naip, pm["pav"])
    res_m = naip.res
    # widest blob still taken for a lane-line dash (4-6 in paint). At 0.3 m blur makes dashes look 0.3-0.6 m wide;
    # at 6 in or better they measure under 0.35 m, and continental crosswalk bars (12-24 in) must not be dropped
    dash_w = 0.7 if res_m >= 0.25 else 0.35
    for i, sl in enumerate(slices):
        if sl is None:
            continue
        sub = lab[sl] == i + 1
        p = blob_props(sub, sl, res_m, naip.x0, naip.y0)
        if p["area"] < 0.25:
            stats["noise"] += 1
            continue
        pt = Point(p["x"], p["y"])
        if runway is not None and runway.contains(pt):
            stats["runway"] += 1
            continue
        if p["area"] > 40 or p["length"] > 30:
            stats["too_big"] += 1
            continue
        if p["fill"] >= 0.6 and p["elong"] < 3.5 and p["area"] >= 3:
            stats["vehicle_like"] += 1
            continue
        nblue = int(pm["blue"][sl][sub].sum())
        in_apron = any(a["kind"] == "apron" and a["poly"].contains(pt) for a in areas)
        if in_apron and p["area"] > 5 and p["fill"] > 0.35:
            stats["aircraft_like"] += 1         # parked airplanes are bright, solid and large
            continue
        if nblue > 0.5 * p["n"]:
            p["color"] = "mutcd_blue"
        else:
            p["color"] = "mutcd_yellow" if float(np.median(pm["dY"][sl][sub])) >= 5 else "mutcd_white"
        # context: nearest road (bearing hint) and whether it sits in a lot / apron
        j = tree.nearest(pt)
        r = centers[j]
        r_near = r
        # where road outlines overlap (junctions, driveways crossing an arterial) the paint belongs to the most
        # important road that covers it, not to whichever centerline is nearest: otherwise the arterial's lane
        # dashes look transverse to a crossing driveway and become "stop bars"
        cover = [centers[q] for q in tree.query(pt.buffer(1.0)) if road_polys[centers[q]["fid"]].contains(pt)]
        if cover:
            top = max(NOMINAL_RANK.get(o["class"], 0) for o in cover)
            if NOMINAL_RANK.get(r["class"], 0) < top or not any(o is r for o in cover):
                best = [o for o in cover if NOMINAL_RANK.get(o["class"], 0) == top]
                r = min(best, key=lambda o: float(np.min(np.hypot(*(o["_center"] - [p["x"], p["y"]]).T))))
        d = np.hypot(*(r["_center"] - [p["x"], p["y"]]).T)
        k = int(np.argmin(d))
        tan = r["_tan"][k]
        p["road_bearing"] = math.degrees(math.atan2(tan[0], tan[1])) % 360
        p["segment"] = r["fid"]
        p["on_road"] = road_polys[r["fid"]].contains(pt)
        p["road_class"] = r["class"]
        p["near_end"] = bool(r["_s"][k] < 35 or r["_s"][-1] - r["_s"][k] < 35)   # stop lines sit at intersections
        p["near_end_60"] = bool(r["_s"][k] < 60 or r["_s"][-1] - r["_s"][k] < 60)  # lane-use arrows: approaches
        hwk = float(r["_hw"][k]) if "_hw" in r else 5.0
        p["clear_of_edge"] = bool(float(d[k]) < hwk - 0.8)    # not on the curb / gutter line
        p["in_area"] = None
        if lot_tree is not None:
            for q in lot_tree.query(pt):
                if area_polys[q].contains(pt):
                    p["in_area"] = areas[q]["kind"]
                    break
        # parking aisles and drive-throughs mapped as service roads behave like lots (stall lines, not stop bars)
        p["lotlike"] = p["in_area"] == "parking" or r.get("service") in LOTLIKE_SERVICE
        p["mask"] = sub
        p["mask_x0"] = naip.x0 + sl[1].start * res_m
        p["mask_y0"] = naip.y0 - sl[0].start * res_m
        rel = angle_diff(p["bearing"], p["road_bearing"])
        if (p["on_road"] and r["kind"] == "highway" and not p["lotlike"] and p["fill"] < 0.55 and p["area"] >= 2.0
                and min(p["length"], p["width"]) >= 1.5 and p["color"] == "mutcd_white"):
            k_bars, gap, span, depth = stripes(sub, res_m, p["road_bearing"])
            # real crosswalk paint is much brighter than the box's typical pavement; sunlit asphalt between branch
            # or power-line shadows only looks bright next to the shadows
            if (k_bars >= 4 and 0.8 <= gap <= 2.2 and 1.5 <= depth <= 7.0
                    and _blob_luma(naip, sub, sl) >= LADDER_MIN_REL_LUMA * pav_L):
                ladders.append(dict(p, bars=k_bars, span=span, depth=depth))
                continue
        if run_tree is not None and rel < 25 and any(run_lines[q].distance(pt) < 0.6 for q in run_tree.query(pt.buffer(0.6))):
            stats["longitudinal"] += 1          # a dash or a piece of an already detected line run
            continue
        if p["elong"] > 4 and p["width"] < dash_w and p["on_road"] and rel < 15 and not p["in_area"]:
            stats["longitudinal"] += 1          # lane-line pieces: handled as line runs
            continue
        if p["in_area"] == "parking" and p["length"] > 7.5 and p["fill"] < 0.35:
            teeth = split_comb(p, res_m)
            if len(teeth) >= 2:
                stalls += teeth
                stats["combs"] = stats.get("combs", 0) + 1
                continue
        if p["elong"] > 3.5 and p["width"] <= 1.0:
            if p["lotlike"] and 3.5 <= p["length"] <= 7.5:
                stalls.append(p)
                continue
            if p["lotlike"]:
                stats["lot_or_other_road"] = stats.get("lot_or_other_road", 0) + 1
                continue
            if r_near is not r and 1.5 <= p["length"] <= 4.2 and r_near["kind"] == "highway":
                # a crosswalk bar at the mouth of a side street: parallel to the side street's traffic, inside the
                # main road's outline too. Group it with the side street's bearing.
                dn = np.hypot(*(r_near["_center"] - [p["x"], p["y"]]).T)
                tn = r_near["_tan"][int(np.argmin(dn))]
                nb = math.degrees(math.atan2(tn[0], tn[1])) % 360
                if angle_diff(p["bearing"], nb) < 20:
                    bars.append(dict(p, road_bearing=nb, segment=r_near["fid"]))
                    continue
            if p["on_road"] and 70 <= rel <= 110 and p["length"] >= 2.2:
                bars.append(p)
                continue
            if p["on_road"] and rel < 20 and 1.5 <= p["length"] <= 4.2 and r["kind"] == "highway":
                bars.append(p)          # continental crosswalk bar (parallel to traffic)
                continue
        if 0.3 <= p["area"] <= 14:
            symbols.append(p)
        else:
            stats["noise"] += 1
    instances, candidates = [], []
    item = cat["_by_id"]

    def add(cid, p, bearing, conf, source="rule", **kw):
        it = item[cid]
        inst = {"fid": stable_id(cid, round(p["x"]), round(p["y"])), "catalog_id": cid, "x": round(p["x"], 2),
                "y": round(p["y"], 2), "bearing": round(bearing % 360, 1), "scale": kw.pop("scale", 1.0),
                "color": kw.pop("color", it["default_color"]), "confidence": round(conf, 2), "source": source,
                "segment": p.get("segment"), "size_m": it["size_m"]}
        inst.update(kw)
        instances.append(inst)

    # crosswalks: 3+ bars parallel to the road, side by side ACROSS the road with 0.8-2.2 m between centers
    # (continental bars 12-24 in wide with 12-60 in gaps), all at about the same place along the road. Dashes of
    # neighboring lanes are 3+ m apart and are not grouped.
    used = set()
    for a_i, a in enumerate(bars):
        if a_i in used or angle_diff(a["bearing"], a["road_bearing"]) >= 20:
            continue
        th = math.radians(a["road_bearing"])
        along = lambda b: (b["x"] - a["x"]) * math.sin(th) + (b["y"] - a["y"]) * math.cos(th)
        across = lambda b: (b["x"] - a["x"]) * math.cos(th) - (b["y"] - a["y"]) * math.sin(th)
        near = [b_i for b_i, b in enumerate(bars) if b_i not in used and angle_diff(b["bearing"], a["bearing"]) < 15
                and abs(along(b)) < 1.2 and abs(across(b)) < 25 and abs(b["length"] - a["length"]) < 1.2]
        near.sort(key=lambda b_i: across(bars[b_i]))
        # keep the run of evenly spaced bars that contains `a`
        best = [a_i]
        k = near.index(a_i)
        lo = hi = k
        while lo - 1 >= 0 and 0.8 <= across(bars[near[lo]]) - across(bars[near[lo - 1]]) <= 2.2:
            lo -= 1
        while hi + 1 < len(near) and 0.8 <= across(bars[near[hi + 1]]) - across(bars[near[hi]]) <= 2.2:
            hi += 1
        grp = near[lo:hi + 1]
        if len(grp) >= 3:
            used.update(grp)
            xs = [bars[g]["x"] for g in grp]
            ys = [bars[g]["y"] for g in grp]
            spread = across(bars[grp[-1]]) - across(bars[grp[0]])
            c = {"x": float(np.mean(xs)), "y": float(np.mean(ys)), "segment": a["segment"]}
            add("crosswalk-continental", c, a["road_bearing"], min(1.0, 0.5 + 0.1 * len(grp)),
                stretch_x=round(max(1.0, (spread + 0.61) / 3.048), 2), stretch_y=round(a["length"] / 3.048, 2),
                bars=len(grp))
    for c in ladders:                   # bars already joined in one blob (ladder style, or merged by blur)
        add("crosswalk-continental", c, c["road_bearing"], min(1.0, 0.5 + 0.1 * c["bars"]),
            stretch_x=round(max(1.0, c["span"] / 3.048), 2), stretch_y=round(min(c["depth"], 4.0) / 3.048, 2),
            bars=c["bars"])
    stats["ladder_crosswalks"] = len(ladders)
    # transverse bars: pairs 1.8-4 m apart = standard crosswalk; yellow on taxiway = hold line; else stop bar
    trans = [(i, b) for i, b in enumerate(bars) if i not in used and 70 <= angle_diff(b["bearing"], b["road_bearing"]) <= 110]
    for ti, (i, b) in enumerate(trans):
        if i in used:
            continue
        mate = None
        for j, c in trans:
            if j != i and j not in used and angle_diff(b["bearing"], c["bearing"]) < 10:
                d = math.hypot(b["x"] - c["x"], b["y"] - c["y"])
                if 1.8 <= d <= 4.5 and abs(b["length"] - c["length"]) < 3:
                    mate = (j, c)
                    break
        if b["road_class"] in ("taxiway", "taxilane"):
            if b["length"] < 4:
                continue
            used.add(i)
            add("hold-short-pattern-a", b, b["road_bearing"], 0.6, stretch_x=round(b["length"] / 7.62, 2),
                color="faa_yellow")
        elif mate:
            used.update({i, mate[0]})
            c2 = {"x": (b["x"] + mate[1]["x"]) / 2, "y": (b["y"] + mate[1]["y"]) / 2, "segment": b["segment"]}
            add("crosswalk-standard", c2, b["road_bearing"], 0.65, stretch_x=round(max(b["length"], mate[1]["length"]) / 3.658, 2))
        elif (b["color"] == "mutcd_white" and b["near_end"] and 0.3 <= b["width"] <= 0.9 and b["length"] >= 2.7
              and b["fill"] >= 0.5 and b["clear_of_edge"]):
            used.add(i)
            add("stop-bar", b, b["road_bearing"], 0.6, stretch_x=round(b["length"] / 3.658, 2),
                stretch_y=round(min(1.0, max(0.5, b["width"] / 0.61)), 2))
    for b_i, b in enumerate(bars):
        if b_i not in used:
            symbols.append(b)
    for s in stalls:
        add("parking-stall-line", s, s["bearing"], 0.7, stretch_y=round(s["length"] / 5.486, 2))
    # symbols: catalog match
    for s in symbols:
        if s["road_class"] in ("taxiway", "taxilane", "runway") and s["in_area"] != "apron":
            # no catalog symbols live on taxiways (surface-painted signs are text); keep as candidates
            stats["taxiway_unmatched"] += 1
        cands = list(SYMBOL_CANDIDATES)
        if s["color"] == "mutcd_blue":
            # a painted 5 ft square: compact, 1.2-2.4 m across; blue cars and roofs are bigger. Leaf-off spring
            # imagery (VBMP) renders shadows blue, and dark blue cars pass the color test too: the paint is about as
            # bright as the pavement around it, shadows and dark cars are much darker
            ok = (1.0 <= s["area"] <= 5.0 and s["length"] <= 2.6 and s["elong"] < 1.8
                  and _relative_luma(naip, pm["pav"], s) >= BLUE_MIN_REL_LUMA)
            cands = ["isa-blue-box"] if ok else []
        elif s["fill"] > 0.55 and s["in_area"] != "apron":
            cands = []                       # painted symbols are strokes; solid blobs are cars, roofs, sheds
        elif s["width"] < 0.75 and s["in_area"] != "apron":
            cands = []                       # narrower than an arrow head: a lane-line dash or a curb piece
        elif s["in_area"] == "apron":
            cands = ["tiedown-tee"]          # painted anchor rings are too small to see at 0.3 m
        elif s["road_class"] in ("taxiway", "taxilane", "runway"):
            cands = []
        elif s["color"] != "mutcd_white":
            cands = []                       # lane-use arrows and word markings are white (MUTCD 3B.20)
        elif s["in_area"] == "parking":
            # the wheelchair symbol alone is ~2 x 2 px: only the blue square (above) is findable
            cands = ["arrow-through", "arrow-left", "arrow-right", "word-stop"]
        if cands and not s["in_area"] and s["road_class"] not in ("taxiway", "taxilane", "runway"):
            # MUTCD lane-use arrows are 2.4-7.3 m long, about 1 m across the head, aligned with traffic and placed on
            # intersection approaches; anything else on a road is a dash fragment, a car or a pavement patch
            if not (s["on_road"] and s["clear_of_edge"] and s["near_end_60"] and 2.4 <= s["length"] <= 8.0
                    and angle_diff(s["bearing"], s["road_bearing"]) < 20 and s["area"] >= 0.8):
                cands = []
        hint = s["road_bearing"] if (s["on_road"] and not s["in_area"]) else None
        # an apron offers only one candidate shape, so a lower score is enough there; roads need 0.7
        thr = 0.45 if s["in_area"] == "apron" else 0.8 if s["in_area"] == "parking" else 0.75
        r = matcher(s["mask"], res_m, cat, candidates=cands, bearing_hint=hint, min_score=thr, min_margin=0.06,
                    scales=(0.67, 0.8, 1.0, 1.25, 1.5)) if cands else []
        best = r[0] if r else None
        if best and best["matched"]:
            add(best["catalog_id"], s, best["rotation_deg"], best["score"], source="catalog", scale=best["scale"],
                color=s["color"] if s["color"] != "mutcd_yellow" or best["catalog_id"].startswith("tiedown")
                else s["color"], margin=best["margin"])
        else:
            candidates.append({"x": round(s["x"], 2), "y": round(s["y"], 2), "area_m2": round(s["area"], 2),
                               "length_m": round(s["length"], 2), "width_m": round(s["width"], 2),
                               "color": s["color"], "context": s["in_area"] or s["road_class"],
                               "best": {k: best[k] for k in ("catalog_id", "score", "margin")} if best else None,
                               "mask": s["mask"]})
    stats.update(bars=len(bars), stall_lines=len(stalls), symbol_blobs=len(symbols), instances=len(instances),
                 unmatched=len(candidates))
    return instances, candidates, stats, pm
