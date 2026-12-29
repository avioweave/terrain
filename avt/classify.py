"""Rule-based material classifier for 4-band NAIP (RGB+NIR) with optional OSM / NLCD priors.

Generic: no place constants. Inputs are float arrays in 0..1 on a common grid.
"""
import numpy as np
from scipy import ndimage as ndi

MATERIALS = [
    ("shadow/unknown", (40, 40, 48)),
    ("grass/lawn", (140, 200, 80)),
    ("forest canopy", (20, 100, 40)),
    ("crop/field", (220, 200, 90)),
    ("bare soil", (170, 120, 80)),
    ("water", (40, 110, 220)),
    ("asphalt road", (80, 80, 90)),
    ("asphalt lot", (110, 110, 125)),
    ("concrete", (200, 200, 200)),
    ("dark roof", (130, 50, 50)),
    ("light roof", (240, 160, 160)),
    ("gravel", (190, 170, 140)),
]
SHADOW, GRASS, FOREST, CROP, SOIL, WATER, ROAD, LOT, CONCRETE, DROOF, LROOF, GRAVEL = range(12)


def features(rgbn):
    """rgbn: (4,H,W) float 0..1. Returns dict of feature rasters."""
    r, g, b, n = rgbn
    bright = (r + g + b) / 3
    chroma = rgbn[:3].max(0) - rgbn[:3].min(0)
    ndvi = (n - r) / np.maximum(n + r, 1e-3)
    mean = ndi.uniform_filter(bright, 5)
    tex = np.sqrt(np.maximum(ndi.uniform_filter(bright ** 2, 5) - mean ** 2, 0))
    nodata = rgbn.max(0) <= 0
    return dict(r=r, g=g, b=b, n=n, bright=bright, chroma=chroma, ndvi=ndvi, tex=tex, nodata=nodata,
                warm=(r - b))


def water_cue(f, min_px=300):
    """Open-water cue: very dark in NIR, dark overall, smooth and non-vegetated after 5 px smoothing, and part of a
    blob of at least min_px pixels. Tuned for precision: looser thresholds caught more pond but also painted
    forest shadows and canopy gaps blue (37 blobs per 4 km2 in a forested box instead of 5; not ground-truthed)."""
    ns, bs, nd = (ndi.uniform_filter(f[k], 5) for k in ("n", "bright", "ndvi"))
    cand = (ns < 0.15) & (bs < 0.30) & (nd < 0.05) & (f["tex"] < 0.02)
    lab, k = ndi.label(cand)
    if not k:
        return cand
    sizes = ndi.sum(cand, lab, range(1, k + 1))
    return np.isin(lab, 1 + np.where(sizes >= min_px)[0])


def majority_filter(idx, size=3, nclass=12):
    """size x size majority (mode) filter; the center pixel's class wins ties."""
    counts = np.stack([ndi.uniform_filter((idx == c).astype(np.float32), size) for c in range(nclass)], 0)
    best = counts.argmax(0).astype(np.uint8)
    center = np.take_along_axis(counts, idx[None].astype(np.intp), 0)[0]
    return np.where(counts.max(0) > center + 1e-4, best, idx).astype(np.uint8)


def classify(rgbn, osm=None, nlcd=None, majority=3):
    """Return uint8 material index raster. osm: dict of bool masks (road, building, water, parking, forest) or None.
    With osm=None the result is image-only (no vector priors) so it can be checked against OSM independently."""
    f = features(rgbn)
    h, w = f["bright"].shape
    out = np.full((h, w), SHADOW, np.uint8)
    bright, chroma, ndvi, tex, warm = f["bright"], f["chroma"], f["ndvi"], f["tex"], f["warm"]
    nl = nlcd if nlcd is not None else np.zeros((h, w), np.uint8)
    nl_forest = np.isin(nl, (41, 42, 43, 90))
    nl_crop = np.isin(nl, (81, 82))
    osm = osm or {}
    z = np.zeros((h, w), bool)
    o_road, o_bld = osm.get("road", z), osm.get("building", z)
    o_water, o_park, o_forest = osm.get("water", z), osm.get("parking", z), osm.get("forest", z)

    veg = ndvi > 0.18
    water_img = water_cue(f)
    shadow = (bright < 0.12) & ~veg

    dense = (bright < 0.33) | (tex > 0.06)
    forest = veg & (dense | nl_forest | o_forest) & ~(nl_crop & (tex < 0.03))
    crop = veg & ~forest & nl_crop & (tex < 0.04)
    grass = veg & ~forest & ~crop
    soil = ~veg & (ndvi > -0.02) & (warm > 0.07) & (chroma > 0.10) & (bright > 0.2)
    gravel = ~veg & ~soil & (warm > 0.03) & (chroma > 0.05) & (bright > 0.40)
    gray = ~veg & ~soil & ~gravel
    dark_gray = gray & (bright < 0.80)
    mid_gray = gravel
    light_gray = gray & (bright >= 0.80)

    out[grass] = GRASS
    out[forest] = FOREST
    out[crop] = CROP
    out[soil] = SOIL
    out[dark_gray] = LOT
    out[mid_gray] = GRAVEL
    out[light_gray] = CONCRETE
    out[water_img & ~veg] = WATER
    out[shadow & ~water_img] = SHADOW

    if osm:
        # OSM is authoritative for non-vegetated pixels it covers (canopy overhang stays vegetation)
        nonveg = ~veg
        roof = o_bld & nonveg & ~shadow
        out[roof & (bright < 0.50)] = DROOF
        out[roof & (bright >= 0.50)] = LROOF
        out[o_bld & shadow] = DROOF
        road = o_road & nonveg & ~o_bld
        out[road & (bright < 0.82)] = ROAD
        out[road & (bright >= 0.82)] = CONCRETE
        park = o_park & nonveg & ~o_bld & ~o_road
        out[park & (bright < 0.82)] = LOT
        out[park & (bright >= 0.82)] = CONCRETE
        out[o_water & nonveg & ~o_bld] = WATER
    out[f["nodata"]] = SHADOW
    return majority_filter(out, majority) if majority else out


def mode_downsample(idx, k, nclass=12):
    """Majority class in k x k blocks (shape cropped to a multiple of k)."""
    h, w = (idx.shape[0] // k) * k, (idx.shape[1] // k) * k
    blocks = idx[:h, :w].reshape(h // k, k, w // k, k).transpose(0, 2, 1, 3).reshape(h // k, w // k, k * k)
    counts = np.stack([(blocks == c).sum(-1) for c in range(nclass)], -1)
    return counts.argmax(-1).astype(np.uint8)
