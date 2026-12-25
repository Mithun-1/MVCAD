"""Width of a vessel that a reviewer traced (edits/trunks.json), along its whole line (step 08).

Read segment by segment, a diving vessel looks like a string of beads: where another vessel lies before or behind it, or where a
branch leaves, one short segment reads far too wide. Real vessels do not do that. From the surface to its far end an arteriole or a
venule only gets narrower, a little at every branch (lab rules 1 to 3). So a traced vessel is read as a whole: cuts every STEP um
along its line give the width across the depth of the stack, which is sharp, and how much deeper than wide the vessel is, taken
over a long stretch because the depth is blurred. An artery is round; veins near the surface can be pressed flat. Through these goes the closest line that never widens on the way out (least sum
of absolute differences, so beads do not pull at it).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from . import lumen

STEP = 3            # um between two cuts
SHAPE = 150         # um of the vessel over which depth / width is taken
ROUND = {'A': (.8, 1.2), 'V': (.7, 2.5), None: (.7, 1.5)}      # what depth / width of an artery, a vein and any other vessel can be
START = 10, 40, 1.25     # um that a line which leaves another vessel still runs in its light; the first so many um are at most so many times wider than what follows
SOFT = 12.          # um, a step in the width is spread over so much
NEAR = 4.           # um between a segment and the line it belongs to
BEAD = 1.25, 40     # a stretch so many times wider than the result, and so long (um), is named in the log
FLIP = .5           # a line that starts at no other traced vessel may run towards the surface: it does if that fits so much better


def falling(y, w):
    """the closest line to y (weights w, least sum of absolute differences) that never rises"""
    def middle(b):
        v, u = np.concatenate([x[0] for x in b]), np.concatenate([x[1] for x in b])
        k = np.argsort(v)
        return v[k][np.searchsorted(np.cumsum(u[k]), .5 * u.sum())]
    B = []                                               # blocks: value, parts
    for v, u in zip(y, w):
        B.append((v, [(np.array([v]), np.array([u]))]))
        while len(B) > 1 and B[-1][0] > B[-2][0]:
            part = B[-2][1] + B[-1][1]
            part = [(np.concatenate([x[0] for x in part]), np.concatenate([x[1] for x in part]))]
            B[-2:] = [(middle(part), part)]
    return np.concatenate([np.full(sum(len(x[0]) for x in p), v) for v, p in B])


def profile(s, side, deep, length, root=True, kind=None):
    """diameter at every um of a line of that length from cuts at the places s (width across, depth without the smear): it never
    rises along the line, or never falls when the line does not start at another vessel and that fits far better"""
    long = np.abs(s[:, None] - s) <= SHAPE / 2
    ratio = np.array([np.median((deep / side)[k]) for k in long]).clip(*ROUND[kind])
    k = (lumen.SPREAD * side) ** 2 / ((lumen.SPREAD * side) ** 2 + (lumen.ERR / 2) ** 2)      # many cuts tell the depth better than one
    y = np.log(side * np.sqrt(1 + k * (ratio - 1)))
    fit = _outwards(s, y)
    if not root:
        back = _outwards(s[-1] - s[::-1], y[::-1])[::-1]
        if np.abs(y - back).sum() < FLIP * np.abs(y - fit).sum():
            fit = back
    return np.exp(ndi.gaussian_filter1d(np.interp(np.arange(length), s, fit), SOFT, mode='nearest')), np.exp(y)


def _outwards(s, y):
    fit = falling(y, np.ones(len(y)))
    k = min(int(np.searchsorted(s, s[0] + START[1])), len(s) - 1)
    if s[k] - s[0] < 1.5 * START[1]:                         # only a short stretch is so wide: the vessel that it leaves
        fit[:k] = np.minimum(fit[:k], fit[k] + np.log(START[2]))
    return fit


def read(V, lines, smear, threads=4):
    """lines: [(name, P at every um with the half width as 4th column, starts at another traced vessel, 'A', 'V' or None)] -> per line
    the diameter at every um and the readings (place, diameter), or None where too few cuts could be read"""
    def one(x):
        name, P, root, kind = x
        half = ndi.median_filter(P[:, 3], 41, mode='nearest')
        out = []
        for i in range(START[0] if root and len(P) > 4 * START[0] else 2, len(P) - 2, STEP):
            lo = max(i - 30, 0)
            c = lumen.cuts(V, P[lo:i + 31, :3], np.array([i - lo]), float(np.clip(2 * half[i], 4, 40)))
            if len(c):
                a, b = lumen.swept(c, smear)
                if a[0] > 2:
                    out.append((i, a[0], max(b[0], .5 * a[0]) if c[0, 6] > .1 else b[0]))
        if len(out) < max(3, .15 * len(P) / STEP):
            return None
        s, a, b = np.array(out, float).T
        D, y = profile(s, a, b, len(P), root, kind)
        return D, s, y
    with ThreadPoolExecutor(threads) as ex:
        return list(ex.map(one, lines))


def segments(lines, axis_of, n):
    """which segments (points axis_of(q), q < n) lie on which line -> {q: (line, first place, last place)}"""
    at = np.concatenate([np.full(len(P), k) for k, (_, P, *_) in enumerate(lines)])
    place = np.concatenate([np.arange(len(P)) for _, P, *_ in lines])
    tree = cKDTree(np.concatenate([P[:, :3] for _, P, *_ in lines]))
    out = {}
    for q in range(n):
        d, i = tree.query(axis_of(q))
        k = at[i]
        best = np.bincount(k).argmax()
        on = (k == best) & (d < NEAR)
        if on.mean() > .8:
            out[q] = int(best), int(place[i[on]].min()), int(place[i[on]].max())
    return out


def traced(V, lines, smear, axis_of, M, log):
    """readings M of the segments on traced lines, replaced by the width of the whole vessel there. Returns {segment: radius}"""
    if not lines:
        return {}
    R = read(V, lines, smear)
    new, was = {}, []
    for q, (k, i, j) in segments(lines, axis_of, len(M)).items():
        if R[k] is None:
            continue
        r = float(np.exp(np.log(R[k][0][i:j + 1]).mean())) / 2
        if np.isfinite(M[q]['r']):
            was.append(M[q]['r'] / r)
        new[q] = r
    beads = []
    for (name, P, *_), x in zip(lines, R):
        if x is None:
            continue
        D, s, y = x
        wide = ndi.median_filter(y, 2 * (BEAD[1] // STEP // 2) + 1, mode='nearest') > BEAD[0] * D[s.astype(int)]
        lab, m = ndi.label(wide)
        for b in range(1, m + 1):
            k = np.nonzero(lab == b)[0]
            if s[k[-1]] - s[k[0]] >= BEAD[1]:
                c = int(s[k[len(k) // 2]])
                beads.append((name, np.round(P[c, :3]).astype(int).tolist(), int(s[k[-1]] - s[k[0]]), round(float(np.median(y[k])), 1), round(float(D[c]), 1)))
    log('traced vessels read as a whole: %d of %d, %d segments; reading of the single segment / width there, pct 5/50/95' % (sum(x is not None for x in R), len(R), len(new)),
        np.percentile(was, [5, 50, 95]).round(2).tolist() if was else '-')
    for (name, P, *_), x in zip(lines, R):
        if x is not None:
            log('  %s: %d um long, %s um from start to end' % (name, len(P), ' '.join('%.1f' % d for d in x[0][np.linspace(0, len(P) - 1, 6).astype(int)])))
    log('  not read:', [n for (n, *_), x in zip(lines, R) if x is None])
    log('  LOOK: the image shows them wider there than nearer the surface (vessel, place z y x in the volume, um long, read, taken):', beads)
    return new


def widen(D, wish, lines, axis_of, ends, log):
    """edits/widen.json: arterioles and venules made wider than the image shows them, because the tissue shrank in the preparation or lost
    its blood pressure. {"curve": {"A": [[0, 0], [8, 15.9]], "V": [...]}, "from_um": 6.5, "same": 0.7}: a vessel of that type in
    trunks.json gets the width that the line through these points (imaged, new) gives, and beyond the last point as many um more as
    there. A vessel that is not in trunks.json gets it too where it carries such a vessel on: it meets it, and is at least from_um wide
    and `same` times as wide in the image; and so on from vessel to vessel, up to another one or an opening. Everything else keeps
    its width: capillaries, side branches, and wide pieces that end among capillaries, where the wall would have to go from 20 to 4 um
    in one joint. ends: the two nodes of every segment. Changes the diameters D; returns the segments it changed"""
    def bent(d, c):
        x, y = np.array(c, float).T
        return np.interp(d, x, y) + np.maximum(d - x[-1], 0)
    curve, was = wish['curve'], np.array(D, float)
    kind = np.full(len(D), '-')
    for q, (k, *_) in (segments(lines, axis_of, len(D)) if lines else {}).items():
        kind[q] = lines[k][3] if lines[k][3] in curve else '-'
    on, at = kind != '-', {}
    for q, e in enumerate(ends):
        for n in e:
            at.setdefault(int(n), []).append(q)
    todo = sorted(np.nonzero(on)[0].tolist(), key=lambda q: -was[q])
    while todo:
        q = todo.pop(0)
        for n in ends[q]:
            for j in at[int(n)]:
                if kind[j] == '-' and was[j] >= max(wish.get('from_um', 6.5), wish.get('same', .7) * was[q]):
                    kind[j] = kind[q]
                    todo.append(j)
    n = 1
    while n:                                                 # what ends among vessels that stay as they are is no part of the way
        tip = [q for q in np.nonzero(~on & (kind != '-'))[0]
               if any(len(at[int(e)]) > 1 and all(kind[j] == '-' for j in at[int(e)] if j != q) for e in ends[q])]
        kind[tip], n = '-', len(tip)
    for c in curve:
        D[kind == c] = bent(was[kind == c], curve[c])
    log('widened on purpose (edits/widen.json), segments and their diameter before -> after, pct 5/50/95:')
    for c in curve:
        for name, k in ((c, on & (kind == c)), (c + ', not traced, carries one on', ~on & (kind == c))):
            if k.any():
                log('  ', name, int(k.sum()), *(np.percentile(x[k], [5, 50, 95]).round(1).tolist() for x in (was, D)))
    k = (kind == '-') & (was >= wish.get('from_um', 6.5))
    log('   other wide pieces, left as they are:', int(k.sum()), np.percentile(was[k], [50, 100]).round(1).tolist() if k.any() else '')
    return set(np.nonzero(np.abs(D - was) > .01)[0].tolist())
