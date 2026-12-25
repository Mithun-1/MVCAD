"""Step 09, a second look at single places: smooths the vessels again near the places that the checks of step 10 list, and near
places that are given, while the rest of the network stays as it is. That takes minutes where the whole step takes an hour.

    python -m pipeline.steps.s09_centerlines CASE --mend [--mend-at places.json]

Links added to edits/drop_links.json since the last run of step 09 are left out as well. Run steps 10 to 12 afterwards.
A new shape is kept only where the checks come out better than before and no vessel leaves its place in the image for it.
"""
from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from scipy.spatial import cKDTree

QUIET = lambda *a: None                                                                                         # noqa: E731
ROOM = 3.4     # um between walls that is aimed at here; the .mvcad keeps every third point and loses up to 0.4 um of it
ASTRAY = 1.5   # um (and half its radius, a wide one its radius) that a vessel may go farther from its line in the image than it was, or than 4 um
TRIES = [dict(reach=a, wide=b, loose=c, iters=d) for a, b, c, d in ((35., 0, 1., 100), (35., 0, .2, 140), (35., 2, .2, 140), (50., 0, .1, 180), (50., 2, .1, 180))]
HARD = [dict(reach=a, wide=b, loose=.03, iters=220) for a, b in ((35., 0), (50., 0), (50., 2))]          # as well, for bends that break the wall
ROUNDS = 4


def unpack(M):
    """model arrays -> (runs of every curve as [segment, points], joint number by (curve, how many runs lie before it))"""
    P, off = M['P'], M['off']
    curves = [[] for _ in off[1:]]
    at = {}
    for c, a, b, q in M['runs'].tolist():
        at[c, a] = len(curves[c])
        curves[c].append([q, P[off[c] + a:off[c] + b + 1].copy()])
        at[c, b] = len(curves[c])
    return curves, {(c, at[c, e]): j for j, c, e in M['J'][:, :3].tolist()}


def pack(M, curves, joint):
    """the opposite of unpack; what else M holds is copied"""
    P, off, runs, J = [], [0], [], []
    for c, R in enumerate(curves):
        n = 0
        for k, (q, p) in enumerate(R):
            if (c, k) in joint:
                J.append((joint[c, k], c, n, 1 if k == 0 else 0))
            P.append(p if k == 0 else p[1:])
            runs.append((c, n, n + len(p) - 1, q))
            n += len(p) - 1
        if (c, len(R)) in joint:
            J.append((joint[c, len(R)], c, n, 2))
        off.append(off[-1] + n + 1)
    J.sort()
    out = dict(M, P=np.concatenate(P), off=np.array(off, np.int32), runs=np.array(runs, np.int64).reshape(-1, 4),
               J=np.array(J, np.int32).reshape(-1, 4))
    out['open_xyz'] = np.array([out['P'][off[c] if e == 0 else off[c + 1] - 1] for c, e in M['open'].tolist()]).reshape(-1, 3)
    return out


def carry(A, M):
    """the network A (step 09 before the smoothing, maybe with fewer links) with the shape that the smoothed model M gave its segments"""
    was = {q: p for R in unpack(M)[0] for q, p in R}
    curves, joint = unpack(A)
    for R in curves:
        for r in R:
            r[1] = was[r[0]].copy()
    return pack(A, curves, joint)


def axis_of(p, ref):
    """the part of the image axis `ref` of a run that belongs to the piece p[i0:i1+1] of it, as a function of (i0, i1): as many points"""
    def arc(x):
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(x, axis=0), axis=1))]
        return s / max(s[-1], 1e-9), s[-1]
    s, L = arc(p)
    u, _ = arc(ref)
    fine = np.linspace(0, 1, max(3, int(4 * L)))
    r = np.c_[[np.interp(fine, u, ref[:, k]) for k in range(3)]].T

    def near(i):
        if i in (0, len(p) - 1):
            return float(i > 0)
        k = np.nonzero(np.abs(fine - s[i]) * L < 10)[0]
        return fine[k[np.linalg.norm(r[k] - p[i], axis=1).argmin()]] if len(k) else s[i]

    def piece(i0, i1):
        a, b = near(i0), near(i1)
        a, b = (a, b) if b > a else (s[i0], s[i1])
        t = a + (b - a) * (s[i0:i1 + 1] - s[i0]) / max(s[i1] - s[i0], 1e-9)
        return np.c_[[np.interp(t, u, ref[:, k]) for k in range(3)]].T
    return piece


