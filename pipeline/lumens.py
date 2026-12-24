"""One lumen drawn twice: two centerlines side by side in one vessel of the mask (step 10).

Step 09 pushes vessels at least 3 um apart, wall to wall, so two copies of one lumen end up apart and the clearance
check no longer sees them. They still sit off the middle of the lumen they share. At stations along every segment
(junction ends left out) the mask is cut square to the centerline: the piece of the cut that holds the centerline
is its lumen, its centroid the lumen's middle and 2 sqrt(area / pi) its width. A station is off centre when the
centerline lies more than OFF_SHARE of the segment's own diameter from that middle.

A segment is a doubled lumen when it is off centre at OFF_STATIONS of its stations or more and
  - another segment runs through the same lumen on the other side of its middle (a pair), or
  - it is part of a small loop (10_checks loops) whose other side is off centre too, or whose hole is under the
    hole limit.
Where the cut runs into a neighbouring vessel at most stations (no clear lumen), a segment that is off centre at
OFF_STATIONS of the few stations left and has a second centerline alongside (within d + 4 um at half its stations)
is listed as unclear, not left out: a lower threshold would hide the problem, a listing cannot.
Found on retina no. 2, where both copies of several vessels were moved apart by step 09. The shares were set on that
one scan: the list is for review and does not stop the run.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

OFF_SHARE = 0.25      # off centre: more than this share of the segment's diameter from the lumen's middle
OFF_STATIONS = 0.5    # share of a segment's stations that must be off centre
STEP_UM = 2.0         # station spacing
GRID_UM = 0.5         # cut resolution
UNCLEAR_SHARE = 0.5   # under this share of stations with a clear lumen, an off-centre twin is listed as unclear


def _perp(t):
    a = np.array([1., 0, 0]) if abs(t[0]) < .9 else np.array([0., 1, 0])
    e1 = np.cross(t, a)
    e1 /= np.linalg.norm(e1)
    return e1, np.cross(t, e1)


def cut(mask, x, t, r):
    """the lumen in the cut of `mask` (uint8) square to unit vector t at x (volume frame): (middle (3,), width) or
    None"""
    R = max(3 * r, r + 8)
    u = np.arange(-R, R + 1e-9, GRID_UM)
    e1, e2 = _perp(t)
    G = x[:, None, None] + e1[:, None, None] * u[None, :, None] + e2[:, None, None] * u[None, None, :]
    S = np.array(mask.shape)[:, None, None] - 1
    inside = ((G >= 0) & (G <= S)).all(0)
    img = ndi.map_coordinates(mask, np.clip(G, 0, S).reshape(3, -1), order=0, mode='nearest')
    img = img.reshape(len(u), len(u)).astype(bool) & inside
    lab, n = ndi.label(img)
    if not n:
        return None
    c = len(u) // 2
    k = lab[c, c]
    if k == 0:                                    # the centerline just outside the mask: the nearest piece within r
        ii, jj = np.nonzero(lab)
        d = np.hypot(u[ii], u[jj])
        if d.min() > r:
            return None
        k = lab[ii[d.argmin()], jj[d.argmin()]]
    ii, jj = np.nonzero(lab == k)
    if ((ii == 0) | (jj == 0) | (ii == len(u) - 1) | (jj == len(u) - 1)).any():
        return None                               # the piece runs out of the cut: along another vessel, no clear lumen
    mid = x + e1 * u[ii].mean() + e2 * u[jj].mean()
    return mid, 2 * np.sqrt(len(ii) * GRID_UM ** 2 / np.pi)


def stations(p, d):
    """points STEP_UM apart along p (model frame), junction ends (d/2 + 3 um) left out, with tangents"""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    skip = d / 2 + 3
    u = np.arange(skip, s[-1] - skip + 1e-9, STEP_UM)
    if len(u) < 3:
        return np.zeros((0, 3)), np.zeros((0, 3))
    X = np.c_[tuple(np.interp(u, s, p[:, k]) for k in range(3))]
    h = np.minimum(1.5, s[-1] / 4)
    T = np.c_[tuple(np.interp(u + h, s, p[:, k]) - np.interp(u - h, s, p[:, k]) for k in range(3))]
    return X, T / np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-9)


def doubled_lumens(M, mask, fr, loops=(), hole_limit=3.5):
    """[{segs, at, why, off_um, lumen_um, d_um, share}] (model frame), from model M (P, off, runs, D)"""
    P, off, runs, D = np.asarray(M['P'], float), np.asarray(M['off']), np.asarray(M['runs']), np.asarray(M['D'], float)
    seg_pts, owner = [], []
    for c, a, b, q in runs.tolist():
        seg_pts.append(P[off[c] + a:off[c] + b + 1])
        owner.append(np.full(b - a + 1, q))
    allp = np.concatenate(seg_pts) if seg_pts else np.zeros((0, 3))
    owner = np.concatenate(owner) if owner else np.zeros(0, int)
    tree = cKDTree(allp) if len(allp) else None
    mask = np.asarray(mask).astype(np.uint8, copy=False)
    info = {}
    for (c, a, b, q), p in zip(runs.tolist(), seg_pts):
        d = float(D[q])
        X, T = stations(p, d)
        if not len(X):
            continue
        Xv, Tv = fr.to_vol(X), np.array([fr.vec_to_vol(t) for t in T])
        rows, n_st = [], len(X)
        for x, xv, tv in zip(X, Xv, Tv):
            got = cut(mask, xv, tv / np.linalg.norm(tv), d / 2)
            if got is None:
                continue
            mid = fr.to_model(got[0][None])[0]
            rows.append((x, mid, got[1]))
        if len(rows) < 3:
            continue
        offc = np.array([np.linalg.norm(x - m) for x, m, _ in rows])
        bad = offc > OFF_SHARE * d
        info[q] = dict(share=float(bad.mean()), rows=rows, bad=bad, d=d, off=offc, X=X, n=n_st)
    off_segs = {q for q, v in info.items() if v['share'] >= OFF_STATIONS}
    out, seen = [], set()

    def add(segs, why, q):
        key = tuple(sorted(segs))
        if key in seen:
            return
        seen.add(key)
        v = info[q]
        k = np.flatnonzero(v['bad'])
        k = k[len(k) // 2] if len(k) else len(v['rows']) // 2
        x, mid, w = v['rows'][k]
        out.append(dict(segs=list(key), at=np.round(mid, 1).tolist(), why=why, off_um=round(float(np.median(v['off'])), 2),
                        lumen_um=round(float(np.median([r[2] for r in v['rows']])), 2), d_um=round(v['d'], 2),
                        share=round(v['share'], 2)))

    # a second centerline in the same lumen, on the other side of its middle
    for q in sorted(off_segs):
        v = info[q]
        votes = {}
        for (x, mid, w), b in zip(v['rows'], v['bad']):
            if not b:
                continue
            for j in tree.query_ball_point(mid, w / 2):
                o = int(owner[j])
                if o != q and np.dot(allp[j] - mid, x - mid) < 0:
                    votes[o] = votes.get(o, 0) + 1
                    break
        for o, n in votes.items():
            if n >= max(2, .5 * v['bad'].sum()):
                add([q, o], 'two centerlines in one lumen, on either side of its middle', q)
    # small loops whose sides sit off the middle of one lumen
    for L in loops:
        s = [q for q in L['segs'] if q in off_segs]
        if len(s) >= 2 or (s and L.get('hole_um', 1e9) < hole_limit):
            add(L['segs'], 'small loop (hole %.1f um) with sides off the middle of one lumen' % L.get('hole_um', np.nan), s[0])
    # no clear lumen at most stations, off centre at the rest, and a second centerline alongside
    for q, v in sorted(info.items()):
        if any(q in x['segs'] for x in out) or len(v['rows']) >= UNCLEAR_SHARE * v['n'] or v['share'] < OFF_STATIONS:
            continue
        side = {}
        for x in v['X']:
            for j in tree.query_ball_point(x, v['d'] + 4):
                o = int(owner[j])
                if o != q:
                    side.setdefault(o, set()).add(tuple(np.round(x, 2)))
        for o, xs in side.items():
            if len(xs) >= .5 * len(v['X']) and not any(set(x['segs']) == {q, o} for x in out):
                add([q, o], 'unclear: the cut runs into another vessel at %d of %d stations; off the middle at %d of the '
                    '%d left, with a second centerline alongside' % (v['n'] - len(v['rows']), v['n'], int(v['bad'].sum()),
                                                                     len(v['rows'])), q)
                out[-1]['unclear'] = True
    out.sort(key=lambda x: (x.get('unclear', False), -x['share']))
    return out
