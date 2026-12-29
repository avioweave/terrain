"""Write pilot outputs: palette PNGs, color-tint WebP, preview HTML, sizes.json."""
import json
import os

import numpy as np
from PIL import Image

from .classify import MATERIALS, mode_downsample


def palette_image(idx):
    im = Image.fromarray(idx, "P")
    pal = []
    for _, c in MATERIALS:
        pal += list(c)
    im.putpalette(pal + [0] * (768 - len(pal)))
    return im


def block_mean(rgb, k):
    h, w = (rgb.shape[0] // k) * k, (rgb.shape[1] // k) * k
    return rgb[:h, :w].reshape(h // k, k, w // k, k, 3).mean((1, 3))


def write_outputs(name, outdir, rgbn, idx1, shape, geo, county_km2):
    rgb = (np.clip(rgbn[:3].transpose(1, 2, 0), 0, 1) * 255).astype(np.uint8)
    sizes = {}

    def save(path, im, **kw):
        im.save(path, **kw)
        sizes[os.path.basename(path)] = os.path.getsize(path)

    p = f"{outdir}/{name}"
    save(f"{p}_material_1m.png", palette_image(idx1), optimize=True)
    save(f"{p}_material_2m.png", palette_image(mode_downsample(idx1, 2)), optimize=True)
    rgbf = rgb.astype(np.float32)
    for k in (4, 8):
        save(f"{p}_tint_{k}m.webp", Image.fromarray(block_mean(rgbf, k).astype(np.uint8)), quality=70, method=6)
    # photo reference for the preview (1 m JPEG; not a deliverable)
    Image.fromarray(rgb).save(f"{p}_photo_1m.jpg", quality=82)
    # colorized material overlay for the preview
    pal = np.array([c for _, c in MATERIALS], np.uint8)
    Image.fromarray(pal[idx1]).save(f"{p}_material_color_1m.png", optimize=True)
    write_preview(name, outdir, rgb.shape[1], rgb.shape[0])
    area_km2 = idx1.shape[0] * idx1.shape[1] / 1e6
    scale = county_km2 / area_km2
    out = {"area_km2": round(area_km2, 3), "county_km2": county_km2, "bytes": sizes,
           "county_extrapolated_mb": {k: round(v * scale / 1e6, 1) for k, v in sizes.items()
                                      if "photo" not in k and "color_1m" not in k}}
    with open(f"{p}_sizes.json", "w") as fh:
        json.dump(out, fh, indent=1)
    return out


def write_preview(name, outdir, w, h):
    legend = "".join(
        f'<li><span style="background:rgb{c}"></span>{n}</li>' for n, c in MATERIALS)
    html = f"""<!doctype html><meta charset=utf-8><title>{name} material preview</title>
<style>body{{margin:0;font:14px system-ui;background:#111;color:#eee}}
#wrap{{position:relative;display:inline-block}}#wrap img{{display:block;max-width:100vw;image-rendering:pixelated}}
#m{{position:absolute;left:0;top:0;width:100%;height:100%;opacity:.6}}
#bar{{padding:8px}}ul{{list-style:none;display:flex;flex-wrap:wrap;gap:6px 14px;margin:6px 0;padding:0}}
li span{{display:inline-block;width:12px;height:12px;margin-right:5px;vertical-align:-1px;border:1px solid #888}}</style>
<div id=bar>Material opacity <input id=o type=range min=0 max=1 step=.01 value=.6>
<ul>{legend}</ul>
<small>Imagery: USDA NAIP (public domain). Roads/buildings/water: &copy; OpenStreetMap contributors (ODbL). Land cover: NLCD (MRLC).</small></div>
<div id=wrap><img src="{name}_photo_1m.jpg"><img id=m src="{name}_material_color_1m.png"></div>
<script>o.oninput=()=>m.style.opacity=o.value</script>"""
    with open(f"{outdir}/{name}_preview.html", "w") as fh:
        fh.write(html)
