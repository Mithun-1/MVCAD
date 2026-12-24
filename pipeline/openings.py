"""Image checks on the vessel graph: signal along a link between depths (07_audit) and the review lists of 10_checks.

A ridge point: the brightest value near the axis stands above the local background (ring just outside the wall,
lower third of it) by at least half the contrast of the vessels around it. A link between two junctions that runs
mostly along depth needs that ridge along its own stretch (past both end radii): two vessels that only cross at
different depths are joined in the mask by the depth blur, and the link between them then has none.
review(): the faults of the face openings and links in a segment graph after step 04 (short face branches that
the face rule of netgraph.prune would not take as openings, two openings on one vessel end, depth links without
signal), for 10_checks. Lengths follow the vessel radius and the image steps (px in the slice, dz between
slices); the thresholds were set on one in vivo scan only.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi

from .geometry_core import frame, plen

RIDGE = 0.5          # ridge contrast against the vessel's own contrast
STEEP = 0.5          # sin(30 deg): least slope of an axis through a depth face
FILL = 0.8           # share of ridge points the outer part needs (and the last two points always)


def _resample(P, h=1.0):
    P = np.asarray(P, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    if s[-1] < 1e-9:
        return P[:1].copy()
    u = np.arange(0, s[-1] + 1e-9, h)
    return np.c_[tuple(np.interp(u, s, P[:, k]) for k in range(3))]


def _tangents(Q, k=2):
    n = len(Q)
    i = np.arange(n)
    T = Q[np.minimum(n - 1, i + k)] - Q[np.maximum(0, i - k)]
    L = np.linalg.norm(T, axis=1, keepdims=True)
    T = np.where(L > 1e-9, T / np.maximum(L, 1e-9), np.array([[0., 0., 1.]]))
    return T


def contrast(image, Q, r, res=1.0):
    """core - background at each point of the polyline Q (volume voxels, 1 um), radius r"""
    Q = np.asarray(Q, float)
    if len(Q) == 0:
        return np.zeros(0)
    T = _tangents(Q) if len(Q) > 1 else np.array([[0., 0., 1.]])
    e1, e2 = frame(T)
    a = np.linspace(0, 2 * np.pi, 12, endpoint=False)
    d = np.cos(a)[None, :, None] * e1[:, None] + np.sin(a)[None, :, None] * e2[:, None]      # (n, 12, 3)
    rc = max(.8, .4 * r)
    core_pts = np.concatenate([Q[:, None], Q[:, None] + rc * d[:, ::3], Q[:, None] + rc * T[:, None], Q[:, None] - rc * T[:, None]], 1)
    ring = Q[:, None] + (r + 2 + res) * d
    S = np.array(image.shape) - 1
    sample = lambda X: ndi.map_coordinates(image, np.clip(X.reshape(-1, 3), 0, S).T, order=1, mode='nearest').reshape(X.shape[:2])
    core = sample(core_pts).max(1)
    bg = np.percentile(sample(ring), 33, axis=1)
    return core - bg


def link_signal(P, image, r, ra=0.0, rb=0.0, px=1.0, dz=1.0, ref=None):
    """share of a link's own stretch (past both end radii) with a ridge; a link between depths needs signal along
    its own path"""
    Q = _resample(P)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))] if len(Q) > 1 else np.zeros(1)
    m = (s > ra) & (s < s[-1] - rb)
    if m.sum() < 2:
        return 1.0
    res = max(px, dz)
    c = contrast(image, Q, max(r, 1.5), res)
    if ref is None:
        ref = float(np.percentile(c, 90))
    return float((c[m] >= RIDGE * max(ref, 1e-9)).mean())


def review(sn, edt, image, px=1.0, dz=1.0, drop=()):
    """list of faults in a SegNet (volume frame): short face branch, second opening on one vessel end, depth link
    without signal. Each: kind, seg(s), at (volume), why."""
    from . import netgraph as ng
    ng.configure(edt.shape, px, dz)
    S, X, at, op = sn.S, sn.X, sn.at, sn.open
    SH = np.array(edt.shape)
    drop = set(int(q) for q in drop)
    R = lambda p: float(edt[tuple(np.clip(np.round(p).astype(int), 0, SH - 1))])
    res = ng.res_um()
    live = lambda n: [q for q in at[n] if q not in drop]
    out = []
    ends = []
    for q, s in enumerate(S):
        if q in drop:
            continue
        a, b = s['a'], s['b']
        for n, o in ((a, b), (b, a)):
            if n not in op:
                continue
            P = np.asarray(s['P'], float)
            Q = P if n == a else P[::-1]
            Q = Q[np.all((Q >= 0) & (Q <= SH - 1), axis=1)]          # the part inside the image
            if len(Q) < 2:
                continue
            fs = ng.faces(Q[0])
            f = min(fs, key=fs.get)
            r_own = float(np.median([R(x) for x in Q[::2]]))
            ends.append((q, n, f, Q, r_own))
            if o in op or len(live(o)) < 3:
                continue
            L = plen(Q)
            rp = R(X[o])
            if L < ng.stub_um(rp):
                w = ng.short_opening(Q, f, L, rp, r_own, edt)
                if w:
                    out.append(dict(kind='short face branch', segs=[q], at=Q[0].round(1).tolist(), why=w, L_um=round(L, 1)))
    # two openings on one vessel end: tips on one mask patch of a face, closer than their diameters + 4 steps
    from collections import defaultdict
    labs, groups = {}, defaultdict(list)
    for q, n, f, Q, r_own in ends:
        ax, sg = ng.FACE[f]
        if f not in labs:
            lay = 1 if sg < 0 else SH[ax] - 2
            labs[f] = ndi.label(np.take(edt, lay, axis=ax) > 0)[0]
        o = [k for k in range(3) if k != ax]
        c = np.clip(np.round(Q[0][o]).astype(int), 0, np.array(labs[f].shape) - 1)
        w = int(np.ceil(r_own + 1))
        win = labs[f][max(0, c[0] - w):c[0] + w + 1, max(0, c[1] - w):c[1] + w + 1]
        if (win > 0).any():
            groups[(f, int(np.bincount(win[win > 0]).argmax()))].append((q, Q[0], r_own))
    for v in groups.values():
        for i in range(len(v)):
            for j in range(i + 1, len(v)):
                if np.linalg.norm(v[i][1] - v[j][1]) <= 2 * (v[i][2] + v[j][2]) + 4 * res:
                    out.append(dict(kind='two openings on one vessel end', segs=[v[i][0], v[j][0]], at=v[i][1].round(1).tolist(),
                                    why='both leave through one patch of the face'))
    # depth links without signal
    if image is not None:
        for q, s in enumerate(S):
            a, b = s['a'], s['b']
            if q in drop or a in op or b in op or a == b or len(live(a)) < 3 or len(live(b)) < 3:
                continue
            P = np.asarray(s['P'], float)
            ch = np.linalg.norm(P[-1] - P[0])
            if s['L'] >= 2 * s['D'] + 6 * res or abs(P[-1, 0] - P[0, 0]) < .5 * max(ch, 1e-9):
                continue
            nb = [r for n in (a, b) for r in live(n) if r != q]
            ref = float(np.median([np.median(contrast(image, np.asarray(S[r]['P'])[::2], max(S[r]['D'] / 2, 1.5), res)) for r in nb]))
            ra = max(S[r]['D'] / 2 for r in live(a) if r != q)
            rb = max(S[r]['D'] / 2 for r in live(b) if r != q)
            share = link_signal(P, image, s['D'] / 2, ra, rb, px, dz, ref=ref)
            if share < .6:
                out.append(dict(kind='depth link without signal', segs=[q], at=P[len(P) // 2].round(1).tolist(),
                                why='ridge along %.0f%% of its own stretch' % (100 * share)))
    return out
