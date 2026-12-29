"""Collect detections from every strip into metric polylines, drop duplicates (chunk overlaps, overlapping corridors)
and join pieces that continue each other."""
import os

import numpy as np
from scipy.spatial import cKDTree

from . import corridor as K
from . import detect as Dt


def detect_all(axes, cache, tmpl, log=print):
    pieces = []
    for ax in axes:
        for k in range(int(np.ceil(ax.length / K.CHUNK_M))):
            p = K.strip_path(cache, ax.id, k)
            if not os.path.exists(p):
                continue
            z = np.load(p)
            tr, _ = Dt.detect_strip(z["img"], z["s"], z["u"], tmpl)
            for t in tr:
                xy = ax.to_xy(t["s"], t["u"])
                pieces.append({"xy": xy, "score": t["score"], "axis": ax.id, "chunk": k})
        log(f"detect {ax.id}: {len(pieces)} pieces so far")
    return pieces


def resample(xy, step=1.8):
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    if d[-1] < step:
        return xy
    s = np.arange(0, d[-1] + 1e-6, step)
    return np.column_stack([np.interp(s, d, xy[:, 0]), np.interp(s, d, xy[:, 1])])


def dedupe(pieces, tol=1.3, min_len=20.0):
    """Longest/strongest first; points within tol of an accepted piece are dropped; remaining runs >= min_len kept."""
    order = sorted(pieces, key=lambda p: -(len(p["xy"]) * float(np.mean(p["score"]))))
    kept, pts = [], np.zeros((0, 2))
    tree = None
    for p in order:
        xy = resample(p["xy"])
        sc = np.interp(np.linspace(0, 1, len(xy)), np.linspace(0, 1, len(p["score"])), p["score"])
        free = np.ones(len(xy), bool) if tree is None else tree.query(xy, distance_upper_bound=tol)[0] > tol
        runs, cur = [], []
        for i, f in enumerate(free):
            if f:
                cur.append(i)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        added = False
        for r in runs:
            if len(r) * 1.8 >= min_len:
                kept.append({"xy": xy[r], "score": sc[r]})
                pts = np.vstack([pts, xy[r]])
                added = True
        if added:
            tree = cKDTree(pts)
    return kept


def _dir(xy, at_end, n=8):
    a = xy[-1] - xy[max(0, len(xy) - n)] if at_end else xy[0] - xy[min(len(xy) - 1, n)]
    L = np.hypot(*a)
    return a / L if L > 0 else a


def join(tracks, max_gap=20.0, max_angle_deg=10.0, max_lat=1.2):
    """Join track ends that continue each other (gap <= max_gap, nearly collinear), greedily by gap."""
    tracks = [dict(t) for t in tracks if len(t["xy"]) >= 2]
    n = len(tracks)
    if n < 2:
        return tracks
    cos_lim = np.cos(np.radians(max_angle_deg))
    ends = []          # (track, at_end)
    P, Dv = [], []
    for i, t in enumerate(tracks):
        for at_end in (False, True):
            ends.append((i, at_end))
            P.append(t["xy"][-1] if at_end else t["xy"][0])
            Dv.append(_dir(t["xy"], at_end))
    P, Dv = np.array(P), np.array(Dv)
    pairs = []
    for a, b in cKDTree(P).query_pairs(max_gap):
        ia, ib = ends[a][0], ends[b][0]
        if ia == ib:
            continue
        v = P[b] - P[a]
        gap = float(np.hypot(*v))
        if np.dot(Dv[a], -Dv[b]) < cos_lim:
            continue
        if gap > 0.5:
            if np.dot(v, Dv[a]) < 0 or abs(Dv[a][0] * v[1] - Dv[a][1] * v[0]) > max_lat:
                continue
        pairs.append((gap, a, b))
    pairs.sort()
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    link = {}
    for gap, a, b in pairs:
        if a in link or b in link:
            continue
        ra, rb = find(ends[a][0]), find(ends[b][0])
        if ra == rb:
            continue
        parent[ra] = rb
        link[a] = b
        link[b] = a
    out, used = [], set()
    for i in range(n):
        if i in used:
            continue
        # chain members via the links, then walk from a free end
        comp, stack = set(), [i]
        while stack:
            x = stack.pop()
            if x in comp:
                continue
            comp.add(x)
            for k2 in (2 * x, 2 * x + 1):
                if k2 in link:
                    stack.append(ends[link[k2]][0])
        free = [x for x in comp if (2 * x) not in link or (2 * x + 1) not in link]
        first = free[0] if free else i
        # orient first so its linked end (if any) is at the end
        rev = (2 * first + 1) not in link and (2 * first) in link
        xy, sc = (tracks[first]["xy"][::-1], tracks[first]["score"][::-1]) if rev else (tracks[first]["xy"], tracks[first]["score"])
        out_end = 2 * first + (0 if rev else 1)
        chain_seen = {first}
        while out_end in link:
            nk = link[out_end]
            nt = ends[nk][0]
            if nt in chain_seen:
                break
            chain_seen.add(nt)
            t = tracks[nt]
            if ends[nk][1]:      # entered at its end: reverse
                xy, sc = np.vstack([xy, t["xy"][::-1]]), np.r_[sc, t["score"][::-1]]
                out_end = 2 * nt
            else:
                xy, sc = np.vstack([xy, t["xy"]]), np.r_[sc, t["score"]]
                out_end = 2 * nt + 1
        used |= comp
        out.append({"xy": xy, "score": sc})
    return out


def smooth_xy(xy, win_m=12.0, step=1.8):
    w = int(win_m / step) | 1
    if len(xy) <= w:
        return xy
    pad = w // 2
    k = np.ones(w) / w
    out = np.empty_like(xy)
    for c in range(2):
        ap = np.concatenate([2 * xy[0, c] - xy[pad:0:-1, c], xy[:, c], 2 * xy[-1, c] - xy[-2:-pad - 2:-1, c]])
        out[:, c] = np.convolve(ap, k, mode="valid")
    return out
