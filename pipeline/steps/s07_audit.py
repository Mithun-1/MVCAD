"""Step 3b (guide "Crossings"): find vessels joined where they only pass over or under each other, and blobs.

    python -m pipeline.steps.s07_audit CASE [--accept]

Runs on the segment graph of step 04 (and the flow of step 06 if there is one). Shapes, each of two straight
vessels at different depths (a straight line = two vessels within about 45 deg of opposite, measured 3-10 um out):
  H bridge      a short link (< 16 um) running mostly along depth between two junctions where the other vessels
                continue straight on, lines >= 5 um apart in depth                                  -> cut the link
  X junction    a junction of 4-5 vessels where a straight pair sits >= 3 um deeper or shallower than the rest
                (5-12 um out); 1 um when the rest is also straight and the mask is as thick as both stacked -> uncross
  stretched X   two 3-way junctions joined by a link < 15 um, each vessel on one side running straight on into one
                on the other, lines >= 3.5 um apart in depth                       -> join the two junctions, part
  + junction / branches at one point / blob (rule 11): junctions grouped by links < 10 um (14 um when both lines run
                straight through); flagged when the arms pair into straight lines, or 3+ junctions, or the mask is
                1.4x wider than the widest vessel                                          -> dissolve (or, when the
                smaller branch is a short vessel < 80 um that only runs to a face, cutbranch)
  depth link without signal: a link between two junctions running mostly along depth, shorter than 2 D + 6 image
                steps, whose own stretch (past both end radii) shows a vessel ridge over less than 60 % of it in the
                raw image (pipeline/openings.py): two vessels at different depths joined through the blur, whatever
                the other vessels do                                                                -> cut the link
  wide vessel   small branches of a vessel over 12 um wide start at its wall, not at its axis, so branches that share a
                place on the axis are no crossing and are left alone; when two of them line up past the side of the wide
                vessel, the place is reported to look at by eye, as parting them would run through its lumen
Reported, not edited: depth bridges and steep branches, junctions of 4+ vessels, split-merge-split places along the
first flow, and mask pieces the graph does not cover ("missed").
Writes work/audit.json, edits/audit_proposed.json (not applied: names not starting with a digit are not edits),
with --accept also edits/NN_audit_rK.json (applied by the next 03_graph); views/audit_*.json, one per flagged place;
stage 07_audit (flagged segments). Rerun steps 03-07 after accepting until the audit finds nothing.
Ported from v2/cross_audit.py, xlink_audit.py, audit_plus.py, audit_conn.py and cfd_model/scripts/r_missed.py.
"""
from __future__ import annotations

import json
from collections import Counter

import networkx as nx
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from .. import edits as ed
from ..common import Case, Log, load, load_volume, mc, step_main
from ..edits import pairings
from ..segnet import SegNet
from ..stageio import seg_polylines

ID, TITLE = '07_audit', 'Crossing / blob audit'
LMAX, LMAX_STRAIGHT = 10., 14.
WIDE = 12.           # um, from this diameter on a branch starts well away from the axis


def add_args(ap):
    ap.add_argument('--accept', action='store_true', help='write the proposed edits as the next edits/NN_audit_rK.json')
    ap.add_argument('--no-views', action='store_true')


