"""Cross-section of a vessel read from the raw brightness, with the smear along the depth of the stack taken off.

A cut square to the vessel shows its lumen as the spot around the axis that is brighter than halfway between the vessel and
its surroundings. Volumes are indexed (depth, row, col), 1 um. The microscope smears along depth only: a 4 um capillary
within a slice looks 4 um wide and 8 to 14 um deep. The smear, read from exactly those capillaries, comes off the depth of
every spot, in whatever direction the vessel runs. It adds the same length at every size: over 600 diving vessels of 3 to 25
um in the raw Kim lab stack, whose depth and width must be spread alike, the depth is 10 um more at every quantile. The depth
that is left is only sure to about 2 um, so for a thin vessel the width read sideways counts more, and for a wide one the
depth does. The diameter is that of the circle with the area of the ellipse of these two. This keeps vessels that are truly
wider one way, such as flat surface veins, which a width read sideways makes too thin. Where a second vessel runs right
beside the first, only the part of the spot on its own side of the dark line between them counts.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from skimage.feature import peak_local_max
from skimage.segmentation import watershed

from .geometry_core import frame, tang

PIX = .5             # um, raster of a cut
SMEAR = 7.           # um, when no capillary tells
ERR = 2.             # um, error of a depth without its smear
TILT = 1.5           # a vessel tilted out of the slices shows (part of the depth axis in its cut) ^ this of the smear
SPREAD = .4          # how far the depth of a real vessel is from its width, as a part of it (surface veins 1.7 times, deep vessels 1.2)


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


def swept(c, smear):
    """(across the depth axis, along it) of the lumen in every cut, um, without the smear along depth. A lumen that is swept over the
    smear makes a spot with straight sides, whose moments read it up to 15% too wide"""
    across = np.maximum(widths(c)[:, 0], 1e-6)
    deep = np.sqrt(np.maximum(c[:, 1] * c[:, 3] - c[:, 2] ** 2, 0)) / across
    e, a = smear * c[:, 6] ** TILT, across
    for _ in range(3):
        a = across * np.sqrt((np.pi / 4 * a + e) / (np.pi / 4 * a + e * 4 / 3))
    return a, deep - e


def blur(groups):
    """smear along depth, um: how much deeper than wide the capillaries within the slices look"""
    x = [c for c in groups if np.median(c[:, 6]) > .95 and np.median(widths(c)[:, 0]) < 5]
    if len(x) < 20:
        return SMEAR
    s = SMEAR
    for _ in range(4):
        s += float(np.median([np.median(np.subtract(*swept(c, s)[::-1])) for c in x]))
    return s


def diameters(c, smear):
    """diameter of the circle with the area of each cut, without the smear"""
    aa, ab, bb = c[:, 1:4].T
    a, b = swept(c, smear)
    k = (SPREAD * a) ** 2 / ((SPREAD * a) ** 2 + ERR ** 2)
    return np.where(c[:, 6] > .1, np.sqrt(a * np.maximum(a + k * (b - a), .5 * a)), np.sqrt(np.sqrt(np.maximum(aa * bb - ab ** 2, 0))))
