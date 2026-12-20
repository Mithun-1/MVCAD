"""Synthetic soft-mask stack with a known vessel network, to test the pipeline end to end.

    python examples/synthetic/make_synthetic.py OUT_DIR

Writes OUT_DIR/stack/Z0001_ch02.tif ... (8-bit soft masks with 11 grey levels, like Armaan's), OUT_DIR/truth.json
(the true centerlines in the model frame and the planted problems), OUT_DIR/labels.json (the A/V calls) and
OUT_DIR/case_frame.json (frame, domain, grid for case.json).

Image: 200 columns x 240 rows at 1 um, 31 slices 1.5 um apart (anisotropic, 45 um deep).
Model frame (as InVivo1, a rotation): x = col + 10.5, y = 1.5 * slice + 9.5, z = 249.5 - row; box 220 x 64 x 260 um.
Planted, in volume um (depth, row, col):
  - an arteriole (D 10 -> 8, branch 7) entering at row 0 and leaving at row 239, depth 25-27
  - a venule (D 9 -> 12) from row 0 to row 239, depth 20, collecting branches
  - capillaries (D 5) between them and to the faces
  - crossing 1: a capillary at depth 18 passing over the arteriole trunk (depth 25): the masks touch -> fused
  - crossing 2: a capillary at depth 28 passing under the venule trunk (depth 20): fused
  - a capillary at depth 9 passing 4 um (wall to wall) over another one (depth 18) in plan view: NOT fused
  - a blob: two capillaries crossing at the same depth (9) inside a 14 x 12 x 9 um ellipsoid (rule 11)
  - artifacts: an isolated bright speck cluster, and a 15 um dead-end stub off the arteriole
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

W, H, NS, DZ = 200, 240, 31, 1.5
FRAME = [[1, 0, 0, 10.5], [0, 0, 1.5, 9.5], [0, -1, 0, 249.5]]
DOMAIN = {'min': [0, 0, 0], 'max': [220, 64, 260]}


def to_model(P):
    P = np.asarray(P, float)
    d, r, c = P[..., 0], P[..., 1], P[..., 2]
    return np.stack([c + 10.5, d + 9.5, 249.5 - r], -1)


def spline(pts, n=200):
    """smooth polyline through control points (Catmull-Rom), um"""
    P = np.asarray(pts, float)
    if len(P) == 2:
        t = np.linspace(0, 1, n)[:, None]
        return P[0] * (1 - t) + P[1] * t
    Q = np.vstack([2 * P[0] - P[1], P, 2 * P[-1] - P[-2]])
    out = []
    for i in range(1, len(Q) - 2):
        p0, p1, p2, p3 = Q[i - 1:i + 3]
        for t in np.linspace(0, 1, n // (len(P) - 1), endpoint=False):
            out.append(.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(P[-1])
    return np.array(out)


# junctions (depth, row, col)
JA1 = (25, 100, 60)    # arteriole: branch
JA2 = (22, 112, 108)   # arteriole branch end: capillaries leave
JA3 = (27, 175, 57)    # arteriole lower trunk: capillary under the venule leaves here
JV1 = (20, 125, 150)   # venule: capillary from JA2 joins
JV2 = (20, 55, 153)    # venule upper: capillary from JC1 joins
JC1 = (18, 62, 112)    # capillary junction

VESSELS = [
    # name, label, diameter, control points (depth,row,col); ends at -4 / +4 beyond the image so the tube fills the edge
    ('A trunk', 'A', 10.0, [(25, -4, 62), (25, 50, 60), JA1]),
    ('A trunk lower', 'A', 8.0, [JA1, (26, 140, 57), JA3]),
    ('A trunk exit', 'A', 8.0, [JA3, (27, 210, 55), (27, H + 3, 55)]),
    ('A branch', 'A', 7.0, [JA1, (24, 104, 85), JA2]),
    ('V upper', 'V', 9.0, [(20, -4, 156), (20, 30, 155), JV2]),
    ('V mid', 'V', 10.0, [JV2, (20, 90, 151), JV1]),
    ('V trunk', 'V', 12.0, [JV1, (20, 180, 150), (20, H + 3, 148)]),
    ('C a2-v1', 'C', 5.0, [JA2, (21, 118, 130), JV1]),
    ('C a2-c1', 'C', 5.0, [JA2, (20, 90, 112), JC1]),
    ('C c1-v2', 'C', 5.0, [JC1, (19, 58, 135), JV2]),
    # crossing 1: depth 18 over the arteriole trunk at depth 25 (tube surfaces overlap 0.5 um) -> fused
    ('C cross1', 'C', 5.0, [(18, 62, -4), (18, 62, 40), (18, 62, 80), JC1]),
    # crossing 2: depth 28 under the venule trunk at depth 20 -> fused
    ('C cross2', 'C', 5.0, [(28, 178, W + 3), (28, 178, 175), (28, 177, 120), JA3]),
    # passes 4 um over 'C cross1' in plan view (depth 9 vs 18, walls 4 um apart): not fused
    ('C over', 'C', 5.0, [(9, -4, 96), (9, 60, 97), (9, 120, 96), (9, 205, 98), (9, H + 3, 100)]),
    # the blob: crosses 'C over' at the same depth inside an ellipsoid
    ('C blob', 'C', 5.0, [(9, 210, -4), (9, 210, 60), (9, 210, 140), (9, 210, W + 3)]),
]
BLOB = dict(at=(9, 207.5, 98.5), radii=(4.5, 6.0, 7.0))   # depth, row, col semi-axes um
STUB = ('stub', 'A', 4.0, [(25, 40, 61), (25, 40, 68), (24.5, 41, 76)])   # dead end off the arteriole
SPECKS = [((36, 30, 30), 4.0), ((38, 34, 37), 2.5), ((5, 150, 20), 3.0)]   # isolated bright artifacts


def render():
    d = np.arange(NS) * DZ
    r = np.arange(H, dtype=float)
    c = np.arange(W, dtype=float)
    G = np.stack(np.meshgrid(d, r, c, indexing='ij'), -1).reshape(-1, 3)
    V = np.zeros(len(G), np.float32)
    soft = lambda x: np.clip(0.5 + x / 1.6, 0, 1)          # half maximum at the wall, 1.6 um ramp
    for name, lab, D, cp in VESSELS + [STUB]:
        P = spline(cp, 400)
        t = cKDTree(P)
        dist, _ = t.query(G, distance_upper_bound=D / 2 + 2)
        k = np.isfinite(dist)
        V[k] = np.maximum(V[k], soft(D / 2 - dist[k]))
    a = np.array(BLOB['at'])
    s = np.array(BLOB['radii'])
    q = np.sqrt((((G - a) / s) ** 2).sum(1))
    V = np.maximum(V, soft((1 - q) * s.min()))
    for p, rad in SPECKS:
        dist = np.linalg.norm(G - np.array(p), axis=1)
        V = np.maximum(V, soft(rad - dist))
    V = np.round(V * 10) / 10                              # 11 grey levels
    return (V.reshape(NS, H, W) * 255 + .5).astype(np.uint8)


def truth():
    vs = []
    for name, lab, D, cp in VESSELS:
        P = spline(cp, 400)
        P[:, 1] = np.clip(P[:, 1], 0, H - 1)
        P[:, 2] = np.clip(P[:, 2], 0, W - 1)
        vs.append(dict(name=name, label=lab, d=D, points=np.round(to_model(P), 3).tolist()))
    planted = [
        dict(kind='crossing', name='cross1 over arteriole', at=to_model((21.5, 62, 60)).round(1).tolist(), fused=True, depth_sep_um=7),
        dict(kind='crossing', name='cross2 under venule', at=to_model((24, 178, 150)).round(1).tolist(), fused=True, depth_sep_um=8),
        dict(kind='blob', name='blob on a + crossing', at=to_model(BLOB['at']).round(1).tolist()),
        dict(kind='near-miss', name='capillary 4 um over another (not fused)', at=to_model((13.5, 62, 96.5)).round(1).tolist(), fused=False),
        dict(kind='artifact', name='dead-end stub', at=to_model((25, 40, 72)).round(1).tolist()),
        dict(kind='artifact', name='isolated specks', at=to_model((36, 30, 30)).round(1).tolist()),
    ]
    return dict(units='um', frame='model', vessels=vs, planted=planted,
                junctions=[to_model(j).round(2).tolist() for j in (JA1, JA2, JA3, JV1, JV2, JC1)])


def main(out):
    import tifffile
    out = Path(out)
    (out / 'stack').mkdir(parents=True, exist_ok=True)
    S = render()
    for k, s in enumerate(S):
        tifffile.imwrite(out / 'stack' / f'Z{k + 1:04d}_ch02.tif', s)
    (out / 'truth.json').write_text(json.dumps(truth(), indent=1), encoding='utf-8')
    labels = {'frame': 'model', 'dmin': 6.5, 'points': [
        {'at': to_model((25, 50, 60)).round(1).tolist(), 'label': 'A', 'why': 'enters from row 0, tapers, branches into capillaries'},
        {'at': to_model((20, 180, 150)).round(1).tolist(), 'label': 'V', 'why': 'widest trunk, collects branches'}]}
    (out / 'labels.json').write_text(json.dumps(labels, indent=1), encoding='utf-8')
    (out / 'case_frame.json').write_text(json.dumps(dict(
        frame={'note': 'x = col+10.5, y = slice*1.5+9.5, z = 249.5-row', 'image_to_model': FRAME},
        domain=DOMAIN, dx_um=0.4, mesh_size_um=1.0), indent=1), encoding='utf-8')
    print('wrote', len(S), 'slices', S.shape, 'grey levels', len(np.unique(S)), '->', out)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
