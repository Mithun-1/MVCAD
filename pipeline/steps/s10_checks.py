"""Step 8 (guide step 6 checks): bends, small loops, room between vessels and openings, and the Euler number to expect.

    python -m pipeline.steps.s10_checks CASE

bends:   tightest bend of every segment against its radius (bend radius / vessel radius); limit 1.3 everywhere.
loops:   closed loops under 70 um around and their hole size; decide on every hole under 3.5 um: drop the link
         (edits/drop_links.json, then rerun 09) if the image shows two walls touching, or keep it and lower the
         rounding there (edits/roundings.json, read by 12_model).
close:   places where two vessels run closer than 3 um, wall to wall (lab rule 12), closest first. Stretches joined by
         a path along the network under 3 (r1 + r2 + 3) um are the start of a fork and do not count.
margins: pairs of openings on one face whose pressure patches (rim + 2 um) would meet (fixed by 11_spread).
euler:   chi = 2(V - E) - b of the graph; the engine prints the mesh's own value at the end of a build.
free:    vessel ends inside the box: a curve end that is not an opening and touches no other curve (a stub left by a
         dropped link, for example). The Euler number cannot see one (a stub adds a node and a segment), so it is
         counted here, and any free end fails this step: the model must not reach 12_model with a dead end.
doubled: one lumen drawn twice (pipeline/lumens.py): a segment off the middle of its lumen in the mask (over a
         quarter of its diameter, at half its stations or more) with a second centerline on the other side of the
         middle, or in a small loop. Step 09 has pushed such copies apart, so the clearance check misses them. Listed
         with a view each, for the slice review; they do not stop the run.
review:  in the raw image (pipeline/openings.py review): short branches to a face that are no opening by the face
         rule of 03 (a bump in a wall, mask not reaching the face, lying flat in the first or last slice), two
         openings on one vessel end, and links between depths without signal along them. Listed with a view each
         and flagged in the stage, for the slice review; they do not stop the run.
Reads work/model_spread.npz if it exists, else work/model.npz. Writes work/checks.json, stage 10_checks (flagged
segments) and views/check_*.json. Ported from v2/bends.py, loops.py, loops2.py and margins.py.
"""
from __future__ import annotations

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

from ..common import Case, Log, load, mc, step_main
from ..geometry_core import geo_filter
from ..segnet import SegNet
from ..stageio import model_polylines

ID, TITLE = '10_checks', 'Checks: bends, loops, clearance, openings'
BEND_LIMIT = 1.3
HOLE_LIMIT = 3.5
CLEARANCE = 3.
NEED = 4.1


def add_args(ap):
    pass


def model_file(case):
    return case.w('model_spread.npz') if case.w('model_spread.npz').exists() else case.w('model.npz')


def curv(p):
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    k = np.zeros(len(p))
    a, b, c = p[:-2], p[1:-1], p[2:]
    A = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    k[1:-1] = 2 * A / np.maximum(np.linalg.norm(b - a, axis=1) * np.linalg.norm(c - b, axis=1) * np.linalg.norm(c - a, axis=1), 1e-12)
    return s, k


def bends(M):
    P, off, runs, D = M['P'], M['off'], M['runs'], M['D']
    out = []
    for c, a, b, q in runs.tolist():
        p = P[off[c] + a:off[c] + b + 1]
        if len(p) < 3:
            continue
        s, k = curv(p)
        f = k * D[q] / 2
        i = int(f.argmax())
        out.append(dict(seg=int(q), ratio=round(float(1 / max(f[i], 1e-9)), 3), D=round(float(D[q]), 2), at=p[i].round(1).tolist(),
                        from_end=round(float(min(s[i], s[-1] - s[i])), 1)))
    out.sort(key=lambda r: r['ratio'])
    return out


