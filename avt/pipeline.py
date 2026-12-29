"""End-to-end pilot for one box: fetch NAIP, OSM, NLCD -> classify -> outputs + checks.

usage: python -m avt.pipeline config.json [outdir]
config: {"name": "...", "lat": .., "lon": .., "size_m": 2000}  or {"name", "bbox": [w,s,e,n]}
"""
import hashlib
import json
import os
import sys

import numpy as np
import rasterio
import rasterio.transform
from PIL import Image
from rasterio.warp import Resampling, reproject

from . import classify as C
from . import fetch, vector
from .render import write_outputs

COUNTY_KM2 = 560.0  # example extrapolation target (Warren County, VA); override with "county_km2" in config


def to_1m(tif):
    """Average-resample the NAIP crop to an aligned 1 m grid. Returns rgbn float (4,H,W), crs, transform."""
    with rasterio.open(tif) as src:
        left, bottom, right, top = src.bounds
        x0, y1 = np.ceil(left), np.floor(top)
        w, h = int(np.floor(right - x0)), int(np.floor(y1 - np.ceil(bottom)))
        tr = rasterio.transform.from_origin(x0, y1, 1.0, 1.0)
        dst = np.zeros((4, h, w), np.float32)
        for b in range(4):
            reproject(rasterio.band(src, b + 1), dst[b], dst_transform=tr, dst_crs=src.crs,
                      resampling=Resampling.average)
        return dst / 255.0, src.crs, tr


def confusion(pred_img_only, masks):
    """Percent of each OSM-authoritative class's pixels assigned to each material (image-only classifier)."""
    res = {}
    for name, m in masks.items():
        n = int(m.sum())
        if not n:
            continue
        counts = np.bincount(pred_img_only[m], minlength=12) / n * 100
        res[name] = {"pixels": n, **{C.MATERIALS[i][0]: round(float(counts[i]), 1) for i in range(12) if counts[i] >= 0.05}}
    return res


def run(cfg, outdir="out", datadir="data"):
    name = cfg["name"]
    bbox = tuple(cfg["bbox"]) if "bbox" in cfg else fetch.bbox_from_center(cfg["lat"], cfg["lon"], cfg["size_m"])
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(datadir, exist_ok=True)
    tif = f"{datadir}/{name}.tif"
    meta_p = f"{datadir}/{name}.meta.json"
    if os.path.exists(tif) and os.path.exists(meta_p):
        meta = json.load(open(meta_p))
    else:
        meta = fetch.fetch_crop(bbox, tif)
        json.dump(meta, open(meta_p, "w"), indent=1)
    rgbn, crs, tr = to_1m(tif)
    shape = rgbn.shape[1:]
    osm_p = f"{datadir}/{name}.osm.json"
    osm = json.load(open(osm_p)) if os.path.exists(osm_p) else vector.overpass(bbox, osm_p)
    masks = vector.rasterize_osm(osm, crs, tr, shape)
    nlcd, nlcd_meta = vector.fetch_nlcd(crs, tr, shape, bbox, cache=f"{datadir}/{name}.nlcd.tif")
    img_only = C.classify(rgbn, None, nlcd)
    fused = C.classify(rgbn, masks, nlcd)
    conf = confusion(img_only, {k: masks[k] for k in ("road", "building", "water")})
    conf_fused_note = "fused result uses OSM for these classes, so its agreement is circular and not reported"
    areas = {C.MATERIALS[i][0]: round(float((fused == i).mean() * 100), 2) for i in range(12)}
    sizes = write_outputs(name, outdir, rgbn, fused, shape, (bbox, crs.to_string()), cfg.get("county_km2", COUNTY_KM2))
    report = {"name": name, "bbox_wgs84": list(bbox), "naip": meta, "nlcd": nlcd_meta,
              "osm_elements": len(osm.get("elements", [])), "grid": list(shape),
              "area_percent": areas, "confusion_image_only_vs_osm_percent": conf,
              "note": conf_fused_note, "sizes": sizes}
    json.dump(report, open(f"{outdir}/{name}.report.json", "w"), indent=1)
    np.save(f"{datadir}/{name}.fused.npy", fused)
    np.save(f"{datadir}/{name}.imgonly.npy", img_only)
    return report


if __name__ == "__main__":
    cfg = json.load(open(sys.argv[1]))
    rep = run(cfg, *(sys.argv[2:3]))
    print(json.dumps({k: rep[k] for k in ("area_percent", "confusion_image_only_vs_osm_percent", "sizes")}, indent=1))
