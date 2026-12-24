"""Join a loose vessel end to the network where the image shows vessel all the way (step 03, raw stacks).

A dim capillary drops under the mask level for a few um, or thinning breaks it. Both halves then end inside the box,
and since no vessel may end there the clean-up would remove them, and whatever hangs on them, one after the other.
Ported from the SSp1 build (bridge.py), with the signal measured against its surroundings:

* a target is a point of another vessel, or another loose end, within REACH um and ahead of the end (in a last round
  up to REACH_LONG um straight ahead of the ends of long vessels);
* the path is the cheapest way through the image to it (bright is cheap);
* signal = (brightness - tissue around it) / noise of that tissue, both from the voxels near the end that are not
  in the mask. Averaged over 3 um it must stay at MIN_SIGNAL or more on the whole path (where the mask starts), and the
  path may be at most 1.6 times the straight distance + 2 um. A dark gap is not joined;
* outside the mask the path must also run on a crest (vesselmask.crest, in units of the noise, at least MIN_CREST).
  The glow around a big bright vessel is bright too, but it has no crest;
* an end takes part in one join only;
* a join that would close a loop shorter than MIN_LOOP um (or 6 lumen radii) is left out: that is a side stub of the
  thinning running back into its own vessel. The clean-up removes the stub.
"""
from __future__ import annotations

import heapq

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from . import netgraph as ng
from . import vesselmask as vm
from .common import plen, resample

VERSION = 5            # raise it when the result changes: step 03 keeps the joined graph
REACH = 20.0
REACH_LONG, LONG = 35.0, 30.0   # the last round looks farther ahead, but only from vessels at least LONG um long
MIN_SIGNAL = 5.0
MIN_CREST = 0.6
MIN_LOOP = 60.0
PAD = 6