def cut_out(M, net, axis, places, reach):
    """the network within `reach` of the places -> (its model arrays for smooth(), where each of its runs comes from)"""
    curves, joint = net
    D = M['D']
    places = np.asarray(places, float).reshape(-1, 3)
    wide, members = {}, {}
    for (c, k), j in joint.items():
        wide[j] = max([wide.get(j, 0)] + [D[curves[c][z][0]] / 2 for z in (k - 1, k) if 0 <= z < len(curves[c])])
        members.setdefault(j, set()).add(c)
    cur, src, at, held, opened = [], [], {}, [], []
    op = {(c, e): n for n, (c, e) in enumerate(M['open'].tolist())}
    for c, R in enumerate(curves):
        n = [len(p) - 1 for _, p in R]
        start = np.r_[0, np.cumsum(n)]
        P = np.concatenate([p if k == 0 else p[1:] for k, (_, p) in enumerate(R)])
        near = np.linalg.norm(P[:, None] - places[None], axis=2).min(1)
        if near.min() > reach + 30:
            continue
        r = np.zeros(len(P))
        for k, (q, _) in enumerate(R):
            z = slice(start[k], start[k + 1] + 1)
            r[z] = np.maximum(r[z], D[q] / 2)
        for k in range(len(R) + 1):
            if (c, k) in joint:
                r[start[k]] = wide[joint[c, k]]
        i = np.nonzero(near < reach + r)[0]
        if not len(i):
            continue
        for part in np.split(i, np.nonzero(np.diff(i) > 12)[0] + 1):
            a, b = max(0, part[0] - 4), min(len(P) - 1, part[-1] + 4)
            if len(P) - 1 - b < 6:
                b = len(P) - 1
            if a < 6:
                a = 0
            runs, w = [], []
            for k in range(len(R)):
                i0, i1 = max(a - start[k], 0), min(b - start[k], n[k])
                if i1 - i0 < 1:
                    continue
                if (c, k) in joint and i0 == 0:
                    at[len(cur), len(runs)] = joint[c, k]
                if (c, k + 1) in joint and i1 == n[k]:
                    at[len(cur), len(runs) + 1] = joint[c, k + 1]
                runs.append([R[k][0], R[k][1][i0:i1 + 1]])
                w.append((c, k, int(i0), int(i1)))
            held += [(len(cur), e) for e, on in ((0, a > 0), (1, b < len(P) - 1)) if on]
            opened += [(op[c, e], len(cur), e) for e, on in ((0, a == 0), (1, b == len(P) - 1)) if on and (c, e) in op]
            cur.append(runs)
            src.append(w)
    seen = {}
    for (c, k), j in at.items():
        seen.setdefault(j, set()).add(src[c][0][0])
    num = {j: n for n, j in enumerate(sorted(seen))}
    sub = {key: num[j] for key, j in at.items()}
    opened.sort()
    A = pack(dict(M, open=np.array([(c, e) for _, c, e in opened], np.int32).reshape(-1, 2)), cur, sub)
    ref = [[axis[q](w[2], w[3]) for (q, _), w in zip(R, W)] for R, W in zip(cur, src)]
    A['P0'] = np.concatenate([p if k == 0 else p[1:] for R in ref for k, p in enumerate(R)])
    A['held'] = held, [num[j] for j in seen if seen[j] != members[j]]      # ends that were cut, joints with a vessel that is not here
    return A, src


def score(M):
    """how bad the checks find a piece of network: 0 is clean"""
    from .steps.s10_checks import bends, close_vessels, inside_trunk
    H = inside_trunk(M)
    b = np.array([x['ratio'] for x in bends(M, H)] or [9.])
    c = np.array([x['gap_um'] for x in close_vessels(M, ROOM, hidden=H)] or [9.])
    return float(np.where(b < 1.3, 1 + 3 * (1.3 - b), .2 * np.clip(1.7 - b, 0, None)).sum() + np.where(c < ROOM, .3 + (ROOM - c) / 3, 0).sum()), int((b < 1.3).sum()), int((c < ROOM).sum())


def astray(A, B):
    """how the vessels of B lie farther from the image than those of A (the same piece before; its P0 is the image axis): the largest
    step beyond what is allowed (under 0: all right), and the sum over the vessels of what is more than before and more than 2 um"""
    now, ref = ({q: p for R in unpack(M)[0] for q, p in R} for M in (B, dict(A, P=A['P0'])))
    was = {q: p for R in unpack(A)[0] for q, p in R}
    more = max([0., *(A['grown'][q] for q in now)]) if 'grown' in A else 0.      # beside a vessel that was widened on purpose there is less room
    over, total = -9., 0.
    for q, p in now.items():
        t = cKDTree(np.concatenate([a + (b - a) * np.linspace(0, 1, 5)[:, None] for a, b in zip(ref[q][:-1], ref[q][1:])]))
        d, d0, r = t.query(p)[0].max(), t.query(was[q])[0].max(), A['D'][q] / 2
        over = max(over, d - max(4., d0) - ASTRAY - (r if r > 6 else r / 2) - more)
        total += max(0., d - max(2., d0, r if r > 6 else 0))
    return over, total


