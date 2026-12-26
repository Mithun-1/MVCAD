"""Step 6 (guide step 5, "one diameter per segment"): measure every segment in the image, then fit all at once.

    python -m pipeline.steps.s08_diameters CASE [--cap 6] [--sideways]

measure: straighten each segment along its image axis and read the width at half brightness from rays that run
sideways (the microscope blurs along depth), station by station; keep the spread. A width read sideways makes every vessel too
thin that is deeper than wide: surface veins, which lie pressed flat in the block, and many diving vessels. So vessels over
about 5 um get the diameter of the circle with the area of their cross-section, without the smear along depth, which adds the same
length at every size (lumen.py). A vessel of edits/trunks.json is read as a whole: from the surface to its far end it only gets
narrower (widths.py). edits/widen.json then makes arterioles and venules wider on purpose, for tissue that shrank.
fit: one diameter per segment, closest to the readings (weighted by length, steadiness and agreement with the first
radius), where along the flow an arteriole never widens at a split and a venule never narrows at a merge, and
parent^3 ~ sum of children^3 (soft). Smallest diameter 3.2 um for capillaries, 4 um for arterioles and venules.
A capillary whose flow direction forces a diameter the image clearly contradicts is tried the other way round.
Without a first flow (no labels) only the readings are fitted. Writes work/meas.npz, work/diam.npz and stage
08_diameters (flagged where the fit differs from the reading by more than 30%).
Ported from v2/measure.py and v2/diam.py.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy import ndimage as ndi
from scipy.optimize import minimize
from scipy.spatial import cKDTree

from ..common import Case, Log, load, load_volume, mc, resample, save, step_main
from .. import lumen, widths
from ..geometry_core import RMAX, Geo, Trunks, across, tang
from ..segnet import SegNet
from ..stageio import seg_polylines

ID, TITLE = '08_diameters', 'Diameters (measured and fitted)'
AREA = 4.5, 6.       # um, diameter by the area of the cross-section: from the first on it counts, from the second on it alone


def add_args(ap):
    ap.add_argument('--cap', type=float, default=6., help='weight cap of the flow-tree rule on capillaries (default 6)')
    ap.add_argument('--sideways', action='store_true',
                    help='read every width sideways only, in the slice plane, without the area of the cross-section (the '
                         'in-plane method, e.g. for a stack whose slice spacing was chosen and not measured)')


def _fw(p, r, core, lo):
    """radius where one radial profile first falls to half way between `core` (the peak) and `lo` (the background)"""
    h = lo + .5 * (core - lo)
    b = np.where(p < h)[0]
    b = b[b > 0]
    if core <= lo or not len(b):
        return np.nan
    k = b[0]
    return r[k - 1] + (p[k - 1] - h) / max(p[k - 1] - p[k], 1e-6) * (r[1] - r[0])


def _fw2(p2, r, RG):
    """full width at half the peak of a vessel's two side profiles p2 (2, len(r)), as a radius: the mean of the two
    sides' crossings, so a centerline a little off the middle does not change it. Peak = brightest place within RG
    of the centerline on either side, background = lower quarter of each side's far part, averaged."""
    near = r <= max(1.5, RG)
    far = (r > 1.5 * RG) | (r > r[-1] * .7)
    core = float(p2[:, near].max())
    lo = float(np.mean([np.percentile(q[far], 25) for q in p2]))
    return np.mean([_fw(q, r, core, lo) for q in p2]), core, lo


def read_width(V, Q, m, RG):
    """half-maximum radius of a vessel on the unsmoothed image V: rays across it within 15 deg of the slice plane
    (the microscope blurs along depth), on each side the lower side of its 5 rays (35th percentile: neighbours
    brighten some), over the whole vessel (r_all) and station by station (st). Q: points 1 um apart, m: the stations."""
    T = tang(Q) if len(Q) > 3 else np.repeat((Q[-1:] - Q[:1]) / max(np.linalg.norm(Q[-1] - Q[0]), 1e-6), len(Q), 0)
    d = across(T)[m]
    R = np.arange(0, 2.4 * RG + 6, .25)
    pr = ndi.map_coordinates(V, (Q[m][:, None, None] + d[:, :, None] * R[None, None, :, None]).reshape(-1, 3).T, order=1, mode='nearest').reshape(m.sum(), d.shape[1], len(R))
    k2 = d.shape[1] // 2
    ray = np.stack([np.percentile(pr[:, :k2], 35, axis=1), np.percentile(pr[:, k2:], 35, axis=1)], 1)   # (stations, 2, R)
    with np.errstate(all='ignore'):
        r_all, core, bg = _fw2(np.median(ray, 0), R, RG)
        sm = ndi.uniform_filter1d(ray, min(5, len(ray)), axis=0)
        st = np.array([_fw2(sm[k], R, RG)[0] for k in range(len(ray))])
    return r_all, st, core, bg, R, d


