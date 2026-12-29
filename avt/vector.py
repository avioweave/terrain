"""OSM (Overpass, ODbL) and NLCD (public domain) rasters aligned to a NAIP crop grid."""
import json
import math
import os
import time

import numpy as np
import rasterio
import rasterio.features
import rasterio.transform
import requests
from rasterio.warp import Resampling, reproject, transform_bounds
from shapely.geometry import LineString, Polygon, mapping
from shapely.ops import transform as shp_transform
import pyproj

USER_AGENT = os.environ.get(
    "AVT_USER_AGENT", "avioweave-terrain/0.1.0 (+https://github.com/avioweave/terrain)")
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]

ROAD_WIDTH_M = {"motorway": 12, "trunk": 11, "primary": 10, "secondary": 8, "tertiary": 7,
                "residential": 6, "unclassified": 6, "service": 4, "living_street": 5}


def overpass(bbox, cache, timeout=90):
    w, s, e, n = bbox
    q = f"""[out:json][timeout:{timeout}][maxsize:1073741824];
(way["highway"]({s},{w},{n},{e});way["building"]({s},{w},{n},{e});
 way["natural"="water"]({s},{w},{n},{e});way["waterway"]({s},{w},{n},{e});
 way["landuse"="reservoir"]({s},{w},{n},{e});way["amenity"="parking"]({s},{w},{n},{e});
 way["natural"="wood"]({s},{w},{n},{e});way["landuse"="forest"]({s},{w},{n},{e});
 relation["natural"="water"]({s},{w},{n},{e});relation["landuse"="reservoir"]({s},{w},{n},{e});
 relation["waterway"="riverbank"]({s},{w},{n},{e}););
out geom;"""
    last = None
    for url in OVERPASS * 2:
        try:
            r = requests.post(url, headers={"User-Agent": USER_AGENT}, data={"data": q}, timeout=timeout + 60)
            r.raise_for_status()
            data = r.json()
            json.dump(data, open(cache, "w"))
            return data
        except Exception as ex:  # noqa: BLE001
            last = ex
            time.sleep(20)
    raise RuntimeError(f"overpass failed: {last}")


def relation_polygon(el):
    """Polygon(s) of a multipolygon relation from `out geom` member geometry (outer rings minus inner rings)."""
    from shapely.ops import polygonize, unary_union
    rings = {"outer": [], "inner": []}
    for m in el.get("members", []):
        if m.get("type") != "way" or not m.get("geometry"):
            continue
        pts = [(g["lon"], g["lat"]) for g in m["geometry"] if g]
        if len(pts) >= 2:
            rings["inner" if m.get("role") == "inner" else "outer"].append(LineString(pts))
    if not rings["outer"]:
        return None
    outer = unary_union(list(polygonize(unary_union(rings["outer"]))))
    if rings["inner"]:
        inner = unary_union(list(polygonize(unary_union(rings["inner"]))))
        outer = outer.difference(inner)
    return outer


