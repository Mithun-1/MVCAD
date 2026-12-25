"""Step 2b + 3 (guide steps 2-3): skeleton -> clean vessel graph, with the review edits applied.

    python -m pipeline.steps.s03_graph CASE [--upto 22_plus.json] [--no-edits] [--no-bridge]

Merges duplicate junctions and paths, drops small triangles and spurs. In a raw stack, traces every wide vessel again as
one line (pipeline/wide.py) and joins loose ends across short gaps where the image shows vessel all the way
(pipeline/bridge.py; the paths are kept in work/joins.npz). Then applies every edits/NN_*.json in name order (see
pipeline/edits.py for the edit kinds), draws the wide vessels of edits/trunks.json as one line each (pipeline/trunks.py),
cleans again, then removes dead ends (free ends that do not leave through a face) until none is left and drops pieces with
fewer than two openings or under 60 um.
Writes work/net.npz and stage 03_graph; removed dead ends are shown flagged ("removed: dead end").
Ported from cfd_model/scripts/s3_graph.py.
"""
from __future__ import annotations

from collections import Counter

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

from .. import bridge as br
from .. import edits as ed
from .. import netgraph as ng
from .. import trunks
from .. import wide
from ..common import Case, Log, load, load_volume, mc, plen, save, step_main, volume_info

ID, TITLE = '03_graph', 'Vessel graph (cleaned, edits applied)'


def add_args(ap):
    ap.add_argument('--upto', help='apply edit files up to and including this name')
    ap.add_argument('--no-edits', action='store_true')
    ap.add_argument('--no-bridge', action='store_true', help='raw stacks: do not trace wide vessels again or join loose ends')


def start_graph(case, edt, image, joining, log):
    """the simplified raw graph with one line per wide vessel and its gaps joined -> (graph, number of joins, lines of the
    wide vessels). It does
    not depend on the edits, so it is kept in work/net_start.npz for the next audit round"""
    raw, kept = case.w('skel_raw.npz'), case.w('net_start.npz')
    key = [br.VERSION, wide.VERSION, bool(joining)] + [case.w(f).stat().st_mtime_ns for f in ('skel_raw.npz', 'image.npy', 'mask.npy', 'edt.npy')]
    if kept.exists():
        d = load(kept)
        if d.get('key') == key:
            log('start graph from work/net_start.npz')
            return ng.Net.from_dict(d), d['joins'], d['axis']
    G = ng.simplify(ng.Net.from_dict(load(raw)), edt, log)
    joins, nwide, axis = [], 0, np.zeros((0, 6))
    if joining:
        G = wide.retrace(G, edt, log)
        axis = getattr(G, 'axis', axis)
        G = ng.simplify(G, edt, log)
        G.axis = axis
        wide.drop_glow(G, image, log)
        axis = G.axis
        nwide = wide.join_ends(G, edt, image, log)
        joins = br.bridge(G, edt, image, np.load(case.w('mask.npy'), mmap_mode='r'), log)
        save(case.w('joins.npz'), dict(paths=[P for P, _ in joins] or [np.zeros((0, 3))], signal=np.array([s for _, s in joins])))
        G = ng.simplify(G, edt, log)
    d = dict(G.to_dict(), key=key, joins=len(joins) + nwide, axis=axis)
    save(kept, d)
    return ng.Net.from_dict(d), d['joins'], axis


def wide_lost(cuts, axis, image, bright=.25):
    """removed dead ends that follow a wide bright vessel: such a vessel does not end in the tissue"""
    A = axis[axis[:, 3] > wide.WIDE_END] if len(axis) else axis
    if not len(A):
        return []
    T, top, out = cKDTree(A[:, :3]), np.array(image.shape) - 1, []
    for P in cuts:
        if plen(P) > 15 and (T.query(P)[0] < 2.5).mean() > .6:
            if np.median(image[tuple(np.clip(np.round(P).astype(int), 0, top).T)]) > bright:
                out.append((round(plen(P)), [P[0], P[-1]]))
    return sorted(out, key=lambda x: -x[0])


