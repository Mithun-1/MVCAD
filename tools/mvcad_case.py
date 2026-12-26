"""Read and write MVCAD case folders: the files the viewer shows and the agent works from.

Any agent (or person) can use this module from Python, or from the shell:

    python tools/mvcad_case.py init cases/MyNet --name MyNet
    python tools/mvcad_case.py flags cases/MyNet               # the human's open flags, as JSON
    python tools/mvcad_case.py reply cases/MyNet f_2026... "split it in edits/25_fix.json"
    python tools/mvcad_case.py stage cases/MyNet 03_graph --status running

    import mvcad_case as mc
    mc.init_case('cases/MyNet', name='MyNet', domain=([0, 0, 0], [420, 70, 520]))
    with mc.stage('cases/MyNet', '02_skeleton', 'Centerline extraction') as st:
        st.centerlines(mc.centerlines_from_polylines([P0, P1], diameters=[5.2, 4.0]))
        st.stats(segments=2)
    mc.write_mask_reference('cases/MyNet', mask, voxel_to_model=M, max_triangles=300_000)
    for c in mc.open_flags('cases/MyNet'): ...
    mc.reply('cases/MyNet', c['id'], 'fixed in edits/25_fix.json')

The file layout is the case contract of the MVCAD agent kit (AGENTS.md):

    case.json, reference/references.json, reference/stack/stack.json, stages/stages.json, stages/<id>.json,
    views/<id>.json, review/flags.json, model/<name>.mvcad

Lengths are in um, in the model frame. Only numpy is required. Marching cubes needs scikit-image; resampling and
smoothing use scipy when it is there. JSON files are written atomically (temporary file + rename) and fields this
module does not know are kept.
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
import os
import random
import string
import struct
import sys
import time
import zlib
from pathlib import Path

import numpy as np

SCHEMA = 1
KINDS = ('centerlines', 'points', 'mesh', 'image')
STATUSES = ('pending', 'running', 'done', 'failed')
FLAG_STATUSES = ('open', 'addressed', 'wontfix', 'resolved')
# 'addressed' is the viewer's "Needs you": the agent answered and waits for the human. 'needs_you' is accepted for it.
_STATUS_ALIASES = {'needs_you': 'addressed', 'needs-you': 'addressed'}


def _status(s):
    return _STATUS_ALIASES.get(s, s)


# ----------------------------------------------------------------------------------------------- basics
def now() -> str:
    """UTC time as ISO 8601 with a Z, the form every case file uses."""
    return _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _jsonable(x):
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, np.ndarray):
        return _jsonable(x.tolist())
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.floating):
        x = float(x)
    if isinstance(x, float) and not np.isfinite(x):
        return None
    if isinstance(x, os.PathLike):
        return os.fspath(x)
    return x


def write_json(path, data, indent=1) -> Path:
    """Write JSON atomically: a reader never sees half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{random.randrange(1 << 30)}.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(_jsonable(data), f, indent=indent, ensure_ascii=False, allow_nan=False)
        f.write('\n')
    for attempt in range(20):  # Windows refuses to replace a file another process has open for a moment
        try:
            os.replace(tmp, path)
            return path
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    os.replace(tmp, path)
    return path


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    for attempt in range(5):
        try:
            with open(path, encoding='utf-8') as f:
                return json.load(f)
        except json.JSONDecodeError:  # caught mid-write by a non-atomic writer: try again
            if attempt == 4:
                raise
            time.sleep(0.05)


def _compact_floats(points, decimals=4):
    """Flat list of floats rounded to `decimals`, so stage files stay small."""
    a = np.round(np.asarray(points, float).ravel(), decimals)
    return [float(v) for v in a]


# ----------------------------------------------------------------------------------------------- case.json
def init_case(case, name=None, description='', domain=None, frame=None, mesh_size_um=None, Lstar_um=None,
              dx_um=None, model=None) -> dict:
    """Make the case folder skeleton and case.json. An existing case.json is kept; given fields are merged in.

    domain: (min, max) or {'min': [...], 'max': [...]}, um in the model frame.
    frame: {'note': str, 'image_to_model': 3x4 matrix applied to [col, row, slice, 1]}.
    """
    case = Path(case)
    for sub in ('reference/stack', 'stages', 'views', 'review', 'model/full'):
        (case / sub).mkdir(parents=True, exist_ok=True)
    data = read_case(case) if (case / 'case.json').exists() else {
        'schema': SCHEMA, 'name': name or case.name, 'description': description, 'units': 'um',
        'domain': None, 'Lstar_um': None, 'grid': None, 'mesh': {'size_um': 0.385}, 'frame': None, 'model': None}
    upd = {}
    if name is not None:
        upd['name'] = name
    if description:
        upd['description'] = description
    if domain is not None:
        lo, hi = (domain['min'], domain['max']) if isinstance(domain, dict) else domain
        upd['domain'] = {'min': [float(v) for v in lo], 'max': [float(v) for v in hi]}
    if frame is not None:
        upd['frame'] = frame
    if mesh_size_um is not None:
        upd['mesh'] = {**(data.get('mesh') or {}), 'size_um': float(mesh_size_um)}
    if Lstar_um is not None:
        upd['Lstar_um'] = float(Lstar_um)
    if dx_um is not None and (upd.get('domain') or data.get('domain')):
        d = upd.get('domain') or data['domain']
        n = [int(round((b - a) / dx_um)) for a, b in zip(d['min'], d['max'])]
        upd['grid'] = {'dx_um': float(dx_um), 'N': [n[0], n[1] + 1, n[2]]}   # the solver's NY counts nodes
    if model is not None:
        upd['model'] = model
    data.update(upd)
    write_json(case / 'case.json', data)
    if not (case / 'stages' / 'stages.json').exists():
        write_json(case / 'stages' / 'stages.json', {'stages': []})
    if not (case / 'reference' / 'references.json').exists():
        write_json(case / 'reference' / 'references.json', {'items': []})
    if not _flags_path(case).exists():
        write_json(_flags_path(case), _load_flags(case))
    return data