def loops(M, sn):
    P, off, runs, D = M['P'], M['off'], M['runs'], M['D']
    S = sn.S
    g = nx.Graph()
    pts = {}
    par = []
    for c, a, b, q in runs.tolist():
        p = P[off[c] + a:off[c] + b + 1]
        pts[q] = p
        L = np.linalg.norm(np.diff(p, axis=0), axis=1).sum()
        u, v = S[q]['a'], S[q]['b']
        if g.has_edge(u, v):
            par.append((q, g[u][v]['q']))
            L = min(L, g[u][v]['L'])
        if not g.has_edge(u, v) or L < g[u][v]['L']:
            g.add_edge(u, v, L=L, q=q)
    ln = lambda q: np.linalg.norm(np.diff(pts[q], axis=0), axis=1).sum()
    found = {}
    for u, v, d in list(g.edges(data=True)):
        g.remove_edge(u, v)
        try:
            w = nx.shortest_path(g, u, v, 'L')
            t = nx.path_weight(g, w, 'L') + d['L']
            if t < 70:
                found[frozenset([d['q']] + [g[a][b]['q'] for a, b in zip(w[:-1], w[1:])])] = t
        except nx.NetworkXNoPath:
            pass
        g.add_edge(u, v, **d)
    for a, b in par:
        found[frozenset((a, b))] = ln(a) + ln(b)

    def hole(s):
        s = list(s)
        C = np.concatenate([pts[q] for q in s])
        R = np.concatenate([np.full(len(pts[q]), D[q] / 2) for q in s])
        c = C.mean(0)
        best = 0
        u, _, vt = np.linalg.svd(C - c)
        n = vt[2]
        r = np.linspace(-15, 15, 61)
        for x in r:
            for y in r:
                o = c + vt[0] * x + vt[1] * y
                e = C - o
                e2 = e - (e @ n)[:, None] * n
                best_ = (np.linalg.norm(e2, axis=1) - R).min()
                a = np.arctan2(e @ vt[1], e @ vt[0])
                h = np.histogram(a, 16, (-np.pi, np.pi))[0]
                if (h > 0).sum() >= 13:
                    best = max(best, best_)
        return 2 * best
    out = []
    for s, t in sorted(found.items(), key=lambda z: z[1]):
        out.append(dict(segs=sorted(int(q) for q in s), around_um=round(float(t), 1), hole_um=round(float(hole(s)), 2),
                        at=np.concatenate([pts[q] for q in s]).mean(0).round(1).tolist()))
    return out


def close_vessels(M, limit=CLEARANCE):
    """places where two stretches of vessel are closer than limit, one per spot and pair of segments, closest first"""
    P, off, runs, D, J = M['P'], M['off'], M['runs'], M['D'], M['J']
    node = np.arange(len(P))           # points of different curves that are one junction share a number
    first = {}
    for j, c, e in J[:, :3].tolist():
        node[off[c] + e] = first.setdefault(j, off[c] + e)
    r = np.zeros(len(P))
    seg = np.zeros(len(P), int)
    for c, a, b, q in runs.tolist():
        r[off[c] + a:off[c] + b + 1] = np.maximum(r[off[c] + a:off[c] + b + 1], D[q] / 2)
        seg[off[c] + a:off[c] + b + 1] = q
    i = np.setdiff1d(np.arange(len(P) - 1), np.asarray(off[1:-1]) - 1)      # last point of a curve does not lead to the next one
    a, b, w = np.r_[node[i], node[i + 1]], np.r_[node[i + 1], node[i]], np.tile(np.linalg.norm(P[i + 1] - P[i], axis=1), 2)
    o = np.argsort(a, kind='stable')
    start = np.r_[0, np.cumsum(np.bincount(a, minlength=len(P)))].astype(np.int64)
    I, K = cKDTree(P).query_pairs(2 * r.max() + limit, output_type='ndarray').T.astype(np.int64)
    gap = np.linalg.norm(P[I] - P[K], axis=1) - r[I] - r[K]
    k = gap < limit
    I, K, gap = I[k], K[k], gap[k]
    k = geo_filter(node[I], node[K], start, b[o].astype(np.int64), w[o], 3 * (r[I] + r[K] + limit)) if len(I) else np.zeros(0, bool)
    I, K, gap = I[k], K[k], gap[k]
    out = []
    for z in np.argsort(gap):
        s, at = sorted({int(seg[I[z]]), int(seg[K[z]])}), (P[I[z]] + P[K[z]]) / 2
        if not any(x['segs'] == s and np.linalg.norm(x['at'] - at) < 15 for x in out):
            out.append(dict(segs=s, gap_um=round(float(gap[z]), 2), at=at))
    for x in out:
        x['at'] = x['at'].round(1).tolist()
    return out


