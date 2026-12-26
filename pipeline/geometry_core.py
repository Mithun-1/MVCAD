"""First geometry: sized, smoothed, collision-free centerlines with exits square to the domain faces (volume frame).

Ported from cfd_model/scripts/s4_geometry.py and robust.py (InVivo1, Dec 2026); the algorithms and numbers are the
tuned ones. Module settings (configure()): SHAPE (volume shape), LO/HI (domain faces in volume um), GAP (wall gap
kept between tubes), GEO (network distance below which two points belong together).
"""
from __future__ import annotations

from collections import defaultdict


import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from . import netgraph as ng
from .common import njit, plen, resample
from .netgraph import FACE, endtan

SHAPE = np.array((53, 500, 400))
PAD = 10.0
LO = np.array([-PAD] * 3)
HI = SHAPE - 1 + PAD
GAP = 1.0
RMIN = 1.6
GEO = 3.0
A = np.linspace(0, 2 * np.pi, 16, endpoint=False)


def configure(shape, lo, hi, gap=1.0):
    """volume shape, domain faces (volume um) and wall gap. PAD = the typical margin between image and faces."""
    global SHAPE, LO, HI, GAP, PAD
    SHAPE = np.array(shape)
    LO = np.array(lo, float)
    HI = np.array(hi, float)
    GAP = gap
    PAD = float(np.median(np.r_[-LO, HI - (SHAPE - 1)]))
    ng.configure(shape)


def frame(T):
    r = np.where(np.abs(T[:, :1]) < .9, np.array([[1., 0, 0]]), np.array([[0, 1., 0]]))
    u = np.cross(T, r)
    u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-9)
    return u, np.cross(T, u)


def tang(P, k=3):
    n = len(P)
    i = np.arange(n)
    T = P[np.minimum(n - 1, i + k)] - P[np.maximum(0, i - k)]
    L = np.linalg.norm(T, axis=1, keepdims=True)
    T = T / np.maximum(L, 1e-6)
    T[L[:, 0] < 1e-6] = [1, 0, 0]
    return T


CONE = np.deg2rad(np.linspace(-15, 15, 5))


def across(T):
    """directions across the vessel within 15 deg of the slice plane, 5 to each side: (n, 10, 3). The microscope
    blurs along depth, so a ray tilted towards depth reads a vessel wider than it is in the slices."""
    u, v = frame(T)      # u is horizontal (perpendicular to depth) unless the vessel runs along depth
    a = np.r_[CONE, CONE + np.pi]
    return np.cos(a)[None, :, None] * u[:, None] + np.sin(a)[None, :, None] * v[:, None]


def fwhm(V, P, rguess, rmax=30.):
    """half-maximum radius at every point: the full width at half the peak of the profile across the vessel in the
    slice plane, from the unsmoothed image. Each side's 5 rays and 3 neighbouring points are averaged into one profile;
    half level = midway between the peak (the brightest place of the two profiles, which need not be on the
    centerline) and the mean of the two sides' darkest values; radius = mean of the two sides' crossings.
    Checked against synthetic tubes of known width (tests/pipeline/test_width_reader.py)."""
    out = np.full(len(P), np.nan)
    T = tang(P)
    d = across(T)
    R = np.arange(0, min(rmax, 2.6 * rguess + 5), .25)
    pr = ndi.map_coordinates(V, (P[:, None, None] + d[:, :, None] * R[None, None, :, None]).reshape(-1, 3).T, order=1, mode='nearest').reshape(len(P), d.shape[1], len(R))
    k2 = d.shape[1] // 2
    pr = np.stack([pr[:, :k2].mean(1), pr[:, k2:].mean(1)], 1)
    pr = ndi.uniform_filter1d(pr, 3, axis=0, mode='nearest')
    peak = pr.max(2).max(1)
    bg = pr.min(2).mean(1)
    half = bg + .5 * (peak - bg)
    below = pr < half[:, None, None]
    has = below.any(2)
    k = np.clip(below.argmax(2), 1, len(R) - 1)
    p1 = np.take_along_axis(pr, (k - 1)[..., None], 2)[..., 0]
    p2 = np.take_along_axis(pr, k[..., None], 2)[..., 0]
    r = R[k - 1] + (p1 - half[:, None]) / np.maximum(p1 - p2, 1e-6) * .25
    ok = has.all(1) & (peak > bg)
    out[ok] = r[ok].mean(1)
    return out


A24 = np.linspace(0, 2 * np.pi, 24, endpoint=False)


def ring_r(V, P, rmax=26., sl=5.):
    """second radius estimate: half maximum of the ring-averaged, length-averaged profile"""
    T = tang(P, 5)
    u, v = frame(T)
    R = np.arange(0, rmax, .5)
    d = np.cos(A24)[None, :, None] * u[:, None] + np.sin(A24)[None, :, None] * v[:, None]
    q = (P[:, None, None] + d[:, :, None] * R[None, None, :, None])
    S = np.array(V.shape) - 1
    inb = ((q >= 0) & (q <= S)).all(-1)
    pr = ndi.map_coordinates(V, np.clip(q, 0, S).reshape(-1, 3).T, order=1).reshape(q.shape[:3])
    w = inb.astype(float) * (np.abs(d[:, :, :1]) < .75)
    m = (pr * w).sum(1) / np.maximum(w.sum(1), 1e-6)
    n = w.sum(1) > 3
    num = ndi.gaussian_filter1d(m * n, sl, axis=0, mode='constant')
    den = ndi.gaussian_filter1d(n.astype(float), sl, axis=0, mode='constant')
    m = num / np.maximum(den, 1e-6)
    out = np.full(len(P), np.nan)
    con = np.zeros(len(P))
    for i in range(len(P)):
        p = m[i]
        c = p[:3].mean()
        # background: first place where the profile flattens or turns up
        mn = np.minimum.accumulate(p)
        j = len(p) - 1
        for k in range(4, len(p) - 4):
            if p[k:k + 5].min() >= mn[k] - .02 * (c - mn[k]) and mn[k] < c - .5 * (c - mn[-1]):
                j = k
                break
        bg = mn[j]
        h = .5 * (c + bg)
        b = np.where(p[:j + 1] < h)[0]
        if len(b) and c > bg and b[0] > 0:
            k = b[0]
            out[i] = .5 * (k - 1 + (p[k - 1] - h) / max(p[k - 1] - p[k], 1e-6))
            con[i] = c - bg
    return out, con


