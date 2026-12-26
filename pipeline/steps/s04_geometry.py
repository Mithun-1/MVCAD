"""Step 4 (guide step 4): openings square to the faces and a first sized, smoothed centerline; the segment graph.

    python -m pipeline.steps.s04_geometry CASE

Contracts links shorter than the vessel, drops short double paths and self loops, zips up branches that leave a
junction side by side, takes one link out of every small loop without a hole (pipeline/loops.py), leaves out
short stubs that crowd another opening, straightens folded ends; reads a first radius at half maximum; pairs the best-aligned
vessels at every junction into curves; runs open ends on to their domain face; fills false narrowings; then
fairs (bend limit), relaxes (walls 1 um apart) and respaces in rounds, and thins tubes that still touch.
Then wide vessels (r >= 6 um) that meet a face at an angle get a short square section and the gentlest arc that
stays on the image (s4b_exits). Takes a few minutes on InVivo1 (numba makes the wall-contact search fast).
Writes work/geom.npz, work/seg.npz (segment graph) and stage 04_geometry (per-point diameter).
Ported from cfd_model/scripts/s4_geometry.py, s4b_exits.py, s6_check.py and v2/example/graph_from_geom.py.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np
from numpy.linalg import norm
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from .. import geometry_core as gc
from .. import netgraph as ng
from ..common import Case, Log, arc, load, load_volume, mc, plen, resample, save, step_main
from ..loops import drop_filled
from ..segnet import SegNet
from ..stageio import geo_polylines

ID, TITLE = '04_geometry', 'First geometry (openings, first radius)'


def add_args(ap):
    pass


def _prune_dead(G, ex, log, why):
    """drop vessels left hanging inside the volume (an end that is not an exit), repeatedly"""
    if ex is None:
        return
    gone = []
    while True:
        dd = [n for n in G.N if G.deg(n) == 1 and n not in ex]
        if not dd:
            break
        es = {G.adj[n][0] for n in dd}
        gone += [round(plen(G.E[e][2]), 1) for e in es]
        G.drop(es)
        G.merge2()
    if gone:
        log('dead ends left by %s dropped (um):' % why, gone)


def _crowded_stubs(G, ex, edt, log, room=4.1, stub=16.):
    """lab rules 6 and 11: a short vessel that only runs from a junction to a face is left out when its opening has no
    room beside another one (2 um around each rim). The shorter of two such stubs goes, one at a time. Two stubs from one
    junction to one face are a frayed vessel end: only the longer one stays.
    ex: {exit node: face} -> number dropped"""
    if not isinstance(ex, dict):
        return 0
    top = ng.SHAPE - 1

    def radius(k):
        """of the vessel at exit k; the mask often tapers right at the face, so its first 20 um count too"""
        a, b, Q = G.E[G.adj[k][0]]
        Q = (Q if a == k else Q[::-1])[:40]
        z = edt[tuple(np.clip(np.round(Q).astype(int), 0, top).T)]
        return max(float(z[0]), float(np.median(z)))
    n = 0
    while True:
        N = [k for k in ex if k in G.N and G.deg(k) == 1]
        if not N:
            return n
        X = np.array([G.N[k] for k in N])
        r = np.array([radius(k) for k in N])
        face = np.array([ex[k] for k in N])
        out = []
        fork = {}
        for i, k in enumerate(N):
            a, b, Q = G.E[G.adj[k][0]]
            if plen(Q) < stub:
                fork.setdefault((b if a == k else a, ex[k]), []).append((plen(Q), int(k)))
        for (o, _), z in fork.items():
            if len(z) > 1 and G.deg(o) >= 3:
                out.append(min(z))
        for f in sorted(set(face.tolist())):
            I = np.nonzero(face == f)[0]
            o = [a for a in range(3) if a != ng.FACE[f][0]]
            P = X[I][:, o]
            gap = np.abs(P[:, None] - P[None]).max(-1) - r[I][:, None] - r[I][None]
            np.fill_diagonal(gap, np.inf)
            for i in I[gap.min(1) < room] if len(I) > 1 else ():
                a, b, Q = G.E[G.adj[N[i]][0]]
                if plen(Q) < stub and G.deg(b if a == N[i] else a) >= 3:
                    out.append((plen(Q), int(N[i])))
        if not out:
            if n:
                log('short vessels to a crowded face opening left out', n)
            return n
        G.drop([G.adj[min(out)[1]][0]])
        G.merge2()
        n += 1


def _prepare(G, edt, log, ex=None):
    """topology clean-up before sizing (s4_geometry __main__)"""
    SHAPE = ng.SHAPE

    def unfold(P):
        Q = resample(P, 1.)
        for rev in (0, 1):
            if rev:
                Q = Q[::-1]
            d = np.linalg.norm(Q - Q[0], axis=1)
            s = np.arange(len(Q))
            j = np.where((s >= 4) & (s <= min(16, len(Q) - 1)) & (d < .72 * s))[0]
            if len(j):
                j = j[-1]
                n = max(2, int(round(d[j])) + 1)
                Q = np.vstack([np.linspace(Q[0], Q[j], n), Q[j + 1:]])
        return Q[::-1]
    for k in range(6):
        sh = [e for e, (a, b, P) in G.E.items() if a != b and G.deg(a) > 1 and G.deg(b) > 1
              and plen(P) < max(3.0, 1.1 * float(np.median(edt[tuple(np.clip(np.round(P).astype(int), 0, SHAPE - 1).T)])))]
        if not sh:
            break
        for e in sh:
            if e in G.E:
                G.contract(e)
        G.merge2()
    H = defaultdict(list)
    for e, (a, b, P) in G.E.items():
        H[(min(a, b), max(a, b))].append(e)
    dbl = [max(v, key=lambda e: plen(G.E[e][2])) for k, v in H.items() if len(v) == 2 and k[0] != k[1]
           and (sum(plen(G.E[e][2]) for e in v) < 34 or (np.linalg.norm(G.N[k[0]] - G.N[k[1]]) < 12 and max(plen(G.E[e][2]) for e in v) < 60))]
    log('short doubles dropped', len(dbl))
    G.drop(dbl)
    G.merge2()
    lp = [e for e, (a, b, P) in G.E.items() if a == b]
    log('loops dropped', [round(plen(G.E[e][2])) for e in lp])
    G.drop(lp)
    G.merge2()
    _prune_dead(G, ex, log, 'dropped loops')

    def zipup(G):
        R = lambda p: float(edt[tuple(np.clip(np.round(p).astype(int), 0, SHAPE - 1))])
        nz = 0
        for n in list(G.N):
            again = True
            while again and G.deg(n) >= 3:
                again = False
                es = sorted(set(G.adj[n]))
                for ii in range(len(es)):
                    for jj in range(ii + 1, len(es)):
                        e, f = es[ii], es[jj]
                        if G.E[e][0] == G.E[e][1] or G.E[f][0] == G.E[f][1]:
                            continue
                        P = resample(G.E[e][2] if G.E[e][0] == n else G.E[e][2][::-1], 1.)
                        Q = resample(G.E[f][2] if G.E[f][0] == n else G.E[f][2][::-1], 1.)
                        m = min(len(P), len(Q), 60)
                        d, k = cKDTree(Q[:m + 10]).query(P[:m])
                        r1, r2 = sorted((np.median([R(p) for p in P[::3]]), np.median([R(p) for p in Q[::3]])))
                        lim = max(2.8, r1, .9 * r2)
                        far = np.where(d > lim)[0]
                        s = (far[0] if len(far) else m) - 1
                        if s < max(5.5, 1.4 * R(G.N[n]) + 2, 1.6 * r2) or s >= min(len(P), len(Q)) - 4:
                            continue
                        j = int(k[s])
                        q = (P[s] + Q[j]) / 2
                        x = max(G.N) + 1
                        G.N[x] = q
                        i = max(G.E) + 1
                        for h, W, c in ((e, P, s), (f, Q, j)):
                            o = G.E[h][1] if G.E[h][0] == n else G.E[h][0]
                            W2 = W[c:].copy()
                            w = np.clip(1 - np.arange(len(W2)) / 8, 0, 1)[:, None]
                            W2 += w * (q - W2[0])
                            G.E[h] = [x, o, W2]
                        M = (P[:s + 1] + Q[k[:s + 1]]) / 2
                        M[0] = G.N[n]
                        M[-1] = q
                        G.E[i] = [n, x, M]
                        G.N = dict(G.N)
                        G.reindex()
                        nz += 1
                        again = True
                        break
                    if again:
                        break
        return nz
    log('parallel branch starts joined', zipup(G))
    G.merge2()
    if drop_filled(G, edt, log):
        _prune_dead(G, ex, log, 'filled loops')
    _crowded_stubs(G, ex, edt, log)
    nf = 0
    for e in G.E:
        L0 = plen(G.E[e][2])
        G.E[e][2] = unfold(G.E[e][2])
        nf += plen(G.E[e][2]) < L0 - 3
    log('folded ends straightened', nf, 'edges', len(G.E))
    _prune_dead(G, ex, log, 'clean-up')
    return G


def fill_narrowings(g, log):
    """a short section between two much wider ones is a misreading, not a narrowing"""
    for rep in range(3):
        nd = 0
        for k, c in enumerate(g.C):
            S = [(a, b, float(np.median(g.R[c[a:b + 1]]))) for e, a, b in g.ename[k]]
            for j in range(1, len(S) - 1):
                a, b, m = S[j]
                lo = min(S[j - 1][2], S[j + 1][2])
                L = np.linalg.norm(np.diff(g.X[c[a:b + 1]], axis=0), axis=1).sum()
                if m < .72 * lo and L < 4 * lo:
                    g.R[c[a:b + 1]] = np.linspace(S[j - 1][2], S[j + 1][2], b - a + 1)
                    nd += 1
        log('false narrowings filled', nd)
        if not nd:
            break


def wide_exits(g, log):
    """s4b_exits: wide vessels meeting a face at an angle: short square section, then the gentlest arc on the image"""
    X, R = g.X, g.R
    X0 = X.copy()
    LO, HI = gc.LO, gc.HI

    def kap(P):
        s = arc(P)
        u = np.arange(0, s[-1], .5)
        Q = np.c_[tuple(np.interp(u, s, P[:, k]) for k in range(3))]
        t = np.gradient(Q, u, axis=0)
        t /= np.linalg.norm(t, axis=1)[:, None]
        return np.linalg.norm(np.gradient(t, u, axis=0), axis=1)

    def bez(A, ta, B, tb, ha, hb, n=60):
        w = np.linspace(0, 1, n)[:, None]
        return (1 - w) ** 3 * A + 3 * (1 - w) ** 2 * w * (A + ta * ha) + 3 * (1 - w) * w * w * (B - tb * hb) + w ** 3 * B
    g.short = {}
    nfix = 0
    for x in g.exits:
        c = g.C[x['curve']]
        c = c if x['end'] != -1 else c[::-1]
        r = float(R[c[0]])
        if r < 6:
            continue
        ax = x['axis']
        inw = np.zeros(3)
        inw[ax] = -x['sign']
        P = X[c]
        s = arc(P)
        st = max(5., min(r + 2, 8 - .25 * (r - 6)))
        k0 = kap(P[s < 4.5 * r])
        I0 = g.X0[c]
        best = None
        o = [k for k in range(3) if k != ax]
        inner = s < min(5 * r, s[-1] * .8)
        for s1 in np.arange(1.2 * r, min(4.5 * r, .8 * s[-1]), .35 * r):
            j = int(np.searchsorted(s, st + s1))
            if j >= len(P) - 1:      # a short exit curve: the far point lies past its end
                break
            j0 = max(0, j - 3)
            tb = P[min(j + 3, len(P) - 1)] - P[j0]
            tb /= norm(tb)
            B = P[j]
            for du in np.arange(-6, 6.1, 1.5):
                for dv in np.arange(-3, 3.1, 1.5):
                    A = P[0] + inw * st
                    lat = B - A
                    lat[ax] = 0
                    n1 = lat / max(norm(lat), 1e-9) if norm(lat) > .5 else np.eye(3)[o[0]]
                    n2 = np.cross(inw, n1)
                    A = A + du * n1 + dv * n2
                    if (A[o] < LO[o] + r + 1).any() or (A[o] > HI[o] - r - 1).any():
                        continue
                    for f in (.35, .45, .55, .7):
                        L = norm(B - A)
                        Q = np.vstack([A - inw * st, A, bez(A, inw, B, tb, f * L, f * L)[1:], P[j + 1:j + 12]])
                        km = kap(Q) * r
                        km = km[3:].max() if len(km) > 3 else 9
                        if km > .95:
                            continue
                        dev = np.mean([norm(I0[inner] - q, axis=1).min() for q in Q[1:40:4] if 0 <= q[ax] - LO[ax] - 10 <= HI[ax] - LO[ax] - 20] or [0])
                        cost = dev + 25 * max(0, km - .6) ** 1.5
                        if best is None or cost < best[0]:
                            best = (cost, dev, km, j, Q[:-11] if len(P) > j + 12 else Q[:61], A)
        tag = 'curve %d end %d r %.1f max kR before %.2f' % (x['curve'] + 1, x['end'], r, (k0 * r).max() if len(k0) else 0)
        if best is None:
            log('  wide exit', tag, 'NO SOLUTION')
            continue
        cost, dev, km, j, Q, A = best
        q = arc(Q)
        m = j + 1
        ks = int(np.ceil(m * st / q[-1]))
        u = np.r_[np.linspace(0, st, max(4, ks)), np.linspace(st, q[-1], m - max(4, ks) + 1)[1:]]
        new = np.c_[tuple(np.interp(u, q, Q[:, k]) for k in range(3))]
        new[:max(4, ks), o] = A[o]
        X[c[:m]] = new
        R[c[:max(4, ks)]] = r
        g.short[int(c[0])] = st
        nfix += 1
        log('  wide exit', tag, 'after %.2f dev %.1f moved %.1f' % (km, dev, norm(new - P[:m], axis=1).max()))
    # side branches follow the moved points
    for ci, c in enumerate(g.C):
        for e in (c, c[::-1]):
            i = e[0]
            d = X[i] - X0[i]
            if np.linalg.norm(d) > .05 and not any(x['curve'] == ci and (x['end'] != -1) == (e is c) for x in g.exits):
                s = arc(X0[e])
                w = np.clip(1 - s / max(15., 4 * np.linalg.norm(d)), 0, 1)[1:, None]
                X[e[1:]] += w * d
    g.X, g.R = X, R
    return nfix


def check(g, log):
    """s6_check: touching pairs, bends, exits square and on their plane"""
    I, J = g.pairs(0.3)
    k = np.concatenate([gc.bend(g.X[c], g.R[c]) for c in g.C if len(c) > 5])
    e = []
    for x in g.exits:
        c = g.C[x['curve']]
        c = c if x['end'] == -1 else c[::-1]
        p, q = g.X[c[-1]], g.X[c[-2]]
        t = (p - q) / np.linalg.norm(p - q)
        e.append((abs(p[x['axis']] - x['plane']), 1 - t[x['axis']] * x['sign']))
    e = np.array(e).reshape(-1, 2)
    out = dict(touching_pairs=int(len(I)), bend_kr_max=round(float(k.max()), 3) if len(k) else 0,
               bend_over_0_8=int((k > .8).sum()), exit_plane_miss=round(float(e[:, 0].max()), 6) if len(e) else 0,
               exit_1_minus_cos=round(float(e[:, 1].max()), 6) if len(e) else 0)
    log('check:', out, 'faces', dict(Counter(x['face'] for x in g.exits)))
    return out, I


def run(case: Case, args=None):
    log = Log(case, ID)
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE) as st:
        image, edt = load_volume(case, 'image', 'edt')
        V = ndi.gaussian_filter(image, .6)
        gc.configure(edt.shape, fr.LO, fr.HI)
        d = load(case.w('net.npz'))
        G = ng.Net.from_dict(d)
        ex = {int(n): f for n, f in zip(d['exit_node'], d['exit_face'])}
        G = _prepare(G, edt, log, ex)
        big = edt.size > 2e8                     # 1 mm3 stacks: the in-plane wall distance goes to a file, slice by slice
        wall = gc.inplane_wall(edt, np.lib.format.open_memmap(case.w('wall2d.npy'), 'w+', np.float32, edt.shape) if big else None)
        g = gc.build(G, ex, V, edt, log, raw=image, wall=wall, axis=d.get('axis'))
        log('points', len(g.X), 'curves', len(g.C), 'exits', len(g.exits))
        D = 2 * np.array(list(g.rad.values()))
        log('diameter percentiles 1/5/25/50/75/95/99/100', np.percentile(D, [1, 5, 25, 50, 75, 95, 99, 100]).round(2).tolist())
        fill_narrowings(g, log)
        gc.straight(g)
        log('bend', round(gc.fair(g, .8), 2))
        gc.relax(g, 250, log)
        gc.respace(g)
        gc.relax(g, 200, log)
        gc.respace(g)
        log('bend', round(gc.fair(g, .75), 2))
        gc.relax(g, 80, log)
        gc.respace(g)
        log('bend', round(gc.fair(g, .75), 2))
        gc.relax(g, 30, log)
        log('bend', round(gc.fair(g, .78, passes=3), 2))
        R1 = g.R.copy()
        geo0 = gc.GEO
        gc.GEO = 6.0
        try:
            gc.squeeze(g, log)
        finally:
            gc.GEO = geo0
        q = g.R / R1
        log('thinned points <.95, <.8, <.6:', int((q < .95).sum()), int((q < .8).sum()), int((q < .6).sum()))
        mv = np.linalg.norm(g.X - g.X0, axis=1)[g.own != -2]
        log('moved from image centre: median %.2f p95 %.2f p99 %.2f max %.2f' % tuple(np.percentile(mv, [50, 95, 99, 100])))
        nwide = wide_exits(g, log)
        chk, I = check(g, log)
        save(case.w('geom.npz'), g.to_dict())
        sn = SegNet.from_geo(g)
        sn.save(case.w('seg.npz'))
        log('segment graph:', sn.summary())
        data = geo_polylines(g, fr)
        st.centerlines(data, curves=len(g.C), segments=len(sn.S), nodes=len(sn.X), openings=len(sn.open),
                       length_mm=round(sum(s['L'] for s in sn.S) / 1e3, 2), wide_exits_fixed=nwide,
                       diameter_median=round(float(np.median([s['D'] for s in sn.S])), 2), **chk)
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
