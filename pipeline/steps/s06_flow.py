"""Step 5b (guide step 5, first 1D flow): flow directions for the diameter rules and the split-merge-split audit.

    python -m pipeline.steps.s06_flow CASE

Poiseuille flow in every segment with the Pries 1992 viscosity at 35% hematocrit; mass conserved at every junction.
Opening pressures are fitted (least squares, after Fry et al. 2012) so that segment speeds approach size-based
targets, with arteriole openings feeding the block and venule openings draining it. Needs labels (step 05); without
any A or V opening it writes no flow and the diameter step then fits without direction rules.
This is an internal first flow for directions only: no pressure decks are written (see the guide, "for later").
Writes work/flow.npz and stage 06_flow (segments drawn in the flow direction, flagged where speed < 0.1 mm/s).
Ported from flow_1d/solve.py and first_flow.py.
"""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sl

from ..common import Case, Log, mc, save, step_main
from ..segnet import SegNet
from ..stageio import LABEL

ID, TITLE = '06_flow', 'First 1D flow (directions)'
MU = 1e-3
HD = .35
MMHG = 133.322


def add_args(ap):
    pass


def murel(d, hd=HD):
    """Pries et al. 1992, blood in glass tubes"""
    m45 = 220 * np.exp(-1.3 * d) + 3.2 - 2.44 * np.exp(-.06 * d ** .645)
    C = (.8 + np.exp(-.075 * d)) * (-1 + 1 / (1 + 1e-11 * d ** 12)) + 1 / (1 + 1e-11 * d ** 12)
    return 1 + (m45 - 1) * ((1 - hd) ** C - 1) / ((1 - .45) ** C - 1)


def target(D, c):
    """mean blood velocity (mm/s): centreline RBC speeds of Santisakultarm et al. 2012, times 0.63 for the blunted
    profile (arterioles, venules) or times tube/discharge hematocrit in capillaries"""
    v = np.full(len(D), 1.5 * .22 / HD)
    A_ = c == 'A'
    V_ = c == 'V'
    v[A_] = .63 * np.where(D[A_] > 10, 3 + .2 * (D[A_] - 10), 1.5 + 1.5 * np.clip((D[A_] - 5) / 5, 0, 1))
    v[V_] = .63 * np.where(D[V_] > 10, 1 + .06 * (D[V_] - 10), 1.25)
    return v


class Flow:
    def __init__(self, sn: SegNet):
        S, at, op = sn.S, sn.at, sn.open
        self.sn = sn
        nN, nS = len(sn.X), len(S)
        self.a = a = np.array([s['a'] for s in S])
        self.b = b = np.array([s['b'] for s in S])
        self.L = np.array([s['L'] for s in S])
        D = np.array([s['Dh'] for s in S])
        self.cls = cls = np.array(sn.cls, dtype='<U1')
        G = np.zeros(nS)
        for q, s in enumerate(S):
            m = np.diff(s['s'])
            w = s['r'][1:] + s['r'][:-1]
            G[q] = 1 / ((128 * MU * murel(w) / np.pi / (w * 1e-6) ** 4 * m * 1e-6).sum())     # m3/s/Pa
        A = np.pi / 4 * (D * 1e-6) ** 2
        self.IN = [n for n in op if cls[at[n][0]] == 'A']
        self.OUT = [n for n in op if cls[at[n][0]] == 'V']
        self.vt = target(D, cls) * 1e-3
        B = np.array(sorted(op))
        I = np.setdiff1d(np.arange(nN), B)
        inc = sp.csr_matrix((np.r_[np.ones(nS), -np.ones(nS)], (np.r_[np.arange(nS), np.arange(nS)], np.r_[a, b])), shape=(nS, nN))
        K = (inc.T @ sp.diags(G * 1e15) @ inc).tocsr()
        T = np.zeros((nN, len(B)))
        T[B, np.arange(len(B))] = 1
        if len(I):
            Kii = K[I][:, I].tocsc()
            # isolated pieces without openings are not in a valid graph; regularise lightly so splu never fails
            T[I] = -sl.splu(Kii + sp.identity(len(I), format='csc') * 1e-12 * abs(Kii).max()).solve(K[I][:, B].toarray())
        self.T = T                                     # node pressure = T @ opening pressure
        self.VM = (inc @ T) * (G / A)[:, None]         # velocity a->b per Pa at the openings
        self.QM = self.VM * A[:, None]
        self.B = B
        self.pos = {n: i for i, n in enumerate(B)}
        self.sgn_out = np.array([1. if S[at[n][0]]['b'] == n else -1. for n in B])   # + = leaves the block
        self.fixed = {**{n: -1. for n in self.IN}, **{n: 1. for n in self.OUT}}
        p0 = np.full(len(B), 22.)
        for n in self.IN:
            p0[self.pos[n]] = 40.
        for n in self.OUT:
            p0[self.pos[n]] = 12.
        self.p0 = p0 * MMHG

    def run(self, lamP=.02, wfix=6., it=80):
        VM, vt, B, at = self.VM, self.vt, self.B, self.sn.at
        p = self.p0.copy()
        w = np.sqrt(np.minimum(self.L, 200.) / 60.)
        W = w.copy()
        ob = np.array([at[n][0] for n in B])
        H = []
        for t in range(it):
            v = VM @ p
            s = np.sign(v)
            s[s == 0] = 1
            goal = vt * s
            for i, n in enumerate(B):
                if n in self.fixed:
                    goal[ob[i]] = self.fixed[n] * self.sgn_out[i] * vt[ob[i]]
                    W[ob[i]] = wfix * max(1, w[ob[i]])
            u = 1 / vt
            M = np.vstack([VM * (W * u)[:, None], np.eye(len(B)) * lamP / MMHG * 5])
            y = np.r_[goal * u * W, self.p0 * lamP / MMHG * 5]
            pn = np.linalg.lstsq(M, y, rcond=None)[0]
            ch = abs(pn - p).max() / MMHG
            p = .5 * p + .5 * pn if t < it // 2 else pn
            H.append(ch)
            if ch < 1e-3 and t > it // 2:
                break
        return p, H

    def report(self, p, log, tag=''):
        v = self.VM @ p * 1e3
        Q = self.QM @ p
        at = self.sn.at
        out = self.sgn_out * Q[[at[n][0] for n in self.B]]
        r = abs(v) / (self.vt * 1e3)
        P = self.T @ p / MMHG
        log(tag, '| speed/target pct 5/25/50/75/95', np.percentile(r, [5, 25, 50, 75, 95]).round(2).tolist(),
            '| slower than .1 mm/s: %d (%.1f%% of length)' % ((abs(v) < .1).sum(), 100 * self.L[abs(v) < .1].sum() / self.L.sum()),
            '| P mmHg %.1f-%.1f' % (P.min(), P.max()), '| in/out nL/s %.3f %.3f' % (-out[out < 0].sum() * 1e12, out[out > 0].sum() * 1e12))
        return v, Q, out, P, r