class Audit:
    def __init__(self, sn: SegNet, mask, edt, Q=None, image=None, px=1.0, dz=1.0):
        self.sn, self.M, self.E, self.Q = sn, mask, edt, Q
        self.I, self.px, self.dz = image, px, dz
        self.S, self.at, self.X, self.cls, self.op = sn.S, sn.at, sn.X, sn.cls, sn.open
        self.SH = np.array(mask.shape)

    # geometry of the arms
    def arm(self, q, n):
        S = self.S
        P = S[q]['P'] if S[q]['a'] == n else S[q]['P'][::-1]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        return P, s

    def tang(self, q, n, d0=3., d1=10.):
        P, s = self.arm(q, n)
        i1 = min(len(P) - 1, int(np.searchsorted(s, d1)))
        t = P[i1] - P[0]
        return t / max(np.linalg.norm(t), 1e-9)

    def far(self, q, n, d0=5., d1=12.):
        P, s = self.arm(q, n)
        k = (s >= d0) & (s <= d1)
        return P[k].mean(0) if k.any() else P[-1]

    def thick(self, p):
        """mask run along depth through (row,col) of p, in um"""
        r, c = int(round(p[1])), int(round(p[2]))
        col = self.M[:, np.clip(r, 0, self.SH[1] - 1), np.clip(c, 0, self.SH[2] - 1)]
        z = int(np.clip(round(p[0]), 0, self.SH[0] - 1))
        if not col[z]:
            return 0.
        a = z
        while a > 0 and col[a - 1]:
            a -= 1
        b = z
        while b < self.SH[0] - 1 and col[b + 1]:
            b += 1
        return float(b - a + 1)

    def pairs(self, n, qs, thr=-.7):
        T = {q: self.tang(q, n) for q in qs}
        out = []
        used = set()
        for d, q1, q2 in sorted((float(T[a] @ T[b]), a, b) for i, a in enumerate(qs) for b in qs[i + 1:]):
            if d < thr and q1 not in used and q2 not in used:
                out.append((q1, q2, d))
                used |= {q1, q2}
        return out, T

    def edtmax(self, p, r=3):
        z, y, x = np.round(p).astype(int)
        return float(self.E[max(z - r, 0):z + r + 1, max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1].max())

    def on_wide(self, at, qs):
        """'' unless the vessels qs around the point `at` are small branches of one wide vessel. Then 'sides', or 'past'
        when two of the branches are in line with each other and pass beside its axis"""
        S = self.S
        D = {q: S[q]['D'] for q in qs}
        top = max(D.values())
        thin = [q for q in qs if D[q] < .65 * top]
        if top < WIDE or len(thin) < max(1, len(qs) - 2):
            return ''
        wall = []
        for q in thin:
            P = S[q]['P']
            d = np.linalg.norm(P - at, axis=1)
            if d[-1] < d[0]:
                P, d = P[::-1], d[::-1]
            out = d > top / 2 + 1
            i = int(out.argmax()) if out.any() else len(P) - 1
            t = P[min(i + 8, len(P) - 1)] - P[i]
            wall.append((P[i], t / max(np.linalg.norm(t), 1e-9)))
        for i, (p, t) in enumerate(wall):
            for q, u in wall[i + 1:]:
                w = np.clip((at - p) @ (q - p) / max((q - p) @ (q - p), 1e-9), 0, 1)
                if t @ u < -.7 and np.linalg.norm(p + w * (q - p) - at) > .3 * top:
                    return 'past'
        return 'sides'

    # cross_audit: H links and X nodes
    def cross(self):
        S, at, X, op, cls = self.S, self.at, self.X, self.op, self.cls
        calls, edits = [], []
        for q, s in enumerate(S):
            a, b = s['a'], s['b']
            if a in op or b in op or len(at[a]) < 3 or len(at[b]) < 3 or a == b:
                continue
            P = s['P']
            L = s['L']
            dz = P[-1, 0] - P[0, 0]
            ch = np.linalg.norm(P[-1] - P[0])
            if L >= 16 or abs(dz) < .5 * ch:
                continue
            ends = []
            for n in (a, b):
                rest = [r for r in at[n] if r != q]
                pr, T = self.pairs(n, rest)
                ends.append((n, rest, pr))
            st = [bool(e[2]) for e in ends]
            za = np.mean([self.far(r, a)[0] for r in ends[0][1]])
            zb = np.mean([self.far(r, b)[0] for r in ends[1][1]])
            Da = max(S[r]['D'] for r in ends[0][1])
            Db = max(S[r]['D'] for r in ends[1][1])
            mid = P[len(P) // 2]
            th = self.thick(mid)
            ok = all(st) and abs(za - zb) >= 5
            calls.append(dict(kind='H', seg=q, L=round(L, 1), at=mid.round(1).tolist(), straight_ends=st, sep=round(float(za - zb), 1), thick=th,
                              Da=round(Da, 1), Db=round(Db, 1), D=round(s['D'], 1), cls=str(cls[q]), cross=bool(ok), segs=[q]))
            if ok:
                edits.append(dict(op='cut', ends=[X[a].round(1).tolist(), X[b].round(1).tolist()], why='H crossing bridge, seg %d' % q))
        # depth links with no signal of their own (any shape around them): needs the raw image
        if self.I is not None:
            from ..openings import contrast, link_signal
            done = {c['seg'] for c in calls if c['kind'] == 'H' and c['cross']}
            res = max(1.0, self.px, self.dz)
            for q, s in enumerate(S):
                a, b = s['a'], s['b']
                if q in done or a in op or b in op or len(at[a]) < 3 or len(at[b]) < 3 or a == b:
                    continue
                P = s['P']
                ch = np.linalg.norm(P[-1] - P[0])
                if s['L'] >= 2 * s['D'] + 6 * res or abs(P[-1, 0] - P[0, 0]) < .5 * max(ch, 1e-9):
                    continue
                nb = [r for n in (a, b) for r in at[n] if r != q]
                ref = float(np.median([np.median(contrast(self.I, S[r]['P'][::2], max(S[r]['D'] / 2, 1.5), res)) for r in nb]))
                ra = max(S[r]['D'] / 2 for r in at[a] if r != q)
                rb = max(S[r]['D'] / 2 for r in at[b] if r != q)
                share = link_signal(P, self.I, s['D'] / 2, ra, rb, self.px, self.dz, ref=ref)
                if share < .6:
                    mid = P[len(P) // 2]
                    calls.append(dict(kind='H', seg=q, L=round(s['L'], 1), at=mid.round(1).tolist(), signal=round(share, 2), D=round(s['D'], 1),
                                      cls=str(cls[q]), cross=True, why='no signal along the link', segs=[q]))
                    edits.append(dict(op='cut', ends=[X[a].round(1).tolist(), X[b].round(1).tolist()],
                                      why='depth link without signal (%.0f%% ridge), seg %d' % (100 * share, q)))
        hcut = {c['seg'] for c in calls if c['kind'] == 'H' and c['cross']}
        for n, qs in at.items():
            if len(qs) < 4 or n in op:
                continue
            pr, T = self.pairs(n, qs)
            if not pr:
                continue
            p = X[n]
            th = self.thick(p)
            for q1, q2, d in pr:
                rest = [q for q in qs if q not in (q1, q2)]
                z_line = (self.far(q1, n)[0] + self.far(q2, n)[0]) / 2
                z_rest = np.mean([self.far(q, n)[0] for q in rest])
                D_line = (S[q1]['D'] + S[q2]['D']) / 2
                D_rest = max(S[q]['D'] for q in rest)
                sep = z_line - z_rest
                two = len(self.pairs(n, rest)[0]) > 0
                stacked = th >= .8 * (D_line + D_rest)
                ok = (abs(sep) >= 3) or (two and stacked and abs(sep) >= 1)
                calls.append(dict(kind='X', node=int(n), deg=len(qs), at=p.round(1).tolist(), line=[q1, q2], straight=round(d, 2), rest=rest,
                                  sep=round(float(sep), 1), thick=th, D_line=round(D_line, 1), D_rest=round(D_rest, 1), cross=bool(ok), segs=list(qs)))
                if ok and set(qs) & hcut:
                    calls[-1]['cross'] = False
                    calls[-1]['note'] = 'H cut here'
                    ok = False
                if ok and self.on_wide(p, qs):
                    calls[-1].update(cross=False, wide=self.on_wide(p, qs))
                    ok = False
                if ok:
                    keep = [self.far(q, n, 3, 6).round(1).tolist() for q in (q1, q2)]
                    sh = float(np.sign(sep) * min(max((D_line + D_rest) / 4, 3), 6))
                    edits.append(dict(op='uncross', at=p.round(1).tolist(), keep=keep, shift=[sh, 0, 0], why='X crossing, node %d' % n))
                    break
        return calls, edits

    # xlink_audit: stretched X
    def xlink(self, busy):
        S, at, op = self.S, self.at, self.op
        out, edits = [], []
        for q, s in enumerate(S):
            a, b = s['a'], s['b']
            if a == b or a in op or b in op or len(at[a]) != 3 or len(at[b]) != 3 or s['L'] >= 15:
                continue
            ua = [r for r in at[a] if r != q]
            vb = [r for r in at[b] if r != q]
            if len(ua) != 2 or len(vb) != 2:
                continue
            Ta = {r: self.tang(r, a) for r in ua}
            Tb = {r: self.tang(r, b) for r in vb}
            best = None
            for (u1, u2) in [(ua[0], ua[1]), (ua[1], ua[0])]:
                d1 = float(Ta[u1] @ Tb[vb[0]])
                d2 = float(Ta[u2] @ Tb[vb[1]])
                if best is None or d1 + d2 < best[0]:
                    best = (d1 + d2, (u1, vb[0]), (u2, vb[1]), d1, d2)
            _, l1, l2, d1, d2 = best
            if d1 > -.6 or d2 > -.6:
                continue
            z1 = (self.far(l1[0], a)[0] + self.far(l1[1], b)[0]) / 2
            z2 = (self.far(l2[0], a)[0] + self.far(l2[1], b)[0]) / 2
            P = s['P']
            mid = P[len(P) // 2]
            sep = float(z1 - z2)
            ok = abs(sep) >= 3.5 and not ({q, *ua, *vb} & busy)
            wide = self.on_wide(mid, [*ua, *vb]) if ok else ''
            ok = ok and not wide
            out.append(dict(kind='stretchedX', seg=q, L=round(s['L'], 1), at=mid.round(1).tolist(), line1=list(l1), line2=list(l2),
                            straight=[round(d1, 2), round(d2, 2)], sep=round(sep, 1), thick=self.thick(mid), D=round(s['D'], 1),
                            cls=str(self.cls[q]), cross=bool(ok), wide=wide, segs=[q, *ua, *vb]))
            if ok:
                keep = [self.far(l1[0], a, 3, 6).round(1).tolist(), self.far(l1[1], b, 3, 6).round(1).tolist()]
                edits.append(dict(op='uncross', at=mid.round(1).tolist(), ends=[self.X[a].round(1).tolist(), self.X[b].round(1).tolist()],
                                  keep=keep, shift=[3.0 * float(np.sign(sep)), 0, 0], why='X stretched over a %d um link, seg %d' % (round(s['L']), q)))
        return out, edits

    # audit_plus: + junctions, branches at one point, blobs
    def plus(self, busy):
        S, at, X, op = self.S, self.at, self.X, self.op
        J = [n for n in at if len(at[n]) >= 3 and n not in op]
        g = nx.Graph()
        g.add_nodes_from(J)

        def straight_link(q):
            a, b = S[q]['a'], S[q]['b']
            ua = [r for r in at[a] if r != q]
            vb = [r for r in at[b] if r != q]
            if len(ua) != 2 or len(vb) != 2:
                return False
            Ta = {r: self.tang(r, a) for r in ua}
            Tb = {r: self.tang(r, b) for r in vb}
            return min(max(float(Ta[ua[0]] @ Tb[vb[0]]), float(Ta[ua[1]] @ Tb[vb[1]])),
                       max(float(Ta[ua[1]] @ Tb[vb[0]]), float(Ta[ua[0]] @ Tb[vb[1]]))) < -.5
        for q, s in enumerate(S):
            if s['a'] != s['b'] and s['a'] in g and s['b'] in g and (s['L'] < LMAX or (s['L'] < LMAX_STRAIGHT and straight_link(q))):
                g.add_edge(s['a'], s['b'], q=q)
        out, edits = [], []
        for c in nx.connected_components(g):
            c = set(c)
            inner = {g[u][v]['q'] for u, v in g.subgraph(c).edges}
            arms = [(q, n) for n in c for q in at[n] if q not in inner]
            # a loop of the cluster on itself (both ends in the cluster) counts twice; skip such clusters
            if len(arms) != len(set(a for a, _ in arms)) or len(arms) < 4 or len(arms) > 10:
                continue
            T = {q: self.tang(q, n) for q, n in arms}
            Z = {q: self.far(q, n)[0] for q, n in arms}
            D = {q: S[q]['D'] for q, _ in arms}
            qs = [q for q, _ in arms]
            best = None
            for p, l in pairings(qs):
                if len(l) > 1:
                    continue
                sc = sum(float(T[a] @ T[b]) + .03 * abs(Z[a] - Z[b]) for a, b in p)
                if best is None or sc < best[0]:
                    best = (sc, p, l)
            sc, p, l = best
            dots = [round(float(T[a] @ T[b]), 2) for a, b in p]
            ctr = np.mean([X[n] for n in c], 0)
            w = self.edtmax(ctr)
            rmax = max(D.values()) / 2
            blob = w >= 1.4 * rmax and w >= 4.5
            kind = 'X' if len(c) == 1 else ('+' if len(c) == 2 else 'blob%d' % len(c))
            straight = all(d < -.5 for d in dots)
            plus = False
            m = o = None
            if len(qs) == 4 and min(dots) < -.7:
                m = p[int(np.argmin(dots))]
                o = [q for q in qs if q not in m]
                u = T[m[0]] - T[m[1]]
                u /= np.linalg.norm(u)
                pa = T[o[0]] - (T[o[0]] @ u) * u
                pb = T[o[1]] - (T[o[1]] @ u) * u
                plus = float(pa @ pb) < 0 and len(c) <= 2
            flag = straight or (len(c) >= 3) or (blob and min(dots) < -.5) or plus
            segs = sorted(set(qs) | inner)
            if flag and set(segs) & busy:
                flag = False
            wide = self.on_wide(ctr, qs) if flag else ''
            flag = flag and not wide
            rec = dict(kind=kind if not blob or kind != 'X' else 'blob', nodes=sorted(int(n) for n in c), at=ctr.round(1).tolist(), arms=qs,
                       pairs=[list(x) for x in p], dots=dots, left=l, zsep=[round(abs(Z[a] - Z[b]), 1) for a, b in p], mask_r=round(w, 1),
                       rmax=round(rmax, 1), blob=bool(blob), plus=bool(plus), flag=bool(flag), cross=bool(flag), wide=wide, segs=segs)
            out.append(rec)
            if not flag:
                continue
            lm = LMAX_STRAIGHT + 1 if any(S[q]['L'] >= LMAX for q in inner) else LMAX + 1
            r = float(max(6, max(np.linalg.norm(X[n] - ctr) for n in c) + 3))
            # branches at one point on the mother vessel, the smaller a short vessel that only runs to a face: drop it
            if o is not None and not plus and len(c) <= 2:
                small = min(o, key=lambda q: D[q])
                nn = dict(arms)[small]
                other = S[small]['b'] if S[small]['a'] == nn else S[small]['a']
                if other in op and S[small]['L'] < 80:
                    P = S[small]['P']
                    edits.append(dict(op='cutbranch', at=X[nn].round(1).tolist(), toward=P[len(P) // 2].round(1).tolist(),
                                      why='branches at one point; the smaller (%d um) only runs to a face' % round(S[small]['L'])))
                    rec['fix'] = 'cutbranch'
                    continue
                edits.append(dict(op='dissolve', at=ctr.round(1).tolist(), r=r, lmax=lm, mother_first=True,
                                  why='branches at one place on the mother vessel, nodes %s' % rec['nodes']))
                rec['fix'] = 'dissolve (mother first)'
                continue
            edits.append(dict(op='dissolve', at=ctr.round(1).tolist(), r=r, lmax=lm, why='%s junction, nodes %s' % (rec['kind'], rec['nodes'])))
            rec['fix'] = 'dissolve'
        return out, edits

    # audit_conn: report
    def conn(self):
        S, at, X, op, cls, Q = self.S, self.at, self.X, self.op, self.cls, self.Q
        deg = {n: len(v) for n, v in at.items()}
        bridges = []
        for q, s in enumerate(S):
            a, b = s['a'], s['b']
            P = s['P']
            dz = abs(P[-1, 0] - P[0, 0])
            ch = np.linalg.norm(P[-1] - P[0])
            if a in op or b in op:
                continue
            if deg[a] >= 3 and deg[b] >= 3 and s['L'] < 16 and dz > .5 * ch:
                bridges.append(dict(kind='depth link', seg=q, L=round(s['L'], 1), dz=round(dz, 1), D=round(s['D'], 1), at=P[len(P) // 2].round(1).tolist(), segs=[q]))
        for n, qs in at.items():
            if len(qs) < 3:
                continue
            T = {q: self.tang(q, n, 0, 6) for q in qs}
            for q in qs:
                rest = [r for r in qs if r != q]
                if len(rest) < 2:
                    continue
                best = min((float(T[r1] @ T[r2]), r1, r2) for i, r1 in enumerate(rest) for r2 in rest[i + 1:])
                if best[0] < -0.8 and abs(T[q][0]) > 0.6:
                    bridges.append(dict(kind='steep branch', seg=q, node=int(n), L=round(S[q]['L'], 1), D=round(S[q]['D'], 1), through=[best[1], best[2]],
                                        tdepth=round(float(T[q][0]), 2), at=X[n].round(1).tolist(), segs=[q]))
        x4 = [dict(kind='4+ junction', node=int(n), deg=len(v), at=X[n].round(1).tolist(), segs=list(v)) for n, v in at.items() if len(v) >= 4]
        sms = []
        nm = ns = 0
        if Q is not None:
            a = np.array([s['a'] for s in S])
            b = np.array([s['b'] for s in S])
            up = np.where(Q >= 0, a, b)
            dn = np.where(Q >= 0, b, a)
            nin = {n: [q for q in at[n] if dn[q] == n] for n in at}
            nout = {n: [q for q in at[n] if up[q] == n] for n in at}
            kind = lambda n: 'split' if len(nin[n]) == 1 and len(nout[n]) >= 2 else 'merge' if len(nin[n]) >= 2 and len(nout[n]) == 1 else 'other'
            for n in at:
                if kind(n) != 'merge':
                    continue
                o = nout[n][0]
                m = dn[o]
                if m in at and kind(m) == 'split' and any(kind(up[i]) == 'split' for i in nin[n]):
                    sms.append(dict(kind='split-merge-split', merge=int(n), split_after=int(m), link=int(o), L=round(S[o]['L'], 1), at=X[n].round(1).tolist(),
                                    segs=[int(o)] + nin[n]))
            nm = sum(kind(n) == 'merge' for n in at)
            ns = sum(kind(n) == 'split' for n in at)
        return bridges, x4, sms, nm, ns

    def missed(self, margin=2.5, min_vox=60):
        """mask parts the graph does not cover: vessel voxels farther than r + 2.5 um from every tube"""
        P, R = [], []
        for s in self.S:
            p = s['P']
            L = s['s']
            u = np.arange(0, L[-1] + .01, .5)
            P.append(np.c_[tuple(np.interp(u, L, p[:, k]) for k in range(3))])
            R.append(np.full(len(u), s['D'] / 2))
        P = np.vstack(P)
        R = np.concatenate(R)
        V = np.argwhere(self.M)
        d, i = cKDTree(P).query(V, workers=-1)
        far = d > R[i] + margin
        F = np.zeros(self.M.shape, bool)
        F[tuple(V[far].T)] = 1
        lab, n = ndi.label(F)
        sz = np.bincount(lab.ravel())
        out = []
        if n:
            objs = ndi.find_objects(lab)
            for k in np.argsort(-sz[1:])[:40] + 1:
                if sz[k] < min_vox:
                    break
                sl = objs[k - 1]
                c = np.argwhere(lab[sl] == k) + [s.start for s in sl]
                out.append(dict(kind='missed', vol_um3=int(sz[k]), at=c.mean(0).round(1).tolist(), extent=(c.max(0) - c.min(0) + 1).tolist(),
                                max_edt=round(float(self.E[tuple(c.T)].max()), 1), segs=[]))
        return out, float(far.mean()) if len(far) else 0.


def _key_point(e):
    return e['at'] if 'at' in e else e.get('ends', e.get('pts', [[np.nan] * 3]))[0]


def drop_stuck(proposed, case, tol=3.0):
    """Leave out proposals that repeat an edit of an earlier accepted round that did not apply (same kind, same
    place within tol um): proposing it again would loop. Returns (proposed, stuck); stuck places need a human or
    agent look (a hand-made edit of another kind, or a larger r)."""
    if not case.w('net.npz').exists():
        return proposed, []
    failed = [e for src, e in (load(case.w('net.npz')).get('failed_edits') or []) if '_audit_r' in str(src)]
    if not failed:
        return proposed, []
    keep, stuck = [], []
    for e in proposed:
        p = np.asarray(_key_point(e), float)
        same = any(f.get('op') == e['op'] and np.linalg.norm(np.asarray(_key_point(f), float) - p) < tol for f in failed)
        (stuck if same else keep).append(e)
    return keep, stuck


def run(case: Case, args=None):
    log = Log(case, ID)
    fr = case.frame()
    accept = getattr(args, 'accept', False)
    with mc.stage(case.dir, ID, TITLE) as st:
        sn = SegNet.load(case.w('seg.npz'))
        mask, edt, image = load_volume(case, 'mask', 'edt', 'image')
        Q = load(case.w('flow.npz'))['Q'] if case.w('flow.npz').exists() else None
        A = Audit(sn, mask, edt, Q, image.astype(np.float32), fr.px, fr.dz)
        cross, e1 = A.cross()
        busy = {q for c in cross if c['cross'] for q in c['segs']}
        xl, e2 = A.xlink(busy)
        busy |= {q for c in xl if c['cross'] for q in c['segs']}
        pl, e3 = A.plus(busy)
        bridges, x4, sms, nm, ns = A.conn()
        miss, frac = A.missed()
        nH = sum(c['kind'] == 'H' and c['cross'] for c in cross)
        nX = sum(c['kind'] == 'X' and c['cross'] for c in cross)
        nS = sum(c['cross'] for c in xl)
        cnt_plus = Counter(o['kind'] for o in pl if o['flag'])
        log('H candidates', sum(c['kind'] == 'H' for c in cross), 'crossing', nH, '| X candidates', sum(c['kind'] == 'X' for c in cross), 'crossing', nX)
        log('stretched X candidates', len(xl), 'crossing', nS)
        log('+ / blob clusters', len(pl), 'flagged', dict(cnt_plus), 'blob by width', sum(o['blob'] for o in pl))
        beside = [c for c in cross + xl + pl if c.get('wide')]
        past = []
        for c in beside:
            if c['wide'] == 'past' and not any(np.linalg.norm(np.subtract(c['at'], o['at'])) < 10 for o in past):
                past.append(c)
        log('small branches at one place of a wide vessel, left alone', len(beside), '| two of them in line past it, look by eye', len(past))
        log('depth links / steep branches', len(bridges), '| junctions of 4+', len(x4), '| split-merge-split', len(sms) if Q is not None else 'no flow',
            '| merges', nm, 'splits', ns)
        log('mask not covered by the graph: %.1f%% of mask voxels, %d pieces >= 60 um3' % (100 * frac, len(miss)))
        for c in [c for c in cross + xl if c['cross']] + [o for o in pl if o['flag']]:
            log(' ', c['kind'], np.round(fr.to_model(c['at']), 1).tolist(), 'sep', c.get('sep', c.get('zsep')), 'fix', c.get('fix', ''))
        proposed, stuck = drop_stuck(e1 + e2 + e3, case)
        for e in stuck:
            log('  not proposed again (an accepted edit there did not apply; look by eye):', e['op'],
                np.round(fr.to_model(_key_point(e)), 1).tolist())
        report = dict(crossings=cross, stretched=xl, plus=pl, bridges=bridges, x4=x4, sms=sms, missed=miss, proposed=proposed,
                      stuck=stuck,
                      counts=dict(H=nH, X=nX, stretchedX=nS, plus=dict(cnt_plus), blobs=sum(o['blob'] and o['flag'] for o in pl),
                                  proposed_edits=len(proposed), stuck=len(stuck), x4=len(x4), sms=len(sms), missed=len(miss)))
        # to the model frame for people and agents
        for group in (cross, xl, pl, bridges, x4, sms, miss):
            for c in group:
                c['at_model'] = np.round(fr.to_model(c['at']), 1).tolist()
        mc.write_json(case.w('audit.json'), report)
        mc.write_json(case.edits / 'audit_proposed.json', ed.to_model_file(proposed, fr, note='proposed by 07_audit; not applied until accepted'))
        written = None
        if accept and proposed:
            k = 1 + sum(1 for f in case.edits.glob('*_audit_r*.json'))
            num = max([int(f.name[:2]) for f in case.edit_files() if f.name[:2].isdigit()] + [19]) + 1
            written = case.edits / ('%02d_audit_r%d.json' % (num, k))
            mc.write_json(written, ed.to_model_file(proposed, fr, note='accepted from 07_audit round %d' % k))
            log('accepted', len(proposed), 'edits ->', written.name)
        # stage and views
        flags = {}
        places = []
        for c in [c for c in cross + xl if c['cross']] + [o for o in pl if o['flag']]:
            lab = {'H': 'H bridge', 'X': 'X junction', 'stretchedX': 'stretched X'}.get(c['kind'], c['kind'] + ' junction' if c['kind'] != 'blob' else 'blob')
            for q in c['segs']:
                flags.setdefault(q, lab)
            places.append((lab, c))
        for c in past:
            for q in c['segs']:
                flags.setdefault(q, 'check: vessel past a wide one?')
        for c in bridges + x4 + sms:
            for q in c['segs']:
                flags.setdefault(q, 'check: ' + c['kind'])
        st.centerlines(seg_polylines(sn, fr, flags=flags), stuck_edits=len(stuck), H=nH, X=nX, stretchedX=nS, plus=sum(cnt_plus.values()),
                       blobs=report['counts']['blobs'], proposed_edits=len(proposed), junctions_4plus=len(x4), split_merge_split=len(sms),
                       missed_pieces=len(miss), accepted=written.name if written else None)
        if not getattr(args, 'no_views', False):
            # one view per flagged place: audit_now_* for the open findings (rewritten every run); when the edits are
            # accepted, also audit_<edit file>_* that stay, so the human can check each fix in the later stages
            mc.remove_views(case.dir, 'audit_now_')
            dax = 'xyz'[fr.axis[0]]
            look = 'xyz'[[k for k in range(3) if k != fr.axis[0]][0]]     # look across the depth axis, so depth shows
            todo = [('now', lab, c, ID) for lab, c in places] + [('now', 'vessel past a wide one?', c, ID) for c in past] + [('now', 'missed vessel?', m, ID) for m in miss[:15]]
            if written:
                todo += [(written.stem, lab, c, None) for lab, c in places]
            count = {}
            for tag, lab, c, sid in todo:
                k = count[tag] = count.get(tag, -1) + 1
                p = fr.to_model(c['at']).tolist()
                extra = {kk: c[kk] for kk in ('sep', 'zsep', 'thick', 'dots', 'mask_r', 'rmax', 'fix', 'vol_um3') if kk in c}
                note = '%s; depth axis is %s. %s' % (lab, dax, json.dumps(extra))
                if sid is None:
                    note += ' Fixed by edits/%s; check it in the later stages.' % written.name
                v = mc.focus_view('audit_%s_%02d' % (tag, k), '%s at %s' % (lab, np.round(p).astype(int).tolist()), p, sid or ID,
                                  radius=18, look_axis=look, segments=c['segs'] if sid else [], notes=note, clip_thickness=24)
                if sid is None:
                    v['right'] = {'source': 'stage:04_geometry'}   # the rebuilt geometry shows the fix after the next round
                mc.write_view(case.dir, v)
        st.notes('%d crossings / blobs flagged, %d edits proposed (edits/audit_proposed.json)%s%s' % (
            len(places), len(proposed), '; accepted as ' + written.name if written else '',
            '; %d places where an accepted edit did not apply: fix by hand (work/audit.json "stuck")' % len(stuck) if stuck else ''))
    log.close()
    return report


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
