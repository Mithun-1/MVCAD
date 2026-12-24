"""Step 5a: arteriole / venule labels (needed for the diameter rules and the first flow).

    python -m pipeline.steps.s05_labels CASE [--dmin 7.5]

Without a figure that marks them, labels are a call by vessel size and connections, and must be reported as such.
This step finds the large-vessel trees (connected vessels with D >= dmin), lists them (work/trees.json, and the
stage 05_labels flags every tree segment "tree k"), and applies the calls in edits/labels.json:

    {"frame": "model", "dmin": 7.5,
     "points": [{"at": [x, y, z], "label": "V", "why": "widest trunk, many tributaries"}, ...],
     "trees":  {"0": "V"}}

A point labels the whole tree of the segment nearest to it (or that segment alone, if it is in no tree); points
survive a rebuild of the graph, tree numbers do not. A label then runs on along wide (D >= 6 um) vessels to an
opening within 40 um, so that each tree has its own opening. Rules of thumb (InVivo1): the widest trunk with many
tributaries and trunks that rise from the deep face are venules; trunks that enter from the pial side and taper
with depth are arterioles. Ported from flow_1d/label_new.py.

Trees depend on the diameters: when the diameter method or dmin changes, a tree can split or grow, and the same
points then label other vessels. Once the labels are right, pin them:

    python -m pipeline.steps.s05_labels CASE --pin

writes edits/labels_pinned.json: every labelled segment as points 2 um apart in the model frame. While that file
exists, step 05 labels by position only: a segment takes the label whose pinned line it follows (PIN_SHARE of its
points within max(3 um, 0.75 D)), whatever its diameter; points and tree calls are not used. --repin labels from the
points and trees again and writes the file anew; delete it to go back to points and trees.
"""
from __future__ import annotations

import json

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

from ..common import Case, Log, mc, step_main
from ..segnet import SegNet
from ..stageio import seg_polylines

ID, TITLE = '05_labels', 'Arteriole / venule labels'
PIN_STEP_UM = 2.0
PIN_SHARE = 0.6


def add_args(ap):
    ap.add_argument('--dmin', type=float, default=None, help='tree diameter threshold, um (default 7.5 or labels.json)')
    ap.add_argument('--pin', action='store_true', help='write edits/labels_pinned.json from the labels of this run')
    ap.add_argument('--repin', action='store_true', help='ignore edits/labels_pinned.json, label from points and trees, '
                    'and pin the result')


def _along(P, step=PIN_STEP_UM):
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    u = np.arange(0, s[-1] + 1e-9, step) if s[-1] > 0 else np.zeros(1)
    return np.c_[tuple(np.interp(u, s, P[:, k]) for k in range(3))]


def pin(S, cls, fr):
    """{"frame": "model", "lines": [{"label", "d", "pts"}]} for every labelled segment"""
    lines = []
    for q, s in enumerate(S):
        if cls[q] in ('A', 'V'):
            lines.append({'label': str(cls[q]), 'd': round(float(s['D']), 2),
                          'pts': np.round(fr.to_model(_along(s['P'])), 2).tolist()})
    return {'frame': 'model', 'lines': lines}


def by_pins(S, pinned, fr):
    """labels from pinned lines: (cls array, number of segments labelled)"""
    cls = np.array(['-'] * len(S), dtype='<U1')
    trees = {}
    for L in pinned.get('lines', []):
        trees.setdefault(L['label'], []).extend(L['pts'])
    trees = {c: cKDTree(np.array(v, float)) for c, v in trees.items() if v}
    for q, s in enumerate(S):
        X = fr.to_model(_along(s['P']))
        tol = max(3.0, .75 * float(s['D']))
        best, share = None, 0.0
        for c, T in trees.items():
            d, _ = T.query(X)
            f = float((d <= tol).mean())
            if f > share:
                best, share = c, f
        if best is not None and share >= PIN_SHARE:
            cls[q] = best
    return cls, int((cls != '-').sum())


def trees(sn, dmin):
    S = sn.S
    H = nx.Graph()
    for q, s in enumerate(S):
        if s['D'] >= dmin:
            H.add_edge(s['a'], s['b'], q=q)
    T = sorted(nx.connected_components(H), key=lambda c: -sum(S[H[u][v]['q']]['L'] for u, v in H.subgraph(c).edges))
    return [[H[u][v]['q'] for u, v in H.subgraph(c).edges] for c in T], T