def run(case: Case, args=None):
    log = Log(case, ID)
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE, keep=False) as st:
        sn = SegNet.load(case.w('seg.npz'))
        F = Flow(sn)
        log('inlets (arteriole openings)', len(F.IN), 'outlets (venule openings)', len(F.OUT))
        if not F.IN or not F.OUT:
            if case.w('flow.npz').exists():
                case.w('flow.npz').unlink()
            st.notes('No flow: needs at least one arteriole opening and one venule opening (edits/labels.json).')
            st.stats(inlets=len(F.IN), outlets=len(F.OUT), solved=False)
            data = mc.centerlines_from_polylines([fr.to_model(s['P']) for s in sn.S], ids=list(range(len(sn.S))),
                                                 ends=[(s['a'], s['b']) for s in sn.S], diameters=[s['D'] for s in sn.S])
            st.centerlines(data)
            log('no labelled inlet/outlet: flow skipped')
            log.close()
            return
        best = None
        for lp in (.003, .01, .03, .1):
            p, H = F.run(lp)
            v, Q, out, P, r = F.report(p, log, 'lamP %.3f' % lp)
            wrong = [n for n in F.fixed if np.sign(out[F.pos[n]]) != F.fixed[n]]
            sc = len(wrong) * 10 + np.mean(np.log(np.maximum(r, 1e-3)) ** 2)
            if best is None or sc < best[0]:
                best = (sc, lp, p, len(wrong))
        _, lp, p, nwrong = best
        v, Q, out, P, r = F.report(p, log, 'chosen lamP %.3f' % lp)
        save(case.w('flow.npz'), dict(p=p, Q=Q, P=P, v=v, out=out, cls=[str(c) for c in F.cls]))
        S = sn.S
        pl = [fr.to_model(s['P'] if Q[q] >= 0 else s['P'][::-1]) for q, s in enumerate(S)]
        ends = [(s['a'], s['b']) if Q[q] >= 0 else (s['b'], s['a']) for q, s in enumerate(S)]
        flags = [('slow flow (%.2f mm/s)' % abs(v[q])) if abs(v[q]) < .1 else None for q in range(len(S))]
        data = mc.centerlines_from_polylines(pl, ids=list(range(len(S))), ends=ends, diameters=[s['D'] for s in S],
                                             labels=[LABEL.get(str(c)) for c in F.cls], flags=flags,
                                             extra={'note': 'each segment runs in its flow direction'})
        st.centerlines(data, inlets=len(F.IN), outlets=len(F.OUT), lamP=lp, fixed_openings_wrong_way=nwrong,
                       inflow_nL_s=round(float(-out[out < 0].sum() * 1e12), 4), slow_segments=int((abs(v) < .1).sum()), solved=True)
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
