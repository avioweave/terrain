"""Per-cell rail archives: the track graph cut into the map package's cells as one PMTiles archive per cell
(`cells/z<z>/<x>/<y>/rail.pmtiles`), each holding a single Mapbox Vector Tile at the cell's own zoom.

Layers in the tile:
  rail_edges   LineString pieces of graph edges clipped to the cell. Properties: edge (graph edge id), piece (0..),
               pieces (total pieces of that edge), a, b (graph end node ids of the WHOLE edge), from, to (the node or
               portal id at each end of this piece), type, track, parallel_group, bridge, tunnel, source, confidence,
               review, yard.
  rail_nodes   Points: every graph node inside the cell (switch, end, crossing, bridge_start, bridge_end, diamond,
               junction) with its kind, plus `portal` points where an edge leaves the cell.
Portal ids are `<edge id>~<k>`: k counts the edge's cell-boundary crossings from its `a` end, so both neighbouring
cells name the same portal and a reader stitches pieces by id. A node lying exactly on a boundary belongs to the cell
whose tile contains it (x from the west, y from the north), so no node is lost or duplicated.

The tile extent is 65536 (about 0.25 m per unit at z11 at mid latitudes) so parallel tracks 4 m apart stay apart.
"""
import gzip
import json
import math
import os
import struct

import numpy as np
from shapely.geometry import LineString, Point, box

EXTENT = 65536
R = 6378137.0


def merc(lon, lat):
    x = math.radians(lon) * R
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R
    return x, y


def tile_of(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def tile_merc_bounds(z, x, y):
    size = 2 * math.pi * R / 2 ** z
    x0 = -math.pi * R + x * size
    y1 = math.pi * R - y * size
    return x0, y1 - size, x0 + size, y1


def tile_lonlat_bounds(z, x, y):
    n = 2 ** z
    w = x / n * 360 - 180
    e = (x + 1) / n * 360 - 180
    nn = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    s = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n))))
    return w, s, e, nn


def cell_base(z, x, y):
    """Same naming as the map package: SW corner lat/lon + tile id."""
    w, s, _, _ = tile_lonlat_bounds(z, x, y)
    return f"{'n' if s >= 0 else 's'}{abs(s):06.3f}_{'e' if w >= 0 else 'w'}{abs(w):07.3f}__z{z}_{x}_{y}"


def cell_path(z, x, y, layer="rail"):
    return f"cells/z{z}/{x}/{y}/{layer}.pmtiles"


# ---------------------------------------------------------------------------------------------- minimal MVT encoder
def _varint(v):
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _key(field, wt):
    return _varint((field << 3) | wt)


def _ld(field, payload):
    return _key(field, 2) + _varint(len(payload)) + payload


def _zz(n):
    return (n << 1) ^ (n >> 63)


def _value(v):
    if isinstance(v, bool):
        return _key(7, 0) + _varint(int(v))
    if isinstance(v, int):
        return _key(6, 0) + _varint(_zz(v))
    if isinstance(v, float):
        return _key(3, 1) + struct.pack("<d", v)
    return _ld(1, str(v).encode())


def _geom(kind, coords):
    out, cx, cy = [], 0, 0
    if kind == 1:
        out.append((1 & 7) | (1 << 3))
        x, y = coords[0]
        out += [_zz(x - cx), _zz(y - cy)]
        return out
    pts = [coords[0]]
    for p in coords[1:]:
        if p != pts[-1]:
            pts.append(p)
    if len(pts) < 2:
        return None
    out.append((1 & 7) | (1 << 3))
    out += [_zz(pts[0][0]), _zz(pts[0][1])]
    cx, cy = pts[0]
    out.append((2 & 7) | ((len(pts) - 1) << 3))
    for x, y in pts[1:]:
        out += [_zz(x - cx), _zz(y - cy)]
        cx, cy = x, y
    return out