def one(job):
    """worker: the best new shape for one group of places -> (score before, score after, its runs, where they come from)"""
    from .steps import s09_centerlines as s09
    s09.GAP = ROOM + .3
    A, src, opt = job
    before = score(A)
    try:
        B, _ = s09.smooth(dict(A), opt['iters'], 100., QUIET, loose=opt['loose'])
    except Exception as e:                               # noqa: BLE001  one bad place must not stop the rest
        return before, (1e3, repr(e), 0), None, src
    (over, far), now = astray(A, B), score(B)
    return before, (now[0] + (0 if opt.get('slack') else .1) * far if over < opt.get('slack', 0) else 1e3, *now[1:]), unpack(B)[0], src


def groups(places, M):
    """places nearer than 20 um are one group; then rounds of groups that lie far enough apart to be done at the same time. Where a
    vessel is wide a group has to reach farther, else ways round it would be cut. -> rounds of (places, radius of the widest vessel)"""
    r = np.zeros(len(M['P']))
    for c, a, b, q in M['runs'].tolist():
        r[M['off'][c] + a:M['off'][c] + b + 1] = M['D'][q] / 2
    tree = cKDTree(M['P'])
    G = []
    for p in np.asarray(places, float):
        for g in G:
            if np.linalg.norm(np.array(g) - p, axis=1).min() < 20:
                g.append(p)
                break
        else:
            G.append([p])
    rounds = []
    for g in G:
        far = max([r[i].max() for i in tree.query_ball_point(np.array(g), 25.) if i] or [0])
        for b in rounds:
            if min(np.linalg.norm(np.array(g)[:, None] - np.array(h)[None], axis=2).min() - 2 * f for h, f in b) > 2 * far + 170:
                b.append((g, far))
                break
        else:
            rounds.append([(g, far)])
    return rounds


def found(M, limit=None):
    from .steps.s10_checks import BEND_LIMIT, bends, close_vessels, inside_trunk
    H = inside_trunk(M)
    b = [x['at'] for x in bends(M, H) if x['ratio'] < (limit or BEND_LIMIT)]
    c = [x['at'] for x in close_vessels(M, ROOM, hidden=H)]
    return b, c


def mend(M, axis_model, more, log, workers=None):
    """M: model arrays in their present shape; axis_model: the network before the smoothing, whose P0 is the image axis. -> new M"""
    P0 = dict(axis_model, P=axis_model['P0'])
    ref = {q: p for R in unpack(P0)[0] for q, p in R}
    curves, joint = unpack(M)
    b, c = found(M)
    best = score(M)[0], M
    log('places to mend: %d bends, %d close places, %d given' % (len(b), len(c), len(more)))
    todo = b + c + [list(p) for p in more]
    with ProcessPoolExecutor(workers or max(1, min(12, (os.cpu_count() or 2) - 1))) as ex:
        last = 0
        for n in range(ROUNDS + 3):
            slack = 0
            if last or n >= ROUNDS:              # a bend this tight breaks the wall: worse than a vessel some um beside its place
                M, slack = M if last else best[1], 8
                curves, joint = unpack(M)
                todo, last = found(M, 1.)[0], last + 1
                if not todo:
                    break
            tries = TRIES + HARD if slack else TRIES
            better = tried = 0
            for batch in groups(todo, M):
                axis = Lazy(curves, ref)
                jobs = [(*cut_out(M, (curves, joint), axis, g, o['reach'] + o['wide'] * r), dict(o, slack=slack)) for g, r in batch for o in tries]
                got = list(ex.map(one, jobs))
                swap = {}
                for k, (g, _) in enumerate(batch):
                    was, now, new, src = max(got[k * len(tries):(k + 1) * len(tries)], key=lambda x: x[0][0] - x[1][0])
                    tried += 1
                    good = now[0] < was[0] - .02
                    better += good
                    log('  at %s x%d: %.2f (%s bends, %s close) -> %.2f (%s, %s)%s' % (np.round(g[0]).astype(int).tolist(), len(g), *was, *now, '' if good else ' not kept'))
                    if good:
                        for R, W in zip(new, src):
                            for (_, p), (c, z, i0, i1) in zip(R, W):
                                swap.setdefault((c, z), []).append((i0, i1, p))
                for (c, k), parts in swap.items():
                    p = curves[c][k][1]
                    for i0, i1, new in sorted(parts, key=lambda z: -z[0]):
                        p = np.concatenate([p[:i0], new, p[i1 + 1:]])
                    curves[c][k][1] = p
                M = pack(M, curves, joint)
            b, c = found(M)
            best = min(best, (score(M)[0], M), key=lambda x: x[0])
            log('round %d: %d of %d places better, left: %d bends, %d close places' % (n + 1, better, tried, len(b), len(c)))
            todo = b + c
            if last == 3 or last and not better:
                break
            last = last or int(not todo or not better)
    return best[1]


class Lazy(dict):
    """segment -> axis_of its run, made when it is asked for"""

    def __init__(self, curves, ref):
        super().__init__()
        self.now, self.ref = {q: p for R in curves for q, p in R}, ref

    def __missing__(self, q):
        self[q] = axis_of(self.now[q], self.ref[q])
        return self[q]