FLAT = 2.5, 4.       # um, wall distance: from the first on the area counts, from the second on it alone
RMAX = 45.


def cut(edt, p, t, u, v, reach=55):
    """the voxels of the lumen around p in the plane u, v across t, 1 um apart: offsets from p, and their u and v; None without one"""
    h = np.arange(-reach, reach + 1.)
    a, b = np.meshgrid(h, h, indexing='ij')
    top = np.array(edt.shape) - 1
    q = np.round(p + a[..., None] * u + b[..., None] * v).astype(int)
    M = np.asarray(edt[tuple(np.clip(q, 0, top).reshape(-1, 3).T)]).reshape(a.shape) > 0
    M &= ((q >= 0) & (q <= top)).all(-1)
    M = ndi.binary_opening(M, np.hypot(*np.mgrid[-2:3, -2:3]) <= 2.3)        # capillaries that touch the vessel do not count
    lab, m = ndi.label(M)
    if m:
        near = np.where(M, np.hypot(a, b), np.inf)
        i = np.unravel_index(near.argmin(), M.shape)
        if near[i] < 6:
            a, b = a[lab == lab[i]], b[lab == lab[i]]
            if len(a) > 3:
                return a[:, None] * u + b[:, None] * v, a, b
    return None, None, None


def sections(edt, P, reach=55, every=3., plane=False):
    """cross-sections of the lumen along the path P -> (radius of the circle with the same area, distance from the path to
    the farthest side), one value per point of P, nan where there is no lumen. With plane also half the thickness and the thin
    direction of the cross-section, from the nearest one taken. Surface vessels lie pressed flat in the block
    (15 x 60 to 100 um), and a width across them, or the circle that fits inside, makes such a vessel far too thin."""
    k = np.unique(np.linspace(0, len(P) - 1, max(1, int(plen(P) / every)) + 1).round().astype(int))
    T = tang(P, 5)[k] if len(P) > 3 else np.repeat((P[-1:] - P[:1]) / max(np.linalg.norm(P[-1] - P[0]), 1e-6), len(k), 0)
    u, v = frame(T)
    out = np.full((len(k), 2), np.nan)
    thin = np.full((len(k), 4), np.nan)
    for n, p in enumerate(P[k]):
        Q, a, b = cut(edt, p, T[n], u[n], v[n], reach)
        if Q is not None:
            out[n] = np.sqrt(len(Q) / np.pi), np.percentile(np.hypot(a, b), 98)
            if plane:
                c = np.linalg.eigh(np.cov(a, b))[1][:, 0]
                thin[n] = np.percentile(np.abs(a * c[0] + b * c[1]), 98), *(c[0] * u[n] + c[1] * v[n])
    ok = np.isfinite(out[:, 0])
    if not ok.any():
        return tuple(np.full(len(P), np.nan) for _ in range(2)) + ((np.full(len(P), np.nan), np.full((len(P), 3), np.nan)) if plane else ())
    r = tuple(np.interp(np.arange(len(P)), k[ok], out[ok, c]) for c in (0, 1))
    near = np.nonzero(ok)[0][np.abs(np.arange(len(P))[:, None] - k[ok][None]).argmin(1)] if plane else None
    return r + ((thin[near, 0], thin[near, 1:]) if plane else ())


def near_pairs(X, r, room):
    """(I, K, distance) of all points I < K closer than r + r + room. Searched by classes of radius: few vessels are wide, and
    one search with the widest radius would list hundreds of neighbours of every capillary point"""
    edges = [0., 3., 5., 8., 12., 20., np.inf]
    cls = [k for k in (np.nonzero((r >= a) & (r < b))[0] for a, b in zip(edges[:-1], edges[1:])) if len(k)]
    trees = [cKDTree(X[k]) for k in cls]
    out = []
    for a in range(len(cls)):
        i, k = cls[a][trees[a].query_pairs(2 * r[cls[a]].max() + room, output_type='ndarray')].T
        d = np.linalg.norm(X[i] - X[k], axis=1)
        on = d < r[i] + r[k] + room
        out.append((np.minimum(i, k)[on], np.maximum(i, k)[on], d[on]))
        for b in range(a + 1, len(cls)):
            m = trees[a].sparse_distance_matrix(trees[b], r[cls[a]].max() + r[cls[b]].max() + room, output_type='ndarray')
            i, k, d = cls[a][m['i']], cls[b][m['j']], m['v']
            on = d < r[i] + r[k] + room
            i, k = i[on], k[on]
            out.append((np.minimum(i, k), np.maximum(i, k), d[on]))
    I, K, d = (np.concatenate(z) for z in zip(*out))
    o = np.lexsort((K, I))
    return I[o].astype(np.int64), K[o].astype(np.int64), d[o]


