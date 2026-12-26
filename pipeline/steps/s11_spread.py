"""Step 9 (guide step 7): give every opening room for its own pressure patch.

    python -m pipeline.steps.s11_spread CASE [--need 4.1] [--len 45]

For each pair of openings on one face whose rim boxes (centre +- radius, as the engine cuts openings round and square
to the face) plus 2 um each would meet, the smaller vessel end moves along one face axis, and the shift fades out
along its own vessel (smootherstep over up to 45 um, before its first junction). The original read the rims from a
built mesh; with round openings flush with the face the rim box is the same, so no mesh build is needed here.
work/model.npz -> work/model_spread.npz; stage 11_spread (moved vessels flagged). Ported from v2/spread.py.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

from ..common import Case, Log, load, mc, save, step_main
from ..stageio import model_polylines
from .s10_checks import margins

ID, TITLE = '11_spread', 'Openings spread apart'


def add_args(ap):
    ap.add_argument('--need', type=float, default=4.1, help='gap between rim boxes, um (rim + 2 um each, + 0.1)')
    ap.add_argument('--len', type=float, default=45., help='length over which a shift fades out, um')


def run(case: Case, args=None):
    log = Log(case, ID)
    NEED = getattr(args, 'need', 4.1)
    LEN = getattr(args, 'len', 45.)
    with mc.stage(case.dir, ID, TITLE, keep=False) as st:
        M = dict(load(case.w('model.npz')))
        P = M['P'].copy()
        P1 = P.copy()
        off, runs, J, D, op = M['off'], M['runs'], M['J'], M['D'], M['open']
        _, rims = margins(M)
        NO = len(op)
        rm = {k: rims[k]['box'].copy() for k in range(NO)}
        rr = np.array([rims[k]['r'] for k in range(NO)])
        cu = np.repeat(np.arange(len(off) - 1), np.diff(off))
        pr = np.zeros(len(P))
        for c, a, b, q in runs:
            pr[off[c] + a:off[c] + b + 1] = np.maximum(pr[off[c] + a:off[c] + b + 1], D[q] / 2)

        def arm(k):
            c, e = op[k]
            i = np.arange(off[c], off[c + 1])
            s = sorted(int(x[2]) if e == 0 else len(i) - 1 - int(x[2]) for x in J if x[1] == c)
            i = i if e == 0 else i[::-1]
            s = [z for z in s if z > 0]
            i = i[:s[0] + 1] if s else i
            l = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P1[i], axis=0), axis=1))]
            n = min(len(i) - 1, int(np.searchsorted(l, LEN)))
            return i[:n + 1], l[:n + 1]

        lo, hi = np.asarray(M['box_min'], float), np.asarray(M['box_max'], float)
        faces = {}
        for k in range(NO):
            faces.setdefault(rims[k]['face'], []).append(k)
        faces = {f: np.array(k) for f, k in faces.items()}
        tot = np.zeros((NO, 3))
        tries = {}
        stuck = set()

        def close(f):
            """pairs (gap, i, j, axis) of openings on face f that need room, closest first"""
            K = faces[f]
            o = rims[K[0]]['o']
            B = np.array([rm[k] for k in K])[:, :, o]                                # opening, low/high, axis
            g = np.maximum(B[:, None, 0] - B[None, :, 1], B[None, :, 0] - B[:, None, 1])
            z = g.argmax(-1)
            g = g.max(-1)
            I, J_ = np.nonzero(np.triu(g < NEED - .02, 1))
            return sorted((float(g[a, b]), int(K[a]), int(K[b]), o[int(z[a, b])]) for a, b in zip(I, J_))
        W = {f: close(f) for f in faces}
        limit = 10 + 10 * sum(map(len, W.values()))
        for it in range(limit):
            w = sorted(x for v in W.values() for x in v if x[1:3] not in stuck)
            if not w:
                break
            g, i, j, ax = w[0]
            tries[i, j] = tries.get((i, j), 0) + 1
            if tries[i, j] > 8:          # they push each other back and forth, or against the edge
                stuck.add((i, j))
                continue
            k, m = (i, j) if rr[i] < rr[j] else (j, i)
            d = (NEED - g) * np.sign(rm[k][:, ax].mean() - rm[m][:, ax].mean() or 1.0)
            if rm[k][0, ax] + d < lo[ax] + 1 or rm[k][1, ax] + d > hi[ax] - 1:      # no room on this side: the other one moves
                k, d = m, -d
                if rm[k][0, ax] + d < lo[ax] + 1 or rm[k][1, ax] + d > hi[ax] - 1:
                    stuck.add((i, j))
                    continue
            rm[k][:, ax] += d
            tot[k, ax] += d
            log('box gap %.2f between %d and %d: opening %d moves %.2f along %s' % (g, i + 1, j + 1, k + 1, d, 'xyz'[ax]))
            W[rims[k]['face']] = close(rims[k]['face'])
        w = [x for v in W.values() for x in v]
        for g, i, j, ax in sorted(w)[:20]:
            log('still close: openings %d and %d, gap %.2f at %s' % (i + 1, j + 1, g, P1[rims[i]['i']].round(1).tolist()))
        flags = {}
        for k in np.where(abs(tot).any(1))[0]:
            i, l = arm(k)
            L = l[-1]
            t = np.clip((l - l[1]) / max(L - l[1], 1e-9), 0, 1)
            f = 1 - (10 * t ** 3 - 15 * t ** 4 + 6 * t ** 5)
            P[i] += f[:, None] * tot[k]
            log('opening', k + 1, 'diameter %.1f' % (2 * pr[i[0]]), 'moved', tot[k].round(2).tolist(), 'eased over %.0f um' % L)
            c = op[k][0]
            for cc, a, b, q in runs:
                if cc == c:
                    flags[int(q)] = 'opening %d moved %.1f um' % (k + 1, float(np.linalg.norm(tot[k])))
        # walls near moved points
        T_ = cKDTree(P)
        mv = np.where(np.linalg.norm(P - P1, axis=1) > 1e-9)[0]
        jn = {int(c): {int(x[0]) for x in J if x[1] == c} for c in range(len(off) - 1)}
        worst = []
        for v in mv:
            for u in T_.query_ball_point(P[v], 25):
                if cu[u] != cu[v] and not jn[cu[u]] & jn[cu[v]]:
                    worst.append(np.linalg.norm(P[u] - P[v]) - pr[u] - pr[v])
        at = np.array([P[off[c] if e == 0 else off[c + 1] - 1] for c, e in op]).reshape(-1, 3)
        M['P'] = P
        M['open_xyz'] = at
        save(case.w('model_spread.npz'), M)
        nmoved = int(abs(tot).any(1).sum())
        log('openings moved', nmoved, '| pairs still close', len(w) if w else 0, '| closest wall gap near moved points %s' % (round(min(worst), 2) if worst else '-'))
        st.centerlines(model_polylines(M, flags=flags), openings_moved=nmoved, still_close=len(w) if w else 0,
                       wall_gap_near_moved=round(min(worst), 2) if worst else None)
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
