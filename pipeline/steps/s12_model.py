"""Step 10 (guide step 8): the MVCAD project the full build uses, and an optional coarse mesh to look at.

    python -m pipeline.steps.s12_model CASE [--rounding 6] [--coarse 1.1]

One curve per through-vessel, one diameter per segment, shared points at junctions, openings named "Opening N"
(numbered face by face as in the segment graph, from 1), vessel orders by diameter (A1-A5 / V1-V5 at 8, 12, 17,
24 um; C = capillary). Junction rounding is a diameter: 6 = 3 um radius; lower it at junctions listed in
edits/roundings.json ({"frame": "model", "junctions": [{"at": [x,y,z], "rounding_diameter": 2}]}) where the ball
would fill a small loop. The box is [0, max] of case.json domain (the engine's box starts at 0).
Writes model/<name>.mvcad, sets case.json "model", stage 12_model; with --coarse SIZE also builds a light mesh with
the engine (--size SIZE --dat) into work/coarse/ and shows it as stage 13_body.
Ported from v2/make_mvcad.py.
"""
from __future__ import annotations

import json
from collections import Counter

import numpy as np

from ..common import Case, Log, load, mc, step_main
from ..mvcadio import build_mesh, mvcad_file, read_dat
from ..stageio import model_polylines
from .s10_checks import model_file

ID, TITLE = '12_model', 'Model (.mvcad)'
STEP = [8, 12, 17, 24]


def add_args(ap):
    ap.add_argument('--rounding', type=float, default=6., help='junction rounding diameter, um (default 6 = 3 um radius)')
    ap.add_argument('--coarse', type=float, default=None, help='also build a coarse mesh with this triangle size (e.g. 1.1)')
    ap.add_argument('--name', default=None, help='project name (default case.json name)')


def write_mvcad(M, out, name, rounding=6., small=None, log=print):
    mv = mvcad_file()
    P, off, runs, D, J, cls, Dm = (M[k] for k in ('P', 'off', 'runs', 'D', 'J', 'cls', 'Dm'))
    box = np.asarray(M['box_max'], float)
    if np.abs(np.asarray(M['box_min'], float)).max() > 1e-9:
        raise ValueError('the engine box starts at 0: set case.json domain.min to [0, 0, 0]')
    small = small or {}
    rnd = lambda j: small.get(int(j), rounding)
    label = ['C' if c == '-' else c + str(1 + int(np.searchsorted(STEP, d, side='right'))) for c, d in zip(cls, D)]
    jat = {(int(c), int(s)): int(j) for j, c, s, k in J}
    num = {(int(c), int(e)): i + 1 for i, (c, e) in enumerate(M['open'])}
    xyz, name_, jp = [], [], {}
    node = dict(id=[], point=[], diameter=[], roundingDiameter=[], measuredDiameter=[], vessel=[])
    curves = []
    for c in range(len(off) - 1):
        p = P[off[c]:off[c + 1]]
        n = len(p)
        R = runs[runs[:, 0] == c]
        keep = {0, n - 1} | {s for (a, s) in jat if a == c}
        for _, a, b, q in R:
            keep |= {int(round(z)) for z in np.linspace(a, b, max(2, int(np.ceil((b - a) / 2.5)) + 1))}
        keep = sorted(keep)
        seg = np.empty(n, int)
        for _, a, b, q in R:
            seg[a + 1:b + 1] = q
        for i, s in enumerate(keep):
            j = jat.get((c, s), -1)
            if j >= 0 and j in jp:
                k = jp[j]
            else:
                k = len(xyz)
                xyz.append(np.round(p[s], 4))
                e = num.get((c, 0 if s == 0 else 1)) if s in (0, n - 1) else None
                name_.append('Opening %d' % e if e and j < 0 else 'P%d' % k)
                if j >= 0:
                    jp[j] = k
            node['id'].append('n%d' % len(node['id']))
            node['point'].append(k)
            q = seg[s] if i else -1
            node['diameter'].append(round(float(D[q]), 3) if i else np.nan)
            node['measuredDiameter'].append(round(float(Dm[q]), 2) if i and np.isfinite(Dm[q]) else np.nan)
            node['vessel'].append(label[q] if i else None)
            node['roundingDiameter'].append(rnd(j) if j >= 0 else np.nan)
        big = R[np.argmax([D[r[3]] for r in R])][3]
        curves.append(dict(id='c%d' % c, name='Vessel %d %s' % (c + 1, label[big]), visible=True, count=len(keep)))
    xyz = np.array(xyz)
    doc = dict(version=1, name=name,
               planes=[dict(id='box%d' % k, name='Domain %s = %g' % ('XYZ'[k], box[k]), parentId=['right', 'top', 'front'][k], offset=float(box[k]), visible=True) for k in range(3)],
               baseVisibility=dict(front=True, top=True, right=True), baseNames=dict(front='Front Plane', top='Top Plane', right='Right Plane'),
               boundingBox=dict(planeIds=['box0', 'box1', 'box2']),
               pointSets=[dict(id='cl', name='Centerline points', visible=False, sourceFiles=[], count=len(xyz))], curves=curves)
    mv.write(str(out), dict(document=doc, point_id=['p%d' % i for i in range(len(xyz))], point_name=name_, xyz=xyz, node=node))
    used = [q for q in range(len(D)) if q not in set(np.asarray(M['drop']).tolist())]
    orders = sorted(Counter(label[q] for q in used).items())
    log(len(xyz), 'points', len(curves), 'curves', len(node['id']), 'nodes; openings named', sum(n.startswith('Opening') for n in name_), '| segments by order', orders)
    return dict(points=len(xyz), curves=len(curves), openings=sum(n.startswith('Opening') for n in name_), orders=dict(orders))


