"""Review images for the roads/markings run (scratch-friendly but kept in the repo for reproducibility).

usage: python -m avt.roads_review_run <name> --data DIR --out DIR --dest DIR [--photo] [--crop x0,y0,x1,y1 ...]

Material-map overlays may be published. --photo overlays are private: only use them for non-residential crops.
Crops are given in meters relative to the box's north-west corner (x east, y south), so commands carry no coordinates.
"""
import argparse
import json
import os

import numpy as np
import rasterio
from PIL import Image

from . import roads as R
from . import roads_review as V


def _segments(result):
    segs = []
    for s in result["segments"]:
        segs.append(dict(s, ctrl=np.array(s["ctrl"]), hw=np.array(s["hw"])))
    return segs


def _areas(result):
    from shapely.geometry import MultiPolygon, Polygon
    out = []
    for a in result["areas"]:
        polys = [Polygon(r) for r in a["rings"]]
        out.append(dict(a, poly=polys[0] if len(polys) == 1 else MultiPolygon(polys)))
    return out


def render(name, data, out, dest, photo=False, crops=(), scale=2, tag=None):
    res = json.load(open(f"{out}/{name}.roads.json"))
    with rasterio.open(f"{data}/{name}.tif") as src:
        x0, y0, rm = src.transform.c, src.transform.f, src.res[0]
        if photo:
            base = np.transpose(src.read([1, 2, 3]), (1, 2, 0))
            res_m, sc = rm, 1
        else:
            cls = np.load(f"{data}/{name}.fused.npy")
            base = V.material_rgb(cls)
            res_m, sc = 1.0, scale
            x0, y0 = float(np.ceil(x0)), float(np.floor(y0))
    cv = V.Canvas(base, x0, y0, res_m, sc)
    V.draw_roads(cv, _segments(res), _areas(res), width=2 if photo else 1)
    V.draw_markings(cv, res["line_runs"], res["instances"])
    os.makedirs(dest, exist_ok=True)
    files = []
    kind = "photo" if photo else "material"
    if not crops:
        crops = [None]
    for k, c in enumerate(crops):
        img = cv.img if c is None else cv.crop(x0 + c[0], y0 - c[1], x0 + c[2], y0 - c[3])
        if img.width > 2400:
            img = img.resize((2400, int(img.height * 2400 / img.width)), Image.Resampling.LANCZOS)
        f = f"{dest}/{name}-{tag or 'crop' + str(k)}-{kind}.png"
        img.save(f, optimize=True)
        files.append(f)
    return files


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--photo", action="store_true")
    ap.add_argument("--tag")
    ap.add_argument("--crop", action="append", default=[])
    a = ap.parse_args(argv)
    crops = [tuple(float(v) for v in c.split(",")) for c in a.crop]
    for f in render(a.name, a.data, a.out, a.dest, a.photo, crops, tag=a.tag):
        print(f)


if __name__ == "__main__":
    main()
