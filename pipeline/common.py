"""Shared pieces of the pipeline: case paths, the volume frame, small file store, polyline helpers, logging.

Frames
------
* image: pixel (col, row, slice) of the source stack.
* volume ("vol"): the stack resampled to 1 um cubes, array axes (depth, row, col), coordinates in um
  (depth = slice * slice spacing, row = row * pixel size, col = col * pixel size). All tuned thresholds of the
  pipeline are in um in this frame, and axis 0 is always the depth through the slices (the blurred axis).
* model: um, the frame of case.json (domain, stages, .mvcad). case.json frame.image_to_model maps image to model;
  it must be a signed axis permutation with scale (a rotation, determinant +1), as for BG1-2 and InVivo1.

Work files live in <case>/work/, review edits in <case>/edits/ (NN_name.json, applied in name order).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import mvcad_case as mc  # noqa: E402

VOXEL = 1.0  # um; the pipeline's thresholds are tuned for 1 um cubes


# ----------------------------------------------------------------------------------------------- paths
class Case:
    def __init__(self, path):
        self.dir = Path(path).resolve()
        if not (self.dir / 'case.json').exists():
            raise FileNotFoundError(f'{self.dir / "case.json"} not found. Make the case first: '
                                    f'node mvcad.mjs init <case>  (or python tools/mvcad_case.py init <case>)')
        self.work = self.dir / 'work'
        self.edits = self.dir / 'edits'
        self.work.mkdir(exist_ok=True)
        self.edits.mkdir(exist_ok=True)

    @property
    def data(self):
        return mc.read_case(self.dir)

    def w(self, name):
        return self.work / name

    def edit_files(self, upto=None):
        """Review edit lists, applied in name order: edits/[0-9]*.json (labels.json etc. are not edits)."""
        fs = sorted(p for p in self.edits.glob('*.json') if p.name[:1].isdigit())
        if upto:
            fs = [p for p in fs if p.name <= upto]
        return fs

    def frame(self) -> 'Frame':
        return Frame.from_case(self.data, self.w('volume.json'))


# ----------------------------------------------------------------------------------------------- frame
class Frame:
    """vol (depth,row,col um) <-> model um, and the domain box in vol coordinates."""

    def __init__(self, image_to_model, shape=None, domain=None):
        A = np.asarray(image_to_model, float)
        L = A[:, :3]
        if np.count_nonzero(np.abs(L) > 1e-12) != 3 or (np.count_nonzero(np.abs(L) > 1e-12, axis=0) != 1).any():
            raise ValueError('frame.image_to_model must map each image axis to one model axis (signed permutation '
                             'with scale); got %s' % L.tolist())
        if np.linalg.det(L) <= 0:
            raise ValueError('frame.image_to_model is a mirror image (determinant <= 0): flip one axis')
        self.A = A
        self.px = float(np.abs(L[:, 0]).sum())   # um per column
        self.py = float(np.abs(L[:, 1]).sum())   # um per row
        self.dz = float(np.abs(L[:, 2]).sum())   # um per slice
        # vol axes (depth,row,col) come from image axes (slice,row,col)
        M = np.zeros((3, 4))
        M[:, 0] = L[:, 2] / self.dz
        M[:, 1] = L[:, 1] / self.py
        M[:, 2] = L[:, 0] / self.px
        M[:, 3] = A[:, 3]
        self.M = M                                          # model = M @ [d,r,c,1]
        self.axis = [int(np.argmax(np.abs(M[:, k]))) for k in range(3)]    # model axis of vol axis k
        self.sign = [float(np.sign(M[self.axis[k], k])) for k in range(3)]
        self.shape = tuple(shape) if shape is not None else None
        self.domain = domain
        if domain is not None:
            lo, hi = np.array(domain['min'], float), np.array(domain['max'], float)
            a = self.to_vol(np.array([lo, hi]))
            self.LO, self.HI = a.min(0), a.max(0)          # domain faces in vol coordinates
        else:
            self.LO = self.HI = None

    @classmethod
    def from_case(cls, data, volume_json=None):
        shape = None
        if volume_json is not None and Path(volume_json).exists():
            shape = json.loads(Path(volume_json).read_text(encoding='utf-8'))['shape']
        return cls(mc.image_to_model(data), shape, data.get('domain'))

    def to_model(self, P):
        P = np.asarray(P, float)
        return (P.reshape(-1, 3) @ self.M[:, :3].T + self.M[:, 3]).reshape(P.shape)

    def to_vol(self, X):
        X = np.asarray(X, float)
        Li = np.linalg.inv(self.M[:, :3])
        return ((X.reshape(-1, 3) - self.M[:, 3]) @ Li.T).reshape(X.shape)

    def vec_to_model(self, v):
        return np.asarray(v, float) @ self.M[:, :3].T

    def vec_to_vol(self, v):
        return np.asarray(v, float) @ np.linalg.inv(self.M[:, :3]).T

    def face_name(self, vol_axis, sign):
        """Model face ('xmin'...) of the vol face on axis vol_axis, side sign (+1 = high index)."""
        m = self.axis[vol_axis]
        hi = (sign * self.sign[vol_axis]) > 0
        return 'xyz'[m] + ('max' if hi else 'min')

    def voxel_to_model_index(self):
        """3x4 affine on volume array indices (voxel = VOXEL um) -> model."""
        M = self.M.copy()
        M[:, :3] *= VOXEL
        return M


# ----------------------------------------------------------------------------------------------- store
def save(path, obj: dict):
    """Save a dict of arrays / ragged lists of arrays / JSON-able values as one .npz (no pickles)."""
    arrays, meta = {}, {}
    for k, v in obj.items():
        if isinstance(v, np.ndarray):
            arrays[k] = v
        elif isinstance(v, list) and v and all(isinstance(x, np.ndarray) for x in v):
            n = [len(x) for x in v]
            arrays[k + '.data'] = np.concatenate(v) if sum(n) else np.zeros((0,) + v[0].shape[1:], v[0].dtype)
            arrays[k + '.off'] = np.r_[0, np.cumsum(n)].astype(np.int64)
            meta[k] = '__ragged__'
        else:
            meta[k] = mc._jsonable(v)
    arrays['__meta__'] = np.frombuffer(json.dumps(meta).encode('utf-8'), np.uint8)
    path = Path(path)
    tmp = path.with_name(path.stem + '.tmp.npz')
    np.savez_compressed(tmp, **arrays)
    tmp.replace(path)


def load(path) -> dict:
    with np.load(path, allow_pickle=False) as z:
        meta = json.loads(bytes(z['__meta__']).decode('utf-8'))
        out = {k: z[k] for k in z.files if k != '__meta__' and not k.endswith(('.data', '.off'))}
        for k, v in meta.items():
            if v == '__ragged__':
                d, o = z[k + '.data'], z[k + '.off']
                out[k] = [d[o[i]:o[i + 1]] for i in range(len(o) - 1)]
            else:
                out[k] = v
    return out


def save_json(path, data):
    mc.write_json(path, data)


# ----------------------------------------------------------------------------------------------- geometry helpers
def plen(P):
    return float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())


def arc(P):
    return np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]


def resample(P, h=1.0, n=None):
    d = arc(P)
    n = n or max(2, int(round(d[-1] / h)) + 1)
    s = np.linspace(0, d[-1], n)
    return np.c_[tuple(np.interp(s, d, P[:, k]) for k in range(3))]


def sample(V, p):
    """Value of a 3D array at the voxel nearest p (clipped to the array)."""
    return float(V[tuple(np.clip(np.round(p).astype(int), 0, np.array(V.shape) - 1))])


# ----------------------------------------------------------------------------------------------- volume
def load_volume(case: Case, *names):
    """Arrays written by the volume step: image (float 0..1), soft (float, skeleton input), mask (bool), edt."""
    out = []
    for n in names:
        a = np.load(case.w(f'{n}.npy'), mmap_mode=None)
        out.append(a.astype(np.float32) if a.dtype == np.float16 else a)
    return out[0] if len(out) == 1 else out


def volume_info(case: Case) -> dict:
    return json.loads(case.w('volume.json').read_text(encoding='utf-8'))


# ----------------------------------------------------------------------------------------------- logging
class Log:
    """print + append to work/log.txt"""

    def __init__(self, case: Case, step: str):
        self.f = open(case.w('log.txt'), 'a', encoding='utf-8')
        self.step = step
        self.t0 = time.time()
        self('---', step, time.strftime('%Y-%m-%d %H:%M:%S'))

    def __call__(self, *a):
        s = ' '.join(str(x) for x in a)
        print(s, flush=True)
        self.f.write(s + '\n')
        self.f.flush()

    def close(self):
        self('--- %s done in %.1f s' % (self.step, time.time() - self.t0))
        self.f.close()


def njit(*args, **kw):
    """numba.njit when numba is installed (much faster), else the plain Python function."""
    try:
        import numba
        return numba.njit(*args, **kw)
    except ImportError:
        if args and callable(args[0]):
            return args[0]
        return lambda f: f


def step_main(fn, add_args=None, doc=None):
    """Standard CLI of a step: python -m pipeline.steps.sNN_x <case> [options]."""
    import argparse
    ap = argparse.ArgumentParser(description=doc)
    ap.add_argument('case', help='case folder (with case.json)')
    if add_args:
        add_args(ap)
    args = ap.parse_args()
    fn(Case(args.case), args)