def unseen(sn, M, log, longest=60.):
    """a width that no cut confirms (cuts: their median radius, or None) may be the trunk's: the branch lies in it from end to end, a
    traced line of the trunk runs on into it, or the profile shows the big vessel beside it. What runs through a vessel also runs
    through the vessels at each of its ends, so such a short one is hardly wider than those together (cubes add up). From the
    thin ends inwards. Where step 03 traced a wide vessel, whose width it read, only a gross mismatch counts. Changes the readings M"""
    was = {}
    doubt = [q for q, m in enumerate(M) if not m['sure'] and np.isfinite(m['r']) and sn.S[q]['L'] < longest]
    for _ in range(4):
        n = 0
        for q in doubt:
            r = M[q]['r']
            for e in 'ab':
                o = [M[j]['r'] for j in sn.at[sn.S[q][e]] if j != q]
                if o and np.isfinite(o).all():               # an open end tells nothing
                    r = min(r, max(1.25 * np.cbrt(np.sum(np.power(o, 3))), M[q]['cut'] or 0.))
            if r < (.48 if M[q]['wide'] else .8) * M[q]['r']:
                was.setdefault(q, round(float(2 * M[q]['r']), 1))
                M[q].update(r=r, flat=True)
                n += 1
        if not n:
            break
    log('widths that no cut confirms:', len(doubt), '| wider than what they lead to, taken back (segment: from, to):',
        {q: (d, round(float(2 * M[q]['r']), 1)) for q, d in was.items()})


def spurs(sn, M, log):
    """where a vessel leaves a wide trunk, the short piece from the middle of the trunk to its wall is seen in the trunk only: even
    clear cuts there show the trunk. Such a piece is about as long as wide, a trunk runs on past one end of it, and at the other end
    everything is much thinner. It takes the width of what it leads to (of a line that step 03 traced only a gross mismatch counts, as
    in unseen: where a flat vein forks, the first piece may well be wide). Changes the readings M"""
    was, new = {}, {}
    for q, m in enumerate(M):
        r = m['r']
        if not np.isfinite(r) or sn.S[q]['L'] > 3 * r:
            continue
        o = [[M[j]['r'] for j in sn.at[sn.S[q][e]] if j != q] for e in 'ab']
        for past, thin in (o, o[::-1]):
            if sum(x > .5 * r for x in past) >= 2 and thin and np.isfinite(thin).all() and max(thin) < .5 * r:
                x = 1.25 * float(np.cbrt(np.sum(np.power(thin, 3))))
                if x < (.48 if m['wide'] else 1.) * r:
                    new[q] = x
                    was[q] = round(float(2 * r), 1), round(2 * x, 1)
    for q, r in new.items():
        M[q].update(r=r, flat=True)
    log('short pieces inside a trunk, with the width of the trunk, taken back (segment: from, to):', was)


def bulges(sn, M, log):
    """a piece not much longer than wide cannot be told from the junctions at its ends, where several vessels make one bright spot.
    What runs through it runs through the vessels at both ends, so it is not wider than those of one end together (cubes add up).
    Changes the readings M"""
    new, was = {}, {}
    for q, m in enumerate(M):
        r = m['r']
        if np.isfinite(r) and sn.S[q]['L'] < 4 * r:
            o = [[M[j]['r'] for j in sn.at[sn.S[q][e]] if j != q] for e in 'ab']
            if all(x and np.isfinite(x).all() for x in o):
                x = 1.1 * max(float(np.cbrt(np.sum(np.power(x, 3)))) for x in o)
                if x < (.6 if m['wide'] else .9) * r:
                    new[q], was[q] = x, (round(float(2 * r), 1), round(2 * x, 1))
    for q, r in new.items():
        M[q].update(r=r, flat=True)
    log('short pieces wider than the vessels at both ends, taken back (segment: from, to):', was)