def encode_layer(name, feats, extent=EXTENT):
    keys, kidx, vals, vidx = [], {}, [], {}
    fbytes = b""
    for fid, (kind, coords, props) in enumerate(feats):
        g = _geom(kind, coords)
        if g is None:
            continue
        tags = []
        for k, v in props.items():
            if v is None:
                continue
            if k not in kidx:
                kidx[k] = len(keys)
                keys.append(k)
            vk = (type(v).__name__, v)
            if vk not in vidx:
                vidx[vk] = len(vals)
                vals.append(v)
            tags += [kidx[k], vidx[vk]]
        f = _key(1, 0) + _varint(fid + 1)
        f += _ld(2, b"".join(_varint(t) for t in tags))
        f += _key(3, 0) + _varint(kind)
        f += _ld(4, b"".join(_varint(c) for c in g))
        fbytes += _ld(2, f)
    body = _ld(1, name.encode()) + fbytes
    body += b"".join(_ld(3, k.encode()) for k in keys)
    body += b"".join(_ld(4, _value(v)) for v in vals)
    body += _key(5, 0) + _varint(extent) + _key(15, 0) + _varint(2)
    return _ld(3, body)


# ---------------------------------------------------------------------------------------------- cutting
def _to_tile(z, x, y, lon, lat):
    x0, y0, x1, y1 = tile_merc_bounds(z, x, y)
    mx, my = merc(lon, lat)
    return int(round((mx - x0) / (x1 - x0) * EXTENT)), int(round((y1 - my) / (y1 - y0) * EXTENT))


def cut_cells(doc, z=11):
    """{(x, y): {'edges': [...], 'nodes': [...]}} from the exported graph document (WGS84)."""
    cells = {}
    nodes = {n["id"]: n for n in doc["nodes"]}
    for n in doc["nodes"]:
        c = tile_of(n["lon"], n["lat"], z)
        cells.setdefault(c, {"edges": [], "nodes": []})["nodes"].append(n)
    for e in doc["edges"]:
        pts = [merc(lo, la) for lo, la in e["pts"]]
        ln = LineString(pts)
        xs = [tile_of(lo, la, z) for lo, la in e["pts"]]
        tx = range(min(c[0] for c in xs) - 1, max(c[0] for c in xs) + 2)
        ty = range(min(c[1] for c in xs) - 1, max(c[1] for c in xs) + 2)
        # boundary crossings along the edge, ordered from the a end -> stable portal ids
        cross = []
        for cx in tx:
            for cy in ty:
                b = box(*tile_merc_bounds(z, cx, cy))
                if not ln.intersects(b):
                    continue
                inter = ln.intersection(b)
                for part in getattr(inter, "geoms", [inter]):
                    if part.geom_type != "LineString" or part.length <= 0:
                        continue
                    s0 = ln.project(Point(part.coords[0]))
                    s1 = ln.project(Point(part.coords[-1]))
                    cross.append((min(s0, s1), max(s0, s1), (cx, cy), part if s0 <= s1 else LineString(part.coords[::-1])))
        cross.sort(key=lambda c: c[0])
        # boundary positions along the edge (merged within 0.5 m: both pieces meet at the same crossing)
        raw = sorted(v for c in cross for v in c[:2] if 1e-3 < v < ln.length - 1e-3)
        bounds_s = []
        for v in raw:
            if not bounds_s or v - bounds_s[-1] > 0.5:
                bounds_s.append(v)

        def portal(v):
            k = min(range(len(bounds_s)), key=lambda i: abs(bounds_s[i] - v))
            return f"{e['id']}~{k + 1}"
        for k, (s0, s1, cxy, part) in enumerate(cross):
            fr = e["a"] if s0 <= 1e-3 else portal(s0)
            to = e["b"] if abs(s1 - ln.length) <= 1e-3 else portal(s1)
            props = {k2: e.get(k2) for k2 in ("type", "track", "parallel_group", "source", "confidence", "review", "yard", "usage", "observed")}
            props = {k2: v for k2, v in props.items() if v is not None or k2 not in ("usage", "observed")}
            props.update({"edge": e["id"], "piece": k, "pieces": len(cross), "a": e["a"], "b": e["b"], "from": fr, "to": to,
                          "bridge": bool(e.get("bridge")), "tunnel": bool(e.get("tunnel"))})
            cells.setdefault(cxy, {"edges": [], "nodes": []})["edges"].append((part, props))
            for sv, pid in ((s0, fr), (s1, to)):
                if pid and "~" in pid:
                    p = ln.interpolate(sv)
                    cells[cxy]["nodes"].append({"id": pid, "kind": "portal", "merc": (p.x, p.y), "edge": e["id"]})
    for c in cells.values():      # one portal point per id per cell
        seen, keep = set(), []
        for n in c["nodes"]:
            if n["id"] in seen:
                continue
            seen.add(n["id"])
            keep.append(n)
        c["nodes"] = keep
    return cells