def margins(M):
    """rim boxes (centre +- r in the two face axes) of openings on one face closer than rim + 2 um each"""
    P, off, runs, D, op = M['P'], M['off'], M['runs'], M['D'], M['open']
    lo, hi = M['box_min'], M['box_max']
    pr = np.zeros(len(P))
    for c, a, b, q in runs:
        pr[off[c] + a:off[c] + b + 1] = np.maximum(pr[off[c] + a:off[c] + b + 1], D[q] / 2)
    rims = []
    for k, (c, e) in enumerate(op):
        i = off[c] if e == 0 else off[c + 1] - 1
        p = P[i]
        ax = min(range(3), key=lambda a: min(abs(p[a] - lo[a]), abs(p[a] - hi[a])))
        side = 0 if abs(p[ax] - lo[ax]) < abs(p[ax] - hi[ax]) else 1
        r = pr[i]
        o = [q for q in range(3) if q != ax]
        rims.append(dict(k=k, face=(ax, side), o=o, box=np.array([p - r, p + r]), r=r, i=i))
    pairs = []
    for i in range(len(rims)):
        for j in range(i + 1, len(rims)):
            if rims[i]['face'] != rims[j]['face']:
                continue
            g = [max(rims[i]['box'][0][q] - rims[j]['box'][1][q], rims[j]['box'][0][q] - rims[i]['box'][1][q]) for q in rims[i]['o']]
            z = int(np.argmax(g))
            if g[z] < NEED - .02:
                pairs.append(dict(a=i + 1, b=j + 1, gap=round(float(g[z]), 2), axis=int(rims[i]['o'][z]), at=P[rims[i]['i']].round(1).tolist()))
    return pairs, rims


def free_ends(M, tol=1e-3):
    """curve ends that are not openings and meet no other curve (its ends or a point inside it): dead ends in the box"""
    P, off = np.asarray(M['P'], float), np.asarray(M['off'])
    opened = {(int(c), int(e)) for c, e in np.asarray(M['open']).reshape(-1, 2)}
    owner = np.repeat(np.arange(len(off) - 1), np.diff(off))
    tree = cKDTree(P)
    out = []
    for c in range(len(off) - 1):
        for e, i in ((0, off[c]), (1, off[c + 1] - 1)):
            if (c, e) in opened:
                continue
            near = [j for j in tree.query_ball_point(P[i], tol) if j != i]
            # another curve there, or this curve closing on itself, makes a junction
            if any(owner[j] != c or j in (off[c], off[c + 1] - 1) for j in near):
                continue
            out.append(dict(curve=c, end=e, at=P[i].round(2).tolist()))
    return out


def euler(M, sn):
    drop = set(np.asarray(M['drop']).tolist())
    E = [q for q in range(len(sn.S)) if q not in drop]
    V = {sn.S[q][e] for q in E for e in 'ab'}
    b = len(M['open'])
    return 2 * (len(V) - len(E)) - b, len(V), len(E), b