def loose_ends(G, edt):
    """[(node, edge, polyline starting at the end)] of the free ends that do not reach a face"""
    top = ng.SHAPE - 1
    out = []
    for n in G.N:
        if G.deg(n) != 1:
            continue
        e = G.adj[n][0]
        a, _, P = G.E[e]
        Q = P if a == n else P[::-1]
        r = float(edt[tuple(np.clip(np.round(Q[len(Q) // 2]).astype(int), 0, top))])
        f = ng.exit_face(Q, r)
        if not f or not ng.reaches(resample(Q, 1.), f, edt):       # near the border, but it may go on to a vessel beside it
            out.append((n, e, Q))
    return out


def best_path(p, t, targets, image, mask, reach=REACH):
    """cheapest supported path from the end p (pointing along t) to one of the targets (points sorted by preference)
    -> (score, index in targets, path, signal) or None"""
    from skimage.graph import MCP_Geometric
    R = int(reach) + PAD
    c = np.round(p).astype(int)
    lo = np.maximum(c - R, 0)
    hi = np.minimum(c + R + 1, ng.SHAPE)
    sl = tuple(slice(a, b) for a, b in zip(lo, hi))
    V = np.asarray(image[sl], np.float32)
    B = ndi.gaussian_filter(V, 1.0)
    M = np.asarray(mask[sl])
    out = B[~M][::3]
    if out.size < 200:
        return None
    med = float(np.median(out))
    noise = 1.4826 * float(np.median(med - out[out <= med]))
    if noise <= 0:
        return None
    S = (B - med) / noise
    a = np.clip(c - lo, 0, np.array(B.shape) - 1)
    ends = np.clip(np.round(targets).astype(int) - lo, 0, np.array(B.shape) - 1)
    # only the box around the end and its targets
    l2 = np.maximum(np.minimum(a, ends.min(0)) - PAD, 0)
    h2 = np.maximum(a, ends.max(0)) + PAD + 1
    box = tuple(slice(x, y) for x, y in zip(l2, h2))
    sub = S[box]
    cr = vm.crest(V / noise, S > 1)[box]
    g = MCP_Geometric(1 / (np.clip(sub / 10, 0, 2) + np.clip(cr / 3, 0, 1) + .04))
    cr = ndi.maximum_filter(cr, 3)                                    # the path may be a voxel off the crest
    cr[ndi.binary_dilation(M[box], iterations=1)] = np.inf            # in a lumen or at its wall
    g.find_costs([a - l2], [tuple(q) for q in np.unique(ends - l2, axis=0)])
    best = None
    for k, q in enumerate(ends - l2):
        P = np.array(g.traceback(q), float)
        s = ndi.uniform_filter1d(sub[tuple(P.astype(int).T)], 3, mode='nearest')
        d = targets[k] - p
        L = float(np.linalg.norm(d))
        long = plen(P)
        k3 = np.convolve(np.pad(np.minimum(cr[tuple(P.astype(int).T)], 99), 1, mode='edge'), np.ones(3) / 3, 'valid')
        if s.min() < MIN_SIGNAL or k3.min() < MIN_CREST or long > 1.6 * L + 2:
            continue
        score = long * (1.6 - float(d @ t) / max(L, 1e-6)) / min(float(s.min()), 10.)
        if best is None or score < best[0]:
            best = (score, k, P + lo + l2, float(s.min()))
    return best


def _attach(G, edges, q):
    """node at the point of `edges` nearest q: one of their nodes, or a new one splitting the edge (index kept valid)"""
    d = [np.linalg.norm(G.E[e][2] - q, axis=1) for e in edges]
    k = int(np.argmin([x.min() for x in d]))
    e, i = edges[k], int(d[k].argmin())
    a, b, P = G.E[e]
    s = plen(P[:i + 1])
    if s < 4 or plen(P) - s < 4:
        n = a if s <= plen(P) - s else b
        return n, G.N[n]
    n, f = max(G.N) + 1, max(G.E) + 1
    G.N[n] = P[i].copy()
    G.E[e] = [a, n, P[:i + 1]]
    G.E[f] = [n, b, P[i:].copy()]
    G.adj[n] = [e, f]
    if a == b:
        G.adj[b].remove(e)
        G.adj[b].append(f)
    else:
        G.adj[b] = [f if x == e else x for x in G.adj[b]]
    edges.append(f)
    return n, G.N[n]


def _nearer(G, n, m, limit):
    """is m within `limit` um of n along the graph?"""
    best = {n: 0.}
    heap = [(0., n)]
    while heap:
        d, x = heapq.heappop(heap)
        if x == m:
            return True
        if d > best[x]:
            continue
        for e in G.adj[x]:
            a, b, P = G.E[e]
            y = b if a == x else a
            c = d + plen(P)
            if c < limit and c < best.get(y, np.inf):
                best[y] = c
                heapq.heappush(heap, (c, y))
    return False


def bridge(G, edt, image, mask, log=print, rounds=3):
    """join the loose ends of G in place; returns the joins as [(path, signal)]"""
    done = []
    for rnd in range(rounds):
        far = rnd == 2
        reach = REACH_LONG if far else REACH
        ends = [x for x in loose_ends(G, edt) if not far or plen(x[2]) >= LONG]
        pts, own = [], []
        for e, (_, _, P) in G.E.items():
            Q = resample(P, 1.0)
            pts.append(Q)
            own.append(np.full(len(Q), e))
        if not ends or not pts:
            break
        pts, own = np.vstack(pts), np.concatenate(own)
        T = cKDTree(pts)
        plan = []
        for n, e, Q in ends:
            p = Q[0]
            Qr = resample(Q, 1.0)
            t = Qr[0] - Qr[min(8, len(Qr) - 1)]
            t /= max(np.linalg.norm(t), 1e-6)
            i = np.array(T.query_ball_point(p, reach), int)
            i = i[own[i] != e]
            d = pts[i] - p
            L = np.linalg.norm(d, axis=1)
            cos = (d @ t) / np.maximum(L, 1e-6)
            ok = (L > .5) & (cos >= np.where(L < 8, .2, np.where(L < REACH, .4, .7)))
            i, L, cos = i[ok], L[ok], cos[ok]
            if not len(i):
                continue
            order = np.argsort(L * (1.5 - cos), kind='stable')
            pick = []
            for k in order:             # up to 5 places that are not the same spot
                if all(np.linalg.norm(pts[i[k]] - pts[i[j]]) > 4 for j in pick):
                    pick.append(k)
                    if len(pick) == 5:
                        break
            b = best_path(p, t, pts[i[pick]], image, mask, reach)
            if b:
                score, k, P, s = b
                plan.append((score, n, int(own[i[pick[k]]]), pts[i[pick[k]]], P, s))
        plan.sort(key=lambda x: x[:2])
        pieces = {}
        used = set()
        made = []
        loops = 0
        for _, n, e, q, P, s in plan:
            if n in used:
                continue
            m, qm = _attach(G, pieces.setdefault(e, [e]), q)
            if m == n or m in used:
                continue
            r = float(edt[tuple(np.clip(np.round(G.N[n]).astype(int), 0, ng.SHAPE - 1))])
            if _nearer(G, n, m, max(MIN_LOOP, 6 * r) - plen(P)):
                loops += 1
                continue
            used |= {n, m}
            if len(P) > 4:
                P = np.vstack([P[:1], ndi.gaussian_filter1d(P, 1.5, axis=0, mode='nearest')[1:-1], P[-1:]])
            P = P.copy() if len(P) > 1 else np.vstack([P, P])
            P[0], P[-1] = G.N[n], qm
            f = max(G.E) + 1
            G.E[f] = [n, m, P]
            G.adj[n].append(f)
            G.adj[m].append(f)
            made.append((P, s))
        G.merge2()             # a point prepared for a join that was left out
        L = [plen(P) for P, _ in made] or [0]
        log('loose ends %d, joined along the image %d (path median %.1f um, longest %.1f); left out as small loops %d'
            % (len(ends), len(made), np.median(L), max(L), loops))
        done += made
    return done
