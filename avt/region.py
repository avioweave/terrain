"""Whole-region run: classify a county (or any boundary) into Web Mercator z/x/y material tiles, a map package.

usage:
  python -m avt.region prepare  configs/<region>.region.json
  python -m avt.region work     configs/<region>.region.json [--workers 4] [--limit N]
  python -m avt.region cut      configs/<region>.region.json
  python -m avt.region package  configs/<region>.region.json OUTDIR
  python -m avt.region status   configs/<region>.region.json
  python -m avt.region all      configs/<region>.region.json OUTDIR [--workers 4]

Everything heavy streams: each work tile (default z15, 1024 px, ~0.93 m at 39 N) reads only the NAIP overview blocks
it needs straight from Planetary Computer (range reads, half-resolution overview), classifies them in memory and keeps
only the class raster (uint8) and a 7 m color-tint thumbnail in the cache. No NAIP imagery is ever written to disk.
The run is resumable (finished work tiles are skipped) and logs progress to <cache>/progress.log.

The package layout and manifest are specified in docs/FORMAT.md (map package format 1).
"""
import argparse
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import time

import numpy as np

from . import __version__
from . import classify as C

R = 6378137.0
NODATA = 255
FORMAT = "avioweave-map-package"
FORMAT_VERSION = 1


# ----------------------------------------------------------------------------------------------- tile math (EPSG:3857)
def tile_bounds(z, x, y):
    """(west, south, east, north) of a z/x/y tile in EPSG:3857 metres."""
    s = 2 * math.pi * R / 2 ** z
    x0 = -math.pi * R + x * s
    y1 = math.pi * R - y * s
    return x0, y1 - s, x0 + s, y1


def lonlat_to_tile(lon, lat, z):
    n = 2 ** z
    s = math.sin(math.radians(lat))
    return int((lon + 180) / 360 * n), int((0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n)


def tile_lonlat_bounds(z, x, y):
    n = 2 ** z
    lon0, lon1 = x / n * 360 - 180, (x + 1) / n * 360 - 180
    lat = lambda yy: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))  # noqa: E731
    return lon0, lat(y + 1), lon1, lat(y)


def coverage_ranges(tiles):
    """{z: {y: [[x0, x1], ...]}} (same shape as AvioWeave Sim's manifest coverage) from a set of (x, y)."""
    rows = {}
    for x, y in sorted(tiles, key=lambda t: (t[1], t[0])):
        r = rows.setdefault(str(y), [])
        if r and r[-1][1] == x - 1:
            r[-1][1] = x
        else:
            r.append([x, x])
    return rows


# ----------------------------------------------------------------------------------------------------------- config
def load_config(path):
    cfg = json.load(open(path))
    cfg.setdefault("work_zoom", 15)
    cfg.setdefault("work_px", 1024)
    cfg.setdefault("margin_px", 16)
    cfg.setdefault("buffer_m", 300)
    cfg["cache"] = os.path.expanduser(os.environ.get("AVT_CACHE", cfg.get("cache", "data/region-cache")))
    return cfg


def cpath(cfg, *parts):
    p = os.path.join(cfg["cache"], cfg["id"], *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def log(cfg, msg):
    line = time.strftime("%Y-%m-%dT%H:%M:%S ") + msg
    print(line, flush=True)
    with open(cpath(cfg, "progress.log"), "a") as fh:
        fh.write(line + "\n")


# ---------------------------------------------------------------------------------------------------------- prepare
def fetch_boundary(cfg):
    """Region boundary as a shapely geometry in EPSG:4326 (cached GeoJSON)."""
    import requests
    from shapely.geometry import shape
    from shapely.ops import unary_union
    p = cpath(cfg, "boundary.geojson")
    if not os.path.exists(p):
        b = cfg["boundary"]
        if "geojson" in b:
            data = json.load(open(b["geojson"]))
        else:
            url = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1/query"
                   f"?where=GEOID%3D%27{b['tigerweb_county_geoid']}%27&outFields=GEOID,NAME&outSR=4326&f=geojson")
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            data = r.json()
        json.dump(data, open(p, "w"))
    data = json.load(open(p))
    return unary_union([shape(f["geometry"]) for f in data["features"]])


def region_geom_3857(cfg):
    import pyproj
    from shapely.ops import transform
    g = fetch_boundary(cfg)
    to = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    return g, transform(to, g)


def work_tiles(cfg):
    """Work tiles (x, y) at work_zoom whose square touches the boundary buffered by buffer_m (ground metres)."""
    from shapely.geometry import box
    from shapely.prepared import prep
    g4326, g = region_geom_3857(cfg)
    lat = g4326.centroid.y
    buf = g.buffer(cfg["buffer_m"] / math.cos(math.radians(lat)))
    pg = prep(buf)
    z = cfg["work_zoom"]
    w, s, e, n = g4326.bounds
    x0, y0 = lonlat_to_tile(w - 0.01, n + 0.01, z)
    x1, y1 = lonlat_to_tile(e + 0.01, s - 0.01, z)
    out = []
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if pg.intersects(box(*tile_bounds(z, x, y))):
                out.append((x, y))
    return out


