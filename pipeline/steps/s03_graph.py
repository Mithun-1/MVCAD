"""Step 2b + 3 (guide steps 2-3): skeleton -> clean vessel graph, with the review edits applied.

    python -m pipeline.steps.s03_graph CASE [--upto 22_plus.json] [--no-edits]

Merges duplicate junctions and paths, drops small triangles and spurs, applies every edits/NN_*.json in name order
(see pipeline/edits.py for the edit kinds), cleans again, then removes dead ends (free ends that do not leave
through a face) until none is left and drops pieces with fewer than two openings or under 60 um.
Writes work/net.npz and stage 03_graph; removed dead ends are shown flagged ("removed: dead end").
A removed dead end that looks like a real vessel (median radius >= 1 um, at least max(8 um, 2 d) long) may be a
vessel whose other end was lost, not a sprout: those are listed in work/pruned_dead_ends.json, counted in the stage
(dead_ends_to_review) and get a view each (views/prune_NN, the largest first), to check on the slices.
Ported from cfd_model/scripts/s3_graph.py.
"""
from __future__ import annotations

import json
from collections import Counter

import networkx as nx
import numpy as np

from .. import edits as ed
from .. import netgraph as ng
from ..common import Case, Log, load, load_volume, mc, plen, save, step_main

ID, TITLE = '03_graph', 'Vessel graph (cleaned, edits applied)'
REVIEW_R_UM = 1.0     # a pruned dead end at least this wide (median radius) and
REVIEW_LEN_D = 2.0    # this many diameters long (and 8 um) is listed for review
REVIEW_VIEWS = 12


def visible_cuts(cuts, edt, fr):
    """The removed dead ends that look like vessels: [{at, ends, length_um, d_um}] in the model frame, largest first."""
    out = []
    hi = np.array(edt.shape) - 1
    for P in cuts:
        if len(P) < 2:
            continue
        r = float(np.median(edt[tuple(np.clip(np.round(P).astype(int), 0, hi).T)]))
        L = plen(P)
        if r < REVIEW_R_UM or L < max(8.0, REVIEW_LEN_D * 2 * r):
            continue
        M = fr.to_model(P)
        out.append({'at': np.round(M[len(M) // 2], 2).tolist(), 'ends': np.round(M[[0, -1]], 2).tolist(),
                    'length_um': round(L, 1), 'd_um': round(2 * r, 2)})
    return sorted(out, key=lambda x: -x['length_um'] * x['d_um'])


def add_args(ap):
    ap.add_argument('--upto', help='apply edit files up to and including this name')
    ap.add_argument('--no-edits', action='store_true')


def run(case: Case, args=None):
    log = Log(case, ID)
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE, keep=False) as st:
        edt, image = load_volume(case, 'edt', 'image')
        ng.configure(edt.shape)
        G = ng.Net.from_dict(load(case.w('skel_raw.npz')))
        G = ng.simplify(G, edt, log)
        files = [] if getattr(args, 'no_edits', False) else case.edit_files(getattr(args, 'upto', None))
        E = [(f.name, e) for f in files for e in ed.load_file(f, fr)]
        log('edit files', [f.name for f in files], 'edits', len(E))
        G, napplied, failed = ed.apply(G, E, edt, image, log)
        G = ng.simplify(G, edt, log)
        G, ex, cuts = ng.prune(G, edt, log)
        H = nx.Graph((a, b) for a, b, _ in G.E.values())
        comps = sorted((len(c) for c in nx.connected_components(H)), reverse=True)
        deg = Counter(G.deg(n) for n in G.N)
        log('nodes', len(G.N), 'edges', len(G.E), 'mm', round(G.length_mm(), 2), 'degrees', dict(sorted(deg.items())))
        log('exits', dict(Counter(ex.values())), 'pieces', len(comps), 'short edges <6 um', sum(plen(P) < 6 for *_, P in G.E.values()))
        d = G.to_dict()
        d.update(exit_node=np.array(sorted(ex), np.int64), exit_face=[ex[n] for n in sorted(ex)], cuts=cuts or [np.zeros((0, 3))],
                 failed_edits=[[s, e] for s, e in failed])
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
                       pieces=len(comps), edits_applied=napplied, edits_failed=len(failed),
                       junctions_4plus=sum(v for k, v in deg.items() if k >= 4))
        seen = visible_cuts(cuts, edt, fr)
        (case.work / 'pruned_dead_ends.json').write_text(json.dumps({'frame': 'model', 'dead_ends': seen}, indent=1),
                                                          encoding='utf-8')
        st.stats(dead_ends_to_review=len(seen))
        mc.remove_views(case.dir, 'prune_')
        look = 'xyz'[[k for k in range(3) if k != fr.axis[0]][0]]     # look across the depth axis
        for k, x in enumerate(seen[:REVIEW_VIEWS]):
            note = ('A vessel with a free end, %.0f um long and %.1f um wide, was removed as a dead end. Check it on '
                    'the slices: if it is real, its link to the network was lost (add it with a "trace" edit through the slices); if not, nothing '
                    'to do.' % (x['length_um'], x['d_um']))
            mc.write_view(case.dir, mc.focus_view('prune_%02d' % k, 'Removed dead end at %s' % np.round(x['at']).astype(int).tolist(),
                                                  x['at'], '02_skeleton', radius=max(18.0, 0.6 * x['length_um']),
                                                  look_axis=look, points=[x['at']] + x['ends'], notes=note,
                                                  clip_thickness=24))
        for x in seen[:5]:
            log('removed dead end to review: %.0f um long, d %.1f um, at %s' % (x['length_um'], x['d_um'], x['at']))
        notes = []
        if seen:
            notes.append('%d removed dead ends look like vessels (work/pruned_dead_ends.json, views prune_NN): check '
                         'them on the slices' % len(seen))
        if failed:
            notes.append('%d edits did not apply (see work/log.txt): %s' % (len(failed), '; '.join(f'{s}:{e.get("op")}' for s, e in failed[:8])))
        if notes:
            st.notes('; '.join(notes))
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