def read_case(case) -> dict:
    data = read_json(Path(case) / 'case.json')
    if data is None:
        raise FileNotFoundError(f'{Path(case) / "case.json"} not found: run `node mvcad.mjs init` or mvcad_case.init_case')
    return data


def update_case(case, **fields) -> dict:
    """Merge top-level fields into case.json (unknown fields are kept)."""
    data = read_case(case)
    data.update(fields)
    write_json(Path(case) / 'case.json', data)
    return data


def image_to_model(case_or_data) -> np.ndarray:
    """3x4 matrix taking [col, row, slice, 1] (pixels) to model um, from case.json frame.image_to_model."""
    data = case_or_data if isinstance(case_or_data, dict) else read_case(case_or_data)
    fr = (data.get('frame') or {}).get('image_to_model')
    if fr is None:
        raise ValueError('case.json has no frame.image_to_model')
    A = np.asarray(fr, float)
    if A.shape != (3, 4):
        raise ValueError('frame.image_to_model must be 3x4')
    return A


def apply_affine(A, pts) -> np.ndarray:
    """Apply a 3x4 affine to points (n x 3)."""
    p = np.asarray(pts, float).reshape(-1, 3)
    return p @ np.asarray(A, float)[:, :3].T + np.asarray(A, float)[:, 3]


def check_grid(data) -> list[str]:
    """Problems with domain / grid in case.json (empty list = fine). The box sides must be whole multiples of dx."""
    out = []
    d, g = data.get('domain'), data.get('grid')
    if not d:
        return ['no domain']
    L = np.subtract(d['max'], d['min'])
    if (L <= 0).any():
        out.append('domain max must be above min')
    if g and g.get('dx_um'):
        n = L / g['dx_um']
        if not np.allclose(n, np.round(n), atol=1e-6):
            out.append('box sides are not whole multiples of dx: %s' % np.round(n, 3).tolist())
    return out


# ----------------------------------------------------------------------------------------------- stages
def _stages_path(case):
    return Path(case) / 'stages' / 'stages.json'


def read_stages(case) -> list[dict]:
    return (read_json(_stages_path(case), {'stages': []}) or {}).get('stages', [])


def set_stage(case, id, title=None, kind=None, status=None, file=None, notes=None, stats=None, order=None,
              **extra) -> dict:
    """Insert or update one entry in stages/stages.json. Entries keep their place; new ones are appended
    in id order (ids start with a step number, NN_name). Fields not given stay as they are. file=False makes a
    checklist-only stage with no data file."""
    if status is not None and status not in STATUSES:
        raise ValueError(f'status must be one of {STATUSES}')
    if kind is not None and kind not in KINDS:
        raise ValueError(f'kind must be one of {KINDS}')
    p = _stages_path(case)
    data = read_json(p, {'stages': []}) or {'stages': []}
    st = data.setdefault('stages', [])
    entry = next((s for s in st if s.get('id') == id), None)
    if entry is None:
        entry = {'id': id, 'title': title or id, 'kind': kind or 'centerlines', 'status': status or 'pending'}
        if file is not False:
            entry['file'] = file or f'{id}.json'
        st.append(entry)
        if order != 'append':
            st.sort(key=lambda s: s.get('id', ''))
    if file is False:
        entry.pop('file', None)
    for k, v in (('title', title), ('kind', kind), ('status', status), ('file', file or None), ('notes', notes)):
        if v is not None:
            entry[k] = v
    if stats is not None:
        entry['stats'] = {**entry.get('stats', {}), **_jsonable(stats)}
    entry.update(_jsonable(extra))
    entry['updated'] = now()
    write_json(p, data)
    return entry


def remove_stage(case, id, delete_file=True):
    p = _stages_path(case)
    data = read_json(p, {'stages': []})
    keep, drop = [], []
    for s in data.get('stages', []):
        (drop if s.get('id') == id else keep).append(s)
    data['stages'] = keep
    write_json(p, data)
    if delete_file:
        for s in drop:
            f = Path(case) / 'stages' / s.get('file', '')
            if f.is_file():
                f.unlink()


def write_stage_file(case, id, data, title=None, kind='centerlines', status='done', notes=None, stats=None,
                     filename=None) -> Path:
    """Write stages/<id>.json (or a given file name) and mark the stage."""
    filename = filename or f'{id}.json'
    path = Path(case) / 'stages' / filename
    write_json(path, data, indent=None)
    set_stage(case, id, title=title, kind=kind, status=status, file=filename, notes=notes, stats=stats)
    return path


