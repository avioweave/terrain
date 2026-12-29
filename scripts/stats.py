"""Feature percentiles inside OSM masks for one fetched box: python scripts/stats.py <name>"""
import json
import sys

import numpy as np
from avt import pipeline, vector, classify as C

name = sys.argv[1] if len(sys.argv) > 1 else "front_royal_downtown"
rgbn, crs, tr = pipeline.to_1m(f"data/{name}.tif")
osm = json.load(open(f"data/{name}.osm.json"))
m = vector.rasterize_osm(osm, crs, tr, rgbn.shape[1:])
f = C.features(rgbn)
for k in ("road", "building", "water", "parking"):
    mk = m[k] & (f["ndvi"] < 0.18)
    print(k, mk.sum())
    for q in ("bright", "chroma", "ndvi", "n", "tex"):
        print("  ", q, np.round(np.percentile(f[q][mk], [10, 25, 50, 75, 90]), 3))
v = f["ndvi"] > 0.18
for q in ("bright", "ndvi", "tex"):
    print("veg", q, np.round(np.percentile(f[q][v], [10, 25, 50, 75, 90]), 3))
print("overall bright", np.round(np.percentile(f["bright"], [5, 25, 50, 75, 95]), 3))