def in_trunk(I, K, d, r, vessels):
    """which points of the vessels lie inside the wider vessel they start from: the first and last points of a vessel (its point
    numbers from end to end) whose tube is within the tube of another point. Nothing of the vessel shows there, so its
    bends and its room to the next branch do not count. A vessel that is inside a wider one from end to end is a mistake and is
    left in. Where a vessel runs on from a wide stretch into a narrow one nothing is hidden: that is its own wall.
    I, K, d: near_pairs of all points with radii r"""
    own = np.full(len(r), -1, np.int64)
    for v, i in enumerate(vessels):
        own[i[1:-1]] = v
    deep = np.zeros(len(r), bool)
    for i, k in ((I, K), (K, I)):
        deep[i[(d + r[i] <= r[k] + .5) & (own[i] != own[k])]] = True
    out = np.zeros(len(r), bool)
    for i in vessels:
        m = deep[i]
        m[0] |= m[1:2].any()                                     # a joint carries the radius of the widest vessel there
        m[-1] |= m[-2:-1].any()
        if m.all():
            continue
        a, b = int(np.argmin(m)), int(np.argmin(m[::-1]))
        out[i[1:a]] = True
        out[i[len(i) - b:-1]] = True
    return out


def wall_radius(s, ends, r):
    """radius of the wall at each point of a vessel, as the surface kernel makes it (load() in engine/network.cpp): one radius per
    stretch, with a smooth change centred on the joint between two stretches. The change takes up to 9 times the step, so a narrow
    stretch is still wide some way on. s: position of the points along the vessel; ends: first point of each stretch and the last
    point of all; r: radius of each stretch"""
    ends = np.asarray(ends)
    r = np.asarray(r, float)
    k = np.clip(np.searchsorted(ends, np.arange(len(s)), 'left') - 1, 0, len(r) - 1)
    out = r[k]
    z = np.asarray(s)[ends]
    for j in range(1, len(r)):
        a, c = r[j - 1], r[j]
        if abs(a - c) < 1e-9:
            continue
        want = max(1.6 * (a + c), 9 * abs(a - c)) / 2
        ha, hb = min(want, .48 * (z[j] - z[j - 1])), min(want, .48 * (z[j + 1] - z[j]))
        i = np.nonzero((s > z[j] - ha) & (s < z[j] + hb))[0]
        t = np.clip((s[i] - z[j] + ha) / (ha + hb), 0, 1)
        out[i] += (c - a) * (t ** 3 * (t * (6 * t - 15) + 10) - (i > ends[j]))
    return out


OWN_LINE = 12         # um along the line of a wide vessel, from which on it is the vessel's own


class Trunks:
    """the lines that step 03 traced down the middle of wide vessels (`axis` in net.npz: x, y, z, radius of the circle with the area
    of the cross-section, distance to its far side, number of the line). They tell a wide vessel from a branch, whose line starts in the
    middle of it, up to 50 um from the wall: a width read there is the trunk's"""

    def __init__(self, axis):
        self.A = np.asarray(axis, float).reshape(-1, 6) if axis is not None else np.zeros((0, 6))
        self.T = cKDTree(self.A[:, :3]) if len(self.A) else None

    def look(self, P):
        """path P, 1 um steps -> (radius, line number, None) on such a line, else (None, -1, which points lie outside wide vessels)"""
        if self.T is None:
            return None, -1, np.ones(len(P), bool)
        d, k = self.T.query(P)
        on = d < 2.5
        if on.mean() > .6:
            return float(np.median(self.A[k[on], 3])), int(np.bincount(self.A[k[on], 5].astype(int)).argmax()), None
        own = np.zeros(len(P), bool)              # a vessel that is wide along a part of it; a branch only starts on its trunk's line
        e = np.nonzero(np.diff(np.r_[False, on, False].astype(int)))[0]
        for a, b in zip(e[::2], e[1::2]):
            own[a:b] = b - a >= max(OWN_LINE, 1.5 * self.A[k[a:b], 3].max())
        return None, -1, own | (d > self.A[k, 4] + 1)


def flat_r(edt, P, free, r0):
    """radius from the area of the cross-section, for a vessel that is clearly wider than its half-maximum reading r0; else None"""
    t = float(np.percentile(edt[tuple(np.clip(np.round(P).astype(int), 0, np.array(edt.shape) - 1).T)], 60))
    if t <= FLAT[0]:
        return None
    r = sections(edt, P)[0]
    if not np.isfinite(r).any():
        return None
    r0 = r0 if np.isfinite(r0) else t
    new = float(np.percentile(r[free] if free.sum() >= 2 else r, 40))       # sections at a branch take in part of the branch
    new = r0 * (max(new, r0) / r0) ** np.clip((t - FLAT[0]) / (FLAT[1] - FLAT[0]), 0, 1)
    return float(np.clip(new, RMIN, RMAX)) if new > 1.1 * r0 else None