def run(case: Case, args=None):
    log = Log(case, ID)
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE, keep=False) as st:
        edt, image = load_volume(case, 'edt', 'image')
        ng.configure(edt.shape)
        joining = volume_info(case).get('mode') == 'raw' and not getattr(args, 'no_bridge', False)
        G, njoins, axis = start_graph(case, edt, image, joining, log)
        files = [] if getattr(args, 'no_edits', False) else case.edit_files(getattr(args, 'upto', None))
        E = [(f.name, e) for f in files for e in ed.load_file(f, fr)]
        log('edit files', [f.name for f in files], 'edits', len(E))
        G, napplied, failed = ed.apply(G, E, edt, image, log)
        drawn = set(getattr(G, 'drawn', ()))
        hand = case.edits / 'trunks.json'
        ends, lines = set(), []
        if hand.exists() and not getattr(args, 'no_edits', False):
            G.axis = axis
            G = trunks.draw(G, trunks.read(hand, fr), edt, image, log)
            axis, ends, lines = G.axis, set(G.drawn), G.lines
        G = ng.simplify(G, edt, log, keep=ends)
        G, ex, cuts = ng.prune(G, edt, log, axis=axis, drawn=drawn | ends)
        lost = wide_lost(cuts, axis, image)
        if lost:
            log('LOOK: bright wide vessels among the removed dead ends (um, from, to):', [(L, *fr.to_model(np.array(e)).round(0).tolist()) for L, e in lost])
        H = nx.Graph((a, b) for a, b, _ in G.E.values())
        comps = sorted((len(c) for c in nx.connected_components(H)), reverse=True)
        deg = Counter(G.deg(n) for n in G.N)
        log('nodes', len(G.N), 'edges', len(G.E), 'mm', round(G.length_mm(), 2), 'degrees', dict(sorted(deg.items())))
        log('exits', dict(Counter(ex.values())), 'pieces', len(comps), 'short edges <6 um', sum(plen(P) < 6 for *_, P in G.E.values()))
        d = G.to_dict()
        d.update(axis=axis, exit_node=np.array(sorted(ex), np.int64), exit_face=[ex[n] for n in sorted(ex)], cuts=cuts or [np.zeros((0, 3))],
                 failed_edits=[[s, e] for s, e in failed])
        if lines:
            d.update(traced=[P for _, P, _ in lines], traced_name=np.array([n for n, *_ in lines]), traced_root=np.array([r for *_, r in lines]))
        save(case.w('net.npz'), d)
        # stage: the graph plus the removed dead ends, flagged
        ids = sorted(G.E)
        pl = [fr.to_model(G.E[e][2]) for e in ids] + [fr.to_model(P) for P in cuts]
        ends = [(G.E[e][0], G.E[e][1]) for e in ids] + [None] * len(cuts)
        ends = [x if x is not None else (('cut', k, 0), ('cut', k, 1)) for k, x in enumerate(ends)]
        flags = [None] * len(ids) + ['removed: dead end'] * len(cuts)
        ops = [{'xyz': fr.to_model(G.N[n]).tolist(), 'face': fr.face_name(*ng.FACE[f])} for n, f in ex.items()]
        data = mc.centerlines_from_polylines(pl, ids=list(range(len(pl))), ends=ends, flags=flags, openings=ops)
        st.centerlines(data, nodes=len(G.N), edges=len(G.E), length_mm=round(G.length_mm(), 2), openings=len(ex),
                       dead_ends_removed=len(cuts), dead_end_mm=round(sum(plen(P) for P in cuts) / 1000, 3),
                       gaps_joined=njoins, pieces=len(comps), edits_applied=napplied, edits_failed=len(failed),
                       junctions_4plus=sum(v for k, v in deg.items() if k >= 4))
        if failed:
            st.notes('%d edits did not apply (see work/log.txt): %s' % (len(failed), '; '.join(f'{s}:{e.get("op")}' for s, e in failed[:8])))
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