class _Stage:
    def __init__(self, case, id, title, kind, keep=True):
        self.case, self.id, self.title, self.kind, self.keep = case, id, title, kind, keep
        self._stats, self._notes, self._written = {}, None, False

    def _skip(self, **stats):
        """A checklist-only stage: keep the numbers, write no data file (and drop one from an earlier run)."""
        self._stats.update(stats)
        for ext in ('json', 'stl'):
            old = Path(self.case) / 'stages' / f'{self.id}.{ext}'
            if old.is_file():
                old.unlink()
        set_stage(self.case, self.id, file=False, status='running', stats=self._stats)
        return True

    def stats(self, **kv):
        self._stats.update(kv)

    def notes(self, text):
        self._notes = text

    def centerlines(self, data: dict, **stats):
        if not self.keep and self._skip(**stats):
            return
        self._stats.update(stats)
        write_stage_file(self.case, self.id, data, title=self.title, kind='centerlines', status='running',
                         stats=self._stats)
        self._written = True

    def mesh(self, vertices, faces, **stats):
        if not self.keep and self._skip(**{'triangles': int(len(faces)), **stats}):
            return
        fn = f'{self.id}.stl'
        write_stl(Path(self.case) / 'stages' / fn, vertices, faces)
        self._stats.update(stats, triangles=int(len(faces)))
        set_stage(self.case, self.id, title=self.title, kind='mesh', file=fn, status='running', stats=self._stats)
        self.kind, self._written = 'mesh', True

    def points(self, xyz, labels=None, **stats):
        if not self.keep and self._skip(**stats):
            return
        d = {'schema': SCHEMA, 'points': _compact_floats(xyz)}
        if labels is not None:
            d['labels'] = list(labels)
        self._stats.update(stats)
        write_stage_file(self.case, self.id, d, title=self.title, kind='points', status='running', stats=self._stats)
        self.kind, self._written = 'points', True


@contextlib.contextmanager
def stage(case, id, title=None, kind='centerlines', keep=True):
    """`with stage(case, id, title) as st:` marks the stage running, then done, or failed (with the error in notes).
    keep=False: an intermediate step that shows in the viewer's checklist but stores no data file."""
    set_stage(case, id, title=title, kind=kind, status='running', notes='', file=None if keep else False)
    st = _Stage(case, id, title, kind, keep)
    t0 = time.time()
    try:
        yield st
    except BaseException as e:
        set_stage(case, id, status='failed', notes=f'{type(e).__name__}: {e}', stats={**st._stats})
        raise
    st._stats['seconds'] = round(time.time() - t0, 1)
    set_stage(case, id, status='done', notes=st._notes, stats=st._stats)


# ----------------------------------------------------------------------------------------------- centerlines
def centerlines_from_polylines(polylines, diameters=None, labels=None, flags=None, ids=None, per_point=None,
                               ends=None, tol=1e-6, openings=None, extra=None) -> dict:
    """Centerline stage data from polylines (each n x 3, um, model frame).

    Ends that coincide (within tol), or that carry the same key in `ends` (list of (key_a, key_b)), share one point;
    a point shared by 3 or more segment ends is listed as a junction. diameters: one number per segment;
    per_point: list of per-point diameter arrays (written as "dp"). openings: list of dicts
    {'xyz' or 'p', 'face', 'n'}; 'xyz' is matched to the nearest segment end.
    """
    pts, segs, keyidx = [], [], {}
    count = {}

    def end_index(p, key):
        if key is None:
            key = tuple(np.round(np.asarray(p, float) / max(tol, 1e-12)).astype(np.int64).tolist())
        if key not in keyidx:
            keyidx[key] = len(pts)
            pts.append(np.asarray(p, float))
        i = keyidx[key]
        count[i] = count.get(i, 0) + 1
        return i

    for k, P in enumerate(polylines):
        P = np.asarray(P, float).reshape(-1, 3)
        if len(P) < 2:
            continue
        ka, kb = ends[k] if ends is not None else (None, None)
        ia = end_index(P[0], ka)
        mid = list(range(len(pts), len(pts) + len(P) - 2))
        pts.extend(P[1:-1])
        ib = end_index(P[-1], kb)
        s = {'id': int(ids[k]) if ids is not None else k, 'p': [ia] + mid + [ib]}
        if diameters is not None and diameters[k] is not None and np.isfinite(diameters[k]):
            s['d'] = round(float(diameters[k]), 3)
        if per_point is not None and per_point[k] is not None:
            s['dp'] = [round(float(v), 3) for v in per_point[k]]
        s['label'] = labels[k] if labels is not None else None
        s['flag'] = flags[k] if flags is not None else None
        segs.append(s)
    X = np.array(pts, float).reshape(-1, 3)
    out = {'schema': SCHEMA, 'points': _compact_floats(X), 'segments': segs,
           'junctions': sorted(i for i, c in count.items() if c >= 3)}
    if openings:
        endpts = sorted({s['p'][0] for s in segs} | {s['p'][-1] for s in segs})
        E = X[endpts] if endpts else np.zeros((0, 3))
        ops = []
        for o in openings:
            if 'p' in o:
                i = int(o['p'])
            else:
                i = endpts[int(np.argmin(np.linalg.norm(E - np.asarray(o['xyz'], float), axis=1)))]
            ops.append({'p': i, 'face': o.get('face'), 'n': o.get('n')})
        out['openings'] = ops
    if extra:
        out.update(_jsonable(extra))
    return out


def read_centerlines(path_or_case, id=None):
    """Read a centerline stage file. Returns (points n x 3, segments list, data dict)."""
    p = Path(path_or_case)
    if id is not None:
        p = p / 'stages' / f'{id}.json'
    d = read_json(p)
    return np.asarray(d['points'], float).reshape(-1, 3), d['segments'], d