def pair_trunks(G, rad):
    """at every junction the best-aligned (and widest) pair runs on as one curve"""
    nxt = {}
    line = getattr(G, 'line', {})
    for n in G.N:
        ends = []
        for e in set(G.adj[n]):
            a, b, P = G.E[e]
            for side, m in ((0, a), (1, b)):
                if m == n:
                    Q = P if side == 0 else P[::-1]
                    ends.append((e, side, -endtan(resample(Q, 1.), int(max(6, 2 * rad[e]))), rad[e]))
        best = []
        for i in range(len(ends)):
            for j in range(i + 1, len(ends)):
                if ends[i][0] == ends[j][0]:
                    continue
                kink = np.degrees(np.arccos(np.clip(-ends[i][2] @ ends[j][2], -1, 1)))
                rm = max(x[3] for x in ends)
                one = line.get(ends[i][0], -1) == line.get(ends[j][0], -2)       # two pieces of one traced wide vessel
                best.append((kink + 60 * (2 - (ends[i][3] + ends[j][3]) / rm) - 1000 * one, i, j))
        if best and G.deg(n) >= 2:
            _, i, j = min(best)
            nxt[ends[i][:2]] = ends[j][:2]
            nxt[ends[j][:2]] = ends[i][:2]
    used = set()
    chains = []

    def walk(e, side):           # leave e through `side`
        out = []
        seen = {G.E[e][0], G.E[e][1]}
        while (e, side) in nxt:
            f, fs = nxt[(e, side)]
            far = G.E[f][1 - fs]
            if f in used or far in seen:
                break
            used.add(f)
            seen.add(far)
            out.append((f, fs))
            e, side = f, 1 - fs
        return out, seen
    for e in sorted(G.E, key=lambda e: -rad[e] * plen(G.E[e][2])):
        if e in used:
            continue
        used.add(e)
        fw, s1 = walk(e, 1)
        # walking backwards must not revisit nodes of the forward part
        bw = []
        cur = (e, 0)
        seen = s1
        while cur in nxt:
            f, fs = nxt[cur]
            far = G.E[f][1 - fs]
            if f in used or far in seen:
                break
            used.add(f)
            seen.add(far)
            bw.append((f, 1 - fs))
            cur = (f, 1 - fs)
        chains.append(bw[::-1] + [(e, 0)] + fw)
    return chains               # list of (edge, entering side): side 0 = traversed a->b


@njit(cache=True)
def geo_filter(I, J, start, nbr, wt, lim):
    """keep pairs whose distance along the network exceeds lim"""
    keep = np.ones(len(I), np.bool_)
    n = len(start) - 1
    D = np.full(n, 1e9)
    st = np.empty(200000, np.int64)
    touched = np.empty(200000, np.int64)
    nt = 0
    order = np.argsort(I)
    k = 0
    while k < len(I):
        i = I[order[k]]
        m = k
        L = 0.
        while m < len(I) and I[order[m]] == i:
            L = max(L, lim[order[m]])
            m += 1
        for t in range(nt):
            D[touched[t]] = 1e9
        nt = 0
        h = 0
        q = 0
        st[q] = i
        q += 1
        D[i] = 0
        touched[nt] = i
        nt += 1
        while h < q and q < 199000:
            x = st[h]
            h += 1
            for a in range(start[x], start[x + 1]):
                y = nbr[a]
                d = D[x] + wt[a]
                if d < L and d < D[y] - 1e-9:
                    if D[y] > 1e8:
                        touched[nt] = y
                        nt += 1
                    D[y] = d
                    st[q] = y
                    q += 1
        for t in range(k, m):
            p = order[t]
            if D[J[p]] < lim[p]:
                keep[p] = False
        k = m
    return keep


class Geo:
    """Curves C (point index arrays) over shared points X with radii R. own: segment of each point (-1 node,
    -2 exit extension); ename: per curve [(edge, first, last)]; exits: [{curve, end, face, axis, sign, plane, node, idx}]"""

    def csr(s):
        a = np.concatenate([c[:-1] for c in s.C])
        b = np.concatenate([c[1:] for c in s.C])
        w = np.linalg.norm(s.X[a] - s.X[b], axis=1)
        s0 = np.r_[a, b]
        s1 = np.r_[b, a]
        w = np.r_[w, w]
        o = np.argsort(s0, kind='stable')
        s.start = np.r_[0, np.cumsum(np.bincount(s0, minlength=len(s.X)))].astype(np.int64)
        s.nbr = s1[o].astype(np.int64)
        s.wt = w[o]

    def pairs(s, gap, slack=0.):
        """points of different vessel stretches whose tubes come closer than gap"""
        s.csr()
        X, R = s.X, s.R
        a, b, _ = near_pairs(X, R, gap + slack)
        up = (R[b] < R[a])                                   # the thicker point first, of two alike the later one
        key = np.sort(np.where(up, a, b) * len(X) + np.where(up, b, a))
        I, J = key // len(X), key % len(X)
        if not len(I):
            return I, J
        lim = GEO * (R[I] + R[J] + max(0., gap - 1.3)) + 2.0
        # Two inner points of the same curve that are closer than lim along it are closer than lim along the network
        # too, so geo_filter would drop the pair: drop it here without the network search. Exact, and most pairs are
        # such neighbours, so the search runs on far fewer points (a big speed-up on 1 mm3 networks).
        cid, pos = s.curve_pos()
        near = (cid[I] >= 0) & (cid[I] == cid[J]) & (np.abs(pos[I] - pos[J]) < lim)
        keep = ~near
        rest = np.nonzero(keep)[0]
        if len(rest):
            keep[rest] = geo_filter(I[rest].astype(np.int64), J[rest].astype(np.int64), s.start, s.nbr, s.wt, lim[rest])
        return I[keep], J[keep]

    def curve_pos(s):
        """per point: the curve it is an inner point of (-1 for curve ends, shared by curves) and the arc length there"""
        n = len(s.X)
        cid = np.full(n, -1, np.int64)
        pos = np.zeros(n)
        for k, c in enumerate(s.C):
            if len(c) < 3:
                continue
            arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(s.X[c], axis=0), axis=1))]
            inner = c[1:-1]
            cid[inner] = np.where(cid[inner] == -1, k, -2)    # -2: inner point of two curves (should not happen)
            pos[inner] = arc[1:-1]
        cid[cid == -2] = -1
        return cid, pos

    # storage
    def to_dict(s):
        d = dict(X=s.X, R=s.R, X0=s.X0, R0=getattr(s, 'R0', s.R), own=s.own, C=[np.asarray(c, np.int64) for c in s.C],
                 rad={str(k): float(v) for k, v in getattr(s, 'rad', {}).items()},
                 nodeof={str(int(k)): int(v) for k, v in s.nodeof.items()},
                 ename=[[[int(e), int(a), int(b)] for e, a, b in sec] for sec in s.ename],
                 exits=[{**{k: v for k, v in x.items() if k != 'idx'}, 'idx': [int(i) for i in x.get('idx', [])]} for x in s.exits],
                 short={str(k): float(v) for k, v in getattr(s, 'short', {}).items()})
        return d

    @classmethod
    def from_dict(cls, d):
        g = cls()
        g.X, g.R, g.X0, g.R0, g.own = (np.array(d[k], float) for k in ('X', 'R', 'X0', 'R0', 'own'))
        g.own = g.own.astype(int)
        g.C = [np.array(c, np.int64) for c in d['C']]
        g.rad = {int(k): v for k, v in d['rad'].items()}
        g.nodeof = {int(k): v for k, v in d['nodeof'].items()}
        g.ename = [[tuple(x) for x in sec] for sec in d['ename']]
        g.exits = [{**x, 'idx': np.array(x['idx'], np.int64)} for x in d['exits']]
        g.short = {int(k): v for k, v in d.get('short', {}).items()}
        return g


