"""Read / write .mvcad projects from the pipeline (MVCAD3 compact format, via mvcad_file.py), and engine calls."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

from .common import ROOT, mc


def mvcad_file():
    """the mvcad_file module, wherever this kit keeps it (tools/ or scripts/)"""
    for p in (ROOT / 'tools' / 'mvcad_file.py', ROOT / 'scripts' / 'mvcad_file.py', ROOT / 'lib' / 'mvcad_file.py'):
        if p.exists():
            spec = importlib.util.spec_from_file_location('mvcad_file', p)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            return m
    raise FileNotFoundError('mvcad_file.py not found in tools/ or scripts/ of the kit')


def to_stage(path, labels=True):
    """.mvcad -> centerline stage data: one segment per stretch between shared points, one diameter each."""
    mv = mvcad_file()
    d = mv.read(str(path))
    xyz = d['xyz']
    node = d['node']
    cs = d['curve_start']
    pt = node['point']
    uses = np.zeros(len(xyz), int)
    for c in range(len(cs) - 1):
        for p in set(pt[cs[c]:cs[c + 1]].tolist()):
            uses[p] += 1
    pl, dia, ends, lab = [], [], [], []
    for c in range(len(cs) - 1):
        a, b = cs[c], cs[c + 1]
        idx = list(range(a, b))
        cut = [0] + [k for k in range(1, len(idx) - 1) if uses[pt[idx[k]]] > 1] + [len(idx) - 1]
        for u, v in zip(cut[:-1], cut[1:]):
            nodes = idx[u:v + 1]
            pl.append(xyz[pt[nodes]])
            dd = np.asarray(node['diameter'])[nodes[1:]]
            dia.append(float(np.nanmedian(dd)) if np.isfinite(dd).any() else None)
            ends.append((int(pt[nodes[0]]), int(pt[nodes[-1]])))
            vs = [node['vessel'][k] for k in nodes[1:] if node['vessel'][k]]
            v = max(set(vs), key=vs.count) if vs else None
            lab.append(None if not v else ('C' if v[0] == 'C' else v[0]))
    ops = []
    names = d['point_name']
    for i, n in enumerate(names):
        if n.startswith('Opening '):
            ops.append({'p_xyz': xyz[i].tolist(), 'n': int(n.split()[1])})
    doc = d['document']
    box = [0.0, 0.0, 0.0]
    try:
        bb = {p['id']: p['offset'] for p in doc['planes']}
        box = [float(bb[i]) for i in doc['boundingBox']['planeIds']]
    except (KeyError, TypeError):
        pass
    from .stageio import face_of
    dom = {'min': [0, 0, 0], 'max': box}
    data = mc.centerlines_from_polylines(pl, diameters=dia, ends=ends, labels=lab if labels else None,
                                         openings=[{'xyz': o['p_xyz'], 'n': o['n'], 'face': face_of(o['p_xyz'], dom)} for o in ops])
    return data, dict(name=doc.get('name'), curves=len(cs) - 1, points=len(xyz), segments=len(pl), openings=len(ops))


def engine_command():
    """argv prefix that builds a network: $MVCAD_ENGINE (split like a shell line), else
    [node, <kit>/mvcad.mjs, network], else [node, <kit>/scripts/network.mjs]"""
    if os.environ.get('MVCAD_ENGINE'):
        import shlex
        return shlex.split(os.environ['MVCAD_ENGINE'], posix=os.name != 'nt')
    node = os.environ.get('MVCAD_NODE') or shutil.which('node') or 'node'
    if (ROOT / 'mvcad.mjs').exists():
        return [node, str(ROOT / 'mvcad.mjs'), 'network']
    if (ROOT / 'scripts' / 'network.mjs').exists():
        return [node, str(ROOT / 'scripts' / 'network.mjs')]
    raise FileNotFoundError('no mvcad.mjs or scripts/network.mjs in the kit')


def build_mesh(project, out_prefix, size=1.1, extra=('--dat',), cmd=None, log=print):
    """engine build; returns the JSON summary (last line of the output)"""
    import json
    argv = (cmd or engine_command()) + ['build', str(project), str(out_prefix), '--size', str(size), *extra]
    log('engine:', ' '.join(f'"{a}"' if ' ' in a else a for a in argv))
    r = subprocess.run(argv, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError('engine build failed: ' + (r.stderr or r.stdout)[-2000:])
    last = [l for l in r.stdout.strip().splitlines() if l.startswith('{')]
    return json.loads(last[-1]) if last else {}, r.stdout


def read_dat(path):
    """Tecplot FEPOINT triangle file of the engine -> (vertices, faces)"""
    with open(path, encoding='utf-8') as f:
        f.readline()
        f.readline()
        z = f.readline()
        f.readline()
        n = int(z.split('N=')[1].split(',')[0])
        e = int(z.split('E=')[1].split(',')[0])
        V = np.loadtxt(f, max_rows=n, usecols=(0, 1, 2))
        F = np.loadtxt(f, max_rows=e, dtype=np.int64) - 1
    return V.reshape(-1, 3), F.reshape(-1, 3)
