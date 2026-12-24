"""Compare the diameters of a finished network with the raw images.

    python tools/diameters.py CASE --stack TIFFS [--stage 12_model] [--step 4] [--threads 4]

At stations along every segment the raw slices are cut square to the vessel. The lumen is the spot around the axis that is
brighter than halfway between the vessel and its surroundings there. The microscope smears every vessel along the depth of the
stack; how much is read from the capillaries that run within a slice, and taken off (pipeline/lumen.py). Prints one line per
kind and size of vessel: diving (steeper than 45 degrees to the top), level (within the slices) and depth (along the stack, where
nothing is smeared), and writes work/review/diameters.json with the segments that are off the most first.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import lumen                            # noqa: E402
from pipeline.common import Case                      # noqa: E402

SIZES = (0, 4, 5, 7, 9, 12, 16, 25, 100)


def compare(raw, to_vol, segs, step=4., threads=4):
    """segs: list of (P in the model frame, d) -> (one dict per segment that could be read, blur in um)"""
    def one(q):
        P, d = segs[q]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        if s[-1] < 10:
            return None
        u = np.arange(0, s[-1], 1.)
        X = to_vol(np.c_[tuple(np.interp(u, s, P[:, k]) for k in range(3))])
        skip = min(.3 * s[-1], .8 * d + 3)                     # the ends lie in a junction
        k = np.arange(skip, s[-1] - skip, step).astype(int)
        c = lumen.cuts(raw, X, k, d)
        return (q, c) if len(c) >= max(2, .3 * len(k)) else None
    with ThreadPoolExecutor(threads) as ex:
        got = [r for r in ex.map(one, range(len(segs))) if r]
    blur = lumen.blur([c for _, c in got])
    rows = []
    for q, c in got:
        P, d = segs[q]
        t = np.abs(P[-1] - P[0]) / max(np.linalg.norm(P[-1] - P[0]), 1e-6)
        wide, deep = np.median(lumen.widths(c), 0)
        rows.append(dict(seg=q, at=np.round(P[len(P) // 2], 1).tolist(), L=round(float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum()), 1),
                         kind='depth' if np.median(np.abs(c[:, 6])) < .5 else 'diving' if t[2] > .7 else 'level', model=round(float(d), 2),
                         image=round(float(np.median(lumen.diameters(c, blur))), 2), smeared=round(float(np.median(2 * np.sqrt(c[:, 0] / np.pi))), 2),
                         sideways=round(float(wide), 1), deep=round(float(deep), 1), bright=round(float(np.median(c[:, 7]))), cuts=len(c)))
    return rows, blur


def table(rows):
    out = []
    for kind in ('diving', 'level', 'depth'):
        for lo, hi in zip(SIZES, SIZES[1:]):
            x = [r for r in rows if r['kind'] == kind and lo <= r['image'] < hi]
            if len(x) > 2:
                m = {k: round(float(np.median([r[k] for r in x])), 1) for k in ('model', 'image', 'smeared', 'sideways', 'deep', 'bright')}
                out.append(dict(kind=kind, um=[lo, hi], segments=len(x), mm=round(sum(r['L'] for r in x) / 1000, 2), **m,
                                ratio=np.percentile([r['model'] / r['image'] for r in x], [5, 25, 50, 75, 95]).round(2).tolist()))
    return out


def raw_stack(folder):
    import tifffile
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in ('.tif', '.tiff'))
    first = tifffile.imread(files[0])
    V = np.empty((len(files), *first.shape), first.dtype)

    def read(k):
        V[k] = tifffile.imread(files[k])
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(read, range(len(files))))
    return V


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('case')
    ap.add_argument('--stack', required=True, help='folder with the TIFF slices that step 01 read (1 um pixels and slices)')
    ap.add_argument('--stage', help='stage file to compare (default: the last one with diameters)')
    ap.add_argument('--step', type=float, default=4., help='um between two cuts (default 4)')
    ap.add_argument('--every', type=int, default=1, help='read only every Nth segment of a large network')
    ap.add_argument('--threads', type=int, default=4)
    a = ap.parse_args(argv)
    case = Case(a.case)
    name = a.stage or next(s for s in ('12_model', '09_centerlines', '04_geometry') if (case.dir / 'stages' / f'{s}.json').exists())
    st = json.loads((case.dir / 'stages' / f'{name}.json').read_text(encoding='utf-8'))
    pts = np.array(st['points'], float).reshape(-1, 3)
    segs = [(pts[s['p']], s['d']) for s in st['segments'] if s.get('d') and len(s['p']) > 1][::a.every]
    rows, blur = compare(raw_stack(a.stack), case.frame().to_vol, segs, a.step, a.threads)
    t = table(rows)
    print('%s: %d of %d segments read, smear along the depth %.1f um' % (name, len(rows), len(segs), blur))
    print('kind      um      n     mm | model image smeared | sideways deep | bright | model / image pct 5/25/50/75/95')
    for r in t:
        print('%-6s %3d-%-3d %5d %6.1f | %5.1f %5.1f %5.1f | %5.1f %5.1f | %6d | %s' % (
            r['kind'], *r['um'], r['segments'], r['mm'], r['model'], r['image'], r['smeared'], r['sideways'], r['deep'], r['bright'], r['ratio']))
    out = case.dir / 'work' / 'review' / 'diameters.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda r: -abs(np.log(r['model'] / r['image'])) * r['image'])
    out.write_text(json.dumps(dict(stage=name, smear=blur, table=t, segments=rows)), encoding='utf-8')


if __name__ == '__main__':
    main()