def inplane_wall(mask, out=None):
    """distance from each mask voxel to the vessel wall within its own slice (depth is axis 0). Flat trunks are
    thinner in depth than across in the mask, so the 3D wall distance gives their depth, not their width.
    mask: anything > 0 inside (the edt will do), read one slice at a time; out: an array to fill (a memmap for big stacks)"""
    out = np.zeros(mask.shape, np.float32) if out is None else out
    for z in range(mask.shape[0]):
        m = np.asarray(mask[z]) > 0
        out[z] = ndi.distance_transform_edt(np.pad(m, 1, mode='edge'))[1:-1, 1:-1] if m.any() else 0
    return out


def radii(G, V, edt, log=print, raw=None, wall=None, axis=None):
    """one radius per edge (half-maximum reading on the unsmoothed image `raw`, dim vessels from the averaged profile
    of the smoothed V) and the radius profile. wall: the in-plane wall distance (inplane_wall), which bounds the reading
    and stands in where there is none; the 3D wall distance edt when not given. axis: the lines of wide vessels that
    step 03 traced (Trunks)."""
    raw = V if raw is None else raw
    wall = edt if wall is None else wall
    rg = {}
    prof = {}
    trunks = Trunks(axis)
    G.line, wide, branch = {}, {}, {}
    hidden = {}                                  # branches that lie in a trunk with their whole length
    for e, (a, b, P) in G.E.items():
        Q = resample(P, 1.)
        i = tuple(np.clip(np.round(Q).astype(int), 0, SHAPE - 1).T)
        t = float(np.percentile(wall[i], 60))
        rg[e] = np.clip(t, 2., 20.)
        f = fwhm(raw, Q, rg[e])
        s = np.arange(len(Q)) * plen(Q) / max(1, len(Q) - 1)
        L = s[-1]
        ra = edt[tuple(np.clip(np.round(Q[0]).astype(int), 0, SHAPE - 1))] if G.deg(a) > 1 else 0
        rb = edt[tuple(np.clip(np.round(Q[-1]).astype(int), 0, SHAPE - 1))] if G.deg(b) > 1 else 0
        core = (s > min(ra + 1, .35 * L)) & (s < L - min(rb + 1, .35 * L)) & np.isfinite(f)
        wide[e], G.line[e], free = trunks.look(Q)
        if free is not None and not free.all():
            branch[e] = free
            t = edt[i]
            if free.sum() < 3:
                hidden[e] = float(np.clip(np.percentile(t, 10), RMIN, 3.))
                core[:] = False
            else:
                rg[e] = np.clip(float(np.percentile(t[free], 60)), 2., 20.)
                f = np.where(free, fwhm(raw, Q, rg[e]), np.nan)
                core = free & np.isfinite(f)
        prof[e] = (s / L, f, core)
    V2 = ndi.gaussian_filter(V, 1.0)
    nr = 0
    for e, (a, b, P) in G.E.items():   # dim vessels: per-ray readings drown in noise, use the averaged profile
        L = plen(P)
        if L <= 30 or e in branch or wide[e]:
            continue
        Q = resample(P, 1.)
        r, _ = ring_r(V2, Q)
        sf, f, core = prof[e]
        m = np.nanmedian(f[core]) if core.sum() >= 2 else np.nan
        rr = np.nanmedian(r) / 1.1 if np.isfinite(r).any() else np.nan
        if np.isfinite(rr) and (not np.isfinite(m) or rr > 1.35 * m):
            prof[e] = (sf, np.where(np.isfinite(r), r / 1.1, rr), np.ones(len(Q), bool))
            rg[e] = float(np.clip(rr, 2, 20))
            nr += 1
    log('averaged-profile radius used on %d dim segments' % nr)
    flat = {}
    for e, (a, b, P) in G.E.items():
        sf, f, core = prof[e]
        r0 = np.nanmedian(f[core]) if core.sum() >= 2 else np.nan
        if wide[e]:
            if not wide[e] < 1.1 * r0:
                flat[e] = float(np.clip(wide[e], RMIN, RMAX))
            continue
        Q = resample(P, 1.)
        if e in branch:
            Q, core = Q[branch[e]], core[branch[e]]
        # a piece between two junctions not much longer than wide shows the junctions in every cut: the crossing of a
        # capillary under a venule would read as one wide vessel (synthetic "cross2 under venule")
        squat = G.deg(a) > 1 and G.deg(b) > 1 and plen(P) < 3 * rg[e]
        r = flat_r(edt, Q, core, r0) if e not in hidden and len(Q) > 3 and not squat else None
        if r:
            flat[e] = r
    log('radius from the area of the cross-section on %d wide segments%s' % (len(flat), ', %.1f um at most' % max(flat.values()) if flat else ''))
    med = {e: (float(np.nanmedian(p[1][p[2]])) if p[2].sum() >= 2 else np.nan) for e, p in prof.items()}
    # no reading: use the distance to the wall of the segmented vessel, scaled to agree with the half-maximum radii on average
    ratios = [med[e] / rg[e] for e in med if np.isfinite(med[e])]
    k = float(np.nanmedian(ratios)) if ratios else 1.0
    log('half-max / wall-distance radius ratio %.2f, no half-max reading on %d segments' % (k, sum(np.isnan(v) for v in med.values())))
    rad = {e: float(np.clip(v if np.isfinite(v) else k * rg[e], RMIN, 22)) for e, v in med.items()}
    rad = {e: (r if r < 1.9 * rg[e] + 1 else float(np.clip(1.4 * rg[e], RMIN, 22))) for e, r in rad.items()}
    for e, r in {**flat, **hidden}.items():
        rad[e] = r
        prof[e] = (prof[e][0], prof[e][1], np.zeros(len(prof[e][2]), bool))
    G.flat = set(flat)
    return rad, prof