def region_bbox(cfg):
    """WGS84 bbox covering every work tile."""
    tiles = work_tiles(cfg)
    z = cfg["work_zoom"]
    bs = [tile_lonlat_bounds(z, x, y) for x, y in tiles]
    return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))


def prepare(cfg):
    import planetary_computer  # noqa: F401  (import check)
    import pystac_client
    from . import vector
    tiles = work_tiles(cfg)
    bbox = region_bbox(cfg)
    log(cfg, f"prepare: {len(tiles)} work tiles at z{cfg['work_zoom']}, bbox {[round(v, 5) for v in bbox]}")
    p = cpath(cfg, "naip-items.json")
    if not os.path.exists(p):
        cat = pystac_client.Client.open("https://planetarycomputer.microsoft.com/api/stac/v1")
        items = []
        for it in cat.search(collections=["naip"], bbox=bbox).items():
            items.append({"id": it.id, "datetime": str(it.datetime), "year": it.datetime.year, "bbox": it.bbox,
                          "gsd": it.properties.get("gsd"), "href": it.assets["image"].href.split("?")[0]})
        years = cfg.get("naip_years")
        if years:
            items = [i for i in items if i["year"] in years]
        items.sort(key=lambda i: i["datetime"], reverse=True)
        json.dump(items, open(p, "w"), indent=0)
        log(cfg, f"prepare: {len(items)} NAIP items, years {sorted({i['year'] for i in items}, reverse=True)}")
    p = cpath(cfg, "osm.json")
    if not os.path.exists(p):
        log(cfg, "prepare: Overpass extract for the region bbox (one query)")
        vector.overpass(bbox, p, timeout=600)
        log(cfg, f"prepare: OSM {os.path.getsize(p)} bytes")
    p = cpath(cfg, "nlcd.npz")
    if not os.path.exists(p):
        import rasterio.transform
        from pyproj import Transformer
        tr4 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
        x0, y0 = tr4(bbox[0], bbox[1])
        x1, y1 = tr4(bbox[2], bbox[3])
        res = 20.0  # EPSG:3857 metres (~15.5 ground m at 39 N): finer than NLCD's 30 m, so cells survive nearest
        w, h = int(math.ceil((x1 - x0) / res)), int(math.ceil((y1 - y0) / res))
        tr = rasterio.transform.from_origin(x0, y1, res, res)
        codes, meta = vector.fetch_nlcd("EPSG:3857", tr, (h, w), bbox)
        if codes is None:
            log(cfg, "prepare: NLCD fetch FAILED; continuing without the NLCD prior")
            codes, meta = np.zeros((h, w), np.uint8), None
        np.savez_compressed(p, codes=codes, transform=np.array(tr)[:6], meta=json.dumps(meta))
        log(cfg, f"prepare: NLCD grid {w}x{h}")
    json.dump({"tiles": tiles, "bbox": bbox}, open(cpath(cfg, "tiles.json"), "w"))
    return tiles


# ------------------------------------------------------------------------------------------------------------- work
_G = {}


def _init_worker(cfg):
    """Per-process state: OSM elements with bounds arrays, NLCD grid, NAIP item list."""
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES")
    os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "5")
    os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "3")
    os.environ.setdefault("GDAL_CACHEMAX", "256")
    os.environ.setdefault("GDAL_HTTP_TIMEOUT", "90")          # a stalled range read retried after 90 s, not ~16 min
    os.environ.setdefault("GDAL_HTTP_CONNECTTIMEOUT", "30")
    osm = json.load(open(cpath(cfg, "osm.json")))
    els = [e for e in osm.get("elements", []) if (e.get("type") == "way" and "geometry" in e) or
           (e.get("type") == "relation" and "bounds" in e)]
    bnd = np.array([[e["bounds"]["minlon"], e["bounds"]["minlat"], e["bounds"]["maxlon"], e["bounds"]["maxlat"]]
                    if "bounds" in e else [min(g["lon"] for g in e["geometry"]), min(g["lat"] for g in e["geometry"]),
                                           max(g["lon"] for g in e["geometry"]), max(g["lat"] for g in e["geometry"])]
                    for e in els], np.float64).reshape(-1, 4)
    nl = np.load(cpath(cfg, "nlcd.npz"))
    import rasterio
    _G.update(cfg=cfg, els=els, bnd=bnd, nlcd=nl["codes"], nlcd_tr=rasterio.Affine(*nl["transform"]),
              items=json.load(open(cpath(cfg, "naip-items.json"))))