# ----------------------------------------------------------------------------------------------- STL / meshes
def write_stl(path, vertices, faces) -> Path:
    """Binary STL (float32), normals from the triangle winding."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    V = np.asarray(vertices, np.float32)
    F = np.asarray(faces, np.int64).reshape(-1, 3)
    T = V[F]
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    rec = np.zeros(len(F), dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')])
    rec['n'], rec['v'] = n, T
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    with open(tmp, 'wb') as f:
        f.write(b'MVCAD binary STL'.ljust(80, b' '))
        f.write(struct.pack('<I', len(F)))
        f.write(rec.tobytes())
    os.replace(tmp, path)
    return path


def read_stl(path):
    """Binary STL -> (vertices, faces) with shared vertices."""
    b = Path(path).read_bytes()
    n = struct.unpack('<I', b[80:84])[0]
    rec = np.frombuffer(b[84:84 + 50 * n], dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')])
    T = rec['v'].reshape(-1, 3)
    V, inv = np.unique(T, axis=0, return_inverse=True)
    return V.astype(float), inv.reshape(-1, 3)


def surface_from_volume(volume, level=0.5, voxel_to_model=None, max_triangles=300_000, smooth_sigma=0.0,
                        pad=True):
    """Iso-surface of a 3D array (mask or soft mask) by marching cubes, made coarser until it fits the triangle
    budget, so the viewer stays fast. volume axes (a0, a1, a2); voxel_to_model: 3x4 affine applied to
    [a0, a1, a2, 1] (index units). Needs scikit-image. Returns (vertices um, faces)."""
    try:
        from skimage.measure import marching_cubes
    except ImportError as e:
        raise ImportError('surface_from_volume needs scikit-image (pip install scikit-image)') from e
    V = np.asarray(volume)
    if V.dtype != np.float32 and (V.size <= 50_000_000 or smooth_sigma > 0):
        V = V.astype(np.float32)   # big bool volumes stay bool: the block mean below makes the float copy, smaller
    if smooth_sigma > 0:
        try:
            from scipy.ndimage import gaussian_filter
            V = gaussian_filter(V, smooth_sigma)
        except ImportError:
            pass
    f = 1
    if V.size > 50_000_000:   # big volume: guess the coarsening from a central block so the first try fits
        c = [max(0, (n - 160) // 2) for n in V.shape]
        blk = V[c[0]:c[0] + 160, c[1]:c[1] + 160, c[2]:c[2] + 160].astype(np.float32)
        if blk.max() > level > blk.min():
            nf = len(marching_cubes(blk, level=level, allow_degenerate=False)[1]) * V.size / blk.size
            f = max(1, int(np.floor(np.sqrt(nf / max_triangles))))
    while True:
        W = V
        if f > 1:  # block mean: cheap and keeps thin vessels visible better than striding
            s = [(n // f) * f for n in V.shape]
            W = V[:s[0], :s[1], :s[2]].reshape(s[0] // f, f, s[1] // f, f, s[2] // f, f).mean((1, 3, 5))
        if W.dtype != np.float32:
            W = W.astype(np.float32)
        if pad:
            W = np.pad(W, 1, constant_values=min(0.0, float(W.min())))
        if W.max() <= level or W.min() >= level:
            return np.zeros((0, 3)), np.zeros((0, 3), int)
        verts, faces, _, _ = marching_cubes(W, level=level, allow_degenerate=False)
        if len(faces) <= max_triangles or min(W.shape) < 8:
            break
        f += 1 if len(faces) < 2.5 * max_triangles else 2
    if pad:
        verts -= 1
    verts = verts * f + (f - 1) / 2.0  # block centre in original index units
    if voxel_to_model is not None:
        A = np.asarray(voxel_to_model, float)
        verts = verts @ A[:, :3].T + A[:, 3]
    # marching_cubes winds triangles with normals toward the low side; flip so normals point out of the
    # vessel, and flip back if the affine mirrors
    mirror = voxel_to_model is not None and np.linalg.det(np.asarray(voxel_to_model, float)[:, :3]) < 0
    if not mirror:
        faces = faces[:, ::-1]
    return verts, faces


def tubes_mesh(points, segments, sides=6, max_triangles=600_000, default_d=4.0):
    """Coarse tubes around centerlines (for a fast 'body' preview stage). points n x 3; segments as in a
    centerline stage. Not a CFD mesh: junctions are simply overlapping tubes."""
    P = np.asarray(points, float).reshape(-1, 3)
    nseg_pts = sum(len(s['p']) for s in segments)
    step = max(1, int(np.ceil(nseg_pts * 2 * sides / max(max_triangles, 1))))
    Vs, Fs, off = [], [], 0
    ang = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    for s in segments:
        idx = s['p'][::step] if len(s['p']) > 2 * step else [s['p'][0], s['p'][-1]]
        if idx[-1] != s['p'][-1]:
            idx = list(idx) + [s['p'][-1]]
        Q = P[idx]
        if len(Q) < 2:
            continue
        d = np.asarray(s['dp'], float)[::step][:len(Q)] if 'dp' in s else np.full(len(Q), s.get('d') or default_d)
        if len(d) < len(Q):
            d = np.r_[d, np.full(len(Q) - len(d), d[-1] if len(d) else default_d)]
        T = np.gradient(Q, axis=0)
        T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-9)
        ref = np.where(np.abs(T[:, :1]) < 0.9, [[1.0, 0, 0]], [[0, 1.0, 0]])
        u = np.cross(T, ref)
        u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-9)
        v = np.cross(T, u)
        ring = Q[:, None] + (d[:, None, None] / 2) * (np.cos(ang)[None, :, None] * u[:, None] + np.sin(ang)[None, :, None] * v[:, None])
        Vs.append(ring.reshape(-1, 3))
        m = len(Q)
        i, j = np.meshgrid(np.arange(m - 1), np.arange(sides), indexing='ij')
        a = i * sides + j
        b = i * sides + (j + 1) % sides
        c, e = a + sides, b + sides
        Fs.append(off + np.concatenate([np.stack([a, b, e], -1).reshape(-1, 3), np.stack([a, e, c], -1).reshape(-1, 3)]))
        off += m * sides
    if not Vs:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    return np.vstack(Vs), np.vstack(Fs)


# ----------------------------------------------------------------------------------------------- references
def _refs_path(case):
    return Path(case) / 'reference' / 'references.json'


def set_reference(case, id, kind, file, label=None, **extra) -> dict:
    """Insert or update an item of reference/references.json (file relative to reference/)."""
    data = read_json(_refs_path(case), {'items': []}) or {'items': []}
    items = data.setdefault('items', [])
    it = next((x for x in items if x.get('id') == id), None)
    if it is None:
        it = {'id': id}
        items.append(it)
    it.update({'kind': kind, 'file': file, 'label': label or it.get('label') or id})
    it.update(_jsonable(extra))
    write_json(_refs_path(case), data)
    return it


def write_reference_mesh(case, id, vertices, faces, label=None, color=None, opacity=0.6, **extra) -> Path:
    path = Path(case) / 'reference' / f'{id}.stl'
    write_stl(path, vertices, faces)
    if color:  # without one the viewer uses its in vivo green
        extra['color'] = color
    set_reference(case, id, 'stl', path.name, label=label, opacity=opacity, triangles=int(len(faces)), **extra)
    return path


def write_glb(path, vertices, faces) -> Path:
    """Binary glTF (one mesh: float32 positions and smooth normals, uint32 indices), much smaller than an STL."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    V = np.ascontiguousarray(vertices, np.float32)
    F = np.ascontiguousarray(np.asarray(faces).reshape(-1, 3), np.uint32)
    T = V[F.astype(np.int64)]
    fn = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])          # area-weighted face normals
    N = np.zeros_like(V)
    for k in range(3):
        np.add.at(N, F[:, k].astype(np.int64), fn)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-20)
    N = N.astype(np.float32)
    pos, nor, idx = V.tobytes(), N.tobytes(), F.tobytes()
    lo = V.min(0).tolist() if len(V) else [0, 0, 0]
    hi = V.max(0).tolist() if len(V) else [0, 0, 0]
    gltf = {'asset': {'version': '2.0', 'generator': 'MVCAD'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
            'nodes': [{'mesh': 0}], 'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'NORMAL': 1}, 'indices': 2}]}],
            'buffers': [{'byteLength': len(pos) + len(nor) + len(idx)}],
            'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': len(pos), 'target': 34962},
                            {'buffer': 0, 'byteOffset': len(pos), 'byteLength': len(nor), 'target': 34962},
                            {'buffer': 0, 'byteOffset': len(pos) + len(nor), 'byteLength': len(idx), 'target': 34963}],
            'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': len(V), 'type': 'VEC3', 'min': lo, 'max': hi},
                          {'bufferView': 1, 'componentType': 5126, 'count': len(V), 'type': 'VEC3'},
                          {'bufferView': 2, 'componentType': 5125, 'count': int(F.size), 'type': 'SCALAR'}]}
    js = json.dumps(gltf, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    binb = pos + nor + idx
    binb += b'\0' * (-len(binb) % 4)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    with open(tmp, 'wb') as f:
        f.write(struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(binb)))
        f.write(struct.pack('<II', len(js), 0x4E4F534A) + js)
        f.write(struct.pack('<II', len(binb), 0x004E4942) + binb)
    os.replace(tmp, path)
    return path


