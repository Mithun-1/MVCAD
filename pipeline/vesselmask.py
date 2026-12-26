"""Vessel mask from raw brightness when small vessels are much dimmer than big ones (step 01, --detect local).

One brightness level cannot fit such a stack (Kim lab STPT: capillaries about 2,000 counts, penetrating vessels 20,000,
tissue 200): a high level loses the capillaries, a low one swells every vessel. Here every vessel is cut at half of
its own brightness:

* floor: tissue median + FLOOR x noise of each slice (noise from the darker half, so vessels do not count);
* body: over the floor and over half of the brightest voxel within 3 um, so the width follows the vessel itself. The glow
  10 um outside a very bright vessel is left out: the place it climbs to in CLIMB steps uphill is over BRIGHT x noise
  (no capillary is) and over 1 / GLOW times as bright, and no ridge is within 2 um;
* ridge: over the floor and the crest of a thin tube (two strongly negative second derivatives). It carries a dim
  capillary up to the wall of a bright vessel, where the half-brightness rule alone would leave a gap; the flank of a
  big vessel is no crest and stays out;
* pieces of the two together are kept when they hold a voxel over the seed level (SEED x noise).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy import ndimage as ndi

FLOOR, SEED = 5.0, 9.0
SIGMA = 1.5          # um, scale of the crest filter: capillaries of 3 to 7 um
BRIGHT, GLOW = 250., .5
CLIMB = 8            # steps uphill, 1 to 1.7 um each
MARGIN = 12          # planes a slab needs on each side


def slice_noise(b, tissue):
    """(median, noise) of the background-subtracted slice b inside the tissue"""
    x = b[tissue][::7]
    if x.size < 500:
        return np.nan, np.nan
    med = float(np.median(x))
    low = x[x <= med]
    return med, 1.4826 * float(np.median(med - low))


def fill_levels(a, width=15):
    """smooth a per-slice value along the stack; slices without tissue take the nearest value"""
    a = np.asarray(a, float)
    ok = np.isfinite(a)
    if not ok.any():
        raise ValueError('no tissue found in the stack')
    a = np.interp(np.arange(len(a)), np.nonzero(ok)[0], a[ok])
    return ndi.uniform_filter1d(ndi.median_filter(a, 5, mode='nearest'), width, mode='nearest')


def crest(b, where, threads=1):
    """minus the middle eigenvalue of the Hessian at scale SIGMA (x SIGMA^2), only at `where`; 0 elsewhere"""
    ij = [(i, j) for i in range(3) for j in range(i, 3)]

    def second(k):
        o = [0, 0, 0]
        o[k[0]] += 1
        o[k[1]] += 1
        return ndi.gaussian_filter(b, SIGMA, order=o)[where].astype(np.float64)
    with ThreadPoolExecutor(threads) as ex:
        H = dict(zip(ij, ex.map(second, ij)))
    q = (H[0, 0] + H[1, 1] + H[2, 2]) / 3
    p2 = (H[0, 0] - q) ** 2 + (H[1, 1] - q) ** 2 + (H[2, 2] - q) ** 2 + 2 * (H[0, 1] ** 2 + H[0, 2] ** 2 + H[1, 2] ** 2)
    p = np.sqrt(np.maximum(p2 / 6, 1e-30))
    a, d, f = (H[0, 0] - q) / p, (H[1, 1] - q) / p, (H[2, 2] - q) / p
    x, y, z = H[0, 1] / p, H[0, 2] / p, H[1, 2] / p
    r = np.clip((a * (d * f - z * z) - x * (x * f - z * y) + y * (x * z - d * y)) / 2, -1, 1)
    phi = np.arccos(r) / 3
    top = q + 2 * p * np.cos(phi)
    bottom = q + 2 * p * np.cos(phi + 2 * np.pi / 3)
    out = np.zeros(b.shape, np.float32)
    out[where] = np.maximum(-(3 * q - top - bottom), 0) * SIGMA ** 2
    return out


def hilltop(b, where):
    """brightness of the voxel reached from each voxel of `where` in CLIMB steps to the brightest neighbour; 0 elsewhere"""
    at = np.flatnonzero(where)
    val = b.ravel()[at]
    pos = np.stack(np.unravel_index(at, b.shape))
    best, to = val.copy(), at.copy()
    shape = np.array(b.shape)[:, None]
    flat = b.ravel()
    for o in np.ndindex(3, 3, 3):
        o = np.array(o)[:, None] - 1
        if not o.any():
            continue
        q = pos + o
        ok = ((q >= 0) & (q < shape)).all(0)
        i = np.ravel_multi_index(q[:, ok], b.shape)
        x = flat[i]
        up = x > best[ok]
        k = np.flatnonzero(ok)[up]
        best[k], to[k] = x[up], i[up]
    row = np.full(b.size, -1, np.int32)
    row[at] = np.arange(len(at), dtype=np.int32)
    nxt = row[to]                        # a brighter neighbour is over the floor too
    nxt = np.where(nxt < 0, np.arange(len(at)), nxt)
    for _ in range(int(np.log2(CLIMB))):
        nxt = nxt[nxt]
    out = np.zeros(b.shape, np.float32)
    out.ravel()[at] = val[nxt]
    return out


def candidates(b, med, noise, threads=1):
    """b: smoothed, background-subtracted slab; med, noise per plane -> (vessel candidates, seeds), bool"""
    med = np.asarray(med, np.float32)[:, None, None]
    noise = np.asarray(noise, np.float32)[:, None, None]
    over = b > med + FLOOR * noise
    body = over & (b > .5 * ndi.maximum_filter(b, 7))
    c = crest(b, over, threads)
    ridge = (c > noise) & (c > .5 * ndi.maximum_filter(c, 5))
    top = hilltop(b, over)
    body &= (top < BRIGHT * noise) | (b > GLOW * top) | ndi.binary_dilation(ridge, iterations=2)
    return body | ridge, b > med + SEED * noise


def vessel_mask(b, tissue, min_object=500):
    """whole-volume version (small stacks and tests); step 01 runs the same parts slab by slab for big ones"""
    lv = [slice_noise(b[z], tissue[z]) for z in range(len(b))]
    med, noise = (fill_levels([x[k] for x in lv]) for k in (0, 1))
    m, seed = candidates(b, med, noise)
    lab, n = ndi.label(m)
    keep = np.zeros(n + 1, bool)
    keep[np.unique(lab[seed])] = True
    keep[0] = False
    m = keep[lab]
    m = ndi.binary_closing(m, ndi.generate_binary_structure(3, 1)) | m
    m = ndi.binary_fill_holes(m)
    lab, n = ndi.label(m)
    keep = np.bincount(lab.ravel()) >= min_object
    keep[0] = False
    return keep[lab]