def _naip_into(grid_b, W, tr):
    """Mosaic NAIP onto the EPSG:3857 grid (newest year first; older years only fill gaps). Returns (rgbn uint8, used)."""
    import planetary_computer
    import rasterio
    from rasterio.warp import Resampling, reproject, transform_bounds
    from rasterio.windows import from_bounds
    from rasterio.windows import transform as win_transform
    ll = transform_bounds("EPSG:3857", "EPSG:4326", *grid_b)
    out = np.zeros((4, W, W), np.uint8)
    used = []
    empty = np.ones((W, W), bool)
    for it in _G["items"]:
        b = it["bbox"]
        if b[0] > ll[2] or b[2] < ll[0] or b[1] > ll[3] or b[3] < ll[1]:
            continue
        if not empty.any():
            break
        # skip an older item whose footprint does not reach the remaining gaps
        if used and it["year"] != used[0]["year"]:
            ys, xs = np.nonzero(empty)
            gx0, gy1 = tr * (xs.min(), ys.min())
            gx1, gy0 = tr * (xs.max() + 1, ys.max() + 1)
            gl = transform_bounds("EPSG:3857", "EPSG:4326", gx0, gy0, gx1, gy1)
            if b[0] > gl[2] or b[2] < gl[0] or b[1] > gl[3] or b[3] < gl[1]:
                continue
        for attempt in range(4):
            try:
                with rasterio.open(planetary_computer.sign(it["href"])) as src:
                    l, bt, r, tp = transform_bounds("EPSG:3857", src.crs, *grid_b, densify_pts=21)
                    win = from_bounds(l, bt, r, tp, transform=src.transform).round_offsets().round_lengths()
                    # read at ~2x the source pixel size: GDAL uses the first internal overview (0.6 m for 0.3 m NAIP)
                    k = 2 if src.res[0] < 0.45 else 1
                    oh, ow = max(1, int(win.height / k)), max(1, int(win.width / k))
                    data = src.read(window=win, boundless=True, fill_value=0, out_shape=(4, oh, ow),
                                    resampling=Resampling.average)
                    wtr = win_transform(win, src.transform) * rasterio.Affine.scale(win.width / ow, win.height / oh)
                    tmp = np.zeros((4, W, W), np.uint8)
                    reproject(data, tmp, src_transform=wtr, src_crs=src.crs, dst_transform=tr, dst_crs="EPSG:3857",
                              resampling=Resampling.average, src_nodata=0, dst_nodata=0)
                break
            except Exception as ex:  # noqa: BLE001  network hiccups: retry with a fresh signature
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
        fill = empty & (tmp.max(0) > 0)
        if fill.any():
            out[:, fill] = tmp[:, fill]
            empty &= ~fill
            used.append({"id": it["id"], "year": it["year"], "datetime": it["datetime"], "gsd": it["gsd"]})
    return out, used


def work_one(xy):
    """Classify one work tile; write <cache>/work/<z>/<x>_<y>.npz (class raster + tint). Returns a status dict."""
    import rasterio
    import rasterio.transform
    from rasterio.warp import Resampling, reproject
    from . import vector
    cfg = _G["cfg"]
    x, y = xy
    z, W0, M = cfg["work_zoom"], cfg["work_px"], cfg["margin_px"]
    out_p = cpath(cfg, "work", str(z), f"{x}_{y}.npz")
    if os.path.exists(out_p):
        return {"tile": xy, "skipped": True}
    t0 = time.time()
    b = tile_bounds(z, x, y)
    px = (b[2] - b[0]) / W0
    W = W0 + 2 * M
    gb = (b[0] - M * px, b[1] - M * px, b[2] + M * px, b[3] + M * px)
    tr = rasterio.transform.from_origin(gb[0], gb[3], px, px)
    rgbn8, used = _naip_into(gb, W, tr)
    t_fetch = time.time() - t0
    nodata = rgbn8.max(0) == 0
    # OSM elements whose bounds touch the grid
    from rasterio.warp import transform_bounds
    ll = transform_bounds("EPSG:3857", "EPSG:4326", *gb)
    bnd = _G["bnd"]
    sel = np.nonzero((bnd[:, 0] <= ll[2]) & (bnd[:, 2] >= ll[0]) & (bnd[:, 1] <= ll[3]) & (bnd[:, 3] >= ll[1]))[0]
    masks = vector.rasterize_osm({"elements": [_G["els"][i] for i in sel]}, "EPSG:3857", tr, (W, W))
    nl = np.zeros((W, W), np.uint8)
    reproject(_G["nlcd"], nl, src_transform=_G["nlcd_tr"], src_crs="EPSG:3857", dst_transform=tr,
              dst_crs="EPSG:3857", resampling=Resampling.nearest)
    rgbn = rgbn8.astype(np.float32) / 255.0
    cls = C.classify(rgbn, masks, nl)
    cls[nodata] = NODATA
    cls = cls[M:M + W0, M:M + W0].copy()
    rgb = rgbn8[:3, M:M + W0, M:M + W0].astype(np.float32)
    k = cfg.get("tint_block", 8)
    valid = (rgbn8[:3, M:M + W0, M:M + W0].max(0) > 0).astype(np.float32)
    hh = W0 // k
    vs = valid.reshape(hh, k, hh, k).sum((1, 3))
    tint = (rgb * valid).reshape(3, hh, k, hh, k).sum((2, 4)) / np.maximum(vs, 1)
    tint = np.clip(tint, 0, 255).astype(np.uint8).transpose(1, 2, 0)
    tint_valid = vs > 0
    del rgbn, rgbn8, rgb
    tmp = out_p + ".tmp.npz"
    np.savez_compressed(tmp, cls=cls, tint=tint, tint_valid=tint_valid)
    os.replace(tmp, out_p)
    meta = {"tile": [z, x, y], "naip": used, "nodata_fraction": round(float((cls == NODATA).mean()), 5),
            "osm_ways": int(len(sel)), "seconds_fetch": round(t_fetch, 1), "seconds": round(time.time() - t0, 1),
            "class_fraction": {str(i): round(float((cls == i).mean()), 5) for i in range(len(C.MATERIALS))}}
    json.dump(meta, open(out_p[:-4] + ".json", "w"))
    return {**meta, "tile": xy, "skipped": False}


