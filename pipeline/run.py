"""Run pipeline steps on a case: one step, a range, or everything, each writing its viewer stage.

    python pipeline/run.py CASE --list
    python pipeline/run.py CASE --stack PATH_TO_TIFFS [--mode mask]          everything, 01 to 12
    python pipeline/run.py CASE --from 03 --to 07                            a range (after new edits)
    python pipeline/run.py CASE --step 07 --accept                           one step, with its options
    python pipeline/run.py CASE --from 03 --to 07 --audit-rounds 3           03-07 again and again, accepting the
                                                                             audit's edits, until it finds nothing
Steps (guide build order):
  01 volume       image stack -> 1 um volume, mask, wall distance; reference surface + slices
  02 skeleton     mask -> raw centerline graph
  03 graph        clean graph, review edits applied, dead ends removed
  04 geometry     openings square to faces, first radius, segment graph
  05 labels       arteriole / venule calls (edits/labels.json)
  06 flow         first 1D flow, for directions
  07 audit        crossings, + junctions, blobs, missed vessels -> proposed edits, one view per place
  08 diameters    measured and fitted, one per segment
  09 centerlines  through-vessels, smoothing in the model frame
  10 checks       bends, small loops, opening room, Euler number
  11 spread       openings moved apart where their patches would meet
  12 model        model/<name>.mvcad (+ --coarse SIZE: engine mesh as stage 13_body)
Options of the steps are passed through (see python -m pipeline.steps.sNN_name --help).
"""
from __future__ import annotations

import argparse
import importlib
import sys
import time
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = 'pipeline'

from pipeline.common import Case  # noqa: E402

STEPS = ['s01_volume', 's02_skeleton', 's03_graph', 's04_geometry', 's05_labels', 's06_flow', 's07_audit',
         's08_diameters', 's09_centerlines', 's10_checks', 's11_spread', 's12_model']


def module(name):
    return importlib.import_module(f'pipeline.steps.{name}')


def pick(key):
    key = str(key)
    for s in STEPS:
        if s[1:3] == key.zfill(2)[:2] or s[4:] == key or s == key:
            return STEPS.index(s)
    raise SystemExit(f'unknown step {key}; steps: {", ".join(STEPS)}')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, conflict_handler='resolve')
    ap.add_argument('case')
    ap.add_argument('--list', action='store_true', help='list the steps and the stages of the case')
    ap.add_argument('--step', help='run one step (number or name)')
    ap.add_argument('--from', dest='frm', help='first step (default 01, or 02 when no --stack is given)')
    ap.add_argument('--to', help='last step (default 12)')
    ap.add_argument('--audit-rounds', type=int, default=0, help='repeat 03-07 accepting the audit edits, at most N times')
    for s in STEPS:
        m = module(s)
        m.add_args(ap) if s != 's01_volume' else None
    g = ap.add_argument_group('01_volume')
    module('s01_volume').add_args(g)
    for a in g._group_actions:
        if a.dest == 'stack':
            a.required = False
    args = ap.parse_args(argv)
    case = Case(args.case)
    if args.list:
        from pipeline.common import mc
        st = {s['id']: s for s in mc.read_stages(case.dir)}
        for s in STEPS:
            m = module(s)
            e = st.get(m.ID, {})
            print(f'{s[1:3]}  {m.ID:16s} {e.get("status", "-"):8s} {m.TITLE}')
        return
    if args.step:
        i0 = i1 = pick(args.step)
    else:
        i0 = pick(args.frm) if args.frm else (0 if args.stack else 1)
        i1 = pick(args.to) if args.to else len(STEPS) - 1
    if i0 == 0 and not args.stack:
        raise SystemExit('step 01 needs --stack PATH')
    t0 = time.time()
    audit_i = STEPS.index('s07_audit')
    if args.audit_rounds and not (i0 <= audit_i <= i1):
        raise SystemExit('--audit-rounds needs a range that includes 07')
    rounds = 0
    i = i0
    while i <= i1:
        s = STEPS[i]
        print(f'=== {s} ===', flush=True)
        if s == 's07_audit' and args.audit_rounds:
            args.accept = rounds < args.audit_rounds
        rep = module(s).run(case, args)
        if s == 's07_audit' and args.audit_rounds:
            n = len(rep['proposed']) if rep else 0
            print(f'audit round {rounds + 1}: {n} edits proposed', flush=True)
            if n and rounds < args.audit_rounds:
                rounds += 1
                i = STEPS.index('s03_graph')
                continue
        i += 1
    print('done in %.0f s' % (time.time() - t0))


if __name__ == '__main__':
    main()