def build(G, ex, V, edt, log=print, raw=None, wall=None, axis=None):
    """graph + exits -> Geo with radius profiles; open ends run on to their domain face. raw: the unsmoothed image,
    read for the half-maximum radius; wall: the in-plane wall distance (inplane_wall); axis: the traced wide vessels"""
    rad, prof = radii(G, V, edt, log, raw, wall, axis)
    chains = pair_trunks(G, rad)
    g = Geo()
    X = []
    R = []
    C = []
    nid = {}
    g.ename = []
    g.exits = []
    own = []

    def node(n):
        if n not in nid:
            nid[n] = len(X)
            X.append(G.N[n])
            R.append(0.)
            own.append(-1)
        return nid[n]
    for ch in chains:
        idx = []
        secs = []
        for e, side in ch:
            a, b, P = G.E[e]
            sf, f, core = prof[e]
            if side:
                a, b, P = b, a, P[::-1]
                sf, f, core = 1 - sf[::-1], f[::-1], core[::-1]
            Q = resample(P, 1.2)
            m = len(Q)
            t = np.linspace(0, 1, m)
            if core.sum() >= 12:
                y = np.interp(t, sf[core], ndi.median_filter(f[core], 9, mode='nearest'))
                y = ndi.gaussian_filter1d(y, 8, mode='nearest')
                y = np.clip(y, .72 * rad[e], 1.4 * rad[e])
            else:
                y = np.full(m, rad[e])
            y = np.clip(y, RMIN, RMAX if e in G.flat else 22)
            ia = node(a) if not idx else idx[-1]
            s0 = len(idx) - 1 if idx else 0
            if not idx:
                idx.append(ia)
            for q, r in zip(Q[1:-1], y[1:-1]):
                idx.append(len(X))
                X.append(q)
                R.append(r)
                own.append(e)
            ib = node(b)
            idx.append(ib)
            R[ia] = max(R[ia], y[0])
            R[ib] = max(R[ib], y[-1])
            secs.append((e, s0, len(idx) - 1))
        C.append(idx)
        g.ename.append(secs)
    nodeof = {v: k for k, v in nid.items()}
    # exits: run on to the domain face
    for ci, idx in enumerate(C):
        for end in (0, -1):
            n = nodeof.get(idx[end])
            if n not in ex:
                continue
            f = ex[n]
            ax, sg = FACE[f]
            plane = HI[ax] if sg > 0 else LO[ax]
            p = np.array(X[idx[end]])
            seq = idx if end == -1 else idx[::-1]
            r = R[seq[-2]]
            R[seq[-1]] = r
            t = endtan(np.array([X[i] for i in seq[::-1][:10]]), 9)
            D = abs(plane - p[ax])
            q = p + t * min(D, .6 * D / max(.3, abs(t[ax])))
            q[ax] = plane
            m = max(4, int(np.ceil(np.linalg.norm(q - p) / 1.2)))
            new = []
            for w in np.linspace(0, 1, m + 1)[1:]:
                new.append(len(X))
                X.append(p + w * (q - p))
                R.append(r)
                own.append(-2)
            if end == -1:
                idx.extend(new)
            else:
                idx[:0] = new[::-1]
                g.ename[ci] = [(e, s0 + m, s1 + m) for e, s0, s1 in g.ename[ci]]
            g.exits.append(dict(curve=ci, end=end, face=f, axis=ax, sign=sg, plane=float(plane), node=int(n)))
    g.X = np.array(X)
    g.R = np.array(R)
    g.C = [np.array(c) for c in C]
    g.own = np.array(own)
    g.rad = rad
    g.X0 = g.X.copy()
    g.R0 = g.R.copy()
    g.nodeof = nodeof
    return g


