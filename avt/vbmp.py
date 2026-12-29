"""Virginia VBMP orthoimagery (VGIN): find tiles, download them, and build a crop on an existing pilot grid.

VBMP (Virginia Base Mapping Program) flies leaf-off orthoimagery every spring for part of the state: 1 ft (0.3048 m)
everywhere it flies, with 6 in and 3 in (0.076 m) upgrades bought by some towns and cities. Four bands (red, green,
blue, near-infrared), delivered as 5000 x 5000 px GeoTIFF tiles in Virginia State Plane (US feet). VGIN publishes the
imagery under CC0 1.0 (docs/sources/state/vgin-vbmp.md). The tiles are downloaded from VGIN's public Box shares, one
link per year; the download tile index tells which tile names cover an area and which share holds them.

usage:
  python -m avt.vbmp tiles --bbox W,S,E,N [--year 2026] [--product "3 inch ortho"]
  python -m avt.vbmp fetch --bbox W,S,E,N --year 2022 --product "3 inch ortho" --dest DIR [--max-gb 20]
  python -m avt.vbmp crop <name> --tiles DIR [DIR...] --grid data/<name>.tif --res 0.15 --data DIR_OUT
      (writes DIR_OUT/<name>.tif + <name>.meta.json on the same CRS and bounds as the NAIP crop, so the OSM extract and
       the 1 m classes of the NAIP run line up; the roads step then reads DIR_OUT like any NAIP box)

Be polite: downloads go one file at a time with a pause; tiles are ~100-140 MB each. Never commit them.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

INDEX = ("https://vginmaps.vdem.virginia.gov/arcgis/rest/services/Download/VBMP_Imagery_Download_Tile_Index/"
         "MapServer/dynamicLayer/query")
# map layer id per flight year in the download tile index (the service hides its layer list; ids read from VGIN's
# "Historic VBMP Imagery Downloads" web map, item 1335b67302da4070a41be478f0c8f791)
INDEX_LAYERS = {2002: 0, 2007: 2, 2011: 5, 2015: 9, 2018: 12, 2022: 15, 2026: 19}
USER_AGENT = "avioweave-terrain (https://github.com/avioweave/terrain)"
BOX = "https://virginiagov.box.com"
CREDIT = "Virginia Geographic Information Network (VGIN), Virginia Base Mapping Program (VBMP), CC0 1.0"
NOTE_54_1_402 = ("Any determination of topography or contours, or any depiction of physical improvements, property "
                 "lines or boundaries is for general information only and shall not be used for the design, "
                 "modification, or construction of improvements to real property or for flood plain determination.")


def _get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def tiles(bbox, year=None, product=None):
    """Tile records {Name, Year, Product, Scale, TIF_Download} intersecting bbox (WGS84), all years or one."""
    years = [year] if year else sorted(INDEX_LAYERS)
    out = []
    for y in years:
        lid = INDEX_LAYERS[y]
        q = {"layer": json.dumps({"id": lid, "source": {"type": "mapLayer", "mapLayerId": lid}}),
             "geometry": ",".join(str(v) for v in bbox), "geometryType": "esriGeometryEnvelope", "inSR": 4326,
             "spatialRel": "esriSpatialRelIntersects", "outFields": "Name,Year,Product,Scale,TIF_Download",
             "returnGeometry": "false", "f": "json"}
        d = json.loads(_get(INDEX + "?" + urllib.parse.urlencode(q)))
        if "error" in d:
            raise RuntimeError(f"tile index {y}: {d['error']}")
        out += [f["attributes"] for f in d.get("features", [])]
    if product:
        out = [t for t in out if t.get("Product") == product]
    return out


# ------------------------------------------------------------------------------------------------ Box shares

def _box_folder(shared, folder_id=None, page=1):
    url = f"{BOX}/s/{shared}" + (f"/folder/{folder_id}" if folder_id else "") + f"?page={page}"
    html = _get(url).decode("utf-8", "replace")
    time.sleep(1.0)
    m = re.search(r"Box\.postStreamData\s*=\s*(\{.*?\});\s*</script>", html, re.S)
    if not m:
        raise RuntimeError(f"unexpected Box page layout: {url}")
    return json.loads(m.group(1))["/app-api/enduserapp/shared-folder"]


def box_list(shared, folder_id=None):
    items, page = [], 1
    while True:
        d = _box_folder(shared, folder_id, page)
        items += d["items"]
        if page >= d.get("pageCount", 1):
            return items
        page += 1


def box_find(shared, names, log=print):
    """Walk a year's share (region / scale / block folders) and return {file name: (file id, size)} for the
    requested tile names (any extension). VBMP names look like DO_N17_5071_21NW.2022: zone N17, block 50 (the
    3-digit folder holds the scale: 050 = 3 in, 100 = 6 in, 200 = 1 ft)."""
    want = {n.lower() for n in names}
    blocks = {}
    for n in names:
        m = re.match(r"DO_(N|S)(\d\d)_(\d)(\d)", n, re.I)
        if m:
            blocks.setdefault((m.group(1).upper(), f"{m.group(1).upper()}{m.group(2)}_{m.group(3)}{m.group(4)}"),
                              set()).add(n.lower())
    found = {}
    top = box_list(shared)
    for (ns, block), _ in blocks.items():
        region = [i for i in top if i["type"] == "folder" and i["name"].lower().startswith(
            "north" if ns == "N" else "south")]
        for r in region:
            for scale in box_list(shared, r["id"]):
                if scale["type"] != "folder":
                    continue
                for b in box_list(shared, scale["id"]):
                    if b["type"] != "folder" or not b["name"].upper().startswith(block):
                        continue
                    for f in box_list(shared, b["id"]):
                        stem = f["name"].rsplit(".", 1)[0].lower()
                        if f["type"] == "file" and stem in want:
                            found[f["name"]] = (f["id"], f.get("itemSize"))
                    log(f"  {r['name']}/{scale['name']}/{b['name']}: {len(found)} files so far")
    return found


def fetch(bbox, year, dest, product=None, max_gb=20.0, log=print):
    recs = tiles(bbox, year, product)
    if not recs:
        raise RuntimeError("no VBMP tiles for that area / year / product")
    shares = {r["TIF_Download"].rstrip("/").rsplit("/", 1)[-1] for r in recs}
    names = sorted({r["Name"] for r in recs})
    log(f"{len(names)} tiles, share(s) {sorted(shares)}")
    os.makedirs(dest, exist_ok=True)
    total = 0
    for shared in shares:
        files = box_find(shared, names, log=log)
        size = sum(s or 0 for _, s in files.values())
        if size / 1e9 > max_gb:
            raise RuntimeError(f"{size / 1e9:.1f} GB is over the {max_gb} GB cap")
        for fname, (fid, fsize) in sorted(files.items(), key=lambda kv: (not kv[0].endswith(".tfw"), kv[0])):
            p = os.path.join(dest, fname)
            if os.path.exists(p) and (not fsize or os.path.getsize(p) == fsize):
                continue
            url = f"{BOX}/index.php?rm=box_download_shared_file&shared_name={shared}&file_id=f_{fid}"
            subprocess.run(["curl", "-sfL", "--retry", "3", "-A", USER_AGENT, "-o", p + ".part", url], check=True)
            os.replace(p + ".part", p)
            with open(p, "rb") as f:
                sha = hashlib.sha256(f.read()).hexdigest()
            with open(os.path.join(dest, "SHA256SUMS"), "a") as f:
                f.write(f"{sha}  {fname}\n")
            total += os.path.getsize(p)
            log(f"  {fname} {os.path.getsize(p) / 1e6:.0f} MB")
            time.sleep(2.0)
    return total


# ------------------------------------------------------------------------------------------------------ crop

def crop(name, tile_dirs, grid_tif, res, data_out, year=None, bbox=None, crs=None, log=print):
    """Average-resample every VBMP tile that touches the grid crop into a 4-band GeoTIFF with the grid's CRS and
    bounds at `res` m. Writes data_out/<name>.tif and <name>.meta.json (same keys as avt.fetch).
    Without a grid, give bbox (WGS84) and a metric crs (e.g. "EPSG:26917", UTM 17N)."""
    import math

    import numpy as np
    import rasterio
    import rasterio.crs
    import rasterio.transform
    from rasterio.warp import Resampling, reproject, transform_bounds

    if grid_tif:
        with rasterio.open(grid_tif) as g:
            crs, (left, bottom, right, top) = g.crs, g.bounds
    else:
        crs = rasterio.crs.CRS.from_user_input(crs)
        l, b, r_, t = transform_bounds("EPSG:4326", crs, *bbox)
        left, bottom = math.floor(l / res) * res, math.floor(b / res) * res
        right, top = math.ceil(r_ / res) * res, math.ceil(t / res) * res
    w, h = int(round((right - left) / res)), int(round((top - bottom) / res))
    tr = rasterio.transform.from_origin(left, top, res, res)
    out = np.zeros((4, h, w), np.uint8)
    used = []
    paths = sorted(os.path.join(d, f) for d in tile_dirs for f in os.listdir(d) if f.lower().endswith(".tif"))
    for p in paths:
        with rasterio.open(p) as src:
            if src.count < 4:
                continue
            b = transform_bounds(src.crs, crs, *src.bounds)
            if b[0] > right or b[2] < left or b[1] > top or b[3] < bottom:
                continue
            tmp = np.zeros((4, h, w), np.uint8)
            for k in range(4):
                reproject(rasterio.band(src, k + 1), tmp[k], dst_transform=tr, dst_crs=crs,
                          resampling=Resampling.average, src_nodata=None, dst_nodata=0)
            fill = (out.max(axis=0) == 0) & (tmp.max(axis=0) > 0)
            out[:, fill] = tmp[:, fill]
            used.append({"item_id": os.path.basename(p), "source_res_m": round(src.res[0] * 0.3048006, 4)})
            log(f"  {os.path.basename(p)}: {fill.mean() * 100:.1f} % of the crop")
    profile = dict(driver="GTiff", height=h, width=w, count=4, dtype="uint8", crs=crs, transform=tr,
                   compress="deflate", tiled=True, blockxsize=512, blockysize=512, BIGTIFF="IF_SAFER")
    os.makedirs(data_out, exist_ok=True)
    tif = os.path.join(data_out, f"{name}.tif")
    with rasterio.open(tif, "w", **profile) as dst:
        dst.write(out)
    with open(tif, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    m = re.search(r"\.(\d{4})\.tif$", used[0]["item_id"]) if used else None
    meta = {"source": "vbmp", "year": year or (int(m.group(1)) if m else None), "items": used,
            "credit": CREDIT, "note": NOTE_54_1_402, "crop_sha256": sha, "crop_bytes": os.path.getsize(tif),
            "crs": crs.to_string(), "resolution_m": res, "shape": [4, h, w],
            "bbox_wgs84": list(transform_bounds(crs, "EPSG:4326", left, bottom, right, top)),
            "nodata_fraction": float((out.max(axis=0) == 0).mean())}
    with open(os.path.join(data_out, f"{name}.meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("tiles", "fetch"):
        p = sub.add_parser(c)
        p.add_argument("--bbox", required=True, help="west,south,east,north (WGS84)")
        p.add_argument("--year", type=int)
        p.add_argument("--product", help='e.g. "3 inch ortho" or "12 inch ortho"')
        if c == "fetch":
            p.add_argument("--dest", required=True)
            p.add_argument("--max-gb", type=float, default=20.0)
    p = sub.add_parser("crop")
    p.add_argument("name")
    p.add_argument("--tiles", nargs="+", required=True)
    p.add_argument("--grid", help="the NAIP crop GeoTIFF whose CRS and bounds are reused")
    p.add_argument("--bbox", help="instead of --grid: west,south,east,north (WGS84) ...")
    p.add_argument("--crs", default="EPSG:26917", help="... and a metric CRS for it (default UTM 17N)")
    p.add_argument("--res", type=float, default=0.15)
    p.add_argument("--data", required=True)
    p.add_argument("--year", type=int)
    a = ap.parse_args(argv)
    if a.cmd in ("tiles", "fetch"):
        bbox = [float(v) for v in a.bbox.split(",")]
        if a.cmd == "tiles":
            for t in tiles(bbox, a.year, a.product):
                print(json.dumps(t))
        else:
            if not a.year:
                sys.exit("--year is required for fetch")
            print(f"{fetch(bbox, a.year, a.dest, a.product, a.max_gb) / 1e9:.2f} GB downloaded")
    else:
        if not a.grid and not a.bbox:
            sys.exit("crop needs --grid or --bbox")
        bbox = [float(v) for v in a.bbox.split(",")] if a.bbox else None
        meta = crop(a.name, a.tiles, a.grid, a.res, a.data, a.year, bbox=bbox, crs=a.crs)
        print(json.dumps({k: meta[k] for k in ("year", "resolution_m", "shape", "nodata_fraction", "crop_bytes")}))


if __name__ == "__main__":
    main()