def write_mask_tiles(case, volume, voxel_to_model, id='mask_tiles', overview='mask_surface', tile=124, block=2,
                     level=0.5, label='Reference STL, full detail', opacity=0.6, max_slab_um=150, max_triangles=6_000_000,
                     log=print) -> Path:
    """Full-detail surface of a big mask in tiles, for the viewer's Section view: a cube of `tile` voxels per GLB,
    surface from `block`-voxel block means (2 keeps 4 um capillaries). The viewer loads the tiles that the section
    slab cuts, nearest the view centre first, up to max_triangles, and hides the coarse `overview` surface meanwhile.
    Writes reference/<id>/tiles.json + t_<i>_<j>_<k>.glb and the reference item (kind "tiles")."""
    from skimage.measure import marching_cubes
    V = volume
    A = np.asarray(voxel_to_model, float)
    mirror = np.linalg.det(A[:, :3]) < 0
    folder = Path(case) / 'reference' / id
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob('t_*.glb'):
        old.unlink()
    tile = int(tile) // block * block
    shape = np.array(V.shape)
    tiles, total = [], 0
    starts = [range(0, int(n), tile) for n in shape]
    for i in starts[0]:
        for j in starts[1]:
            for k in starts[2]:
                a = np.array([i, j, k])
                b = np.minimum(a + tile, shape)
                lo = np.maximum(a - block, 0)
                hi = np.minimum(b + block, shape)
                sub = np.asarray(V[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]], np.float32)
                s = (np.array(sub.shape) // block) * block
                W = sub[:s[0], :s[1], :s[2]].reshape(s[0] // block, block, s[1] // block, block, s[2] // block, block).mean((1, 3, 5))
                W = np.pad(W, 1, constant_values=0.0)
                if not (W.max() > level > W.min()):
                    continue
                verts, faces, _, _ = marching_cubes(W, level=level, allow_degenerate=False)
                verts = (verts - 1) * block + (block - 1) / 2.0 + lo      # vol index units
                cen = verts[faces].mean(1)
                inside = ((cen >= a - 0.5) & (cen < b - 0.5)).all(1)
                # the padding closes the surface only where the tile meets the box faces
                faces = faces[inside]
                if not len(faces):
                    continue
                used, inv = np.unique(faces.ravel(), return_inverse=True)
                faces = inv.reshape(-1, 3)
                verts = verts[used] @ A[:, :3].T + A[:, 3]
                if not mirror:
                    faces = faces[:, ::-1]
                name = 't_%d_%d_%d.glb' % (i // tile, j // tile, k // tile)
                write_glb(folder / name, verts, faces)
                c = np.array([a - 0.5, b - 0.5]) @ A[:, :3].T + A[:, 3]
                tiles.append({'file': name, 'min': np.round(c.min(0), 3).tolist(), 'max': np.round(c.max(0), 3).tolist(),
                              'triangles': int(len(faces))})
                total += len(faces)
    meta = {'tile_voxels': tile, 'block_voxels': block, 'level': level, 'overview': overview, 'max_slab_um': max_slab_um,
            'max_triangles': max_triangles, 'triangles': int(total), 'tiles': tiles}
    write_json(folder / 'tiles.json', meta)
    set_reference(case, id, 'tiles', f'{id}/tiles.json', label=label, opacity=opacity, triangles=int(total))
    log('reference detail tiles: %d tiles, %d triangles' % (len(tiles), total))
    return folder / 'tiles.json'


def write_mask_reference(case, volume, voxel_to_model, id='mask_surface', label='Reference STL',
                         level=0.5, max_triangles=300_000, smooth_sigma=0.0, color=None, opacity=0.6) -> Path:
    """Mask (or soft mask) -> decimated surface STL in the model frame -> reference item."""
    V, F = surface_from_volume(volume, level=level, voxel_to_model=voxel_to_model, max_triangles=max_triangles,
                               smooth_sigma=smooth_sigma)
    return write_reference_mesh(case, id, V, F, label=label, color=color, opacity=opacity, level=level)


def png_gray(path, img) -> Path:
    """8-bit grayscale PNG without any imaging library."""
    a = np.asarray(img)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    h, w = a.shape
    raw = b''.join(b'\x00' + a[i].tobytes() for i in range(h))

    def chunk(t, d):
        c = struct.pack('>I', len(d)) + t + d
        return c + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    data = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 0, 0, 0, 0)) + \
        chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b'')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def to_uint8(img, lo=None, hi=None):
    """Scale an image to 0..255 (lo/hi default: the 0.5 and 99.8 percentiles; uint8 input is kept)."""
    a = np.asarray(img)
    if a.dtype == np.uint8 and lo is None and hi is None:
        return a
    a = a.astype(np.float32)
    lo = float(np.percentile(a, 0.5)) if lo is None else lo
    hi = float(np.percentile(a, 99.8)) if hi is None else hi
    return np.clip((a - lo) / max(hi - lo, 1e-12) * 255 + 0.5, 0, 255).astype(np.uint8)


