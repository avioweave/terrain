"""Roads and markings as vector-tile layers in per-cell PMTiles archives (one archive per layer per cell).

Map packages are split into cells: one cell = one z11 Web Mercator tile, the same region-neutral grid the map package
uses for its raster layers. For every cell this writes

    cells/z11/<x>/<y>/roads.pmtiles     layers road_surface, road_center, road_color, paved_area   (z12-z16)
    cells/z11/<x>/<y>/markings.pmtiles  layers marking_line, marking_symbol                      (z16)

Tiles are Mapbox Vector Tiles (extent 4096, gzip), clipped to the tile with a small buffer, in the same z/x/y
pyramid as the rest of the package. Features crossing a tile or cell edge are clipped; every piece keeps the same
feature id (MVT `id`, a stable 53-bit hash of the string `fid` that is also a property), so a renderer can stitch
pieces across tiles and cells. Dashed line pieces carry `s0`, the arclength of the piece start along the full run,
so the dash phase continues across edges. Layer encodings: docs/ROADS.md, "Map package layers".
"""
import gzip
import hashlib
import json
import math
import os

import mapbox_vector_tile
import pyproj
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import transform as shp_transform

CELL_ZOOM = 11
ROADS_ZOOMS = (12, 13, 14, 15, 16)
MARKINGS_ZOOMS = (16,)
EXTENT = 4096
BUFFER = 64                     # tile units of overlap kept around each tile (1.6 %)
ORIGIN = 20037508.342789244     # Web Mercator half circumference (m)
LAYER_FORMAT_VERSION = 1

# lowest zoom at which each class appears (coarser zooms carry fewer roads)
CLASS_MINZOOM = {"motorway": 12, "trunk": 12, "primary": 12, "secondary": 12, "runway": 12, "tertiary": 13,
                 "taxiway": 13, "taxilane": 14, "residential": 14, "unclassified": 14, "living_street": 14,
                 "service": 15}


def feature_id(fid):
    """Stable 53-bit integer id from a string feature id (same everywhere, so pieces stitch across cells)."""
    return int(hashlib.sha1(str(fid).encode()).hexdigest()[:13], 16)


def tile_bounds(z, x, y):
    size = 2 * ORIGIN / (1 << z)
    x0 = -ORIGIN + x * size
    y1 = ORIGIN - y * size
    return x0, y1 - size, x0 + size, y1


