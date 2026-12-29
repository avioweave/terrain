"""Track detection in a straightened strip (rows = arc length s every DS m, columns = lateral offset u every DU m).

How a track looks from above at 0.3 m varies (dark wood ties or light concrete ties, fresh or dirty ballast, rail
shadows on one side), so the detector learns the cross-section from the region itself:

1. Along-track averaging: each strip is averaged along ~15 m at 11 small slopes (+-14 degrees), so straight, parallel
   structure (rails, tie ends, ballast edges) survives and random texture (grass, gravel, cars) averages out.
2. Template: starting from a generic "dark tie band between bright ballast" bar, cross-profiles at mapped, isolated
   single tracks are aligned by correlation and averaged (3 rounds), then made symmetric. One template per region.
3. Response: normalized cross-correlation (NCC) of every averaged row with the template, best over slopes, gated by
   low NDVI (no vegetation on the bar); flat windows (contrast under ~4 grey levels) score 0.
4. Peaks per row (>= 3.3 m apart; parallel tracks are ~4-4.6 m center to center) are linked into curves u(s).

Tie spacing (~0.5 m) is finer than two NAIP pixels, so tie texture is not used directly; the rail pair (1.435 m) is
only ~5 pixels and shows up in the learned template when the imagery resolves it.
"""
import numpy as np
from scipy.ndimage import correlate1d, maximum_filter1d, uniform_filter1d

from .corridor import DS, DU

SLOPES = np.linspace(-0.25, 0.25, 11)      # du/ds
LONG_HALF_ROWS = 12                        # 2 * 12 + 1 rows * 0.6 m = 15 m
T_HALF = 10                                # template half width in pixels (3 m)
NDVI_MAX = 0.12
SHOULDER_REL = 0.8                         # shoulder brightness vs the strip median


def _shear_mean(a, k, half):
    """mean over t in [-half, half] of a[i + t, j + k * t * DS / DU] (linear in j, edge rows clamped)."""
    ns, nu = a.shape
    acc = np.zeros_like(a)
    cols = np.arange(nu, dtype="float32")
    for t in range(-half, half + 1):
        rows = np.clip(np.arange(ns) + t, 0, ns - 1)
        sh = k * t * DS / DU
        src = a[rows]
        if abs(sh) < 1e-6:
            acc += src
            continue
        c = cols + sh
        c0 = np.floor(c).astype(int)
        f = (c - c0).astype("float32")
        acc += src[:, np.clip(c0, 0, nu - 1)] * (1 - f) + src[:, np.clip(c0 + 1, 0, nu - 1)] * f
    return acc / (2 * half + 1)


def bar_template():
    x = np.arange(-T_HALF, T_HALF + 1) * DU
    t = np.where(np.abs(x) < 1.2, -1.0, 1.0)
    t[np.abs(x) > 2.4] = 0.0
    return t.astype("float32")


def bands(img):
    R, Gc, B, N = (img[b].astype("float32") for b in range(4))
    L = (R + Gc + B) / 3.0
    ndvi = (N - R) / np.maximum(1.0, N + R)
    return L, ndvi, img.max(axis=0) > 0


def averaged(L, slopes=SLOPES):
    return [(k, _shear_mean(L, k, LONG_HALF_ROWS)) for k in slopes]


def ncc_rows(A, tmpl):
    """NCC of each row of A with tmpl centered at every column (0 where the window is flat)."""
    t = tmpl - tmpl.mean()
    t = (t / max(1e-6, np.sqrt((t * t).sum()))).astype("float32")
    n = len(t)
    num = correlate1d(A, t, axis=1, mode="nearest")
    m = uniform_filter1d(A, n, axis=1, mode="nearest")
    m2 = uniform_filter1d(A * A, n, axis=1, mode="nearest")
    sd = np.sqrt(np.maximum(m2 - m * m, 1e-6) * n)
    out = num / sd
    out[sd < np.sqrt(n) * 4.0] = 0
    return out


def coherence(L, A):
    """Structure energy across u after along-track averaging, relative to before (1 = perfectly straight structure)."""
    def hp(a):
        return a - uniform_filter1d(a, 9, axis=1, mode="nearest")
    e1 = uniform_filter1d(uniform_filter1d(hp(L) ** 2, 8, axis=1), 2 * LONG_HALF_ROWS + 1, axis=0)
    e15 = uniform_filter1d(hp(A) ** 2, 8, axis=1)
    return e15 / np.maximum(e1, 1.0), np.sqrt(e15)