def run(case: Case, args=None):
    log = Log(case, ID)
    with mc.stage(case.dir, ID, TITLE, keep=False) as st:
        M = load(model_file(case))
        sn = SegNet.load(case.w('seg.npz'))
        B = bends(M)
        Lp = loops(M, sn)
        Cl = close_vessels(M)
        Mg, _ = margins(M)
        chi, V, E, b = euler(M, sn)
        tight = [x for x in B if x['ratio'] < BEND_LIMIT]
        small = [x for x in Lp if x['hole_um'] < HOLE_LIMIT]
        log('tightest bend radius / vessel radius: %s; under %.1f: %d segments' % (B[0]['ratio'] if B else '-', BEND_LIMIT, len(tight)))
        for x in B[:8]:
            log('  bend %.2f seg %d D %.1f at %s, %.1f um from the segment end' % (x['ratio'], x['seg'], x['D'], x['at'], x['from_end']))
        log('loops under 70 um', len(Lp), '| holes under %.1f um: %d' % (HOLE_LIMIT, len(small)))
        for x in Lp[:8]:
            log('  loop %.0f um, hole %.1f um, segments %s at %s' % (x['around_um'], x['hole_um'], x['segs'], x['at']))
        log('places where vessels are closer than %.0f um:' % CLEARANCE, len(Cl))
        for x in Cl[:8]:
            log('  gap %.2f um, segments %s at %s' % (x['gap_um'], x['segs'], x['at']))
        log('opening pairs closer than rim + 2 um:', len(Mg))
        log('Euler number of the graph chi = 2(V - E) - b = 2(%d - %d) - %d = %d' % (V, E, b, chi))
        Fr = free_ends(M)
        from ..common import load_volume
        from ..openings import review
        edt, image, mask = load_volume(case, 'edt', 'image', 'mask')
        fr_ = case.frame()
        from ..lumens import doubled_lumens
        Dl = doubled_lumens(M, mask, fr_, Lp, HOLE_LIMIT)
        log('one lumen drawn twice (off the middle of a shared lumen):', len(Dl))
        for x in Dl[:8]:
            log('  segments %s at %s: %s, %.1f um off the middle of a %.1f um lumen (d %.1f)' % (
                x['segs'], x['at'], x['why'], x['off_um'], x['lumen_um'], x['d_um']))
        Rv = review(sn, edt, image, fr_.px, fr_.dz, drop=np.asarray(M['drop']).tolist())
        Rv_model = [dict(x, at=np.round(fr_.to_model(np.array(x['at'], float)), 1).tolist()) for x in Rv]
        log('image review: %s' % dict(__import__('collections').Counter(x['kind'] for x in Rv)))
        for x in Rv_model[:12]:
            log('  %s: segs %s at %s (%s)' % (x['kind'], x['segs'], x['at'], x['why']))
        log('vessel ends inside the box (not an opening, touching no other vessel):', len(Fr))
        for x in Fr[:8]:
            log('  free end of curve %d at %s' % (x['curve'], x['at']))
        mc.write_json(case.w('checks.json'), dict(bends=B[:200], loops=Lp, close=Cl, margins=Mg, euler=dict(chi=chi, V=V, E=E, b=b),
                                                   free_ends=Fr, review=Rv_model, doubled=Dl, model=model_file(case).name))
        flags = {}
        for x in tight:
            flags[x['seg']] = 'tight bend %.2f' % x['ratio']
        for x in small:
            for q in x['segs']:
                flags.setdefault(q, 'small loop, hole %.1f um' % x['hole_um'])
        for x in Cl:
            for q in x['segs']:
                flags.setdefault(q, 'close to another vessel, gap %.1f um' % x['gap_um'])
        mc.remove_views(case.dir, 'check_')
        k = 0
        for x in Dl:
            for q in x['segs']:
                flags.setdefault(q, 'one lumen drawn twice? %.1f um off the middle' % x['off_um'])
        for x in Rv_model:
            for q in x['segs']:
                flags.setdefault(q, '%s: %s' % (x['kind'], x['why']))
        for lab, items in (('Free end', Fr[:20]), ('Doubled lumen', Dl[:20]), ('Review', Rv_model[:30]), ('Tight bend', tight[:20]), ('Small loop', small[:20]), ('Vessels close', Cl[:20]), ('Openings close', Mg[:20])):
            for x in items:
                mc.write_view(case.dir, mc.focus_view('check_%02d' % k, '%s at %s' % (lab, np.round(x['at']).astype(int).tolist()), x['at'], '09_centerlines',
                                                      radius=15, segments=x.get('segs', [x['seg']] if 'seg' in x else []), notes=str(x)))
                k += 1
        st.centerlines(model_polylines(M, flags=flags), bend_ratio_min=B[0]['ratio'] if B else None, bends_under_limit=len(tight),
                       loops=len(Lp), small_holes=len(small), close_vessels=len(Cl), close_openings=len(Mg), euler_graph=chi, V=V, E=E, openings=b,
                       free_ends=len(Fr), review=len(Rv), doubled_lumens=len(Dl))
        if Dl:
            st.notes('%d places where one lumen may be drawn twice (checks.json "doubled", views check_*): look at each on '
                     'the slices; if it is one vessel, delete one copy (edits/) and rerun from 03' % len(Dl))
        if Fr:
            log.close()
            raise RuntimeError('%d vessel end(s) inside the box, first at %s: remove the stub (edits/drop_links.json or an edit '
                               'file) or run the vessel to a face, then rerun from 09' % (len(Fr), Fr[0]['at']))
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