def work(cfg, workers=4, limit=None):
    import multiprocessing as mp
    tiles = [tuple(t) for t in json.load(open(cpath(cfg, "tiles.json")))["tiles"]]
    z = cfg["work_zoom"]
    todo = [t for t in tiles if not os.path.exists(cpath(cfg, "work", str(z), f"{t[0]}_{t[1]}.npz"))]
    # nearest the region centre first (a partial run still shows the middle of the county)
    cx = sum(t[0] for t in tiles) / len(tiles)
    cy = sum(t[1] for t in tiles) / len(tiles)
    pri = cfg.get("priority_tiles_lonlat", [])
    pri_xy = [lonlat_to_tile(lo, la, z) for lo, la in pri]
    todo.sort(key=lambda t: min([abs(t[0] - px) + abs(t[1] - py) for px, py in pri_xy] or [1e9]) * 0.25 +
              math.hypot(t[0] - cx, t[1] - cy))
    if limit:
        todo = todo[:limit]
    done0 = len(tiles) - len([t for t in tiles if not os.path.exists(cpath(cfg, "work", str(z), f"{t[0]}_{t[1]}.npz"))])
    log(cfg, f"work: {len(todo)} to do, {done0}/{len(tiles)} already done, {workers} workers")
    t0 = time.time()
    n = 0
    ctx = mp.get_context("fork")
    with ctx.Pool(workers, initializer=_init_worker, initargs=(cfg,)) as pool:
        for res in pool.imap_unordered(_safe_work, todo):
            n += 1
            if res.get("error"):
                log(cfg, f"work: tile {res['tile']} FAILED: {res['error']}")
                continue
            el = time.time() - t0
            eta = el / n * (len(todo) - n)
            log(cfg, f"work: {done0 + n}/{len(tiles)} z{z}/{res['tile'][0]}/{res['tile'][1]} "
                     f"{res.get('seconds', 0)} s (fetch {res.get('seconds_fetch', 0)}), nodata {res.get('nodata_fraction')}, "
                     f"years {sorted({u['year'] for u in res.get('naip', [])})}, elapsed {el / 60:.1f} min, eta {eta / 60:.1f} min")


def _safe_work(xy):
    try:
        return work_one(xy)
    except Exception as ex:  # noqa: BLE001
        return {"tile": xy, "error": repr(ex)[:300]}


def status(cfg):
    tiles = [tuple(t) for t in json.load(open(cpath(cfg, "tiles.json")))["tiles"]]
    z = cfg["work_zoom"]
    done = [t for t in tiles if os.path.exists(cpath(cfg, "work", str(z), f"{t[0]}_{t[1]}.npz"))]
    return {"work_tiles": len(tiles), "done": len(done), "percent": round(100 * len(done) / max(1, len(tiles)), 1)}


# -------------------------------------------------------------------------------------------------------------- cut
def mode_down(idx, k, nclass=len(C.MATERIALS)):
    """Majority downsample by k that keeps NODATA (255) as its own class; ties go to the lowest class id."""
    a = np.where(idx == NODATA, nclass, idx).astype(np.uint8)
    out = C.mode_downsample(a, k, nclass + 1)
    return np.where(out == nclass, NODATA, out).astype(np.uint8)


def palette_bytes():
    pal = []
    for _, c in C.MATERIALS:
        pal += list(c)
    pal += [0, 0, 0] * (256 - len(C.MATERIALS))
    return pal


def write_class_png(path, idx):
    """8-bit indexed PNG, palette = default render colors, index 255 transparent. No palette remapping."""
    from PIL import Image
    im = Image.fromarray(idx.astype(np.uint8), "P")
    im.putpalette(palette_bytes())
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(tmp, format="PNG", transparency=NODATA, compress_level=9, bits=8)
    os.replace(tmp, path)


def _load_work(cfg, x, y):
    p = cpath(cfg, "work", str(cfg["work_zoom"]), f"{x}_{y}.npz")
    if not os.path.exists(p):
        return None
    return np.load(p)


def in_areas(z, x, y, areas):
    w, s, e, n = tile_lonlat_bounds(z, x, y)
    return any(not (e < a[0] or w > a[2] or n < a[1] or s > a[3]) for a in areas)


