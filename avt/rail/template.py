"""Learn the region's track cross-section template from mapped, isolated OSM tracks."""
import os

import numpy as np

from . import corridor as K
from . import detect as Dt


def mapped_su(axis, tracks):
    """{track index: (s, u)} for mapped tracks that run through this axis' strip."""
    out = {}
    for i, t in enumerate(tracks):
        if t.get("dup_of_osm") or t["geom"].distance(axis.line) > float(axis.half.max()):
            continue
        s, u = axis.su(t["geom"])
        if len(s) >= 5:
            out[i] = (s, u)
    return out


def template_samples(axes, tracks, cache, every_m=6.0, max_samples=6000, min_gap=8.0):
    samples = []
    for ax in axes:
        su = mapped_su(ax, tracks)
        nchunks = int(np.ceil(ax.length / K.CHUNK_M))
        osm = {i: v for i, v in su.items() if tracks[i]["source"] == "osm" and not tracks[i]["disused"]}
        if not osm:
            continue
        for k in range(nchunks):
            p = K.strip_path(cache, ax.id, k)
            if not os.path.exists(p):
                continue
            z = np.load(p)
            img, s, u = z["img"], z["s"], z["u"]
            L, _, _ = Dt.bands(img)
            A = Dt._shear_mean(L, 0.0, Dt.LONG_HALF_ROWS)
            for i, (ts, tu) in osm.items():
                m = (ts >= s[0] + 8) & (ts <= s[-1] - 8)
                for sv, uv in list(zip(ts[m], tu[m]))[::int(every_m)]:
                    near = [np.min(np.abs(ou[np.abs(os_ - sv) < 3] - uv)) for j, (os_, ou) in su.items()
                            if j != i and np.any(np.abs(os_ - sv) < 3)]
                    if near and min(near) < min_gap:
                        continue
                    row = int(round((sv - s[0]) / K.DS))
                    j0 = int(round((uv - u[0]) / K.DU))
                    if 0 <= row < A.shape[0] and img[:, row, j0].max() > 0:
                        samples.append((A[row], j0))
            if len(samples) >= max_samples:
                return samples
    return samples


def learn(axes, tracks, cache):
    smp = template_samples(axes, tracks, cache)
    tmpl, used = Dt.learn_template(smp)
    return tmpl, {"samples": len(smp), "aligned": used}
