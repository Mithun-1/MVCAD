"""Test single places of a large network at the final mesh size, without meshing all of it.

    python tools/spots.py PROJECT.mvcad --at X Y Z [--at X Y Z ...] [--size 0.4] [--half 20] [--json OUT]

Cuts a box of 2 x HALF um around each place out of the project, with every vessel that comes near it unchanged, meshes it and
prints the places where the wall is poor (model frame), as `network build --spots` does for the whole model. Poor spots within 3 um
of the sides of the box come from the cut and are left out. A place without spots is clean.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / 'tools'))
import mvcad_file  # noqa: E402

NEAR = 40.             # um round the box: vessels, junctions and roundings that can still matter inside it
SPOT = re.compile(r'spot (.+?) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+) worst ([\d.]+) count (\d+)')


def cutout(doc, lo, size):
    """the project doc as seen in the box [lo, lo + size], moved to the origin"""
    X, start, node = doc['xyz'], doc['curve_start'], doc['node']
    p = X[node['point']]
    near = ((p > lo - NEAR) & (p < lo + size + NEAR)).all(1)
    keep = [c for c in range(len(start) - 1) if near[start[c]:start[c + 1]].any()]
    at = np.concatenate([np.arange(start[c], start[c + 1]) for c in keep]) if keep else np.zeros(0, int)
    used, point = np.unique(node['point'][at], return_inverse=True)
    d = copy.deepcopy(doc['document'])
    d['curves'] = [doc['document']['curves'][c] for c in keep]
    sides = d['boundingBox']['planeIds']
    for q in d['planes']:
        if q['id'] in sides:
            q['offset'] = float(size[sides.index(q['id'])])
    d['pointSets'] = [dict(s, count=len(used)) for s in d['pointSets'][:1]]
    return dict(document=d, point_id=['p%d' % i for i in range(len(used))], point_name=['P%d' % i for i in range(len(used))], xyz=X[used] - lo,
                node={k: point if k == 'point' else [v[i] for i in at] if isinstance(v, list) else np.asarray(v)[at] for k, v in node.items()})


def look(doc, place, half, size, folder, box):
    lo = np.maximum(np.floor(np.array(place, float) - half), 0)
    width = np.minimum(lo + 2 * half, box) - lo
    path = Path(folder) / ('at_%d_%d_%d.mvcad' % tuple(np.round(place)))
    mvcad_file.write(str(path), cutout(doc, lo, width))
    run = subprocess.run(['node', str(KIT / 'mvcad.mjs'), 'network', 'build', str(path), str(path.with_suffix('')), '--size', str(size), '--spots', '--threads', '1'],
                         capture_output=True, text=True)
    text = run.stdout + run.stderr
    spots = []
    for kind, x, y, z, worst, n in SPOT.findall(text):
        q = np.array([x, y, z], float)
        if ((q > 3) & (q < width - 3)).all():
            spots.append(dict(kind=kind, at=(q + lo).round(1).tolist(), worst=float(worst), count=int(n)))
    return dict(place=[float(v) for v in place], meshed='surface:' in text, spots=spots, log=text.strip().splitlines()[-1:])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('project')
    ap.add_argument('--at', nargs=3, type=float, action='append', required=True, metavar=('X', 'Y', 'Z'))
    ap.add_argument('--size', type=float, default=.4)
    ap.add_argument('--half', type=float, default=20.)
    ap.add_argument('--threads', type=int, default=4)
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    doc = mvcad_file.read(a.project)
    sides = doc['document']['boundingBox']['planeIds']
    off = {q['id']: q['offset'] for q in doc['document']['planes']}
    box = np.array([off[k] for k in sides], float)
    with tempfile.TemporaryDirectory() as t, ThreadPoolExecutor(a.threads) as ex:
        out = list(ex.map(lambda p: look(doc, p, a.half, a.size, t, box), a.at))
    for r in out:
        state = 'clean' if r['meshed'] and not r['spots'] else 'NOT MESHED: %s' % ' '.join(r['log']) if not r['meshed'] else '%d poor' % sum(s['count'] for s in r['spots'])
        print('%7.1f %7.1f %7.1f  %s' % (*r['place'], state))
        for s in sorted(r['spots'], key=lambda s: -s['count'])[:6]:
            print('        %-14s at %.1f %.1f %.1f worst %.3f count %d' % (s['kind'], *s['at'], s['worst'], s['count']))
    if a.json:
        Path(a.json).write_text(json.dumps(out), encoding='utf-8')


if __name__ == '__main__':
    main()
