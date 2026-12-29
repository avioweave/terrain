"""Review images for the rail layer.

  photo overlays   NAIP crop with the graph drawn on it. PRIVATE (aerial photo): only rail corridors and yards, never
                   residential close-ups; write them outside the repo (the owner's private review folder).
  material overlays the box's material map (avt.pipeline classes, no photo) with the graph drawn on it: public-safe.

Colors: blue = mapped only (not seen in the imagery), green = mapped and seen, orange = newly detected (needs review),
yellow dots = switches (ringed red when placed by the detector), magenta = bridges, white ticks = level crossings.
"""
import json
import os

import numpy as np
from PIL import Image, ImageDraw

COL = {"mapped": (60, 140, 255), "both": (40, 220, 90), "detected": (255, 140, 0)}


def draw_graph(im, doc, to_px, scale=1.0, focus=None):
    dr = ImageDraw.Draw(im)
    w = max(1, int(round(2 * scale)))
    bridged = {e for b in doc["bridges"] for e in b["edges"]}
    for e in doc["edges"]:
        pts = [to_px(lo, la) for lo, la in e["pts"]]
        if e["id"] in bridged:
            dr.line(pts, fill=(255, 0, 255), width=w + 4)
        dr.line(pts, fill=COL.get(e["source"], (200, 200, 200)), width=w)
    for n in doc["nodes"]:
        x, y = to_px(n["lon"], n["lat"])
        r = 4 * scale
        if n["kind"] == "switch":
            dr.ellipse([x - r, y - r, x + r, y + r], fill=(255, 230, 0), outline=(255, 0, 0) if n.get("placed_by") == "detected" else (0, 0, 0))
        elif n["kind"] == "crossing":
            dr.rectangle([x - r / 2, y - r / 2, x + r / 2, y + r / 2], fill=(255, 255, 255))
        elif n["kind"] == "end":
            dr.rectangle([x - r / 2, y - r / 2, x + r / 2, y + r / 2], outline=(255, 60, 60))
    return im


def photo_overlay(doc, naip, proj, center_xy, size_m, out_png, upscale=2):
    """NAIP crop (RGB) of size_m around center (metric) with the graph drawn; returns the path."""
    cx, cy = center_xy
    h = size_m / 2
    img, (l0, t0, res) = naip.read(cx - h, cy - h, cx + h, cy + h)
    rgb = np.transpose(img[:3], (1, 2, 0))
    im = Image.fromarray(np.ascontiguousarray(rgb)).resize((rgb.shape[1] * upscale, rgb.shape[0] * upscale), Image.LANCZOS)

    def to_px(lo, la):
        x, y = proj.fwd.transform(lo, la)
        return ((x - l0) / res * upscale, (t0 - y) / res * upscale)
    draw_graph(im, doc, to_px, scale=upscale / 2 + 0.5)
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    im.save(out_png)
    return out_png


def material_overlay(doc, material_png, transform, crs, out_png, upscale=2):
    """material_png: color material map written by avt.pipeline (1 m), `transform` its affine (rasterio), crs its CRS."""
    import pyproj
    im = Image.open(material_png).convert("RGB")
    im = im.resize((im.width * upscale, im.height * upscale), Image.NEAREST)
    fwd = pyproj.Transformer.from_crs(4326, crs, always_xy=True)
    inv = ~transform

    def to_px(lo, la):
        x, y = fwd.transform(lo, la)
        c, r = inv * (x, y)
        return (c * upscale, r * upscale)
    draw_graph(im, doc, to_px, scale=upscale / 2 + 0.5)
    im.save(out_png)
    return out_png


def load(path):
    return json.load(open(path))