def rasterize_osm(osm, crs, transform, shape):
    """Return dict of boolean masks: road, building, water, parking (OSM authoritative classes)."""
    to_crs = pyproj.Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    buckets = {"road": [], "building": [], "water": [], "parking": [], "forest": []}
    for el in osm.get("elements", []):
        if el.get("type") == "relation":
            # multipolygon water (rivers drawn as areas are relations: a 15 m centerline buffer misses most of a river)
            g = relation_polygon(el)
            if g is not None and not g.is_empty:
                buckets["water"].append(shp_transform(to_crs, g))
            continue
        if el.get("type") != "way" or "geometry" not in el:
            continue
        t = el.get("tags", {})
        pts = [(g["lon"], g["lat"]) for g in el["geometry"]]
        if len(pts) < 2:
            continue
        closed = pts[0] == pts[-1] and len(pts) >= 4
        if "building" in t and closed:
            buckets["building"].append(shp_transform(to_crs, Polygon(pts)))
        elif t.get("amenity") == "parking" and closed:
            buckets["parking"].append(shp_transform(to_crs, Polygon(pts)))
        elif (t.get("natural") == "water" or t.get("landuse") == "reservoir") and closed:
            buckets["water"].append(shp_transform(to_crs, Polygon(pts)))
        elif "waterway" in t and t["waterway"] in ("river", "stream", "canal"):
            wdt = 15 if t["waterway"] == "river" else 3
            buckets["water"].append(shp_transform(to_crs, LineString(pts)).buffer(wdt / 2))
        elif t.get("natural") == "wood" or t.get("landuse") == "forest":
            if closed:
                buckets["forest"].append(shp_transform(to_crs, Polygon(pts)))
        elif "highway" in t and t["highway"] in ROAD_WIDTH_M and t.get("area") != "yes":
            if t.get("tunnel") in ("yes", "building_passage") or t.get("covered") == "yes":
                continue
            wdt = ROAD_WIDTH_M[t["highway"]]
            buckets["road"].append(shp_transform(to_crs, LineString(pts)).buffer(wdt / 2, cap_style=2))
    out = {}
    for k, geoms in buckets.items():
        if geoms:
            out[k] = rasterio.features.rasterize([(mapping(g), 1) for g in geoms if not g.is_empty],
                                                 out_shape=shape, transform=transform, dtype="uint8").astype(bool)
        else:
            out[k] = np.zeros(shape, bool)
    return out


NLCD_COLORS = {11: (70, 107, 159), 21: (222, 197, 197), 22: (217, 146, 130), 23: (235, 0, 0), 24: (171, 0, 0),
               31: (179, 172, 159), 41: (104, 171, 95), 42: (28, 95, 44), 43: (181, 197, 143),
               52: (204, 184, 121), 71: (223, 223, 194), 81: (220, 217, 57), 82: (171, 108, 40),
               90: (184, 217, 235), 95: (108, 159, 184)}
NLCD_WMS = "https://www.mrlc.gov/geoserver/mrlc_display/NLCD_{year}_Land_Cover_L48/wms"


def fetch_nlcd(crs, transform, shape, bbox, year=2021, cache=None):
    """NLCD land-cover codes (30 m, MRLC WMS, public domain) resampled nearest onto the grid; (None, None) on failure."""
    import io
    w, s, e, n = bbox
    px = max(64, int((e - w) * 111320 * math.cos(math.radians((s + n) / 2)) / 30) + 1)
    py = max(64, int((n - s) * 111320 / 30) + 1)
    params = dict(service="WMS", version="1.1.1", request="GetMap", layers=f"NLCD_{year}_Land_Cover_L48", styles="",
                  srs="EPSG:4326", bbox=f"{w},{s},{e},{n}", width=px, height=py, format="image/geotiff")
    url = NLCD_WMS.format(year=year)
    try:
        r = requests.get(url, params=params, timeout=120)
        r.raise_for_status()
        raw = r.content
    except Exception:  # noqa: BLE001
        return None, None
    if cache:
        open(cache, "wb").write(raw)
    with rasterio.MemoryFile(raw) as mf, mf.open() as src:
        idx = src.read(1)
        cmap = src.colormap(1)
        lut = np.zeros(256, np.uint8)
        for i, (rr, gg, bb, *_a) in cmap.items():
            lut[i] = min(NLCD_COLORS, key=lambda c: sum((a - b) ** 2 for a, b in zip(NLCD_COLORS[c], (rr, gg, bb))))
        codes = lut[idx]
        src_transform, src_crs = src.transform, src.crs
        dst = np.zeros(shape, np.uint8)
        reproject(codes, dst, src_transform=src_transform, src_crs=src_crs, dst_transform=transform,
                  dst_crs=crs, resampling=Resampling.nearest)
    return dst, {"year": year, "url": url + "?layers=" + params["layers"], "resolution_m": 30}