def straight(g):
    """the last stretch of every exit runs straight and square into its face"""
    for x in g.exits:
        c = g.C[x['curve']]
        c = c if x['end'] == -1 else c[::-1]
        r = g.R[c[-1]]
        need = (r + 2.0 if r < 6 else max(5.0, 8 - .25 * (r - 6)))
        k = 40
        while True:                              # the length from the end on, as far as it is needed
            q = g.X[c[::-1][:k]]
            s = np.r_[0, np.cumsum(np.sqrt((np.diff(q, axis=0) ** 2).sum(1)))]
            if s[-1] > need or k >= len(c):
                break
            k *= 4
        m = min(int(np.searchsorted(s, need)) + 1, len(c) - 2)
        L = c[::-1][:max(3, m)]
        ax = x['axis']
        o = [k for k in range(3) if k != ax]
        P = g.X[L].copy()
        w = np.linspace(1, 2, len(L))
        mean = (P[:, o] * w[:, None]).sum(0) / w.sum()
        mean = np.clip(mean, LO[o] + r + 1.5, HI[o] - r - 1.5)
        g.X[np.ix_(L, o)] = mean
        g.X[L, ax] = x['plane'] - x['sign'] * np.linspace(0, max(need, 1.0 * (len(L) - 1)), len(L))
        g.R[L] = r
        x['idx'] = L


def relax(g, iters=400, log=print):
    """smooth (curvature-aware), pull towards the image axis, push touching tubes apart, keep exits straight"""
    n = len(g.X)
    prev = np.full(n, -1)
    nx_ = np.full(n, -1)
    for c in g.C:
        prev[c[1:-1]] = c[:-2]
        nx_[c[1:-1]] = c[2:]
    inn = np.where(prev >= 0)[0]
    ext = g.own == -2
    near = np.zeros(n)            # weaker image pull near exits
    for x in g.exits:
        c = g.C[x['curve']]
        c = c if x['end'] == -1 else c[::-1]
        r = g.R[c[-1]]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(g.X[c[::-1]], axis=0), axis=1))]
        near[c[::-1]] = np.maximum(near[c[::-1]], np.clip(1.6 - (s - PAD) / (4 * r + 10 if r < 6 else 1.6 * r + 10), 0, 1))
    pull = .10 * (1 - near)
    pull[ext] = 0
    fixed = np.zeros(n, bool)
    straight(g)
    for x in g.exits:
        fixed[x['idx']] = True
    k = np.zeros(0, bool)
    need = np.zeros(0)
    for it in range(iters):
        if it % 10 == 0:
            I, J = g.pairs(GAP + .1, slack=.6)
        X = g.X
        a, b = X[prev[inn]], X[nx_[inn]]
        mid = (a + b) / 2
        h = np.linalg.norm(b - a, axis=1) / 2
        sag = np.linalg.norm(mid - X[inn], axis=1)
        kap = 2 * sag / np.maximum(h, .3) ** 2
        al = np.clip(.22 + .9 * (kap * g.R[inn] - .45), .22, .9)
        dX = np.zeros_like(X)
        dX[inn] = al[:, None] * (mid - X[inn])
        # smoother (4th order) part so that smoothing does not shorten gentle arcs
        lap = np.zeros_like(X)
        lap[inn] = mid - X[inn]
        l2 = np.zeros_like(X)
        l2[inn] = (lap[prev[inn]] + lap[nx_[inn]]) / 2
        soft = kap * g.R[inn] < .45
        dX[inn[soft]] -= .2 * l2[inn[soft]]
        dX += pull[:, None] * (g.X0 - X)
        v = X[I] - X[J]
        d = np.linalg.norm(v, axis=1)
        need = g.R[I] + g.R[J] + GAP - d
        k = need > 0
        if k.any():
            u = v[k] / np.maximum(d[k], 1e-3)[:, None]
            wi = g.R[J[k]] ** 2
            wj = g.R[I[k]] ** 2
            s = wi + wj
            m = need[k][:, None] * u
            acc = np.zeros_like(X)
            cnt = np.zeros(n)
            np.add.at(acc, I[k], m * (wi / s)[:, None])
            np.add.at(acc, J[k], -m * (wj / s)[:, None])
            np.add.at(cnt, I[k], 1)
            np.add.at(cnt, J[k], 1)
            acc /= np.maximum(cnt, 1)[:, None]
            for c in g.C:
                acc[c] = ndi.gaussian_filter1d(acc[c], 2., axis=0, mode='nearest') if len(c) > 6 else acc[c]
            dX += 1.2 * acc
        q = np.linalg.norm(dX, axis=1)
        dX *= np.minimum(1, .8 / np.maximum(q, 1e-9))[:, None]
        g.X = X + dX
        g.X = np.where((g.own == -2)[:, None] | fixed[:, None], g.X, np.clip(g.X, LO + g.R[:, None] + .6, HI - g.R[:, None] - .6))
        straight(g)
        if it % 100 == 99 or it == iters - 1:
            log(it + 1, 'overlaps', int(k.sum()), 'max overlap %.2f' % (need.max() if len(need) else 0),
                'kappa*r p99 %.2f max %.2f' % tuple(np.percentile(kap * g.R[inn], [99, 100])))
    return g


def bend(P, r):
    """curvature x radius at every point, measured over about +-0.8 radius of arc"""
    n = len(P)
    k = np.clip(np.round(.8 * r / 1.2).astype(int), 2, 12)
    i = np.arange(n)
    k = np.minimum(k, np.minimum(i, n - 1 - i))
    a, b = P[i - k], P[i + k]
    A_ = np.linalg.norm(a - P, axis=1)
    B_ = np.linalg.norm(b - P, axis=1)
    C_ = np.linalg.norm(a - b, axis=1)
    out = np.zeros(n)
    q = k > 0
    out[q] = (2 * np.linalg.norm(np.cross(a - P, b - P), axis=1) / np.maximum(A_ * B_ * C_, 1e-6) * r)[q]
    return out