def pyramid_spec(cfg):
    """Pyramid settings: every level is `tile_px` square; `region_zoom` is the finest level over the whole region,
    `area_zoom` a finer level inside `areas` only; levels down to `min_zoom` are derived by 2x2 class majority."""
    p = cfg["pyramid"]
    return (p.get("tile_px", 256), p["min_zoom"], p["region_zoom"], p.get("area_zoom"),
            [a["bbox"] for a in p.get("areas", [])])


def cut(cfg):
    """Write the class pyramid and the tint pyramid from the work rasters. Idempotent; rewrites all outputs.

    Finest levels come straight from the 1024 px work rasters (area_zoom by cropping, region_zoom by 2x2 majority);
    every coarser level is the 2x2 class majority of the level below (never an average of class ids). A tile that is all
    one class is not written when a parent exists ("missing tile = use parent"; lossless, because a uniform child makes
    the matching quarter of its majority-downsampled parent uniform too). All-no-data tiles are never written."""
    import shutil
    from PIL import Image
    zw, W = cfg["work_zoom"], cfg["work_px"]
    size, zmin, zreg, zarea, areas = pyramid_spec(cfg)
    tiles = [tuple(t) for t in json.load(open(cpath(cfg, "tiles.json")))["tiles"]]
    done = sorted(t for t in tiles if os.path.exists(cpath(cfg, "work", str(zw), f"{t[0]}_{t[1]}.npz")))
    out_root = cpath(cfg, "cut", "x")[:-2]
    for sub in ("tiles", "tint"):
        if os.path.isdir(os.path.join(out_root, sub)):
            shutil.rmtree(os.path.join(out_root, sub))
    stats = {}

    def emit(z, x, y, arr, finest_area=False):
        st = stats.setdefault(z, {"written": [], "uniform_skipped": 0, "nodata_skipped": 0})
        if (arr == NODATA).all():
            st["nodata_skipped"] += 1
            return
        if z > zmin and (arr == arr.flat[0]).all():
            st["uniform_skipped"] += 1
            return
        write_class_png(f"{out_root}/tiles/{z}/{x}/{y}.png", arr)
        st["written"].append((x, y))

    level = {}          # (x, y) -> uint8 tile at the current level (all tiles kept, written or skipped)
    tint_level = {}     # (x, y) -> (rgb float sum, weight) at the tint zoom
    tz = cfg.get("tint")
    d_reg, d_area = zreg - zw, (zarea - zw) if zarea else None
    for (x, y) in done:
        w = _load_work(cfg, x, y)
        arr = w["cls"]
        if zarea and areas:
            n = 1 << d_area
            sub = W // n
            for j in range(n):
                for i in range(n):
                    tx, ty = (x << d_area) + i, (y << d_area) + j
                    if in_areas(zarea, tx, ty, areas):
                        part = arr[j * sub:(j + 1) * sub, i * sub:(i + 1) * sub]
                        emit(zarea, tx, ty, part if sub == size else mode_down(part, sub // size))
        n = 1 << d_reg if d_reg >= 0 else 1
        sub = W // n
        for j in range(n):
            for i in range(n):
                part = arr[j * sub:(j + 1) * sub, i * sub:(i + 1) * sub]
                level[((x << d_reg) + i, (y << d_reg) + j)] = part if sub == size else mode_down(part, sub // size)
        if tz:
            # work tint (W / tint_block px) lands in its quarter of the tint-zoom tile
            dt = zw - tz["zoom"]
            t, tv = w["tint"].astype(np.float32), w["tint_valid"].astype(np.float32)
            per = size >> dt
            f = t.shape[0] // per
            t = (t * tv[..., None]).reshape(per, f, per, f, 3).sum((1, 3))
            tv = tv.reshape(per, f, per, f).sum((1, 3))
            key = (x >> dt, y >> dt)
            if key not in tint_level:
                tint_level[key] = (np.zeros((size, size, 3), np.float32), np.zeros((size, size), np.float32))
            oy, ox = (y - (key[1] << dt)) * per, (x - (key[0] << dt)) * per
            tint_level[key][0][oy:oy + per, ox:ox + per] = t
            tint_level[key][1][oy:oy + per, ox:ox + per] = tv
    for (x, y), arr in level.items():
        emit(zreg, x, y, arr)
    for z in range(zreg - 1, zmin - 1, -1):
        parents = {}
        for (x, y), arr in level.items():
            c = parents.setdefault((x >> 1, y >> 1), np.full((2 * size, 2 * size), NODATA, np.uint8))
            c[(y & 1) * size:((y & 1) + 1) * size, (x & 1) * size:((x & 1) + 1) * size] = arr
        level = {k: mode_down(c, 2) for k, c in parents.items()}
        for (x, y), arr in level.items():
            emit(z, x, y, arr)
    for z in sorted(stats):
        st = stats[z]
        log(cfg, f"cut: z{z} {len(st['written'])} tiles written, {st['uniform_skipped']} uniform skipped (use parent)")
    # tint pyramid: RGB WebP, weighted mean down the levels, gaps filled with the tile mean (no alpha)
    tint_stats = {}
    if tz:
        q = tz.get("quality", 70)
        lv = tint_level
        for z in range(tz["zoom"], tz.get("min_zoom", zmin) - 1, -1):
            if z < tz["zoom"]:
                nxt = {}
                for (x, y), (t, tv) in lv.items():
                    key = (x >> 1, y >> 1)
                    if key not in nxt:
                        nxt[key] = (np.zeros((size, size, 3), np.float32), np.zeros((size, size), np.float32))
                    h = size // 2
                    oy, ox = (y & 1) * h, (x & 1) * h
                    nxt[key][0][oy:oy + h, ox:ox + h] = t.reshape(h, 2, h, 2, 3).sum((1, 3))
                    nxt[key][1][oy:oy + h, ox:ox + h] = tv.reshape(h, 2, h, 2).sum((1, 3))
                lv = nxt
            tint_stats[z] = []
            for (x, y), (t, tv) in lv.items():
                if not (tv > 0).any():
                    continue
                rgb = t / np.maximum(tv, 1e-6)[..., None]
                rgb[tv <= 0] = rgb[tv > 0].mean(0)
                pth = f"{out_root}/tint/{z}/{x}/{y}.webp"
                os.makedirs(os.path.dirname(pth), exist_ok=True)
                Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(pth + ".tmp", format="WEBP", quality=q, method=6)
                os.replace(pth + ".tmp", pth)
                tint_stats[z].append((x, y))
            log(cfg, f"cut: tint z{z} {len(tint_stats[z])} tiles")
    json.dump({"class": {str(z): {"written": v["written"], "uniform_skipped": v["uniform_skipped"]} for z, v in stats.items()},
               "tint": {str(z): v for z, v in tint_stats.items()}},
              open(cpath(cfg, "cut", "written.json"), "w"))
    return stats, tint_stats


# ---------------------------------------------------------------------------------------------------------- package
def git_info():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        commit = subprocess.check_output(["git", "-C", here, "rev-parse", "HEAD"], text=True).strip()
        dirty = bool(subprocess.check_output(["git", "-C", here, "status", "--porcelain", "--", "avt"], text=True).strip())
        tag = subprocess.run(["git", "-C", here, "describe", "--tags", "--always"], text=True,
                             capture_output=True).stdout.strip()
    except Exception:  # noqa: BLE001
        commit, dirty, tag = None, None, None
    return {"name": "avioweave-terrain", "version": __version__, "commit": commit, "describe": tag, "dirty": dirty}


LAYER_FILES = {"material": ("tiles", ".png", "png-indexed-8bit", "PNG"), "tint": ("tint", ".webp", "webp-rgb", "WEBP")}


def cell_base(z, x, y):
    """Human-readable archive base name: SW corner lat/lon (3 decimals, hemisphere letters) + the tile id.
    The layer and extension follow: <base>.<layer>.pmtiles"""
    w, s, _, _ = tile_lonlat_bounds(z, x, y)
    return f"{'n' if s >= 0 else 's'}{abs(s):06.3f}_{'e' if w >= 0 else 'w'}{abs(w):07.3f}__z{z}_{x}_{y}"


def write_archive(path, tiles, meta, bounds, tile_type):
    """tiles: {(z, x, y): bytes} -> PMTiles v3 (one layer; tiles are already compressed images)."""
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import Writer
    w, s, e, n = bounds
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        wr = Writer(f)
        for tid, k in sorted((zxy_to_tileid(*k), k) for k in tiles):
            wr.write_tile(tid, tiles[k])
        zs = [k[0] for k in tiles]
        wr.finalize({"tile_type": TileType[tile_type], "tile_compression": Compression.NONE,
                     "min_lon_e7": int(w * 1e7), "min_lat_e7": int(s * 1e7), "max_lon_e7": int(e * 1e7),
                     "max_lat_e7": int(n * 1e7), "center_zoom": min(zs),
                     "center_lon_e7": int((w + e) / 2 * 1e7), "center_lat_e7": int((s + n) / 2 * 1e7)}, meta)
    os.replace(tmp, path)


def cell_path(z, x, y, layer):
    """Repo path of a cell archive: computed from the cell's tile id alone (no lookup table)."""
    return f"cells/z{z}/{x}/{y}/{layer}.pmtiles"


def package(cfg, outdir):
    """Pack the staged pyramid (cut) into per-layer cell archives inside OUTDIR (an avioweave-maps checkout):
    cells/z<cell_zoom>/<x>/<y>/<layer>.pmtiles hold levels cell_zoom..finest under that cell, and coarse overview
    cells cells/z<overview_zoom>/<x>/<y>/<layer>.pmtiles hold min_zoom..cell_zoom-1. Existing archives at the same
    path are replaced. index.json is NOT written here: the maps repo generates it from the files present.
    Returns a summary dict (also written to <cache>/package-summary.json)."""
    zw = cfg["work_zoom"]
    cz = cfg.get("cell_zoom", 11)
    oz = cfg.get("overview_cell_zoom", 7)
    src_root = cpath(cfg, "cut", "x")[:-2]
    size, zmin, zreg, zarea, _ = pyramid_spec(cfg)
    assert zmin >= oz, "min_zoom must be >= overview_cell_zoom (overview cells hold only their own descendants)"
    staged = {}
    for layer, (sub, ext, _, _) in LAYER_FILES.items():
        root = os.path.join(src_root, sub)
        if not os.path.isdir(root) or layer not in cfg.get("layers", ["material"]):
            continue
        for zdir in os.listdir(root):
            for xdir in os.listdir(os.path.join(root, zdir)):
                for fn in os.listdir(os.path.join(root, zdir, xdir)):
                    if fn.endswith(ext):
                        k = (int(zdir), int(xdir), int(fn[:-len(ext)]))
                        staged.setdefault(layer, {})[k] = open(os.path.join(root, zdir, xdir, fn), "rb").read()
    used, years, frac, nfr = {}, {}, np.zeros(len(C.MATERIALS)), 0
    for x, y in [tuple(t) for t in json.load(open(cpath(cfg, "tiles.json")))["tiles"]]:
        p = cpath(cfg, "work", str(zw), f"{x}_{y}.json")
        if os.path.exists(p):
            m = json.load(open(p))
            for u in m["naip"]:
                used[u["id"]] = u
                years[u["year"]] = years.get(u["year"], 0) + 1
            frac += np.array([m["class_fraction"].get(str(i), 0) for i in range(len(C.MATERIALS))])
            nfr += 1
    nlcd_meta = json.loads(str(np.load(cpath(cfg, "nlcd.npz"))["meta"]))
    sources = sources_block(cfg, used, years, nlcd_meta)
    gen = git_info()
    built = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    legend = legend_entries()
    written = []
    for layer, tiles in staged.items():
        groups = {}
        for (z, x, y), data in tiles.items():
            c = cz if z >= cz else oz
            groups.setdefault((c, x >> (z - c), y >> (z - c)), {})[(z, x, y)] = data
        for (c, x, y), tl in sorted(groups.items()):
            w, s, e, n = tile_lonlat_bounds(c, x, y)
            zs = sorted({k[0] for k in tl})
            zooms = {}
            for k, data in tl.items():
                zz = zooms.setdefault(str(k[0]), {"tiles": 0, "bytes": 0})
                zz["tiles"] += 1
                zz["bytes"] += len(data)
            meta = {
                # "format" is the tile format (TileJSON/MBTiles style, as the released rail and roads layers write
                # it); the package id lives in "map_format" (docs/FORMAT.md changelog)
                "format": LAYER_FILES[layer][3].lower(), "map_format": FORMAT, "format_version": FORMAT_VERSION,
                "layer": layer, "layer_version": 1,
                "encoding": LAYER_FILES[layer][2],
                "cell": {"z": c, "x": x, "y": y, "kind": "cell" if c == cz else "overview",
                         "bounds_wgs84": [round(w, 7), round(s, 7), round(e, 7), round(n, 7)],
                         "sw_corner": [round(s, 6), round(w, 6)], "name": cell_base(c, x, y)},
                "zoom_range": [zs[0], zs[-1]], "tile_px": size, "zooms": zooms,
                "missing_tile": "use the nearest ancestor tile (all-one-class tiles are omitted when a parent exists)",
                "region": {"id": cfg["id"], "name": cfg["name"]},
                "license": "ODbL-1.0", "license_note": "derived from OpenStreetMap; NAIP/NLCD inputs are public domain",
                "attribution": "© OpenStreetMap contributors; USDA FSA NAIP; MRLC NLCD 2021",
                "sources": sources,
                "generator": {"name": gen["name"], "version": gen["version"], "commit": gen["commit"],
                              "config": os.path.basename(cfg["_path"]), "command": cfg.get("regenerate_command")},
                "built_utc": built,
            }
            if layer == "material":
                meta["legend"] = legend
                meta["nodata"] = NODATA
            rel = cell_path(c, x, y, layer)
            path = os.path.join(outdir, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_archive(path, tl, meta, (w, s, e, n), LAYER_FILES[layer][3])
            written.append({"path": rel, "bytes": os.path.getsize(path), "tiles": len(tl), "zoom_range": [zs[0], zs[-1]]})
    cells = sorted(v["bytes"] for v in written if f"/z{cz}/" in v["path"])
    summary = {"region": cfg["id"], "archives": written, "cells": len(cells),
               "cell_bytes_min": cells[0] if cells else 0, "cell_bytes_median": cells[len(cells) // 2] if cells else 0,
               "cell_bytes_max": cells[-1] if cells else 0,
               "overview_bytes": sum(v["bytes"] for v in written if f"/z{oz}/" in v["path"]),
               "total_bytes": sum(v["bytes"] for v in written),
               "classes_summary_percent": {legend[i]["key"]: round(100 * frac[i] / max(1, nfr), 2) for i in range(len(C.MATERIALS))},
               "coverage_status": status(cfg), "per_zoom": _per_zoom(staged, cfg)}
    json.dump(summary, open(cpath(cfg, "package-summary.json"), "w"), indent=1)
    log(cfg, f"package: {len(written)} archives ({len(cells)} z{cz} cells), {summary['total_bytes']} bytes -> {outdir}")
    return summary


def _per_zoom(staged, cfg):
    wr = json.load(open(cpath(cfg, "cut", "written.json")))
    out = {}
    for layer, tiles in staged.items():
        for (z, _, _), data in tiles.items():
            r = out.setdefault(layer, {}).setdefault(str(z), {"tiles": 0, "bytes": 0})
            r["tiles"] += 1
            r["bytes"] += len(data)
        if layer == "material":
            for z, r in out[layer].items():
                r["uniform_skipped"] = wr["class"].get(z, {}).get("uniform_skipped", 0)
    return {k: dict(sorted(v.items(), key=lambda kv: int(kv[0]))) for k, v in out.items()}


# Suggested shading per class: base color (linear-ish sRGB 0-255), roughness and a procedural detail recipe a
# terrain shader can follow. Keys are stable identifiers; names are for people.
SHADING = [
    ("shadow", "shadow/unknown", (52, 62, 44), {"detail": "forest_floor", "note": "mostly canopy gaps and tree shadow"}),
    ("grass", "grass/lawn", (104, 128, 66), {"detail": "grass", "scale_m": 2.0, "contrast": 0.18}),
    ("forest", "forest canopy", (46, 70, 38), {"detail": "canopy", "scale_m": 7.0, "contrast": 0.35}),
    ("crop", "crop/field", (124, 130, 72), {"detail": "rows", "scale_m": 1.5, "contrast": 0.15}),
    ("soil", "bare soil", (128, 102, 76), {"detail": "soil", "scale_m": 3.0, "contrast": 0.2}),
    ("water", "water", (46, 72, 84), {"detail": "water", "scale_m": 12.0, "contrast": 0.08, "specular": 0.6}),
    ("asphalt_road", "asphalt road", (62, 62, 64), {"detail": "asphalt", "scale_m": 0.6, "contrast": 0.12}),
    ("asphalt_lot", "asphalt lot", (78, 78, 80), {"detail": "asphalt", "scale_m": 0.6, "contrast": 0.12}),
    ("concrete", "concrete", (150, 148, 140), {"detail": "concrete", "scale_m": 1.0, "contrast": 0.08}),
    ("roof_dark", "dark roof", (90, 84, 80), {"detail": "concrete", "note": "under buildings; drawn as pavement"}),
    ("roof_light", "light roof", (140, 138, 132), {"detail": "concrete", "note": "under buildings; drawn as pavement"}),
    ("gravel", "gravel", (132, 122, 104), {"detail": "gravel", "scale_m": 0.8, "contrast": 0.2}),
]


def legend_entries():
    out = []
    for i, ((name, color), (key, sname, base, shade)) in enumerate(zip(C.MATERIALS, SHADING)):
        assert name == sname, (name, sname)
        out.append({"id": i, "key": key, "name": name, "palette_rgb": list(color), "render_rgb": list(base),
                    "shader": shade})
    out.append({"id": NODATA, "key": "nodata", "name": "no data", "palette_rgb": [0, 0, 0], "transparent": True,
                "shader": {"detail": "fallback", "note": "draw the sim's own ground shading"}})
    return out


def sources_block(cfg, used, years, nlcd_meta):
    return [
        {"name": "USDA NAIP (National Agriculture Imagery Program), 4-band", "role": "classified imagery (not shipped)",
         "license": "Public domain (USDA Farm Service Agency)",
         "access": "Microsoft Planetary Computer STAC collection 'naip' (COG range reads, first overview)",
         "years_used": {str(k): v for k, v in sorted(years.items(), reverse=True)},
         "items_used": sorted(used), "dates": sorted({u["datetime"][:10] for u in used.values()})},
        {"name": "OpenStreetMap", "role": "roads, buildings, parking, water, woods masks",
         "license": "ODbL 1.0", "attribution": "© OpenStreetMap contributors",
         "url": "https://www.openstreetmap.org/copyright",
         "extract": f"Overpass API, region bbox, {time.strftime('%Y-%m-%d', time.gmtime(os.path.getmtime(cpath(cfg, 'osm.json'))))}"},
        {"name": "NLCD 2021 Land Cover (MRLC / USGS)", "role": "weak forest and crop prior",
         "license": "Public domain", "access": (nlcd_meta or {}).get("url")},
        {"name": "US Census Bureau TIGERweb county boundary", "role": "region boundary and tile selection",
         "license": "Public domain"},
    ]


# ------------------------------------------------------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m avt.region")
    ap.add_argument("cmd", choices=["prepare", "work", "cut", "package", "status", "all"])
    ap.add_argument("config")
    ap.add_argument("outdir", nargs="?")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    cfg["_path"] = a.config
    if a.cmd in ("prepare", "all"):
        prepare(cfg)
    if a.cmd in ("work", "all"):
        work(cfg, a.workers, a.limit)
    if a.cmd in ("cut", "all"):
        cut(cfg)
    if a.cmd in ("package", "all"):
        if not a.outdir:
            ap.error("package needs OUTDIR")
        package(cfg, a.outdir)
    if a.cmd == "status":
        print(json.dumps(status(cfg)))


if __name__ == "__main__":
    main()