def response(img, tmpl):
    """(score, slope index, raw ncc). score = NCC where the gates pass, else 0."""
    L, ndvi, valid = bands(img)
    best = np.full(L.shape, -1.0, "float32")
    arg = np.zeros(L.shape, np.int8)
    bestA = np.zeros_like(L)
    for ki, (_, A) in enumerate(averaged(L)):
        r = ncc_rows(A, tmpl)
        m = r > best
        best[m] = r[m]
        arg[m] = ki
        bestA[m] = A[m]
    nd = uniform_filter1d(uniform_filter1d(ndvi, 2 * T_HALF + 1, axis=1), 2 * LONG_HALF_ROWS + 1, axis=0)
    # ballast shoulders are among the brightest ground in the strip; tree-shadow edges and dark fields are not
    sh = uniform_filter1d(bestA, 5, axis=1, mode="nearest")
    off = int(round(2.3 / DU))
    shoulder = np.minimum(np.roll(sh, off, axis=1), np.roll(sh, -off, axis=1))
    ref = float(np.median(L[valid])) if valid.any() else 0.0
    score = best.copy()
    score[(nd > NDVI_MAX) | ~valid | (shoulder < SHOULDER_REL * ref)] = 0
    score[:, :T_HALF] = 0
    score[:, -T_HALF:] = 0
    return np.maximum(score, 0), arg, best


def learn_template(samples, rounds=3, search_px=7):
    """samples: list of (averaged luminance row, mapped track column). Returns (symmetric template, profiles used)."""
    tmpl, cnt = bar_template(), 0
    for _ in range(rounds):
        acc, cnt = np.zeros_like(tmpl), 0
        for row, j0 in samples:
            lo, hi = j0 - search_px - T_HALF, j0 + search_px + T_HALF + 1
            if lo < 0 or hi > len(row):
                continue
            seg = row[lo:hi].astype("float32")
            r = ncc_rows(seg[None, :], tmpl)[0]
            r[:T_HALF] = -1
            r[len(seg) - T_HALF:] = -1
            j = int(np.argmax(r))
            if r[j] < 0.5:
                continue
            p = seg[j - T_HALF:j + T_HALF + 1]
            acc += (p - p.mean()) / max(1e-6, p.std())
            cnt += 1
        if cnt < 20:
            break
        t = acc / cnt
        tmpl = ((t + t[::-1]) / 2).astype("float32")
    return tmpl, cnt


def peaks(S, row, thr, min_sep_m=3.3):
    r = S[row]
    w = int(round(min_sep_m / DU)) | 1
    mx = maximum_filter1d(r, size=w, mode="nearest")
    out = []
    for j in np.where((r >= mx) & (r > thr))[0]:
        if 0 < j < len(r) - 1:
            a, b, c = r[j - 1], r[j], r[j + 1]
            den = a - 2 * b + c
            off = 0.5 * (a - c) / den if den < 0 else 0.0
            out.append((j + float(np.clip(off, -0.5, 0.5)), float(b)))
    return out


def link(S, arg, u, s, thr_lo=0.45, thr_hi=0.62, row_step=3, gate_m=0.9, max_gap_m=15.0, min_len_m=30.0, keep=0.55):
    """Curves {s, u, score, slope} (numpy arrays, metres; plus mean_score) from the response S."""
    tracks, live = [], []
    for row in range(0, S.shape[0], row_step):
        cand = [(u[0] + j * DU, val, SLOPES[arg[row, int(round(j))]]) for j, val in peaks(S, row, thr_lo)]
        used = set()
        for t in sorted(live, key=lambda t: -np.mean(t["score"][-10:])):
            sl = np.polyfit(t["s"][-6:], t["u"][-6:], 1)[0] if len(t["s"]) >= 6 else t["slope"][-1]
            pred = t["u"][-1] + sl * (s[row] - t["s"][-1])
            best, bd = None, gate_m
            for ci, c in enumerate(cand):
                if ci not in used and abs(c[0] - pred) < bd:
                    best, bd = ci, abs(c[0] - pred)
            if best is not None:
                used.add(best)
                uu, val, slp = cand[best]
                for k2, v2 in (("s", s[row]), ("u", uu), ("score", val), ("slope", slp)):
                    t[k2].append(float(v2))
        for ci, (uu, val, slp) in enumerate(cand):
            if ci in used or val < thr_hi or any(abs(uu - t["u"][-1]) < 2.5 for t in live):
                continue
            live.append({"s": [float(s[row])], "u": [float(uu)], "score": [float(val)], "slope": [float(slp)]})
        still = []
        for t in live:
            (tracks if s[row] - t["s"][-1] > max_gap_m else still).append(t)
        live = still
    tracks += live
    out = []
    for t in tracks:
        if t["s"][-1] - t["s"][0] < min_len_m or len(t["s"]) < 8:
            continue
        t = {k: np.asarray(v) for k, v in t.items()}
        t["mean_score"] = float(np.mean(t["score"]))
        if t["mean_score"] >= keep:
            out.append(t)
    return out


def detect_strip(img, s, u, tmpl):
    S, arg, _ = response(img, tmpl)
    return link(S, arg, u, s), S