def run(case: Case, args=None):
    log = Log(case, ID)
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE, keep=False) as st:
        sn = SegNet.load(case.w('seg.npz'))
        S, op = sn.S, sn.open
        cfg_path = case.edits / 'labels.json'
        cfg = json.loads(cfg_path.read_text(encoding='utf-8')) if cfg_path.exists() else {}
        pin_path = case.edits / 'labels_pinned.json'
        pinned = None
        if pin_path.exists() and not getattr(args, 'repin', False):
            pinned = json.loads(pin_path.read_text(encoding='utf-8'))
        dmin = getattr(args, 'dmin', None) or cfg.get('dmin', 7.5)
        TE, TN = trees(sn, dmin)
        tree_of = {q: k for k, E in enumerate(TE) for q in E}
        info = []
        for k, E in enumerate(TE):
            nodes = TN[k]
            P = np.vstack([S[q]['P'] for q in E])
            info.append(dict(tree=k, segments=len(E), length_um=round(sum(S[q]['L'] for q in E)), D_max=round(max(S[q]['D'] for q in E), 1),
                             D_median=round(float(np.median([S[q]['D'] for q in E])), 1),
                             openings=sorted(op[n] + 1 for n in nodes if n in op),
                             depth_um=[round(float(P[:, 0].min())), round(float(P[:, 0].max()))],
                             centre_model=fr.to_model(P.mean(0)).round(1).tolist()))
        mc.write_json(case.w('trees.json'), {'dmin': dmin, 'trees': info})
        for t in info[:12]:
            log('tree %(tree)d: %(segments)d segments, %(length_um)d um, D max %(D_max)s median %(D_median)s, depth %(depth_um)s, openings %(openings)s' % t)
        cls = np.array(['-'] * len(S), dtype='<U1')
        calls = {}
        for k, c in (cfg.get('trees') or {}).items():
            calls[int(k)] = c
        pts = cfg.get('points') or []
        frame_of = cfg.get('frame', 'model')
        single = []
        for p in pts:
            at = np.array(p['at'], float)
            at = fr.to_vol(at) if frame_of == 'model' else at
            q = min(range(len(S)), key=lambda q: np.linalg.norm(S[q]['P'] - at, axis=1).min())
            if q in tree_of:
                calls[tree_of[q]] = p['label']
            else:
                single.append((q, p['label']))
        G = nx.Graph()
        for q, s in enumerate(S):
            G.add_edge(s['a'], s['b'], q=q, L=s['L'], D=s['D'])
        for k, c in calls.items():
            if k >= len(TE):
                log('labels.json: no tree', k)
                continue
            E = TE[k]
            cls[E] = c
            nodes = set(TN[k])
            for n in nodes:                       # short wide runs to an opening
                dist, paths = nx.single_source_dijkstra(G, n, cutoff=40, weight='L')
                for o in op:
                    if o in nodes or o not in paths:
                        continue
                    path = paths[o]
                    qs = [G[u][v]['q'] for u, v in zip(path[:-1], path[1:])]
                    if sum(S[q]['L'] for q in qs) <= 40 and min(S[q]['D'] for q in qs) >= 6 and not set(path[1:]) & nodes:
                        cls[qs] = c
            log('tree', k, c, 'segments', int((cls == c).sum()))
        for q, c in single:
            cls[q] = c
        if pinned is not None:
            by_tree = cls
            cls, n = by_pins(S, pinned, fr)
            moved = int((by_tree != cls).sum())
            log('labels by position from edits/labels_pinned.json: %d segments; points and trees would give %d '
                'segments another label' % (n, moved))
        if getattr(args, 'pin', False) or getattr(args, 'repin', False):
            case.edits.mkdir(exist_ok=True)
            pin_path.write_text(json.dumps(pin(S, cls, fr), separators=(',', ':')), encoding='utf-8')
            log('pinned the labels of %d segments to edits/labels_pinned.json' % int((cls != '-').sum()))
        for q in range(len(S)):
            S[q]['lab'] = '' if cls[q] == '-' else cls[q]
        sn.cls = cls
        sn.save(case.w('seg.npz'))
        from collections import Counter
        cnt = Counter(cls.tolist())
        log('labels', dict(cnt), '(from edits/labels.json)' if cfg else '(no edits/labels.json: everything is capillary)')
        flags = {q: 'tree %d' % k for q, k in tree_of.items()}
        st.centerlines(seg_polylines(sn, fr, flags=flags), trees=len(TE), arterioles=cnt.get('A', 0), venules=cnt.get('V', 0),
                       capillaries=cnt.get('-', 0), dmin=dmin, pinned=pinned is not None)
        if pinned is not None:
            st.notes('Labels by position (edits/labels_pinned.json); %d segments differ from the points and trees: '
                     'check them, and rerun with --repin to label from points and trees again' % moved
                     if moved else 'Labels by position (edits/labels_pinned.json)')
        elif not cfg:
            st.notes('No edits/labels.json yet: look at the trees (flag "tree k", work/trees.json) and write the A/V calls.')
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
