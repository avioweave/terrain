"""Fetch a bbox crop of the newest 4-band NAIP (RGB+NIR) via Planetary Computer STAC + COG range reads."""
import hashlib
import json
import math
import os

import numpy as np
import planetary_computer
import pystac_client
import rasterio
import rasterio.transform
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"


def bbox_from_center(lat, lon, size_m):
    """Return (west, south, east, north) in WGS84 for a square of size_m meters."""
    dlat = size_m / 2 / 111320.0
    dlon = size_m / 2 / (111320.0 * math.cos(math.radians(lat)))
    return (lon - dlon, lat - dlat, lon + dlon, lat + dlat)


def naip_items(bbox):
    """All NAIP items intersecting bbox, newest first."""
    cat = pystac_client.Client.open(STAC, modifier=planetary_computer.sign_inplace)
    items = list(cat.search(collections=["naip"], bbox=bbox).items())
    if not items:
        raise RuntimeError("no NAIP coverage for bbox")
    items.sort(key=lambda i: str(i.datetime), reverse=True)
    return items


def fetch_crop(bbox, out_tif):
    """Mosaic the newest NAIP year over bbox (COG range reads only), write a GeoTIFF; return metadata."""
    items = naip_items(bbox)
    year = items[0].datetime.year
    items = [i for i in items if i.datetime.year == year]
    with rasterio.open(items[0].assets["image"].href) as s0:
        crs, res = s0.crs, s0.res[0]
    left, bottom, right, top = transform_bounds("EPSG:4326", crs, *bbox)
    w, h = int(round((right - left) / res)), int(round((top - bottom) / res))
    transform = rasterio.transform.from_origin(left, top, res, res)
    mosaic = np.zeros((4, h, w), np.uint8)
    used = []
    for it in items:
        href = it.assets["image"].href
        with rasterio.open(href) as src:
            if src.crs != crs:
                continue
            win = from_bounds(left, bottom, right, top, transform=src.transform)
            win = win.round_offsets().round_lengths()
            data = src.read(window=win, boundless=True, fill_value=0, out_shape=(4, h, w))
        empty = mosaic.max(axis=0) == 0
        mosaic[:, empty] = data[:, empty]
        used.append({"item_id": it.id, "datetime": str(it.datetime), "source_url": href.split("?")[0]})
    profile = dict(driver="GTiff", height=h, width=w, count=4, dtype="uint8", crs=crs,
                   transform=transform, compress="deflate")
    with rasterio.open(out_tif, "w", **profile) as dst:
        dst.write(mosaic)
    sha = hashlib.sha256(open(out_tif, "rb").read()).hexdigest()
    return {"year": year, "items": used, "crop_sha256": sha, "crop_bytes": os.path.getsize(out_tif),
            "crs": crs.to_string(), "resolution_m": res, "shape": [4, h, w],
            "bbox_wgs84": list(bbox), "nodata_fraction": float((mosaic.max(axis=0) == 0).mean())}


if __name__ == "__main__":
    import sys
    lat, lon, size = float(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3])
    print(json.dumps(fetch_crop(bbox_from_center(lat, lon, size), sys.argv[4]), indent=1))