def write_stack_reference(case, slices, image_to_model, id='stack', label='Z stack', slice_axis_model=None,
                          lo=None, hi=None, sub='stack', note=None, threshold=None) -> Path:
    """Slices (iterable of 2D arrays, row x col, in slice order) -> reference/<sub>/z###.png + stack.json.
    image_to_model maps [col, row, slice, 1] to model um. All slices share one gray scale.
    threshold: the slice value where vessel starts, for the viewer's Binary slice (default: half the gray scale)."""
    S = [np.asarray(s) for s in slices]
    if not S:
        raise ValueError('no slices')
    if any(s.shape != S[0].shape for s in S):
        raise ValueError('slices differ in size')
    if lo is None or hi is None:
        allv = np.concatenate([s.ravel()[::max(1, s.size // 20000)] for s in S]).astype(np.float32)
        if S[0].dtype == np.uint8:
            lo, hi = (0, 255) if lo is None and hi is None else (lo or 0, hi or 255)
        else:
            lo = float(np.percentile(allv, 0.5)) if lo is None else lo
            hi = float(np.percentile(allv, 99.8)) if hi is None else hi
    folder = Path(case) / 'reference' / sub
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for k, s in enumerate(S):
        fn = f'z{k:03d}.png'
        png_gray(folder / fn, to_uint8(s, lo, hi))
        files.append(fn)
    A = np.asarray(image_to_model, float)
    if slice_axis_model is None:
        slice_axis_model = 'xyz'[int(np.argmax(np.abs(A[:, 2])))]
    meta = {'count': len(S), 'width': int(S[0].shape[1]), 'height': int(S[0].shape[0]), 'files': files,
            'slice_axis_model': slice_axis_model, 'image_to_model': A.tolist(), 'gray': [lo, hi],
            'note': note or 'pixel (col,row,slice) -> model um via image_to_model (3x4, applied to [col,row,slice,1])'}
    if threshold is not None:
        meta['threshold'] = round(float(np.clip((threshold - lo) / max(hi - lo, 1e-12) * 255, 1, 255)), 1)   # on the PNG's 0-255
    write_json(folder / 'stack.json', meta)
    set_reference(case, id, 'stack', f'{sub}/stack.json', label=label)
    return folder / 'stack.json'


def write_mask_slices(case, mask, sub='stack') -> Path:
    """The vessel mask itself, one black and white PNG per slice (same slices, rows and columns as the stack), for the
    viewer's Binary slice. Without it, Binary is only the raw slice cut at `threshold`. Call after write_stack_reference."""
    folder = Path(case) / 'reference' / sub
    meta = read_json(folder / 'stack.json')
    if tuple(np.shape(mask)) != (meta['count'], meta['height'], meta['width']):
        raise ValueError(f"mask {np.shape(mask)} does not match the stack {(meta['count'], meta['height'], meta['width'])}")
    meta['mask_files'] = []
    for k in range(meta['count']):
        fn = f'm{k:03d}.png'
        png_gray(folder / fn, np.asarray(mask[k]).astype(bool).astype(np.uint8) * 255)
        meta['mask_files'].append(fn)
    return write_json(folder / 'stack.json', meta)


# ----------------------------------------------------------------------------------------------- views
def write_view(case, view: dict) -> Path:
    """views/<id>.json. Required: id, title. layout: split | single | slice. Sources: 'reference:<id>' or
    'stage:<id>'. Optional: camera {target, position, up}, clip {axis, center, thickness}, slice {index},
    highlight {segments, points}, notes."""
    v = dict(view)
    if not v.get('id') or not all(c.isalnum() or c in '-_' for c in v['id']):
        raise ValueError('view id must be letters, digits, - or _')
    v.setdefault('title', v['id'])
    v.setdefault('layout', 'split')
    if v['layout'] not in ('split', 'single', 'slice'):
        raise ValueError('layout must be split, single or slice')
    return write_json(Path(case) / 'views' / f"{v['id']}.json", v)


def focus_view(id, title, at, stage_id, reference='mask_surface', radius=25.0, look_axis='y', up=(0, 0, 1),
               segments=None, points=None, notes='', clip_thickness=None, slice_index=None) -> dict:
    """A split view centred on a point: the usual view for one flagged place."""
    at = [float(v) for v in at]
    k = 'xyz'.index(look_axis)
    pos = list(at)
    pos[k] -= 3.5 * radius
    v = {'id': id, 'title': title, 'layout': 'split', 'left': {'source': f'reference:{reference}'},
         'right': {'source': f'stage:{stage_id}'},
         'camera': {'target': at, 'position': pos, 'up': list(up)},
         'highlight': {'segments': [int(s) for s in (segments or [])], 'points': [list(map(float, p)) for p in (points or [at])]},
         'notes': notes}
    if clip_thickness:
        v['clip'] = {'axis': look_axis, 'center': at[k], 'thickness': float(clip_thickness)}
    if slice_index is not None:
        v['slice'] = {'index': int(slice_index)}
    return v


def list_views(case) -> list[dict]:
    return [read_json(p) for p in sorted((Path(case) / 'views').glob('*.json'))]


def remove_views(case, prefix):
    """Delete views/<prefix>*.json (e.g. the flagged-place views of the last audit round)."""
    for p in (Path(case) / 'views').glob(f'{prefix}*.json'):
        p.unlink()


# ----------------------------------------------------------------------------------------------- flags
def _flags_path(case):
    return Path(case) / 'review' / 'flags.json'


def _load_flags(case) -> dict:
    """review/flags.json, or the comments.json of a case made before kit 0.3."""
    d = read_json(_flags_path(case))
    if d is None:
        old = read_json(Path(case) / 'review' / 'comments.json') or {}
        d = {**{k: v for k, v in old.items() if k != 'comments'}, 'flags': old.get('comments') or []}
    d.setdefault('flags', [])
    _number_flags(d)
    return d


def _is_number(n):
    return isinstance(n, int) and not isinstance(n, bool) and n > 0


def _number_flags(data):
    """Every flag has a number `n` (1, 2, 3, ...; "#12" in a note refers to flag 12). Old flags get theirs in file order."""
    top = max([f['n'] for f in data['flags'] if isinstance(f, dict) and _is_number(f.get('n'))] or [0])
    used = set()
    for f in data['flags']:
        if not isinstance(f, dict):
            continue
        if not _is_number(f.get('n')) or f['n'] in used:
            top += 1
            f['n'] = top
        used.add(f['n'])


def _find_flag(data, ref):
    """A flag by id, or by number (12, '12', '#12')."""
    text = str(ref).strip()
    flags = [x for x in data['flags'] if isinstance(x, dict)]
    hit = next((x for x in flags if x.get('id') == text), None)
    if hit is None and text.lstrip('#').isdigit():
        hit = next((x for x in flags if x.get('n') == int(text.lstrip('#'))), None)
    if hit is None:
        raise KeyError(f'no flag {ref}')
    return hit


def read_flags(case, status=None) -> list[dict]:
    c = _load_flags(case)['flags']
    if status is not None:
        want = {_status(status)} if isinstance(status, str) else {_status(x) for x in status}
        c = [x for x in c if x.get('status', 'open') in want]
    return c


def open_flags(case) -> list[dict]:
    return read_flags(case, 'open')


def mark_seen(case, flags):
    """Show the human in the viewer that the agent has read these open flags."""
    ids = {c.get('id') for c in flags if c.get('status', 'open') == 'open' and not c.get('seen')}

    def fn(data):
        for c in data['flags']:
            if c.get('id') in ids:
                c.setdefault('seen', now())
    if ids:
        _edit_flags(case, fn)


def _edit_flags(case, fn):
    """Read-modify-write review/flags.json, retrying when the viewer wrote it meanwhile."""
    p = _flags_path(case)
    for _ in range(10):
        before = p.stat().st_mtime_ns if p.exists() else None
        data = _load_flags(case)
        res = fn(data)
        after = p.stat().st_mtime_ns if p.exists() else None
        if after == before:
            write_json(p, data)
            return res
        time.sleep(0.05)
    raise RuntimeError('review/flags.json keeps changing; try again')


def _set_status(c, status, by):
    c['status'] = status
    if status in ('resolved', 'wontfix'):
        c['resolved'], c['resolved_by'] = now(), by
    else:
        c.pop('resolved', None)
        c.pop('resolved_by', None)


def reply(case, flag_id, text, status='addressed', author='agent') -> dict:
    """Add a reply to a flag (by id or number) and set its status: 'addressed' ("Needs you", the default) when the
    human has to answer or judge, 'resolved' when the fix was simple and is done."""
    status = _status(status)
    if status is not None and status not in FLAG_STATUSES:
        raise ValueError(f'status must be one of {FLAG_STATUSES}')

    def fn(data):
        c = _find_flag(data, flag_id)
        c.setdefault('replies', []).append({'author': author, 'created': now(), 'text': text})
        if status is not None:
            _set_status(c, status, author)
        c.setdefault('seen', now())
        c.pop('working', None)
        c['updated'] = now()
        return c
    return _edit_flags(case, fn)


def set_flag_status(case, flag_id, status, by='agent') -> dict:
    """Set a flag's status without a reply."""
    status = _status(status)
    if status not in FLAG_STATUSES:
        raise ValueError(f'status must be one of {FLAG_STATUSES}')

    def fn(data):
        c = _find_flag(data, flag_id)
        _set_status(c, status, by)
        c['updated'] = now()
        return c
    return _edit_flags(case, fn)


def add_flag(case, text, position=None, author='agent', panel='model', stage=None, view=None, segment=None,
                status='open', **extra) -> dict:
    """Plant a flag (the viewer does this for humans; agents can leave notes too)."""
    cid = 'f_%s_%s' % (_dt.datetime.now(_dt.timezone.utc).strftime('%Y%m%dT%H%M%S'),
                       ''.join(random.choices(string.ascii_lowercase + string.digits, k=4)))
    c = {'id': cid, 'created': now(), 'author': author, 'status': status, 'panel': panel, 'text': text, 'replies': []}
    for k, v in (('position', position), ('stage', stage), ('view', view), ('segment', segment)):
        if v is not None:
            c[k] = _jsonable(v)
    c.update(_jsonable(extra))

    def fn(d):
        c['n'] = 1 + max([f['n'] for f in d['flags'] if isinstance(f, dict) and _is_number(f.get('n'))] or [0])
        d['flags'].append(c)
    _edit_flags(case, fn)
    return c


# ----------------------------------------------------------------------------------------------- CLI
def _main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='MVCAD case helper (stages, references, views, flags).')
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('init', help='make the case folder skeleton and case.json')
    a.add_argument('case')
    a.add_argument('--name')
    a.add_argument('--domain', nargs=6, type=float, metavar=('XMIN', 'YMIN', 'ZMIN', 'XMAX', 'YMAX', 'ZMAX'))
    a.add_argument('--mesh-size', type=float)
    a.add_argument('--lstar', type=float)
    a = sub.add_parser('stages', help='list stages')
    a.add_argument('case')
    a = sub.add_parser('stage', help='set a stage status / notes')
    a.add_argument('case')
    a.add_argument('id')
    a.add_argument('--title')
    a.add_argument('--kind', choices=KINDS)
    a.add_argument('--status', choices=STATUSES)
    a.add_argument('--notes')
    a = sub.add_parser('flags', help='print the flags as JSON (default: open ones)')
    a.add_argument('case')
    a.add_argument('--status', default='open', help='open | needs_you | resolved | all')
    a = sub.add_parser('reply', help='reply to a flag: it needs the human ("Needs you") unless --status resolved')
    a.add_argument('case')
    a.add_argument('id', help='the flag number (12) or id')
    a.add_argument('text')
    a.add_argument('--status', default='addressed', choices=FLAG_STATUSES + tuple(_STATUS_ALIASES))
    a = sub.add_parser('surface', help='mask .npy/.tif -> reference surface STL')
    a.add_argument('case')
    a.add_argument('volume', help='.npy (axes slice,row,col) or multi-page .tif')
    a.add_argument('--level', type=float, default=None, help='iso level (default: half the max)')
    a.add_argument('--max-triangles', type=int, default=300_000)
    a.add_argument('--id', default='mask_surface')
    args = ap.parse_args(argv)
    if args.cmd == 'init':
        dom = (args.domain[:3], args.domain[3:]) if args.domain else None
        print(json.dumps(init_case(args.case, name=args.name, domain=dom, mesh_size_um=args.mesh_size,
                                   Lstar_um=args.lstar), indent=1))
    elif args.cmd == 'stages':
        for s in read_stages(args.case):
            print(f"{s['id']:24s} {s.get('status', ''):8s} {s.get('kind', ''):12s} {s.get('title', '')}")
    elif args.cmd == 'stage':
        print(json.dumps(set_stage(args.case, args.id, title=args.title, kind=args.kind, status=args.status,
                                   notes=args.notes), indent=1))
    elif args.cmd == 'flags':
        found = read_flags(args.case, None if args.status == 'all' else _status(args.status))
        mark_seen(args.case, found)
        print(json.dumps(found, indent=1))
    elif args.cmd == 'reply':
        print(json.dumps(reply(args.case, args.id, args.text, status=args.status), indent=1))
    elif args.cmd == 'surface':
        if args.volume.lower().endswith('.npy'):
            vol = np.load(args.volume)
        else:
            import tifffile
            vol = tifffile.imread(args.volume)
        A = image_to_model(args.case)
        # volume axes (slice,row,col) -> [col,row,slice]
        M = np.c_[A[:, 2], A[:, 1], A[:, 0], A[:, 3]]
        lvl = args.level if args.level is not None else float(vol.max()) / 2
        p = write_mask_reference(args.case, vol, M, id=args.id, level=lvl, max_triangles=args.max_triangles)
        print(p)


if __name__ == '__main__':
    _main()
