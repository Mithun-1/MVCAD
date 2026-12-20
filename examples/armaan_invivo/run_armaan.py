"""Armaan's in vivo network (InVivo1): make the case and run the whole pipeline on the TIFF folder.

    python examples/armaan_invivo/run_armaan.py "PATH/TO/Image Files 2_New" [--case DIR] [options]
    python examples/armaan_invivo/run_armaan.py --import-only [--case DIR]

The folder holds the 36 segmented slices Z1407_ch02 ... Z1442_ch02 (8-bit, 400 x 500 px). Quote the path: it has
spaces. The case goes to cases/InVivo1 in the kit unless --case is given. What it does:

  1. makes the case from case.json here (frame, 420 x 70 x 520 um box, mesh 0.385 um, grid 0.4 um);
  2. copies the review edits of the delivered build (edits/20..24, volume frame) and the A/V calls (labels.json),
     unless --no-edits;
  3. imports the delivered InVivo1.mvcad as the stage "99_delivered", so the viewer can compare it with the rebuild;
  4. runs steps 01-12 with --audit-rounds (default 2): new audit edits are written as edits/25_audit_r1.json etc.;
  5. with --coarse SIZE (default 1.1) builds a coarse mesh for the viewer (needs the engine: node mvcad.mjs).

Then open it:  node mvcad.mjs serve cases/InVivo1   (or the --case folder).
An existing case is kept (its edits and comments too) unless --fresh.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from pipeline import mvcadio  # noqa: E402
from pipeline import run as prun  # noqa: E402
from pipeline.common import mc  # noqa: E402

DELIVERED = HERE / 'InVivo1.mvcad'


def make_case(case: Path, fresh: bool, edits: bool):
    if fresh and case.exists():
        shutil.rmtree(case)
    t = json.loads((HERE / 'case.json').read_text(encoding='utf-8'))
    mc.init_case(case, name=t['name'], description=t['description'], domain=t['domain'], frame=t['frame'],
                 mesh_size_um=t['mesh']['size_um'], dx_um=t['grid']['dx_um'], Lstar_um=t.get('Lstar_um'))
    mc.update_case(case, source=t['source'])
    ed = case / 'edits'
    ed.mkdir(exist_ok=True)
    if edits:
        for p in sorted((HERE / 'edits').glob('*.json')):
            if not (ed / p.name).exists():      # never overwrite edits made in the case since
                shutil.copy(p, ed / p.name)


def import_final(case: Path, path: Path, stage_id='99_delivered'):
    """A finished .mvcad as a centerline stage (one diameter per segment, labels from the vessel names)."""
    data, info = mvcadio.to_stage(path)
    mc.set_stage(case, stage_id, title=f'Delivered model, for comparison ({path.name})', status='running', role='comparison')  # id 99 keeps it after the pipeline stages
    mc.write_stage_file(case, stage_id, data, title=f'Delivered model, for comparison ({path.name})', status='done',
                        notes='The model as delivered (17 Dec 2026), for comparison with this rebuild.',
                        stats={k: v for k, v in info.items() if k != 'name'})
    print(f'imported {path.name} as stage {stage_id}: {info["segments"]} segments, {info["openings"]} openings')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('tiffs', nargs='?', help='folder with the 36 slice TIFFs (Z1407_ch02.tif ... Z1442_ch02.tif, or any *.tif in name order)')
    ap.add_argument('--case', default=str(ROOT / 'cases' / 'InVivo1'), help='case folder (default cases/InVivo1)')
    ap.add_argument('--glob', default='Z14*_ch02*.tif*', help='file pattern in the folder')
    ap.add_argument('--no-edits', action='store_true', help='start without the delivered review edits')
    ap.add_argument('--fresh', action='store_true', help='delete the case folder first')
    ap.add_argument('--audit-rounds', type=int, default=2)
    ap.add_argument('--coarse', type=float, default=1.1, help='coarse mesh size for the viewer, 0 = none')
    ap.add_argument('--import-final', default=str(DELIVERED), help='finished .mvcad to show as stage 99_delivered')
    ap.add_argument('--import-only', action='store_true', help='only make the case and import the .mvcad')
    a = ap.parse_args(argv)
    case = Path(a.case).resolve()
    make_case(case, a.fresh, not a.no_edits)
    if a.import_final and Path(a.import_final).exists():
        if Path(a.import_final).is_file():
            import_final(case, Path(a.import_final))
        else:
            print(f'no delivered model at {a.import_final}: skipping stage 99_delivered (pass --import-final PATH)')
    if a.import_only:
        return 0
    if not a.tiffs:
        ap.error('give the TIFF folder (or --import-only)')
    src = Path(a.tiffs)
    files = sorted(src.glob(a.glob)) if src.is_dir() else []
    if not files and src.is_dir() and a.glob == ap.get_default('glob'):
        # Copies of the stack carry other names (e.g. "Article 3D Model Replication Processed-20000.tif"); same slices, same order.
        files = sorted(src.glob('*.tif')) or sorted(src.glob('*.tiff'))
        if files:
            a.glob = files[0].suffix and ('*' + files[0].suffix)
            print(f'no Z14*_ch02 files; using the {len(files)} {a.glob} files in name order')
    if src.is_dir() and len(files) != 36:
        print(f'warning: {len(files)} files match {a.glob} in {src} (36 expected)')
    if src.is_dir() and not files:
        raise SystemExit(f'no {a.glob} in {src}')
    opts = [str(case), '--stack', str(src), '--glob', a.glob, '--mode', 'mask', '--audit-rounds', str(a.audit_rounds)]
    if a.coarse:
        opts += ['--coarse', str(a.coarse)]
    prun.main(opts)
    print(f'\ndone. Look at it:  node mvcad.mjs serve "{case}"')
    return 0


if __name__ == '__main__':
    sys.exit(main())
