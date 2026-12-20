"""End-to-end test of the pipeline on the synthetic stack: generate, make the case, run every step, evaluate.

    python examples/synthetic/run_synthetic.py [CASE_DIR] [--no-mesh]

CASE_DIR defaults to cases/synthetic in the kit. The source stack and truth go to CASE_DIR/../synthetic_src.
Then look at it:  node mvcad.mjs serve CASE_DIR
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import make_synthetic  # noqa: E402
import evaluate  # noqa: E402
from pipeline import run as prun  # noqa: E402
from pipeline.common import mc  # noqa: E402


def main(argv):
    args = [a for a in argv if not a.startswith('--')]
    case = Path(args[0]) if args else ROOT / 'cases' / 'synthetic'
    src = case.parent / (case.name + '_src')
    if case.exists():
        shutil.rmtree(case)
    make_synthetic.main(src)
    f = json.loads((src / 'case_frame.json').read_text(encoding='utf-8'))
    mc.init_case(case, name='Synth1', description='Synthetic soft-mask network with planted crossings, a blob and artifacts',
                 domain=f['domain'], frame=f['frame'], mesh_size_um=f['mesh_size_um'], dx_um=f['dx_um'])
    (case / 'edits').mkdir(exist_ok=True)
    shutil.copy(src / 'labels.json', case / 'edits' / 'labels.json')
    opts = [str(case), '--stack', str(src / 'stack'), '--mode', 'mask', '--audit-rounds', '3']
    if '--no-mesh' not in argv:
        opts += ['--coarse', '1.1']
    prun.main(opts)
    out = evaluate.main(case, src / 'truth.json')
    bad = [p['name'] for p in out['planted'] if not p['ok']]
    print('planted problems handled:', len(out['planted']) - len(bad), 'of', len(out['planted']), ('; NOT: ' + ', '.join(bad)) if bad else '')
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