def fair(g, kmax=.6, rounds=16, passes=2, soft=None, sz=None, lim=None):
    """give every curve the least extra stiffness that keeps its bend radius above r/kmax.
    soft/sz/lim: the variant of the final centerline step (stiffness scale, per-curve stiffness profile, and lim(ci):
    how far each point of curve ci may leave the image axis before it is held harder)."""
    from scipy.linalg import solveh_banded
    lock = {}
    for x in g.exits:
        lock.setdefault(x['curve'], []).append(x['idx'])
    worst = 0
    cnt = np.bincount(np.concatenate(g.C), minlength=len(g.X))
    thr = {}
    for c in g.C:
        for i in c[1:-1]:
            if cnt[i] > 1:
                thr[int(i)] = max(thr.get(int(i), 0), g.R[i])
    for ps in range(passes):
        for ci, c in enumerate(g.C):
            n = len(c)
            if n < 6:
                continue
            x = g.X[c].copy()
            r = np.maximum(g.R[c], ndi.maximum_filter1d(g.R[c], 5))
            w = np.ones(n)
            for i in (0, -1):      # inside the vessel it joins, a branch may take the straightest way to the axis
                if int(c[i]) in thr:
                    w[np.linalg.norm(x - x[i], axis=1) < thr[int(c[i])]] = .02
            w[[0, -1]] = 1e6
            for idx in lock.get(ci, ()):
                w[np.isin(c, idx)] = 1e6
            if soft is None:
                lam = .3 * np.clip(ndi.gaussian_filter1d(r, 4, mode='nearest')[1:-1] / 2.6, 1, 6) ** 4
                lm = None
            else:
                lam = soft * np.clip(ndi.gaussian_filter1d(r, 4, mode='nearest')[1:-1] / 2.6, 1, 6) ** 4 * sz(g, ci, c)[1:-1]
                lm = lim(ci)
            y = x
            for it in range(rounds):
                k = bend(y, r)
                bad = np.where(k > kmax)[0]
                if it and not len(bad):
                    break
                if it:
                    m = np.zeros(n, bool)
                    for b in bad:
                        h = int(2.5 * r[b] / 1.2) + 2
                        m[max(0, b - h):b + h + 1] = True
                    lam[m[1:-1]] *= 2.5
                if it and lm is not None:
                    w[np.linalg.norm(y - g.X0[c], axis=1) > lm] *= 3.
                ab = np.zeros((3, n))
                ab[2] = w
                L = lam   # upper banded form of W + D'LD, D = second difference
                ab[2, :-2] += L
                ab[2, 1:-1] += 4 * L
                ab[2, 2:] += L
                ab[1, 1:-1] += -2 * L
                ab[1, 2:] += -2 * L
                ab[0, 2:] += L
                y = solveh_banded(ab, w[:, None] * x)
            g.X[c[1:-1]] = y[1:-1]
            worst = max(worst, bend(y, r).max())
    straight(g)
    return worst


def respace(g, h=1.2):
    """even point spacing between junctions; X0 carried along"""
    cnt = defaultdict(int)
    for c in g.C:
        for i in c:
            cnt[i] += 1
    keep = {i for i, k in cnt.items() if k > 1} | {c[0] for c in g.C} | {c[-1] for c in g.C} | set(g.nodeof)
    for x in g.exits:
        keep |= set(x['idx'].tolist())
    X, X0, R, own = [], [], [], []
    new = {}

    def add(i):
        if i not in new:
            new[i] = len(X)
            X.append(g.X[i])
            X0.append(g.X0[i])
            R.append(g.R[i])
            own.append(g.own[i])
        return new[i]
    C = []
    names = []
    for c, sec in zip(g.C, g.ename):
        k = [j for j, i in enumerate(c) if i in keep]
        out = [add(c[0])]
        mp = {0: 0}
        for a, b in zip(k[:-1], k[1:]):
            if b > a + 1:
                s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(g.X[c[a:b + 1]], axis=0), axis=1))]
                m = max(2, int(round(s[-1] / h)))
                t = np.linspace(0, s[-1], m + 1)[1:-1]
                for arr, dst in ((g.X, X), (g.X0, X0)):
                    dst.extend(np.c_[tuple(np.interp(t, s, arr[c[a:b + 1], q]) for q in range(3))])
                R.extend(np.interp(t, s, g.R[c[a:b + 1]]))
                own.extend([g.own[c[a + 1]]] * len(t))
                out.extend(range(len(R) - len(t), len(R)))
            out.append(add(c[b]))
            mp[b] = len(out) - 1
        C.append(np.array(out))
        names.append([(e, mp[s0], mp[s1]) for e, s0, s1 in sec])
    g.X, g.X0, g.R, g.own = map(np.array, (X, X0, R, own))
    g.C = C
    g.ename = names
    g.nodeof = {new[i]: n for i, n in g.nodeof.items() if i in new}
    for x in g.exits:
        x['idx'] = np.array([new[i] for i in x['idx']])
    return g


def squeeze(g, log=print, gap=None, lim=.75):
    """last resort for tubes that still touch: thin both locally"""
    gap = GAP if gap is None else gap
    for it in range(40):
        I, J = g.pairs(gap)
        if not len(I):
            break
        d = np.linalg.norm(g.X[I] - g.X[J], axis=1)
        need = g.R[I] + g.R[J] + gap - d
        f = np.ones(len(g.X))
        s = 1 - np.minimum(.03, need / (g.R[I] + g.R[J]))
        np.minimum.at(f, I, s)
        np.minimum.at(f, J, s)
        for c in g.C:
            f[c] = np.minimum(f[c], ndi.minimum_filter1d(f[c], 5))
        g.R = np.maximum(g.R * f, np.maximum(1.45, lim * g.R))
    I, J = g.pairs(gap * .5)
    log('pairs still closer than', gap * .5, ':', len(I))
    return I, J
