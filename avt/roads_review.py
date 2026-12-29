"""Review overlays: detected road outlines, lots, line runs and marking instances drawn on a base image.

Public images use the material map (no photo). Photo overlays are for private review only, and only for
non-residential crops (airport, commercial downtown core): see docs/ROADS.md, "Privacy".
"""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import classify as C
from .roads import outline

LINE_COLORS = {"mutcd_white": (255, 255, 255), "mutcd_yellow": (255, 200, 0), "faa_yellow": (255, 200, 0)}


def material_rgb(classes):
    pal = np.array([C.MATERIALS[i][1] for i in range(len(C.MATERIALS))], np.uint8)
    return pal[np.clip(classes, 0, len(pal) - 1)]


class Canvas:
    """A base image with a map->pixel transform (x0, y0 top-left in map units, res m/px)."""

    def __init__(self, rgb, x0, y0, res, scale=1):
        self.img = Image.fromarray(rgb).convert("RGB")
        if scale != 1:
            self.img = self.img.resize((self.img.width * scale, self.img.height * scale), Image.Resampling.NEAREST)
        self.x0, self.y0, self.res = x0, y0, res / scale
        self.draw = ImageDraw.Draw(self.img, "RGBA")

    def px(self, pts):
        pts = np.asarray(pts)
        return [((x - self.x0) / self.res, (self.y0 - y) / self.res) for x, y in pts]

    def crop(self, x0, y0, x1, y1):
        """Crop to a map-unit box (x0 < x1, y1 < y0)."""
        a = self.px([(x0, y0), (x1, y1)])
        return self.img.crop((int(a[0][0]), int(a[0][1]), int(a[1][0]), int(a[1][1])))


def draw_roads(cv, segments, areas, width=2):
    for a in areas:
        polys = [a["poly"]] if a["poly"].geom_type == "Polygon" else list(a["poly"].geoms)
        for p in polys:
            cv.draw.polygon(cv.px(p.exterior.coords), outline=(255, 0, 255, 255), fill=(255, 0, 255, 40))
    for s in segments:
        c, left, right = outline(s, 1.0)
        col = (0, 255, 255, 255) if s.get("measured") else (255, 140, 0, 255)
        cv.draw.line(cv.px(left), fill=col, width=width)
        cv.draw.line(cv.px(right), fill=col, width=width)
        cv.draw.line(cv.px(c), fill=(0, 255, 255, 90), width=1)


def draw_markings(cv, runs, instances, cat=None, font=None):
    font = font or ImageFont.load_default()
    for r in runs:
        col = LINE_COLORS.get(r["color"], (255, 255, 255)) + (255,)
        if r.get("pattern"):
            # draw dashes so solid vs dashed is visible
            pts = np.asarray(r["points"])
            seg = np.hypot(*np.diff(pts, axis=0).T)
            s = np.concatenate([[0], np.cumsum(seg)])
            on, off = r["pattern"]
            t = r.get("phase_m", 0.0)
            while t < s[-1]:
                a, b = t, min(t + on, s[-1])
                xs = np.interp([a, b], s, pts[:, 0])
                ys = np.interp([a, b], s, pts[:, 1])
                cv.draw.line(cv.px(list(zip(xs, ys))), fill=col, width=2)
                t += on + off
        else:
            cv.draw.line(cv.px(r["points"]), fill=col, width=2)
    for m in instances:
        (x, y), = cv.px([(m["x"], m["y"])])
        w, h = m.get("size_m", (2, 2))
        sx = m.get("stretch_x", 1) * m.get("scale", 1)
        sy = m.get("stretch_y", 1) * m.get("scale", 1)
        th = math.radians(m["bearing"])
        corners = []
        for cx, cy in ((-w / 2 * sx, -h / 2 * sy), (w / 2 * sx, -h / 2 * sy), (w / 2 * sx, h / 2 * sy),
                       (-w / 2 * sx, h / 2 * sy)):
            e = cx * math.cos(th) + cy * math.sin(th)
            n = -cx * math.sin(th) + cy * math.cos(th)
            corners.append((x + e / cv.res, y - n / cv.res))
        col = (255, 40, 40, 255) if m.get("source") == "catalog" else (40, 255, 40, 255)
        cv.draw.polygon(corners, outline=col)
        # forward tick
        fx, fy = x + math.sin(th) * h / 2 * sy / cv.res, y - math.cos(th) * h / 2 * sy / cv.res
        cv.draw.line([(x, y), (fx, fy)], fill=col, width=1)
        cv.draw.text((x + 4, y + 4), m["catalog_id"].replace("arrow-", "a:"), fill=col, font=font)