def measure(image, V, trunks, g, sn, log, lines=(), sideways=False):
    """the readings of every segment. image: the unsmoothed image, for the width read sideways (smoothing widens a vessel's
    half-maximum); V: the smoothed one, for the cuts of the lumen. sideways: widths read sideways only, no cross-sections"""
    S = sn.S
    SH = np.array(V.shape)
    XI = g.X0
    tree = cKDTree(g.X)
    out, sites = [], []
    on_line = []                                             # the wide vessels themselves: points and radius
    for q, s in enumerate(S):
        P = resample(XI[tree.query(s['P'])[1]], 1.)
        w = trunks.look(P)[0]
        if w:
            on_line.append(np.c_[P, np.full(len(P), w)])
    on_line = np.concatenate(on_line) if on_line else np.zeros((0, 4))
    wide_tree = cKDTree(on_line[:, :3]) if len(on_line) else None
    for q, s in enumerate(S):
        i = tree.query(s['P'])[1]
        P = XI[i]
        L = s['s']
        ra = max([S[j]['D'] / 2 for j in sn.at[s['a']] if j != q] or [0])
        rb = max([S[j]['D'] / 2 for j in sn.at[s['b']] if j != q] or [0])
        RG = max(s['D'] / 2, 1.8)

        u = np.arange(0, L[-1] + .01, 1.)
        Q = np.c_[tuple(np.interp(u, L, P[:, k]) for k in range(3))]
        ina = ((Q > 0) & (Q < SH - 1)).all(1)
        m = (u > min(ra + 2, .4 * L[-1])) & (u < L[-1] - min(rb + 2, .4 * L[-1])) & ina
        wide, _, free = trunks.look(Q)
        if free is not None and wide_tree is not None:       # a branch may start along the line of its trunk
            far, k = wide_tree.query(Q)
            free = free & (far > on_line[k, 3])
        hidden = False
        if free is not None and not free.all():   # the part of a branch that lies in its trunk shows the trunk
            hidden = (free & ina).sum() < 3
            m = ina if hidden else free & ina
        if m.sum() < 2:
            m = ina if ina.sum() >= 2 else np.ones(len(u), bool)
        r_all, st, core, bg, R, d = read_width(image, Q, m, RG)
        ok = np.isfinite(st)
        zz = np.nanstd(image[tuple(np.clip(Q[m] + d[:, 0] * R[-1], 0, SH - 1).astype(int).T)])
        flat = s['D'] / 2 if hidden else max(wide, np.nan_to_num(r_all)) if wide else None
        if not hidden and not sideways:
            sites.append((q, Q, np.nonzero(m)[0][::max(1 if wide else 3, min(5, m.sum() // 5))], 2 * wide if wide else max(2 * np.nan_to_num(r_all, nan=RG), s['D']), wide))
        out.append(dict(r=flat or r_all, flat=bool(flat), wide=bool(wide), sure=False, cut=None, n=int(m.sum()), core=core, bg=bg, st=np.nanpercentile(st, [10, 25, 50, 75, 90]) if ok.sum() > 1 else np.full(5, r_all),
                        inside=float(ina.mean()), snr=(core - bg) / max(zz, 1e-3)))
    with ThreadPoolExecutor(4) as ex:
        C = list(ex.map(lambda x: lumen.cuts(V, *x[1:4]), sites))
    smear = lumen.blur([c for c in C if len(c)])
    ratio = []
    for (q, _, at, _, wide), c in zip(sites, C):
        r0, r = out[q]['r'], float(np.median(lumen.diameters(c, smear))) / 2 if len(c) else None
        out[q]['cut'] = r
        if len(c) < max(2 if wide else 3, .3 * len(at)):     # two cuts of a short vessel may show the junction beside it
            continue
        out[q]['sure'] = True
        k = 1. if out[q]['flat'] else np.clip((2 * r - AREA[0]) / (AREA[1] - AREA[0]), 0, 1)
        if k > 0:
            r = min(r if not np.isfinite(r0) else r0 * (r / r0) ** k, RMAX)
            ratio.append(r / r0)
            out[q].update(r=r, flat=True)
    whole = widths.traced(V, lines, smear, lambda q: resample(XI[tree.query(S[q]['P'])[1]], 1.), out, log)
    for clean in (unseen, spurs, bulges, None):               # what is beside a traced vessel is judged by its width
        for q, r in whole.items():
            out[q].update(r=min(r, RMAX), flat=True, sure=True, cut=r)
        if clean:
            clean(sn, out, log)
    if ratio:
        log('smear along depth %.1f um; area of the cross-section / width sideways, pct 5/50/95' % smear, np.nanpercentile(ratio, [5, 50, 95]).round(2).tolist())
    Dm = 2 * np.array([o['r'] for o in out])
    D = np.array([s['D'] for s in S])
    ok = np.isfinite(Dm)
    log('read from the area of the cross-section:', sum(o['flat'] for o in out), 'wide segments')
    log('measured', int(ok.sum()), 'of', len(S), '| reading / first radius, pct 5/25/50/75/95', np.percentile((Dm / D)[ok], [5, 25, 50, 75, 95]).round(2).tolist() if ok.any() else '-')
    return out


def fit(sn, M, F, cap, log):
    S, at = sn.S, sn.at
    n = len(S)
    a = np.array([s['a'] for s in S])
    b = np.array([s['b'] for s in S])
    L = np.array([s['L'] for s in S])
    D1 = np.array([s['D'] for s in S])
    Dm = 2 * np.array([m['r'] for m in M])
    cls = np.array(sn.cls, dtype='<U1')
    nN = len(sn.X)
    if F is not None:
        Q, P = F['Q'], F['P']
        up = np.where(Q >= 0, a, b)
        dn = np.where(Q >= 0, b, a)
        okp = (np.isclose(P[up], P[dn]) | (P[up] > P[dn])).mean()
        if okp < .99:
            log('WARNING: flow and pressure disagree on %.1f%% of segments' % (100 * (1 - okp)))
    else:
        up, dn = a.copy(), b.copy()
    meas = np.isfinite(Dm)
    Dm_ = np.where(meas, Dm, D1)
    flat = np.array([m['flat'] for m in M], bool)
    D1 = np.where(flat, Dm_, D1)                          # the area of the cross-section stands alone
    # image reading: geometric mean of the two estimates; trust falls with disagreement, spread, short length and poor signal
    x0 = .5 * (np.log(D1) + np.log(np.clip(Dm_, 2.5, 90)))
    dis = abs(np.log(D1) - np.log(np.clip(Dm_, 2.5, 90)))     # both readings unbiased: agreement means no offset
    sp_ = np.array([(m['st'][3] - m['st'][1]) / max(m['st'][2], 1) if np.isfinite(m['st']).all() else 1. for m in M])
    ln = np.array([m['n'] for m in M])
    w = np.minimum(ln, 60) / 20. / (1 + (dis / .15) ** 2 + (sp_ / .3) ** 2)
    w[np.array([m['inside'] for m in M]) < .3] *= .1
    w[~meas] *= .1
    w = np.clip(w, .02, 3)
    lo = np.where(cls == '-', np.log(3.2), np.log(4.))
    hi = np.where(flat, np.log(90.), np.log(32.))
    x0 = np.clip(x0, lo, hi)
    st = {}

    def setup():
        in_ = [[] for _ in range(nN)]
        ou = [[] for _ in range(nN)]
        for s in range(n):
            in_[dn[s]].append(s)
            ou[up[s]].append(s)
        pairs = []
        mur = []                                          # (wide, narrow), (trunk, parts)
        if F is not None:
            for v in range(nN):
                i, o = in_[v], ou[v]
                if len(i) == 1 and len(o) >= 2:
                    pairs += [(i[0], c) for c in o]
                    mur.append((i[0], o))
                elif len(o) == 1 and len(i) >= 2:
                    pairs += [(o[0], c) for c in i]
                    mur.append((o[0], i))
        pw = np.array(pairs, int).reshape(-1, 2)
        st.update(in_=in_, ou=ou, pw=pw, tree=(cls[pw] != '-').any(1) if len(pw) else np.zeros(0, bool),
                  T=np.array([m[0] for m in mur], int), mm=[m[1] for m in mur])
        st['Pj'] = np.concatenate([np.full(len(c), j) for j, c in enumerate(st['mm'])]).astype(int) if mur else np.zeros(0, int)
        st['Pc'] = np.concatenate(st['mm']).astype(int) if mur else np.zeros(0, int)
    setup()
    k3, wm = 3., .6

    def obj(x, mu):
        d = x - x0
        h = .25
        q = np.where(abs(d) < h, d * d, 2 * h * abs(d) - h * h)
        g = np.where(abs(d) < h, 2 * d, 2 * h * np.sign(d))
        f = (w * q).sum()
        g = w * g
        T, Pj, Pc, pw, tree = st['T'], st['Pj'], st['Pc'], st['pw'], st['tree']
        if len(T):
            e = np.exp(k3 * x[Pc])
            s = np.bincount(Pj, e, len(T))
            r = x[T] - np.log(s) / k3
            h = .2
            q = np.where(abs(r) < h, r * r, 2 * h * abs(r) - h * h)
            z = np.where(abs(r) < h, 2 * r, 2 * h * np.sign(r)) * wm
            f += wm * q.sum()
            np.add.at(g, T, z)
            np.add.at(g, Pc, -z[Pj] * e / s[Pj])
        if len(pw):
            v = np.maximum(x[pw[:, 1]] - x[pw[:, 0]] + .02, 0)
            m_ = np.where(tree, mu, np.minimum(mu, cap))
            f += (m_ * v * v).sum()
            np.add.at(g, pw[:, 1], 2 * m_ * v)
            np.add.at(g, pw[:, 0], -2 * m_ * v)
        return f, g

    def run_fit(x, mus=(1, 10, 100, 1000), it=3000):
        for mu in mus:
            q = minimize(obj, x, args=(mu,), jac=True, method='L-BFGS-B', bounds=list(zip(lo, hi)), options=dict(maxiter=it, maxcor=30))
            x = q.x
        return x, q.fun
    x, f = run_fit(x0.copy())
    log('objective', round(f, 2))
    flipped = []
    if F is not None:
        # a capillary whose flow direction forces a diameter the image clearly contradicts: try it the other way round
        for rnd in range(4):
            z = abs(x - x0) * np.sqrt(w)
            cand = set()
            for q in np.argsort(-z)[:70]:
                cand |= {int(q)} | {int(c) for v in (a[q], b[q]) for c in at[v]}
            ch = 0
            for q in sorted(cand, key=lambda q: -z[q]):
                if cls[q] != '-' or q in flipped:
                    continue
                u, v = up[q], dn[q]
                in_, ou = st['in_'], st['ou']
                if (len(ou[u]) == 1 and len(in_[u]) > 0) or (len(in_[v]) == 1 and len(ou[v]) > 0):
                    continue      # would leave a junction without an inlet or an outlet
                up[q], dn[q] = v, u
                setup()
                y, fy = run_fit(x, (30, 1000), 300)
                if fy < f - .35:
                    flipped.append(q)
                    x, f = y, fy
                    ch += 1
                else:
                    up[q], dn[q] = u, v
                    setup()
            log('round', rnd, 'flow directions changed', ch, 'objective', round(f, 2))
            if not ch:
                break
        x, f = run_fit(x)
    D = np.exp(x)
    pw = st['pw']
    if len(pw):
        v = x[pw[:, 1]] - x[pw[:, 0]]
        log('rule broken by more than 1%:', int((v > .01).sum()), '>10%', int((v > .1).sum()), '>25%', int((v > .22).sum()), 'max', np.exp(v.max()).round(3))
    if len(st['T']):
        r = x[st['T']] - np.log(np.bincount(st['Pj'], np.exp(k3 * x[st['Pc']]), len(st['T']))) / k3
        log('junction law ratio pct 5/50/95', np.exp(np.percentile(r, [5, 50, 95])).round(2).tolist())
    ch = np.exp(x - x0)
    log('fit / reading pct 1/5/25/50/75/95/99', np.percentile(ch, [1, 5, 25, 50, 75, 95, 99]).round(2).tolist())
    for c in 'AV-':
        k = cls == c
        if k.any():
            log(c, int(k.sum()), 'D first median %.1f fit %.1f' % (np.median(D1[k]), np.median(D[k])), 'fit pct 5/95', np.percentile(D[k], [5, 95]).round(1).tolist())
    return dict(D=D, ref=np.exp(x0), w=w, D1=D1, Dm=Dm, up=up, dn=dn, cls=[str(c) for c in cls], L=L, a=a, b=b,
                flipped=np.array(flipped, int))


def set_by_hand(case, sn, fr, D, log):
    """edits/diameters.json {"frame": "model", "segments": [{"at": [x, y, z], "d": um}]}: the segment nearest each point gets
    that diameter instead of the fitted one, in the order of the list. A vessel that the human removed later (a delete in
    edits/NN_human.json at the same place) is skipped, or its diameter would go to a neighbor. Returns the segments and how many found none."""
    path = case.edits / 'diameters.json'
    if not path.exists():
        return set(), 0
    d = json.loads(path.read_text(encoding='utf-8'))
    gone = [np.array(e['at'], float) for f in case.edits.glob('*_human.json') for e in json.loads(f.read_text(encoding='utf-8'))['edits']
            if e['op'] == 'delete']
    done, failed = set(), 0
    for e in d.get('segments', []):
        p = np.array(e['at'], float)
        if any(np.linalg.norm(p - q) < 5 for q in gone):
            continue
        p = fr.to_vol(p) if d.get('frame', 'model') == 'model' else p
        far = [np.linalg.norm(s['P'] - p, axis=1).min() for s in sn.S]
        q = int(np.argmin(far))
        if far[q] > 10:
            failed += 1
            log('diameters.json: no segment within 10 um of', e['at'])
            continue
        log('segment %d set by hand: %.2f um, fitted %.2f' % (q, e['d'], D[q]))
        D[q] = float(e['d'])
        done.add(q)
    return done, failed


def widen(case, sn, g, lines, D, log):
    """edits/widen.json: arterioles and venules get another width than the image shows (widths.widen), last of all. Returns the segments"""
    path = case.edits / 'widen.json'
    if not path.exists():
        return set()
    tree = cKDTree(g.X)
    return widths.widen(D, json.loads(path.read_text(encoding='utf-8')), lines, lambda q: resample(g.X0[tree.query(sn.S[q]['P'])[1]], 1.),
                        [(s['a'], s['b']) for s in sn.S], log)


def run(case: Case, args=None):
    log = Log(case, ID)
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE, keep=False) as st:
        image = load_volume(case, 'image')
        g = Geo.from_dict(load(case.w('geom.npz')))
        sn = SegNet.load(case.w('seg.npz'))
        V = ndi.gaussian_filter(image, .6)
        net = load(case.w('net.npz'))
        lines = [(n, P, root, kind) for (n, root, kind), P in zip(net['traced_what'], net['traced'])] if 'traced' in net else []
        M = measure(image, V, Trunks(net.get('axis')), g, sn, log, lines, getattr(args, 'sideways', False))
        save(case.w('meas.npz'), dict(r=np.array([m['r'] for m in M]), n=np.array([m['n'] for m in M]), st=np.array([m['st'] for m in M]),
                                      inside=np.array([m['inside'] for m in M]), snr=np.array([m['snr'] for m in M])))
        F = load(case.w('flow.npz')) if case.w('flow.npz').exists() else None
        if F is None:
            log('no first flow (labels missing): fitting the readings only, without the flow-tree rules')
        R = fit(sn, M, F, getattr(args, 'cap', 6.), log)
        hand, lost = set_by_hand(case, sn, fr, R['D'], log)
        R['imaged'] = R['D'].copy()
        hand |= widen(case, sn, g, lines, R['D'], log)
        save(case.w('diam.npz'), R)
        D, Dm = R['D'], R['Dm']
        flags = {q: 'D %.1f vs image %.1f' % (D[q], Dm[q]) for q in range(len(D))
                 if np.isfinite(Dm[q]) and abs(np.log(D[q] / Dm[q])) > np.log(1.3) and R['L'][q] > 10 and q not in hand}
        cls = np.array(R['cls'])
        st.centerlines(seg_polylines(sn, fr, D=D, flags=flags), measured=int(np.isfinite(Dm).sum()), segments=len(D),
                       D_min=round(float(D.min()), 2), D_max=round(float(D.max()), 2),
                       D_cap_median=round(float(np.median(D[cls == '-'])), 2) if (cls == '-').any() else None,
                       flow_rules=F is not None, flipped=len(R['flipped']), flagged=len(flags), set_by_hand=len(hand))
        if lost:
            st.notes('%d entries of edits/diameters.json found no vessel within 10 um: see work/log.txt.' % lost)
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
