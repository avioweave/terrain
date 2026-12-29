"""Straightened NAIP strips along each axis: pixel (i, j) = band values at arc length s_i, lateral offset u_j.

The strip is sampled from NAIP COGs by range reads (Planetary Computer `naip` collection), bilinear, at DS metres
along and DU metres across. Strips are cached as compressed .npz under the cache dir (uint8, 4 bands: R, G, B, NIR);
they are derived imagery: keep them local, never commit or publish them, delete them when done (`cache_bytes` /
`prune_cache` enforce a size cap).
"""
import os
import time

import numpy as np
import planetary_computer
import pystac_client
import rasterio
from rasterio.windows import from_bounds
from scipy.ndimage import map_coordinates

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
DS = 0.6
DU = 0.3
CHUNK_M = 300.0


class Naip:
    """Newest NAIP year over a bbox; reads metric windows from every item and mosaics them."""

    def __init__(self, bbox_wgs84, epsg):
        cat = pystac_client.Client.open(STAC)
        items = list(cat.search(collections=["naip"], bbox=bbox_wgs84).items())
        if not items:
            raise RuntimeError("no NAIP coverage")
        year = max(i.datetime.year for i in items)
        self.items = [i for i in items if i.datetime.year == year]
        self.year = year
        self.epsg = epsg
        self._bounds = {}
        self._signed_at = 0
        self._hrefs = {}

    def hrefs(self):
        if time.time() - self._signed_at > 1800:
            self._hrefs = {i.id: planetary_computer.sign(i.assets["image"].href) for i in self.items}
            self._signed_at = time.time()
        return self._hrefs

    def item_ids(self):
        return [i.id for i in self.items]

    def read(self, left, bottom, right, top, res=0.3):
        """(4, h, w) uint8 mosaic of the window in self.epsg, plus its transform origin (left, top) and res."""
        w = int(np.ceil((right - left) / res))
        h = int(np.ceil((top - bottom) / res))
        out = np.zeros((4, h, w), np.uint8)
        for iid, href in self.hrefs().items():
            for k in range(3):
                try:
                    with rasterio.open(href) as src:
                        if src.crs.to_epsg() != self.epsg:
                            break
                        b = src.bounds
                        if b.right <= left or b.left >= right or b.top <= bottom or b.bottom >= top:
                            break
                        win = from_bounds(left, bottom, right, top, transform=src.transform).round_offsets().round_lengths()
                        data = src.read(window=win, boundless=True, fill_value=0, out_shape=(4, h, w))
                    empty = out.max(axis=0) == 0
                    out[:, empty] = data[:, empty]
                    break
                except Exception:  # noqa: BLE001
                    self._signed_at = 0
                    time.sleep(3 * (k + 1))
        return out, (left, top, res)


def sample_chunk(naip, axis, s0, s1):
    """Straightened strip for s in [s0, s1): returns (img (4, ns, nu) uint8, s array, u array)."""
    hw = float(np.max(axis.half[(axis.s >= s0 - 2) & (axis.s <= s1 + 2)])) if axis.length > 0 else 40.0
    s = np.arange(s0, s1, DS)
    u = np.arange(-hw, hw + 1e-6, DU)
    p, _, nr = axis.at(s)
    X = p[:, None, 0] + nr[:, None, 0] * u[None, :]
    Y = p[:, None, 1] + nr[:, None, 1] * u[None, :]
    pad = 2.0
    left, right, bottom, top = X.min() - pad, X.max() + pad, Y.min() - pad, Y.max() + pad
    img, (l0, t0, res) = naip.read(left, bottom, right, top)
    rows = (t0 - Y) / res - 0.5
    cols = (X - l0) / res - 0.5
    out = np.empty((4, len(s), len(u)), np.uint8)
    for b in range(4):
        out[b] = np.clip(map_coordinates(img[b].astype(np.float32), [rows, cols], order=1, mode="constant", cval=0), 0, 255)
    # mask lateral offsets outside the local half width (the strip is as wide as the widest station in the chunk)
    halfs = np.interp(s, axis.s, axis.half)
    outside = np.abs(u)[None, :] > halfs[:, None]
    out[:, outside] = 0
    return out, s, u


def strip_path(cache, axis_id, k):
    return os.path.join(cache, "strips", f"{axis_id}_{k:04d}.npz")


def load_or_sample(naip, axis, cache, k):
    path = strip_path(cache, axis.id, k)
    if os.path.exists(path):
        z = np.load(path)
        return z["img"], z["s"], z["u"]
    s0 = k * CHUNK_M
    s1 = min(axis.length, s0 + CHUNK_M + 12.0)      # small overlap so tracks link across chunks
    img, s, u = sample_chunk(naip, axis, s0, s1)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    np.savez_compressed(path + ".tmp.npz", img=img, s=s, u=u)
    os.replace(path + ".tmp.npz", path)
    return img, s, u


def cache_bytes(cache):
    tot = 0
    for root, _, files in os.walk(cache):
        for f in files:
            tot += os.path.getsize(os.path.join(root, f))
    return tot


def prune_cache(cache, cap_bytes):
    """Delete the oldest strips until the cache is under cap_bytes."""
    d = os.path.join(cache, "strips")
    if not os.path.isdir(d):
        return 0
    files = sorted((os.path.getmtime(os.path.join(d, f)), os.path.join(d, f)) for f in os.listdir(d))
    tot = cache_bytes(cache)
    removed = 0
    for _, f in files:
        if tot <= cap_bytes:
            break
        sz = os.path.getsize(f)
        os.remove(f)
        tot -= sz
        removed += 1
    return removed