def run(case: Case, args=None):
    log = Log(case, ID)
    data = case.data
    fr = case.frame()
    name = getattr(args, 'name', None) or data.get('name') or case.dir.name
    with mc.stage(case.dir, ID, TITLE) as st:
        M = load(model_file(case))
        small = {}
        rp = case.edits / 'roundings.json'
        if rp.exists():
            R = json.loads(rp.read_text(encoding='utf-8'))
            jx = {}
            for j, c, s, k in M['J']:
                jx[int(j)] = M['P'][M['off'][c] + s]
            for x in R.get('junctions', []):
                at = np.array(x['at'], float) if R.get('frame', 'model') == 'model' else fr.to_model(np.array(x['at'], float))
                j = min(jx, key=lambda j: np.linalg.norm(jx[j] - at))
                if np.linalg.norm(jx[j] - at) < 5:
                    small[j] = float(x['rounding_diameter'])
                else:
                    log('roundings.json: no junction within 5 um of', x['at'])
        out = case.dir / 'model' / f'{name}.mvcad'
        out.parent.mkdir(parents=True, exist_ok=True)
        info = write_mvcad(M, out, name, getattr(args, 'rounding', 6.), small, log)
        mc.update_case(case.dir, model=f'model/{name}.mvcad')
        st.centerlines(model_polylines(M), project=out.name, small_roundings=len(small), **{k: v for k, v in info.items() if k != 'orders'})
        st.notes('model/%s.mvcad; full build: node mvcad.mjs build <case>' % name)
    coarse = getattr(args, 'coarse', None)
    if coarse:
        with mc.stage(case.dir, '13_body', 'Coarse wall mesh (engine, size %g)' % coarse, kind='mesh',
                      keep=False) as st2:
            (case.work / 'coarse').mkdir(exist_ok=True)
            pre = case.work / 'coarse' / name
            summ, text = build_mesh(out, pre, size=coarse, extra=('--dat',), log=log)
            log('engine summary', summ)
            V, F = read_dat(str(pre) + '.dat')
            st2.mesh(V, F, **{k: v for k, v in summ.items() if isinstance(v, (int, float))})
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
