"""Step 7 (guide step 6, "final centerlines"): through-vessels, constant diameter per segment, smoothing in the model frame.

    python -m pipeline.steps.s09_centerlines CASE [--iter 140] [--anchor 100] [--mend [--mend-at places.json]]

geom:   which vessels run straight through each junction (best aligned, widest), one curve each; one radius per
        segment (junction points take the wider); faired (bend limit), relaxed (walls 3.3 um apart, points held within
        4 + 0.3 r of the image axis, more near faces) and respaced in rounds; last close pairs pushed apart.
export: to the model frame; links listed in edits/drop_links.json are cut out (loops too small for the image). An
        entry names its link by "ends" (both) and "length_um"; an old entry with only "at" (the middle) cuts only a
        link under 25 um. Entries that match nothing are logged and counted in the stage (drop_links_unused).
smooth: all vessels together, one sparse least-squares problem solved again and again: stay on the image axis
        (across the vessel only), little bending and much stiffer where the bend radius < 2 x vessel radius (1.55 near
        faces for wide vessels), walls 3.3 um apart, walls inside the box, open ends meeting their face squarely.
        Each point is matched to its own place along the vessel (no hairpin swaps) and junctions stay near the image.
--mend: only the places that the checks of step 10 list, and new entries of edits/drop_links.json (pipeline/mend.py). Minutes, not an hour.
        After step 08 has run again (other widths) it keeps the shape that the vessels have and gives them the new widths.
Writes work/model.npz (P, off, runs, D, J, open, ...; model frame) and stage 09_centerlines.
Ported from v2/geom.py, v2/export.py and v2/smooth.py.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

import numpy as np
import scipy.ndimage as ndi
import scipy.sparse as sp
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

from .. import geometry_core as gc
from ..common import Case, Log, arc, load, mc, njit, plen, save, step_main
from ..geometry_core import Geo, in_trunk, near_pairs, wall_radius
from ..loops import without_hole
from ..mend import carry, mend
from ..segnet import SegNet
from ..stageio import model_polylines

ID, TITLE = '09_centerlines', 'Final centerlines (smoothed, model frame)'
# Lab rule 12 is 3 um between walls. A little more is aimed at, because the .mvcad keeps every third point and cuts bends short.
GAP = 3.3
RAMP = .4, .8       # the smoothing starts at 1.3 um and widens the gap between these parts of its rounds


def add_args(ap):
    ap.add_argument('--iter', type=int, default=140, help='smoothing rounds (guide: 140)')
    ap.add_argument('--anchor', type=float, default=100., help='hold of open ends on their place on the face (guide: 100)')
    ap.add_argument('--mend', action='store_true', help='step 09 has run: only smooth the places again that the checks list')
    ap.add_argument('--mend-at', help='with --mend: a JSON list of more places [[x, y, z], ...], model frame')


# ----------------------------------------------------------------------------------------------- geom
def through_vessels(g0, sn, D, log):
    S, at = sn.S, sn.at
    deg = Counter()
    for c in g0.C:
        for a, b in zip(c[:-1], c[1:]):
            deg[a] += 1
            deg[b] += 1
    key = {i for i in deg if deg[i] != 2}
    I = []
    for c in g0.C:
        cut = [0] + [q for q in range(1, len(c) - 1) if c[q] in key] + [len(c) - 1]
        I += [np.array(c[a:b + 1]) for a, b in zip(cut[:-1], cut[1:])]
    assert len(I) == len(S) and all(np.allclose(g0.X[i[0]], s['P'][0]) for i, s in zip(I, S)), 'segment graph and geometry differ: rerun 04_geometry'
    X, X0 = g0.X.copy(), g0.X0.copy()
    Lq = np.array([s['L'] for s in S])

    def tan(q, v):
        P = X[I[q]] if S[q]['a'] == v else X[I[q]][::-1]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        r = max(6, 1.2 * D[q])
        t = np.array([np.interp(min(r, s[-1]), s, P[:, k]) for k in range(3)]) - P[0]
        return t / max(np.linalg.norm(t), 1e-9)
    nxt = {}
    kk = []
    for v, E in at.items():
        if len(E) < 3:
            continue
        t = [tan(q, v) for q in E]
        best = min((np.degrees(np.arccos(np.clip(-t[i] @ t[j], -1, 1))) + 150 * (2 - (D[E[i]] + D[E[j]]) / max(D[E])), i, j)
                   for i in range(len(E)) for j in range(i) if E[i] != E[j])
        i, j = best[1:]
        a, b = E[i], E[j]
        nxt[a, v] = b
        nxt[b, v] = a
        kk.append(np.degrees(np.arccos(np.clip(-t[i] @ t[j], -1, 1))))
    used = set()
    CH = []
    other = lambda q, v: S[q]['b'] if S[q]['a'] == v else S[q]['a']
    for q in np.argsort(-D * np.sqrt(Lq)):
        q = int(q)
        if q in used:
            continue
        used.add(q)
        ends = [S[q]['a'], S[q]['b']]
        ch = [(q, 0)]
        seen = set(ends)
        for side in (1, 0):
            v = ends[side]
            e = q
            while (e, v) in nxt:
                f = nxt[e, v]
                w = other(f, v)
                if f in used or w in seen:
                    break
                used.add(f)
                seen.add(w)
                if side:
                    ch.append((f, 0 if S[f]['a'] == v else 1))
                else:
                    ch.insert(0, (f, 0 if S[f]['b'] == v else 1))
                e, v = f, w
        CH.append(ch)
    log('curves', len(CH), 'first geometry had', len(g0.C), '| kink at through-vessels pct 50/90/99',
        np.percentile(kk, [50, 90, 99]).round().tolist() if kk else '-')
    g = Geo()
    g.X = X.copy()
    g.X0 = X0.copy()
    g.R = np.zeros(len(X))
    g.own = np.full(len(X), -1)
    g.C = []
    g.ename = []
    g.exits = []
    for q, i in enumerate(I):
        g.R[i[1:-1]] = D[q] / 2
        g.own[i[1:-1]] = q
    for q, i in enumerate(I):
        for e in (i[0], i[-1]):
            g.R[e] = max(g.R[e], D[q] / 2)
    g.own[g0.own == -2] = -2
    ex = {int(x['idx'][0]): x for x in g0.exits}
    nodes = {}
    for ci, ch in enumerate(CH):
        idx = []
        sec = []
        for q, rev in ch:
            i = I[q][::-1] if rev else I[q]
            s0 = max(len(idx) - 1, 0)
            idx += list(i if not idx else i[1:])
            sec.append((q, s0, len(idx) - 1))
            nodes[int(i[0])] = S[q]['b' if rev else 'a']
            nodes[int(i[-1])] = S[q]['a' if rev else 'b']
        g.C.append(np.array(idx))
        g.ename.append(sec)
        for end in (0, -1):
            x = ex.get(int(idx[end]))
            if x is not None:
                ax = x['axis']
                g.exits.append(dict(curve=ci, end=end, face=x['face'], axis=ax, sign=x['sign'],
                                    plane=float(gc.HI[ax] if x['sign'] > 0 else gc.LO[ax]), node=nodes[int(idx[end])]))
    g.nodeof = nodes
    g.R0 = g.R.copy()
    assert len(g.exits) == len(sn.open), 'exits %d, openings %d' % (len(g.exits), len(sn.open))
    return g


def geom(g0, sn, D, log):
    gc.GAP = GAP
    g = through_vessels(g0, sn, D, log)
    gc.straight(g)
    gc.respace(g)

    def setR():
        """constant radius per segment; junction points take the wider one"""
        g.R[:] = 0
        for c, sec in zip(g.C, g.ename):
            for q, a, b in sec:
                g.R[c[a + 1:b]] = D[q] / 2
                g.R[c[a]] = max(g.R[c[a]], D[q] / 2)
                g.R[c[b]] = max(g.R[c[b]], D[q] / 2)

    def stat(t):
        m = np.linalg.norm(g.X - g.X0, axis=1)[g.own != -2]
        I_, J = g.pairs(1.)
        log(t, '| moved from image axis median %.2f p95 %.2f p99 %.2f max %.2f' % tuple(np.percentile(m, [50, 95, 99, 100])), '| pairs under 1 um', len(I_))

    exits_of = {}
    for x in g.exits:
        exits_of.setdefault(x['curve'], []).append(x)

    def limits():
        """how far each point may sit from the image axis: a few um, more where a vessel is turned square to a face"""
        L = 4 + .3 * g.R
        for x in g.exits:
            c, v = at_exit(x)
            L[c] = np.maximum(L[c], v)
        return L

    def at_exit(x):
        c = g.C[x['curve']]
        c = c if x['end'] == 0 else c[::-1]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(g.X[c], axis=0), axis=1))]
        return c, 8 * np.clip(2 - s / (12 + 4 * g.R[c[0]]), 0, 1)

    def curve_limits():
        """limits() for one curve at a time, for gc.fair: only the exits of the curve itself and of the curves it shares a
        point with count, so the cost does not grow with curves x exits"""
        by_point = {}
        count = np.bincount(np.concatenate(g.C), minlength=len(g.X))
        for x in g.exits:
            c = g.C[x['curve']]
            for i in c[count[c] > 1]:
                by_point.setdefault(int(i), []).append(x)

        def one(ci):
            c = g.C[ci]
            L = 4 + .3 * g.R[c]
            for x in exits_of.get(ci, ()):
                v = at_exit(x)[1]
                L = np.maximum(L, v if x['end'] == 0 else v[::-1])
            for k in np.nonzero(count[c] > 1)[0]:
                for x in by_point.get(int(c[k]), ()):
                    if x['curve'] != ci:
                        e, v = at_exit(x)
                        L[k] = max(L[k], v[e == c[k]].max())
            return L
        return one

    def relax(n):
        for k in range(0, n, 15):
            gc.relax(g, 15, log=lambda *a: None)
            dv = g.X - g.X0
            m = np.linalg.norm(dv, axis=1)
            L = limits()
            f = np.where(g.own == -2, 1, np.minimum(1, L / np.maximum(m, 1e-9)))
            for c in g.C:
                f[c] = ndi.gaussian_filter1d(f[c], 2., mode='nearest') if len(c) > 6 else f[c]
            g.X = g.X0 + dv * f[:, None]
            gc.straight(g)

    def soft(g, ci, c):
        f = np.ones(len(c))
        for x in exits_of.get(ci, ()):
            e = c if x['end'] == 0 else c[::-1]
            s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(g.X[e], axis=0), axis=1))]
            r = g.R[e[0]]
            h = .06 + .94 * np.clip((s - 5 * r) / (3 * r), 0, 1)
            f = np.minimum(f, h if x['end'] == 0 else h[::-1])
        return f
    SOFT = [5.]
    fair2 = lambda kmax, passes=2: gc.fair(g, kmax, passes=passes, soft=SOFT[0], sz=soft, lim=curve_limits())
    for x in g.exits:          # the first geometry already found good turns at the faces: aim for those there, for the image axis elsewhere
        c = g.C[x['curve']]
        c = c if x['end'] == 0 else c[::-1]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(g.X[c], axis=0), axis=1))]
        r = g.R[c[0]]
        h = np.clip((9 * r - s) / (3 * r), 0, 1)[:, None]
        g.X0[c] = h * g.X[c] + (1 - h) * g.X0[c]
    stat('start')
    setR()
    log('bend', round(fair2(.75), 2))
    stat('faired')
    relax(240)
    gc.respace(g)
    setR()
    log('bend', round(fair2(.7), 2))
    relax(150)
    gc.respace(g)
    setR()
    log('bend', round(fair2(.7), 2))
    SOFT[0] = 2.
    relax(60)
    gc.respace(g)
    setR()
    log('bend', round(fair2(.72, passes=3), 2))
    stat('end')
    fix = np.zeros(len(g.X), bool)
    for x in g.exits:
        fix[x['idx']] = True
    k = np.zeros(0, bool)
    dd = np.zeros(0)
    I_ = np.zeros(0, int)
    J = np.zeros(0, int)
    for it in range(80):       # last pairs that are still close: shift both along the line between them, spread smoothly along each vessel
        I_, J = g.pairs(GAP)
        v = g.X[I_] - g.X[J]
        dd = np.linalg.norm(v, axis=1)
        need = g.R[I_] + g.R[J] + GAP - dd
        k = need > .02
        if not k.any():
            break
        acc = np.zeros_like(g.X)
        u = v[k] / dd[k][:, None]
        a_ = I_[k]
        b_ = J[k]
        sh = np.where(fix[a_], 0., np.where(fix[b_], 1., g.R[b_] / (g.R[a_] + g.R[b_])))
        for q, p, m in zip(range(k.sum()), a_, need[k]):
            for e, w, sg in ((p, sh[q], 1), (b_[q], (1 - sh[q]) if not fix[b_[q]] else 0., -1)):
                t = sg * w * m * u[q]
                acc[e] = np.where(abs(t) > abs(acc[e]), t, acc[e])
        out = np.zeros_like(g.X)
        for c in g.C:
            if not abs(acc[c]).any():
                continue
            P = arc(g.X[c])
            for e in np.where(abs(acc[c]).any(1))[0]:
                h = np.exp(-.5 * ((P - P[e]) / max(5., 1.6 * g.R[c[e]])) ** 2)[:, None]
                t = .35 * h * acc[c[e]]
                out[c] = np.where(abs(t) > abs(out[c]), t, out[c])
        out[fix] = 0
        g.X += out
    log('pairs still closer than %.1f after the last shifts:' % GAP, int(k.sum()), ('worst gap %.2f' % (dd - g.R[I_] - g.R[J]).min()) if len(I_) else '')
    log('bend', round(max(gc.bend(g.X[c], g.R[c]).max() for c in g.C), 2))
    stat('end')
    return g


# ----------------------------------------------------------------------------------------------- export
def taper(vessels, D, sn=None, steep=.55):
    """a vessel can change its width only as fast as the surface kernel can follow: between two stretches that are both short the
    wall would be a steep cone and break. The shorter of the two then takes a width nearer to the other one, but does not grow much
    wider than all it leads to: a wide end in the middle of a thin junction is worse than the cone. vessels: per vessel its (segment,
    length) in order. Changes D; returns [(segment, old D, new D)]"""
    was = D.copy()

    def most(a, b):                 # the widest that a may become to meet b
        if sn is None:
            return np.inf
        far = [e for e in 'ab' if b not in sn.at[sn.S[a][e]]]
        o = [D[j] for e in far for j in sn.at[sn.S[a][e]] if j != a]
        return 1.25 * max(o) if o else np.inf

    def slope(d, e, k, m):          # of the wall, from the kernel's law (geometry_core.wall_radius)
        x, y = abs(d - e) / 2, max(.8 * (d + e), 4.5 * abs(d - e)) / 2
        return 1.875 * x / max(min(y, .48 * k) + min(y, .48 * m), 1e-9)
    for _ in range(60):
        n = 0
        for v in vessels:
            for (p, k), (q, m) in zip(v[:-1], v[1:]):
                if slope(D[p], D[q], k, m) > steep:
                    a, b = (p, q) if k < m else (q, p)
                    new = D[a] + .15 * (D[b] - D[a])
                    if new < D[a] or new <= most(a, b):
                        D[a] = new
                        n += 1
        if not n:
            break
    return [(int(q), round(float(was[q]), 1), round(float(D[q]), 1)) for q in np.nonzero(np.abs(D - was) > .05)[0]]


def export(g, sn, DM, fr, DROP, log, shut=()):
    """centerlines and diameters in the model frame; DROP: indices of segments to cut out (match_drops), shut: those that
    close a loop with the new widths (shut_loops)"""
    lo = np.array(fr.domain['min'], float)
    hi = np.array(fr.domain['max'], float)
    X = fr.to_model(g.X)
    X0 = fr.to_model(g.X0)
    nodeof = g.nodeof
    S = sn.S
    D = DM['D'].copy()
    DROP = set(DROP) | set(shut)
    C2, E2, ren = [], [], {}
    for k, (c, sec) in enumerate(zip(g.C, g.ename)):   # a dropped link may sit inside a longer curve: cut it out, splitting the curve
        parts = [[]]
        for s in sec:
            if s[0] in DROP:
                parts.append([])
            else:
                parts[-1].append(s)
        parts = [p for p in parts if p]
        for j, p in enumerate(parts):
            a0 = p[0][1]
            b0 = p[-1][2]
            if a0 == 0:
                ren[(k, 0)] = len(C2)
            if b0 == len(c) - 1:
                ren[(k, -1)] = len(C2)
            C2.append(c[a0:b0 + 1])
            E2.append([(q, a - a0, b - a0) for q, a, b in p])
    exits = [dict(x) for x in g.exits]
    for x in exits:
        x['curve'] = ren[(x['curve'], x['end'])]
    deg = np.bincount([S[q][e] for q in range(len(S)) if q not in DROP for e in 'ab'], minlength=1 + max(max(s['a'], s['b']) for s in S))
    touched = {S[q][e] for q in DROP for e in 'ab'}
    Lc = lambda c, a, b: np.linalg.norm(np.diff(X[c[a:b + 1]], axis=0), axis=1).sum()
    nm = 0
    for c, sec in zip(C2, E2):   # where a dropped link leaves a plain vessel, both sides get one diameter
        for _ in range(40):
            i = 0
            while i + 1 < len(sec):
                n = int(nodeof[int(c[sec[i][2]])])
                if n in touched and deg[n] == 2:
                    (p, a, b), (q, _, e) = sec[i], sec[i + 1]
                    l1, l2 = Lc(c, a, b), Lc(c, b, e)
                    d = (D[p] * l1 + D[q] * l2) / (l1 + l2)
                    nm += _ == 0
                    D[p] = D[q] = d
                i += 1
    log('links dropped', len(DROP), 'vessels joined', nm)
    log('short pieces whose width steps too steeply for the wall (segment, D before, after):',
        taper([[(q, Lc(c, a, b)) for q, a, b in sec] for c, sec in zip(C2, E2)], D, sn))
    P, P0, off, runs, vn, J = [], [], [0], [], [], []
    for ci, (c, sec) in enumerate(zip(C2, E2)):
        P.append(X[c])
        P0.append(X0[c])
        off.append(off[-1] + len(c))
        ends = sorted({a for _, a, _ in sec} | {b for _, _, b in sec})
        for q, a, b in sec:
            runs.append((ci, a, b, q))
        vn.append([(int(nodeof[int(c[e])]), e) for e in ends])
    count = {}
    for v in vn:
        for n, _ in v:
            count[n] = count.get(n, 0) + 1
    jid = {n: k for k, n in enumerate(sorted(n for n, k in count.items() if k > 1))}
    for ci, v in enumerate(vn):
        L = off[ci + 1] - off[ci] - 1
        for n, e in v:
            if n in jid:
                J.append((jid[n], ci, e, 0 if 0 < e < L else 1 if e == 0 else 2))
    P = np.concatenate(P)
    at = np.array([P[off[x['curve']] + (0 if x['end'] == 0 else off[x['curve'] + 1] - off[x['curve']] - 1)] for x in exits])
    F = [min(((abs(p[k] - w), 'xyz'[k] + ('max' if w == hi[k] else 'min'), k, w) for k in range(3) for w in (lo[k], hi[k]))) for p in at]
    log('end point off its face, max %.2g' % max(f[0] for f in F))
    # openings keep the numbers of the segment graph (face by face from 0); +1 in every delivered file
    num = np.array([sn.open[x['node']] for x in exits])
    order = np.argsort(num)
    oe = np.array([(exits[k]['curve'], 0 if exits[k]['end'] == 0 else 1) for k in order], np.int32).reshape(-1, 2)
    for k in range(len(at)):   # exactly on the face
        i = off[exits[k]['curve']] + (0 if exits[k]['end'] == 0 else off[exits[k]['curve'] + 1] - off[exits[k]['curve']] - 1)
        P[i, F[k][2]] = F[k][3]
        at[k] = P[i]
    off = np.array(off, np.int32)
    J = np.array(J, np.int32).reshape(-1, 4)
    log('curves, points, runs, joint rows, joints, openings', [len(off) - 1, len(P), len(runs), len(J), len(jid), len(oe)])
    return dict(P0=np.concatenate(P0), drop=np.array(sorted(DROP), np.int64), P=P, off=off, runs=np.array(runs, np.int64).reshape(-1, 4), D=D, J=J,
                jnode=np.array(sorted(jid), np.int64), open=oe, open_node=np.array([exits[k]['node'] for k in order], np.int64),
                open_face=[F[k][1] for k in order], box_min=lo, box_max=hi, cls=np.array(DM['cls'], dtype='<U1'), Dm=DM['Dm'], D1=DM['D1'],
                grown=(DM['D'] - DM.get('imaged', DM['D'])) / 2,       # um of radius that step 08 added on purpose
                open_xyz=at[order])


# ----------------------------------------------------------------------------------------------- smooth
def unkink(X, i, r, ends, limit=1 / 1.4):
    """redraw the short pieces of a vessel (points i of X, wall radii r) that bend more tightly than the wall allows: the shortest
    piece round the kink that an even curve between its two ends can replace. The points `ends` (places in i) stay. Changes X; returns (kinks found, kinks redrawn)"""
    def fold(p, r):
        a, b, c = p[:-2], p[1:-1], p[2:]
        u, v, w = (np.linalg.norm(z, axis=1) for z in (b - a, c - b, c - a))
        return 2 * np.linalg.norm(np.cross(b - a, c - a), axis=1) / np.maximum(u * v * w, 1e-12) * r[1:-1]
    found = done = 0
    stuck = np.zeros(len(i), bool)
    while True:
        p = X[i]
        f = np.r_[0, fold(p, r), 0]
        f[stuck] = 0
        m = int(f.argmax())
        if f[m] <= limit:
            return found, done
        found += 1
        lo, hi = max([e for e in ends if e < m], default=0), min([e for e in ends if e > m], default=len(i) - 1)
        best = None
        for w in range(3, 40):
            a, b = max(lo, m - w), min(hi, m + w)
            if m in ends or b - a < 4:
                break
            A, B = p[a], p[b]
            ta = p[a + 1] - p[max(a - 1, 0)]
            tb = p[min(b + 1, len(p) - 1)] - p[b - 1]
            L = np.linalg.norm(B - A)
            ta, tb = (z / max(np.linalg.norm(z), 1e-9) * L for z in (ta, tb))
            t = np.linspace(0, 1, 8 * (b - a) + 1)[:, None]
            q = A * (2 * t ** 3 - 3 * t ** 2 + 1) + ta * (t ** 3 - 2 * t ** 2 + t) + B * (3 * t ** 2 - 2 * t ** 3) + tb * (t ** 3 - t ** 2)
            s = arc(q)
            q = np.c_[[np.interp(np.linspace(0, s[-1], b - a + 1), s, q[:, k]) for k in range(3)]].T
            z = slice(max(a - 1, 0), min(b + 2, len(p)))
            g = fold(np.vstack([p[max(a - 1, 0):a], q, p[b + 1:b + 2]]), r[z]).max()
            if best is None or g < best[3]:
                best = a, b, q, g
            if g <= limit:
                break
            if a == lo and b == hi:
                break
        if best is None or best[3] > limit:              # beside a junction that is bent itself: as good as it gets
            stuck[max(0, m - 3):m + 4] = True
            if best is None or best[3] > .7 * f[m]:
                continue
            stuck[best[0]:best[1] + 1] = True
        X[i[best[0]:best[1] + 1]] = best[2]
        done += 1


def smooth(A, ITER, ANCHOR, log, loose=1.):
    """A['held'], when only a piece of the network is smoothed (pipeline/mend.py): the ends where it was cut out, and joints, that stay.
    loose: weight of the place in the image, 1 = as for the whole network"""
    P, P0, off, runs, D, J, oe = (A[k] for k in ('P', 'P0', 'off', 'runs', 'D', 'J', 'open'))
    LOm, HIm = A['box_min'], A['box_max']
    H = 1.2
    LIMIT = 2.0
    # even spacing between joints; one unknown per point, shared at joints
    nc = len(off) - 1
    jn = {(int(c), int(e)): int(j) for j, c, e, _ in J}
    nj = int(J[:, 0].max()) + 1 if len(J) else 0
    Q = []
    node = []
    n_ = nj
    noff = [0]
    nruns = []
    nJ = []
    rad = []
    runs_l = runs.tolist()
    for c in range(nc):
        p = P[off[c]:off[c + 1]]
        s = arc(p)
        ids = []
        pts = []
        rr = []
        Rc = [r for r in runs_l if r[0] == c]
        for k, (cc, a, b, q) in enumerate(Rc):
            m = max(3, int(round((s[b] - s[a]) / H)))
            t = np.linspace(s[a], s[b], m + 1)
            z = np.c_[[np.interp(t, s, p[:, i]) for i in range(3)]].T
            st = 0 if k == 0 else 1
            i0 = len(pts) if k == 0 else len(pts) - 1
            for l in range(st, m + 1):
                e = a if l == 0 else b if l == m else -1
                j = jn.get((c, e), -1) if e >= 0 else -1
                if j >= 0:
                    ids.append(j)
                    nJ.append((j, c, len(pts), 0))
                else:
                    ids.append(n_)
                    n_ += 1
                pts.append(z[l])
                rr.append(D[q] / 2)
            nruns.append((c, i0, len(pts) - 1, q))
        Q.append(np.array(pts))
        node.append(np.array(ids))
        rad.append(np.array(rr))
        noff.append(noff[-1] + len(pts))
    N = n_
    X = np.zeros((N, 3))
    r = np.zeros(N)
    for p, i, q in zip(Q, node, rad):
        X[i] = p
        r[i] = np.maximum(r[i], q)
    for k, (j, c, e, _) in enumerate(nJ):
        nJ[k] = (j, c, e, 1 if e == 0 else 2 if e == len(node[c]) - 1 else 0)
    Xs = X.copy()
    log('points', N, 'was', len(P))
    E = np.concatenate([np.c_[i[:-1], i[1:]] for i in node])
    G = sp.coo_matrix((np.ones(2 * len(E)), (np.r_[E[:, 0], E[:, 1]], np.r_[E[:, 1], E[:, 0]])), (N, N)).tocsr()

    # per point: the vessel it is an inner point of (-1 at joints)
    cidN = np.full(N, -1, np.int64)
    for c, i in enumerate(node):
        cidN[i[i >= nj]] = c

    # per point: its segment and the joints at the two ends of it (-1 for none)
    segN = np.full(N, -1, np.int64)
    ends_ = np.full((N, 2), -1, np.int64)
    for c, a, b, q in nruns:
        i = node[c][a:b + 1]
        segN[i[1:-1]] = q
        ends_[i[1:-1]] = [v if v < nj else -1 for v in (i[0], i[-1])]
    nseg = 1 + max(q for *_, q in nruns)
    hidden = np.zeros(N, bool)
    parts = [([], []) for _ in range(nc)]      # per vessel: where its stretches start, and their radii
    for c, a, b, q in nruns:
        parts[c][0].append(a)
        parts[c][1].append(D[q] / 2)

    def wall():     # radius of the wall at each triple's middle point, and at each point
        w = [wall_radius(arc(X[i]), a + [len(i) - 1], q) for i, (a, q) in zip(node, parts)]
        out = np.zeros(N)
        for i, v in zip(node, w):
            out[i] = np.maximum(out[i], v)
        return np.concatenate([v[1:-1] for v in w]), out
    rw, rn = wall()

    def siblings(I, K):
        a, b = ends_[I], ends_[K]
        return ((a[:, :, None] == b[:, None, :]) & (a[:, :, None] >= 0)).any((1, 2))
    rowN = np.repeat(np.arange(N), np.diff(G.indptr))
    ptrN, idxN = G.indptr.astype(np.int64), G.indices.astype(np.int64)

    def pairs(slack=1.):
        I, K, d = near_pairs(X, r, GAP + slack)
        hidden[:] = in_trunk(I, K, d, r, node)
        # joined vessels are close by nature near the junction. 10_checks looks from a path of 3 x (r + r + 3) on, so the
        # room must be there already, a little earlier. Measured along the points as they are now: they do not stay even
        lim = 3 * (r[I] + r[K] + 3.) - 1.5
        along = np.zeros(N)
        for i in node:
            along[i] = np.r_[0, np.cumsum(np.linalg.norm(np.diff(X[i], axis=0), axis=1))]
        # two points of one vessel that are near enough along it are related: no search needed
        free = ~((cidN[I] >= 0) & (cidN[I] == cidN[K]) & (np.abs(along[I] - along[K]) <= lim))
        z = np.nonzero(free)[0]
        if len(z):
            free[z] = gc.geo_filter(I[z], K[z], ptrN, idxN, np.linalg.norm(X[rowN] - X[idxN], axis=1), lim[z])
        return I[free], K[free], d[free]
    # distance from each point to the open end of its vessel
    face = {}
    ends = {}
    for k, (c, e) in enumerate(oe):
        v = node[c][0 if e == 0 else -1]
        p = X[v]
        ax = min(range(3), key=lambda a: min(abs(p[a] - LOm[a]), abs(p[a] - HIm[a])))
        face[v] = (ax, LOm[ax] if abs(p[ax] - LOm[ax]) < 1 else HIm[ax], abs(p[ax] - LOm[ax]) < 1)
        ends.setdefault(int(c), []).append(int(e))

    def toEnd():
        d = np.full(N, 1e9)
        ax = np.full(N, -1)
        for c, ee in ends.items():
            s = arc(X[node[c]])
            for e in ee:
                u = s if e == 0 else s[-1] - s
                k = u < d[node[c]]
                d[node[c][k]] = u[k]
                ax[node[c][k]] = face[node[c][0 if e == 0 else -1]][0]
        return d, ax
    REF = [P0[off[c]:off[c + 1]] for c in range(nc)]
    REF = [(lambda p: (lambda s: np.c_[[np.interp(np.arange(0, s[-1] + .3, .3), s, p[:, i]) for i in range(3)]].T)(arc(p)))(p) for p in REF]
    WIN = np.arange(-15, 16)

    def place0():   # where each point starts out on the image axis, by its position along the vessel
        out = []
        for c in range(nc):
            so = arc(P[off[c]:off[c + 1]])
            sr = arc(P0[off[c]:off[c + 1]])
            sn = np.zeros(len(node[c]))
            for (a, b, q), (_, a2, b2, _q) in zip([x[1:] for x in runs_l if x[0] == c], [x for x in nruns if x[0] == c]):
                sn[a2:b2 + 1] = np.linspace(so[a], so[b], b2 - a2 + 1)
            out.append(np.interp(sn, so, sr) / .3)
        return out
    PL = place0()
    JP = np.zeros((nj, 3))
    cn = np.zeros(nj)
    for j, c, e, _ in J:
        JP[j] += P0[off[c] + e]
        cn[j] += 1
    JP /= np.maximum(cn, 1)[:, None]
    hold = np.interp(r, [4, 10], [1, 10])
    JW = 6. * hold[:nj] * loose
    cut, tied = A.get('held', ([], []))
    fixed = np.array(sorted({int(v) for c, e in cut for v in (node[c][:2] if e == 0 else node[c][-2:])} | set(tied)), np.int64)

    def match(c):   # closest place on the image axis near the last one, so the legs of a hairpin do not swap
        k = np.clip(np.round(PL[c]).astype(int)[:, None] + WIN, 1, max(1, len(REF[c]) - 2))
        d = np.linalg.norm(REF[c][k] - X[node[c]][:, None], axis=2)
        j = d.argmin(1)
        z = np.arange(len(j))
        PL[c] = k[z, j].astype(float)
        return d[z, j], k[z, j]
    trip = []
    tc = []
    for c, i in enumerate(node):
        trip.append(np.c_[i[:-2], i[1:-1], i[2:]])
        tc += [c] * (len(i) - 2)
    trip = np.concatenate(trip)
    first = np.r_[0, np.cumsum([len(i) - 2 for i in node])]

    def fold():
        a, b, c = X[trip].transpose(1, 0, 2)
        A2 = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        k = 2 * A2 / np.maximum(np.linalg.norm(b - a, axis=1) * np.linalg.norm(c - b, axis=1) * np.linalg.norm(c - a, axis=1), 1e-12)
        return np.where(hidden[trip[:, 1]], 0, k * rw)
    stiff = np.ones(len(trip))
    t0 = time.time()
    gap = {}
    vio = np.zeros(0)
    f = fold()
    for it in range(ITER):
        dE, aE = toEnd()
        ro, co, va = [], [], []
        rhs = np.zeros(3 * N)

        def row(i, j, v):
            ro.append(np.ravel(i))
            co.append(np.ravel(j))
            va.append(np.ravel(v))
        # bending
        rt = rw
        al = np.maximum(2., .9 * rt) ** 4 * stiff / H ** 4
        c3 = np.array([1., -2., 1.])
        for p in range(3):
            for q in range(3):
                for k in range(3):
                    row(3 * trip[:, p] + k, 3 * trip[:, q] + k, al * c3[p] * c3[q])
        for v, (ax, w, low) in face.items():
            nb_ = G.indices[G.indptr[v]]
            s = 1e7
            for k in range(3):
                if k != ax:
                    for a, b, gg in ((v, v, 1), (nb_, nb_, 1), (v, nb_, -1), (nb_, v, -1)):
                        row(3 * a + k, 3 * b + k, s * gg)
            for k in range(3):
                if k != ax:
                    row(3 * v + k, 3 * v + k, ANCHOR)
                    rhs[3 * v + k] += ANCHOR * Xs[v, k]
            row(3 * nb_ + ax, 3 * nb_ + ax, 1e7)
            rhs[3 * nb_ + ax] += 1e7 * (w + H if low else w - H)   # one step straight in from the face
            row(3 * v + ax, 3 * v + ax, 1e7)
            rhs[3 * v + ax] += 1e7 * w
        for c, i in enumerate(node):   # across the image axis only
            d, m = match(c)
            t = REF[c][np.minimum(m + 7, len(REF[c]) - 1)] - REF[c][np.maximum(m - 7, 0)]
            t /= np.maximum(np.linalg.norm(t, axis=1), 1e-9)[:, None]
            w = np.clip((dE[i] - 2 * r[i]) / (5 * r[i] + 6), .03, 1)
            # a wide vessel is the sure thing in the image: it stays, and the small ones around it give way
            w = loose * w * hold[i] / np.sqrt(1 + (d / np.where(r[i] < 6, 8, 1e9)) ** 2)
            for a in range(3):
                for b in range(3):
                    mm = w * ((a == b) - .8 * t[:, a] * t[:, b])
                    row(3 * i + a, 3 * i + b, mm)
                    np.add.at(rhs, 3 * i + a, mm * REF[c][m][:, b])
        z = np.arange(nj)   # junctions stay near their place in the image
        for k in range(3):
            row(3 * z + k, 3 * z + k, JW)
            rhs[3 * z + k] += JW * JP[:, k]
        for k in range(3):
            row(3 * fixed + k, 3 * fixed + k, np.full(len(fixed), 1e6))
            rhs[3 * fixed + k] += 1e6 * Xs[fixed, k]
        I, K, d = pairs()
        u = (X[I] - X[K]) / d[:, None]
        # full room from the start would push tight loops shut before they have settled, so it grows
        need = r[I] + r[K] + 1.3 + (GAP - 1.3) * np.clip((it / ITER - RAMP[0]) / (RAMP[1] - RAMP[0]), 0, 1)
        vio = np.maximum(need - d, 0)
        key = I.astype(np.int64) * N + K
        old = np.array([gap.get(int(k), 0.) for k in key])
        lam = np.minimum(np.where(vio > 0, np.maximum(old * 1.5, 3.) * (1 + 2 * vio), old * .8), 3000.)
        # two branches of one junction push each other apart only as far as neither is bent too tightly: near a junction
        # a narrow gap does less harm than a kink
        tight = np.zeros(nseg + 1)
        np.maximum.at(tight, segN[trip[:, 1]], f)
        tight[-1] = 0
        k = (np.maximum(tight[segN[I]], tight[segN[K]]) > .62) & siblings(I, K)
        lam[k] = np.minimum(lam[k], old[k] * .7)
        gap = {int(k): l for k, l in zip(key, lam) if l > .5}
        on = lam > .5
        I, K, u, need, lam = I[on], K[on], u[on], need[on] + .03, lam[on]
        for a in range(3):
            for b in range(3):
                gg = lam * u[:, a] * u[:, b]
                row(3 * I + a, 3 * I + b, gg)
                row(3 * K + a, 3 * K + b, gg)
                row(3 * I + a, 3 * K + b, -gg)
                row(3 * K + a, 3 * I + b, -gg)
            np.add.at(rhs, 3 * I + a, lam * u[:, a] * need)
            np.add.at(rhs, 3 * K + a, -lam * u[:, a] * need)
        for k in range(3):   # walls inside the box
            fr_ = (dE > 4 * rn) | (aE != k)
            lo = LOm[k] + rn + 1.
            hi = HIm[k] - rn - 1.
            for msk, w in ((fr_ & (dE > 0) & (X[:, k] < lo), lo), (fr_ & (dE > 0) & (X[:, k] > hi), hi)):
                z = np.where(msk)[0]
                row(3 * z + k, 3 * z + k, 200 * hold[z])
                rhs[3 * z + k] += 200 * hold[z] * w[z]
        z = np.arange(3 * N)
        row(z, z, np.full(3 * N, .02))
        rhs += .02 * X.ravel()
        Sm = sp.csc_matrix((np.concatenate(va), (np.concatenate(ro), np.concatenate(co))), (3 * N, 3 * N))
        Y = splu(Sm, permc_spec='MMD_AT_PLUS_A', options=dict(SymmetricMode=True), diag_pivot_thresh=0.).solve(rhs).reshape(-1, 3)
        mv = np.linalg.norm(Y - X, axis=1)
        X = X + (Y - X) * np.minimum(1, (1.5 if it < ITER - 15 else .5) / np.maximum(mv, 1e-9))[:, None]
        if it % 8 == 7 and it < ITER - 20:   # even spacing again
            for (c, a, b, q) in nruns:
                i = node[c][a:b + 1]
                s = arc(X[i])
                u_ = np.linspace(0, s[-1], len(i))
                X[i] = np.c_[[np.interp(u_, s, X[i][:, k]) for k in range(3)]].T
                PL[c][a:b + 1] = np.interp(u_, s, PL[c][a:b + 1])
        rw, rn = wall()
        f = fold()
        LM = np.interp(rt, [3, 6], [LIMIT, 1.5])      # a wide vein would cut its corners by tens of um for a bend that is wide enough
        fl = f * LM
        hot = max(.3, 1 - it / (.7 * ITER))
        g_ = np.clip(fl, .5, 2) ** (1.5 * hot)
        g_ = np.where(fl > 1, g_, np.where(stiff > 1, np.maximum(fl, .5) ** (.5 * hot), 1))
        stiff = np.clip(stiff * g_, 1, 400)
        for c in range(nc):
            a, b = first[c], first[c + 1]
            w = max(1, int(np.median(rad[c]) * .5 / H))
            if b > a and stiff[a:b].max() > 1.01:
                stiff[a:b] = np.exp(gaussian_filter1d(maximum_filter1d(np.log(stiff[a:b]), 2 * w + 1), w))
        if it % 10 == 9 or it == ITER - 1:
            log('%3d %4.0fs moved %.3f | fold max %.2f over limit/.6/.8: %d %d %d | contacts %d worst %.2f' % (
                it + 1, time.time() - t0, mv.max(), f.max(), (fl > 1).sum(), (f > .6).sum(), (f > .8).sum(), (vio > .02).sum(), vio.max() if len(vio) else 0))
    ends_in = [int(node[c][0 if e == 0 else -1]) for c, e in cut] + list(tied)
    X[ends_in] = Xs[ends_in]
    n = [unkink(X, i, wall_radius(arc(X[i]), a + [len(i) - 1], q), a + [len(i) - 1]) for i, (a, q) in zip(node, parts)]
    log('kinks left by the smoothing: %d, redrawn as an even bend: %d' % tuple(np.sum(n, 0)))
    for v, (ax, w, low) in face.items():
        X[v, ax] = w
    PN = np.concatenate([X[i] for i in node])
    out = {k: A[k] for k in A if k not in ('P', 'P0', 'off', 'runs', 'J', 'held')}
    at = np.array([X[node[c][0 if e == 0 else -1]] for c, e in oe]).reshape(-1, 3)
    if len(at):
        log('openings moved: median %.2f p95 %.2f max %.2f um' % tuple(np.percentile(np.linalg.norm(at - A['open_xyz'], axis=1), [50, 95, 100])))
    dv = np.concatenate([match(c)[0] for c in range(nc)])
    log('distance from the image axis: median %.2f p95 %.2f p99 %.2f max %.2f' % tuple(np.percentile(dv, [50, 95, 99, 100])))
    if nj:
        jm = np.linalg.norm(X[:nj] - JP, axis=1)
        log('junctions from the image: median %.2f p95 %.2f max %.2f' % tuple(np.percentile(jm, [50, 95, 100])))
    out.update(open_xyz=at, P=PN, off=np.array(noff, np.int32), runs=np.array(nruns, np.int64), J=np.array(nJ, np.int32).reshape(-1, 4))
    stats = dict(axis_dist_median=round(float(np.median(dv)), 3), axis_dist_max=round(float(dv.max()), 2),
                 fold_max=round(float(f.max()), 3), contacts=int((vio > .02).sum()))
    return out, stats


DROP_END_UM = 4.0        # a link's two ends must each be this close to the entry's ends (step 09 moves them a little)
DROP_LENGTH = 0.2        # and its length within this share (or 3 um)
DROP_LEGACY_MAX_UM = 25.0   # an entry with only "at" may only drop a link shorter than this


def read_drop(case, fr):
    """edits/drop_links.json entries in the model frame: {at, ends?, length_um?}"""
    p = case.edits / 'drop_links.json'
    if not p.exists():
        return []
    d = json.loads(p.read_text(encoding='utf-8'))
    model = d.get('frame', 'model') == 'model'
    out = []
    for x in d.get('links', []):
        e = dict(x)
        for k in ('at',):
            if k in e and not model:
                e[k] = fr.to_model(np.array(e[k], float)).tolist()
        if 'ends' in e and not model:
            e['ends'] = fr.to_model(np.array(e['ends'], float)).tolist()
        out.append(e)
    return out


def match_drops(entries, S, fr, log):
    """Which segments the drop_links entries mean. An entry with "ends" and "length_um" must match both ends (4 um)
    and the length (20 %); one with only "at" takes the segment whose middle is within 6 um, but only if that segment
    is short (a small loop's link), so that an old entry cannot cut a long vessel after a rebuild.
    Returns (segment indices, entries that matched nothing or were refused)."""
    if not entries:
        return set(), []
    mids = np.array([fr.to_model(s['P'][len(s['P']) // 2]) for s in S])
    ends = np.array([fr.to_model(np.array([s['P'][0], s['P'][-1]])) for s in S])
    L = np.array([float(s['L']) for s in S])
    drop, bad = set(), []
    for x in entries:
        if x.get('ends') is not None and x.get('length_um') is not None:
            pa, pb = np.array(x['ends'], float)
            err = np.minimum(np.maximum(np.linalg.norm(ends[:, 0] - pa, axis=1), np.linalg.norm(ends[:, 1] - pb, axis=1)),
                             np.maximum(np.linalg.norm(ends[:, 0] - pb, axis=1), np.linalg.norm(ends[:, 1] - pa, axis=1)))
            Lx = float(x['length_um'])
            ok = (err <= DROP_END_UM) & (np.abs(L - Lx) <= max(3.0, DROP_LENGTH * Lx))
            if ok.any():
                drop.add(int(np.argmin(np.where(ok, err, np.inf))))
            else:
                log('drop_links: no link with these ends and length (%.1f um):' % Lx, np.round(x['ends'], 1).tolist())
                bad.append(dict(x, why='no link with these ends and length'))
            continue
        if 'at' not in x:
            bad.append(dict(x, why='no "at" and no "ends"'))
            continue
        p = np.asarray(x['at'], float)
        q = int(np.argmin(np.linalg.norm(mids - p, axis=1)))
        if np.linalg.norm(mids[q] - p) >= 6:
            log('drop_links: no segment midpoint within 6 um of', np.round(p, 1).tolist())
            bad.append(dict(x, why='no segment middle within 6 um'))
        elif L[q] > DROP_LEGACY_MAX_UM:
            log('drop_links: refused at', np.round(p, 1).tolist(), '- the segment there is %.0f um long, not a small '
                'link; give the entry "ends" and "length_um"' % L[q])
            bad.append(dict(x, why='segment there is %.0f um long' % L[q]))
        else:
            drop.add(q)
    return drop, bad


def shut_loops(g, sn, D, log, gone=()):
    """segments to leave out because the final diameters close the hole of their loop; those in `gone` are out already"""
    way = {}                                             # the vessels as they run now. Step 04 makes room in a loop that is shut
    for c, sec in zip(g.C, g.ename):                     # in the image by a wide detour, so both paths have to leave a hole
        for q, a, b in sec:
            way[q] = g.X[c[a:b + 1]]
    left = [q for q in range(len(sn.S)) if q not in set(gone)]
    shut = [([left[k] for k in s], a, h) for s, a, h in without_hole([sn.S[q] for q in left], D[left])]
    out = {k for s in shut for k in s[0]}
    left = [q for q in left if q not in out]
    now = [dict(a=sn.S[q]['a'], b=sn.S[q]['b'], P=way.get(q, sn.S[q]['P'])) for q in left]
    shut += [([left[k] for k in s], a, h) for s, a, h in without_hole([dict(s, L=plen(s['P'])) for s in now], D[left])]
    log('loops that the final diameters close, link left out (segments, um around, hole):', [(q, round(a), round(h, 1)) for q, a, h in shut])
    return [q for s in shut for q in s[0]]


def run(case: Case, args=None):
    log = Log(case, ID)
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE) as st:
        vol = json.loads(case.w('volume.json').read_text(encoding='utf-8'))
        gc.configure(vol['shape'], fr.LO, fr.HI, gap=GAP)
        g0 = Geo.from_dict(load(case.w('geom.npz')))
        sn = SegNet.load(case.w('seg.npz'))
        DM = load(case.w('diam.npz'))
        if getattr(args, 'mend', False):
            g = Geo.from_dict(load(case.w('geom_final.npz')))
            old = load(case.w('model.npz'))
            gone = old['drop'].tolist()                  # the widths may have changed since then: other loops are shut now
            drop, _ = match_drops(read_drop(case, fr), sn.S, fr, log)
            A = export(g, sn, DM, fr, drop, log, sorted({*gone, *shut_loops(g, sn, DM['D'], log, gone)}))
            save(case.w('model_a.npz'), A)
            more = json.loads(Path(args.mend_at).read_text(encoding='utf-8')) if args.mend_at else []
            M = mend(carry(A, old), A, more, log)
            M.pop('P0', None)
            save(case.w('model.npz'), M)
            if case.w('model_spread.npz').exists():
                case.w('model_spread.npz').unlink()
            st.centerlines(model_polylines(M), curves=len(M['off']) - 1, segments=len(M['runs']), openings=len(M['open']),
                           joints=int(len(M['jnode'])), dropped_links=int(len(M['drop'])))
            log.close()
            return
        g = geom(g0, sn, DM['D'], log)
        save(case.w('geom_final.npz'), g.to_dict())
        drop, bad_drops = match_drops(read_drop(case, fr), sn.S, fr, log)
        shut = shut_loops(g, sn, DM['D'], log)
        A = export(g, sn, DM, fr, drop, log, shut)
        save(case.w('model_a.npz'), A)
        M, stats = smooth(A, getattr(args, 'iter', 140), getattr(args, 'anchor', 100.), log)
        save(case.w('model.npz'), M)
        if case.w('model_spread.npz').exists():
            case.w('model_spread.npz').unlink()
        st.centerlines(model_polylines(M), curves=len(M['off']) - 1, segments=len(M['runs']), openings=len(M['open']),
                       joints=int(len(M['jnode'])), dropped_links=int(len(M['drop'])), drop_links_unused=len(bad_drops), **stats)
        if bad_drops:
            st.notes('%d drop_links entries matched no link and were skipped (see work/log.txt): fix or remove them'
                     % len(bad_drops))
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