def tiles_for(bounds, z):
    x0, y0, x1, y1 = bounds
    size = 2 * ORIGIN / (1 << z)
    tx0, tx1 = int((x0 + ORIGIN) // size), int((x1 + ORIGIN) // size)
    ty0, ty1 = int((ORIGIN - y1) // size), int((ORIGIN - y0) // size)
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            yield tx, ty


def cell_of(z, x, y):
    s = z - CELL_ZOOM
    return (x >> s, y >> s) if s >= 0 else None


def cell_name(cx, cy):
    """Cell file stem: south-west corner lat/lon + z11 tile id, e.g. n38.891_w078.398_z11-578-786.
    If the map-package writer (avt.cells) provides its own naming, that one wins."""
    try:
        from . import cells  # noqa: F401  (provided by the map-package branch when it lands)
        return cells.cell_name(cx, cy)
    except Exception:  # noqa: BLE001
        pass
    x0, y0, _x1, _y1 = tile_bounds(CELL_ZOOM, cx, cy)
    lon = x0 / ORIGIN * 180
    lat = math.degrees(math.atan(math.sinh(y0 / ORIGIN * math.pi)))
    return f"{'n' if lat >= 0 else 's'}{abs(lat):06.3f}_{'e' if lon >= 0 else 'w'}{abs(lon):07.3f}_z{CELL_ZOOM}-{cx}-{cy}"


class LayerTiles:
    """Accumulates clipped features per (z, x, y) for one archive (several MVT layers)."""

    def __init__(self, zooms):
        self.zooms = zooms
        self.tiles = {}            # (z, x, y) -> {layer: [features]}
        self.fields = {}           # layer -> {field: type}

    def add(self, layer, geom, props, fid, minzoom=None, simplify=True, s_line=None, s_factor=1.0):
        for z in self.zooms:
            if minzoom and z < minzoom:
                continue
            unit = 2 * ORIGIN / (1 << z) / EXTENT
            g = geom.simplify(unit * 1.5, preserve_topology=True) if (simplify and z < max(self.zooms)) else geom
            if g.is_empty:
                continue
            for tx, ty in tiles_for(g.bounds, z):
                b = tile_bounds(z, tx, ty)
                buf = BUFFER * unit
                clip = g.intersection(box(b[0] - buf, b[1] - buf, b[2] + buf, b[3] + buf))
                if clip.is_empty or (clip.geom_type in ("Polygon", "MultiPolygon") and clip.area <= 0):
                    continue
                if clip.geom_type == "GeometryCollection":
                    parts = [p for p in clip.geoms if p.geom_type == geom.geom_type]
                    if not parts:
                        continue
                    clip = parts[0] if len(parts) == 1 else type(geom)(parts) if geom.geom_type != "Point" else parts[0]
                p = dict(props)
                if s_line is not None and clip.geom_type in ("LineString", "MultiLineString"):
                    first = clip if clip.geom_type == "LineString" else clip.geoms[0]
                    p["s0"] = round(float(s_line.project(Point(first.coords[0]))) * s_factor, 2)   # ground meters
                # to tile coordinates: x right, y down, 0..EXTENT
                t = affinity.affine_transform(clip, [EXTENT / (b[2] - b[0]), 0, 0, -EXTENT / (b[3] - b[1]),
                                                     -b[0] * EXTENT / (b[2] - b[0]), b[3] * EXTENT / (b[3] - b[1])])
                self.tiles.setdefault((z, tx, ty), {}).setdefault(layer, []).append(
                    {"geometry": t, "properties": p, "id": feature_id(fid)})
        f = self.fields.setdefault(layer, {})
        for k, v in props.items():
            f[k] = "Number" if isinstance(v, (int, float)) and not isinstance(v, bool) else "String"
        f.setdefault("fid", "String")

    def encode(self, key):
        layers = [{"name": name, "features": feats} for name, feats in sorted(self.tiles[key].items())]
        raw = mapbox_vector_tile.encode(layers, default_options={"extents": EXTENT, "y_coord_down": True})
        return gzip.compress(raw, mtime=0)


def write_archives(tiles, archive, out_dir, meta):
    """Group tiles by cell and write cells/z11/<x>/<y>/<archive>.pmtiles (docs/FORMAT.md path rule, the same as the
    rail layer); returns {cell name: {file, bytes, tiles, zooms}}. `out_dir` is the package's cells/ directory."""
    by_cell = {}
    for key in tiles.tiles:
        c = cell_of(*key)
        if c is not None:
            by_cell.setdefault(c, []).append(key)
    os.makedirs(out_dir, exist_ok=True)
    index = {}
    to_ll = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
    for c, keys in sorted(by_cell.items()):
        name = cell_name(*c)
        fn = f"z{CELL_ZOOM}/{c[0]}/{c[1]}/{archive}.pmtiles"
        path = os.path.join(out_dir, fn)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        entries = sorted(keys, key=lambda k: zxy_to_tileid(*k))
        x0, y0, x1, y1 = tile_bounds(CELL_ZOOM, *c)
        (lo0, la0), (lo1, la1) = to_ll(x0, y0), to_ll(x1, y1)
        with open(path, "wb") as f:
            w = Writer(f)
            for k in entries:
                w.write_tile(zxy_to_tileid(*k), tiles.encode(k))
            zs = [k[0] for k in entries]
            header = {"tile_type": TileType.MVT, "tile_compression": Compression.GZIP,
                      "min_lon_e7": int(lo0 * 1e7), "min_lat_e7": int(la0 * 1e7),
                      "max_lon_e7": int(lo1 * 1e7), "max_lat_e7": int(la1 * 1e7),
                      "center_zoom": max(zs), "center_lon_e7": int((lo0 + lo1) / 2 * 1e7),
                      "center_lat_e7": int((la0 + la1) / 2 * 1e7)}
            layer_zooms = {}
            for k in entries:
                for lname in tiles.tiles[k]:
                    lz = layer_zooms.setdefault(lname, [k[0], k[0]])
                    lz[0], lz[1] = min(lz[0], k[0]), max(lz[1], k[0])
            zcount = {}
            for k in entries:
                zcount[str(k[0])] = zcount.get(str(k[0]), 0) + 1
            metadata = dict(meta, name=f"{name} {archive}", format="pbf",
                            # map-package keys (docs/FORMAT.md)
                            map_format="avioweave-map-package", format_version=1, layer=archive,
                            layer_version=LAYER_FORMAT_VERSION, encoding="mvt-gzip",
                            cell={"z": CELL_ZOOM, "x": c[0], "y": c[1], "kind": "cell",
                                  "bounds_wgs84": [lo0, la0, lo1, la1], "sw_corner": [la0, lo0], "name": name},
                            zoom_range=[min(zs), max(zs)], zooms={z: {"tiles": n} for z, n in zcount.items()},
                            missing_tile="use the nearest ancestor tile", license="ODbL-1.0",
                            layer_format_version=LAYER_FORMAT_VERSION,
                            vector_layers=[{"id": ln, "fields": tiles.fields.get(ln, {}), "minzoom": lz[0],
                                            "maxzoom": lz[1]} for ln, lz in sorted(layer_zooms.items())])
            w.finalize(header, metadata)
        index[name] = {"file": fn, "bytes": os.path.getsize(path), "tiles": len(entries),
                       "zooms": [min(zs), max(zs)]}
    return index


# ------------------------------------------------------------------------------------------- building the layers

def _rgb_int(c):
    return (int(c[0]) << 16) | (int(c[1]) << 8) | int(c[2])


# Symbols checked by eye on the pilot boxes and good enough to place in the sim (docs/ROADS.md sections 5 and 6).
# Continental (bar) crosswalks need leaf-off VBMP imagery to be found at all (82 % right at 1 ft, 96 % at 3 in); the
# accessible-parking blue square only holds up on 6 in or sharper imagery (dark blue cars pass at 1 ft). Arrows, stop
# bars, standard crosswalks and words stay out of the package unless asked for; they remain in <box>.roads.json.
PACKAGED_SYMBOLS = ("parking-stall-line", "tiedown-tee", "tiedown-anchor", "isa-blue-box", "hold-short-pattern-a",
                    "crosswalk-continental")
# coarsest imagery (m per pixel) a packaged symbol may come from
SYMBOL_MAX_RES_M = {"isa-blue-box": 0.2}


IMAGERY_CREDIT = {
    "naip": "USDA NAIP (public domain)",
    "vbmp": "Virginia Geographic Information Network (VGIN), VBMP (CC0)",
}


def attribution_for(results):
    """Credit line for the imagery the boxes were measured on (each roads.json records its source)."""
    srcs = sorted({(r.get("naip") or {}).get("source", "naip") for r in results}) or ["naip"]
    return "© OpenStreetMap contributors (ODbL); " + "; ".join(IMAGERY_CREDIT.get(s, s) for s in srcs)


def build_layers(results, out_dir, meta, symbols=PACKAGED_SYMBOLS):
    """results: list of roads.json dicts (one per box). Writes both archives for every touched cell; returns the
    index fragment {cell: {roads: {...}, markings: {...}}}."""
    from .roads import catmull_rom, arclength, normals
    import numpy as np

    roads = LayerTiles(ROADS_ZOOMS)
    marks = LayerTiles(MARKINGS_ZOOMS)
    seen = set()
    for res in results:
        to_m = pyproj.Transformer.from_crs(res["crs"], "EPSG:3857", always_xy=True).transform

        def M(g):
            return shp_transform(to_m, g)

        for s in res["segments"]:
            if s["fid"] in seen:          # same OSM way measured in two overlapping boxes: keep the first
                continue
            seen.add(s["fid"])
            ctrl = np.asarray(s["ctrl"])
            c = catmull_rom(ctrl, 0.5)
            sc = arclength(c)
            s_ctrl = arclength(ctrl)
            s_ctrl = s_ctrl / max(s_ctrl[-1], 1e-9) * sc[-1]
            hw = np.interp(sc, s_ctrl, s["hw"])
            n, _ = normals(c)
            left, right = c - n * hw[:, None], c + n * hw[:, None]
            poly = Polygon(np.vstack([left, right[::-1]])).buffer(0)
            minz = CLASS_MINZOOM.get(s["class"], 15)
            surf = s.get("color", {}).get("surface", "unknown")
            base = {"fid": s["fid"], "class": s["class"]}
            roads.add("road_surface", M(poly), dict(base, surf=surf, measured=int(bool(s.get("measured"))),
                                                    w=s.get("mean_width_m", 0)), s["fid"], minzoom=minz)
            center = LineString(c)
            roads.add("road_center", M(center), dict(base, hw=round(float(np.median(hw)), 2)), s["fid"], minzoom=minz)
            runs = s.get("color", {}).get("runs", [])
            for k, (s0, rgb) in enumerate(runs):
                s1 = runs[k + 1][0] if k + 1 < len(runs) else sc[-1]
                a, b = np.searchsorted(sc, s0), np.searchsorted(sc, s1)
                piece = c[max(0, a - 1):min(len(c), b + 1)]
                if len(piece) >= 2:
                    roads.add("road_color", M(LineString(piece)), dict(base, rgb=_rgb_int(rgb), hex="#%02x%02x%02x" % tuple(rgb),
                                                                        s=float(s0)), f"{s['fid']}:c{k}",
                              minzoom=max(minz, 15))
        for a in res["areas"]:
            polys = [Polygon(r).buffer(0) for r in a["rings"]]
            g = polys[0] if len(polys) == 1 else MultiPolygon([q for q in polys if q.geom_type == "Polygon"])
            roads.add("paved_area", M(g), {"fid": a["fid"], "kind": a["kind"], "refined": int(bool(a["refined"]))},
                      a["fid"], minzoom=14)
        for r in res["line_runs"]:
            line = M(LineString(r["points"]))
            props = {"fid": f"L{r['fid']}", "segment": r["segment"], "style": r["style"], "color": r["color"],
                     "phase": r.get("phase_m", 0.0), "conf": r["confidence"]}
            if r.get("pattern"):
                props.update(dash=round(r["pattern"][0], 3), gap=round(r["pattern"][1], 3))
            # dash phase follows ground meters: Web Mercator lengths are scaled by cos(latitude)
            lat = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform(
                line.centroid.x, line.centroid.y)[1]
            marks.add("marking_line", line, props, f"L{r['fid']}", simplify=False, s_line=line,
                      s_factor=math.cos(math.radians(lat)))
        res_m = (res.get("naip") or {}).get("resolution_m", 0.3)
        for m in res["instances"]:
            if symbols is not None and m["catalog_id"] not in symbols:
                continue
            if symbols is not None and res_m > SYMBOL_MAX_RES_M.get(m["catalog_id"], 99):
                continue
            pt = M(Point(m["x"], m["y"]))
            props = {"fid": f"M{m['fid']}", "cid": m["catalog_id"], "rot": m["bearing"], "scale": m.get("scale", 1.0),
                     "sx": m.get("stretch_x", 1.0), "sy": m.get("stretch_y", 1.0), "color": m["color"],
                     "conf": m["confidence"], "src": m.get("source", "rule")}
            marks.add("marking_symbol", pt, props, f"M{m['fid']}", simplify=False)
    meta = dict(meta, attribution=attribution_for(results))
    idx_roads = write_archives(roads, "roads", out_dir, dict(meta, description="Road outlines, centers, color "
                                                                  "ramps and paved lots/aprons"))
    idx_marks = write_archives(marks, "markings", out_dir, dict(meta, description="Painted line runs and "
                                                                     "catalog marking instances"))
    cells = {}
    for layer, idx in (("roads", idx_roads), ("markings", idx_marks)):
        for cell, v in idx.items():
            cells.setdefault(cell, {})[layer] = v
    return cells