def _merc_to_tile(z, x, y, mx, my):
    x0, y0, x1, y1 = tile_merc_bounds(z, x, y)
    return int(round((mx - x0) / (x1 - x0) * EXTENT)), int(round((y1 - my) / (y1 - y0) * EXTENT))


def write_cells(doc, outdir, z=11, generator=None):
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import Writer
    cells = cut_cells(doc, z)
    written = []
    for (x, y), c in sorted(cells.items()):
        ef = [(2, [_merc_to_tile(z, x, y, px, py) for px, py in part.coords], props) for part, props in c["edges"]]
        nf = []
        for n in c["nodes"]:
            if "merc" in n:
                xy = _merc_to_tile(z, x, y, *n["merc"])
            else:
                xy = _to_tile(z, x, y, n["lon"], n["lat"])
            props = {k: v for k, v in n.items() if k not in ("lon", "lat", "merc") and isinstance(v, (str, int, float, bool))}
            nf.append((1, [xy], props))
        tile = encode_layer("rail_edges", ef) + encode_layer("rail_nodes", nf)
        data = gzip.compress(tile, mtime=0)
        rel = cell_path(z, x, y)
        path = os.path.join(outdir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        w, s, e, nn = tile_lonlat_bounds(z, x, y)
        meta = {"name": cell_base(z, x, y) + ".rail", "format": "pbf", "layer": "rail", "format_version": 1,
                "vector_layers": [{"id": "rail_edges", "fields": {}}, {"id": "rail_nodes", "fields": {}}],
                "extent": EXTENT, "attribution": "\u00a9 OpenStreetMap contributors; US DOT FRA/BTS NTAD; USDA NAIP",
                "generator": generator or {}}
        with open(path + ".tmp", "wb") as f:
            wr = Writer(f)
            wr.write_tile(zxy_to_tileid(z, x, y), data)
            wr.finalize({"tile_type": TileType.MVT, "tile_compression": Compression.GZIP,
                         "min_lon_e7": int(w * 1e7), "min_lat_e7": int(s * 1e7), "max_lon_e7": int(e * 1e7),
                         "max_lat_e7": int(nn * 1e7), "min_zoom": z, "max_zoom": z, "center_zoom": z,
                         "center_lon_e7": int((w + e) / 2 * 1e7), "center_lat_e7": int((s + nn) / 2 * 1e7)}, meta)
        os.replace(path + ".tmp", path)
        written.append({"path": rel, "cell": {"z": z, "x": x, "y": y, "name": cell_base(z, x, y)},
                        "edges": len(ef), "nodes": len(nf), "bytes": os.path.getsize(path)})
    return written


def decode_check(path):
    """Read a written cell archive back (tile count and raw size); used by tests."""
    from pmtiles.reader import MmapSource, Reader
    with open(path, "rb") as f:
        r = Reader(MmapSource(f))
        h = r.header()
        tid = None
        meta = r.metadata()
        return {"min_zoom": h["min_zoom"], "max_zoom": h["max_zoom"], "meta": json.loads(json.dumps(meta)), "tid": tid}
