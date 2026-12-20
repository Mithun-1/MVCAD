"""Pipeline results -> viewer stages (model frame), via tools/mvcad_case.py."""
from __future__ import annotations

import numpy as np

from .common import mc

LABEL = {'A': 'A', 'V': 'V', '-': 'C', '': None}


def face_of(xyz, domain):
    """name of the domain face nearest a point ('xmin' ... 'zmax')"""
    lo, hi = np.array(domain['min'], float), np.array(domain['max'], float)
    p = np.asarray(xyz, float)
    d = np.r_[np.abs(p - lo), np.abs(p - hi)]
    k = int(np.argmin(d))
    return 'xyz'[k % 3] + ('min' if k < 3 else 'max')


def net_polylines(G, frame, flags=None):
    """Net (volume frame) -> centerline stage data. flags: {edge id: text}."""
    ids = sorted(G.E)
    return mc.centerlines_from_polylines(
        [frame.to_model(G.E[e][2]) for e in ids], ids=ids, ends=[(G.E[e][0], G.E[e][1]) for e in ids],
        flags=[(flags or {}).get(e) for e in ids])


def geo_polylines(g, frame, flags=None, exits=True):
    """Geo (volume frame) -> centerline stage with a per-point diameter, one segment per graph edge piece."""
    pl, dp, ends, ids, fl = [], [], [], [], []
    for c, sec in zip(g.C, g.ename):
        bounds = sorted({0, len(c) - 1} | {a for _, a, _ in sec} | {b for _, _, b in sec})
        for a, b in zip(bounds[:-1], bounds[1:]):
            idx = c[a:b + 1]
            pl.append(frame.to_model(g.X[idx]))
            dp.append(2 * g.R[idx])
            ends.append((int(idx[0]), int(idx[-1])))
            ids.append(len(ids))
            fl.append(None)
    ops = []
    if exits:
        for x in g.exits:
            c = g.C[x['curve']]
            i = int(c[0] if x['end'] == 0 else c[-1])
            ops.append({'xyz': frame.to_model(g.X[i]).tolist(), 'face': frame.face_name(x['axis'], x['sign']), 'n': x.get('n')})
    return mc.centerlines_from_polylines(pl, per_point=dp, ends=ends, ids=ids, flags=fl, openings=ops)


def seg_polylines(sn, frame, D=None, flags=None, numbers=True):
    """SegNet -> centerline stage: one diameter per segment (D, default the segment's own), A/V/C labels."""
    S = sn.S
    D = [s['D'] for s in S] if D is None else D
    ops = []
    for n, k in sn.open.items():
        q = sn.at[n][0]
        x = frame.to_model(sn.X[n])
        ops.append({'xyz': x.tolist(), 'n': int(k) + 1 if numbers else None, 'face': face_of(x, frame.domain)})
    return mc.centerlines_from_polylines(
        [frame.to_model(s['P']) for s in S], diameters=list(D), ids=list(range(len(S))),
        ends=[(s['a'], s['b']) for s in S], labels=[LABEL.get(str(c), None) for c in sn.cls],
        flags=[(flags or {}).get(q) for q in range(len(S))], openings=ops)


def model_polylines(M, flags=None):
    """model npz dict (model frame: P, off, runs, D, cls, open) -> centerline stage, one diameter per segment."""
    P, off, runs, D = M['P'], M['off'], M['runs'], M['D']
    cls = M.get('cls')
    J = M['J']
    jat = {(int(c), int(s)): int(j) for j, c, s, _ in J}
    pl, d, ends, ids, lab, fl = [], [], [], [], [], []
    for c, a, b, q in np.asarray(runs).tolist():
        p = P[off[c] + a:off[c] + b + 1]
        pl.append(p)
        d.append(float(D[q]))
        ends.append((('j', jat[(c, a)]) if (c, a) in jat else ('c', c, a), ('j', jat[(c, b)]) if (c, b) in jat else ('c', c, b)))
        ids.append(int(q))
        lab.append(LABEL.get(str(cls[q]), None) if cls is not None else None)
        fl.append((flags or {}).get(int(q)))
    ops = []
    for k, (c, e) in enumerate(np.asarray(M['open']).tolist()):
        i = off[c] if e == 0 else off[c + 1] - 1
        ops.append({'xyz': P[i].tolist(), 'n': k + 1,
                    'face': M['open_face'][k] if 'open_face' in M else face_of(P[i], {'min': M['box_min'], 'max': M['box_max']})})
    return mc.centerlines_from_polylines(pl, diameters=d, ends=ends, ids=ids, labels=lab, flags=fl, openings=ops)
