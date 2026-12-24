"""Cross-section of a vessel read from the raw brightness, with the smear along the depth of the stack taken off.

A cut square to the vessel shows its lumen as the spot around the axis that is brighter than halfway between the vessel and
its surroundings. Volumes are indexed (depth, row, col), 1 um. The microscope smears along depth only: a 4 um capillary within
a slice looks 4 um wide and 8 to 12 um deep. The smear, read from exactly those capillaries, comes off the depth of every spot, in
whatever direction the vessel runs. At half brightness a smear widens a thin vessel a lot and one much wider than itself not at
all, so the cubes of the widths are taken as the sum (within 10% for ellipses of 4 to 60 um). What is left is an ellipse, and the
diameter is that of the circle with the same area. This keeps vessels that are truly wider one way, which a width read
sideways makes too thin. Where a second vessel runs right beside the first, only the part of the spot on its own side of the
dark line between them counts.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from skimage.feature import peak_local_max
from skimage.segmentation import watershed

from .geometry_core import frame, tang

PIX = .5             # um, raster of a cut
SMEAR = 7.           # um, when no capillary tells


def alone(I, M, i, dip=.8):
    """the part of the spot M of a cut I (brightness over the surroundings) that belongs to the vessel at pixel i. Two thin vessels side
    by side make one spot at half brightness, but it is darker between them than dip x the fainter one. A wide vessel has no such valley"""
    J = ndi.gaussian_filter(np.where(np.isfinite(I), I, 0), 1 / PIX)
    top = peak_local_max(J, min_distance=3, labels=M.astype(np.int32), exclude_border=False)
    if len(top) < 2:
        return M
    seed = np.zeros(M.shape, np.int32)
    seed[tuple(top.T)] = np.arange(1, len(top) + 1)
    W = watershed(-J, seed, mask=M)
    high = np.r_[0, J[tuple(top.T)]]
    own = np.arange(len(high))
    pas = {}                                                 # highest pass between two peaks
    for ax in (0, 1):
        w, b = np.moveaxis(W, ax, 0), np.moveaxis(J, ax, 0)
        on = (w[:-1] != w[1:]) & (w[:-1] > 0) & (w[1:] > 0)
        for p, q, v in zip(w[:-1][on].tolist(), w[1:][on].tolist(), np.minimum(b[:-1], b[1:])[on].tolist()):
            k = (min(p, q), max(p, q))
            pas[k] = max(pas.get(k, 0.), v)
    for (p, q), v in sorted(pas.items(), key=lambda z: -z[1]):
        p, q = own[p], own[q]
        if p != q and v > dip * min(high[p], high[q]):
            own[own == (p if high[p] < high[q] else q)] = q if high[p] < high[q] else p
    W = own[W]
    return W == W[i]


def cuts(V, X, at, d, contrast=0.):
    """cuts at the points `at` of the path X (1 um steps) of a vessel about d um wide -> rows (area um2, moments aa, ab, bb as
    squared full widths, depth axis in the cut (2), its length, brightness over the surroundings); cuts whose spot runs out of the frame or lies off the axis are left out"""
    half = max(14., 1.6 * d + 8)
    h = np.arange(-half, half + PIX, PIX)
    a, b = np.meshgrid(h, h, indexing='ij')
    r = np.hypot(a, b)
    inner, near_ = r < max(1.5, .35 * d), max(2., .4 * d)
    T = tang(X, max(3, int(d / 3))) if len(X) > 3 else np.repeat((X[-1:] - X[:1]) / max(np.linalg.norm(X[-1] - X[0]), 1e-6), len(X), 0)
    u, v = frame(T[at])
    out = []
    for n, p in enumerate(X[at]):
        Q = p + a[..., None] * u[n] + b[..., None] * v[n]
        lo = np.maximum(np.floor(Q.reshape(-1, 3).min(0)).astype(int), 0)
        hi = np.minimum(np.floor(Q.reshape(-1, 3).max(0)).astype(int) + 2, V.shape)
        if (hi - lo < 1).any():
            continue
        I = ndi.map_coordinates(np.asarray(V[tuple(slice(*k) for k in zip(lo, hi))], np.float32), np.moveaxis(Q - lo, -1, 0), order=1, cval=np.nan)
        ok = np.isfinite(I)
        if ok[r < .6 * d].mean() < .98:
            continue
        core, bg = np.percentile(I[inner & ok], 75), np.percentile(I[ok], 15)
        if core - bg <= contrast:
            continue
        M = ok & (I > .5 * (core + bg))
        lab, _ = ndi.label(M)
        far = np.where(M, r, np.inf)
        i = np.unravel_index(far.argmin(), r.shape)
        if far[i] > near_:
            continue
        M = lab == lab[i]
        edge = ~ok | ndi.binary_dilation(~ok)
        if M[0].any() or M[-1].any() or M[:, 0].any() or M[:, -1].any() or (M & edge).any() or M.sum() < 8:
            continue                                         # also when it is the shoulder of a big vessel beside it
        if M.sum() * PIX ** 2 > 28:                           # wider than 6 um
            M = alone(I - bg, M, i)
            if M.sum() < 8:
                continue
        C = 16 * np.cov(np.c_[a[M], b[M]].T)              # an ellipse with axes A, B has moments A^2/16, B^2/16
        w = np.array([u[n, 0], v[n, 0]])
        out.append((M.sum() * PIX ** 2, C[0, 0], C[0, 1], C[1, 1], *w, np.hypot(*w), core - bg))
    return np.array(out, float).reshape(-1, 8)


def widths(c):
    """(across the depth axis, along it) of every cut, um"""
    w = c[:, 4:6] / np.maximum(c[:, 6:7], 1e-6)
    n = np.c_[-w[:, 1], w[:, 0]]
    return np.c_[tuple(np.sqrt(np.maximum(c[:, 1] * e[:, 0] ** 2 + 2 * c[:, 2] * e[:, 0] * e[:, 1] + c[:, 3] * e[:, 1] ** 2, 0)) for e in (n, w))]


def blur(groups):
    """smear along depth, um: how much deeper than wide the capillaries within the slices look"""
    x = []
    for c in groups:
        if np.median(c[:, 6]) > .95:
            s, d = np.median(widths(c), 0)
            if s < 5 and d > s:
                x.append(d ** 3 - s ** 3)
    return float(np.cbrt(np.median(x))) if len(x) >= 20 else SMEAR


def diameters(c, smear):
    """diameter of the circle with the area of each cut, without the smear; at least the narrowest width that the cut shows"""
    aa, ab, bb = c[:, 1:4].T
    least = np.sqrt(np.maximum((aa + bb) / 2 - np.sqrt((aa - bb) ** 2 / 4 + ab ** 2), 0))
    area = np.sqrt(np.maximum(aa * bb - ab ** 2, 0))      # width x width
    across = np.maximum(widths(c)[:, 0], 1e-6)
    m = c[:, 6]
    deep = np.cbrt(np.maximum((area / across) ** 3 - (smear * m) ** 3, 0))
    return np.where(m > .1, np.sqrt(np.maximum(across * deep, least ** 2)), np.sqrt(area))
