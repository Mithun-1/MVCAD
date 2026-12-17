"""Chunked helpers for the 1000^3 SSp1 volume (arrays are (s,r,c) = (y, 1000-z, x), 1 um voxels, voxel centre +0.5).
Everything works in slabs along s so that only a few hundred MB are in memory at once."""
import os, numpy as np
from scipy import ndimage as ndi
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
W = os.path.join(ROOT, 'work')
N = 1000

def path(name): return os.path.join(W, name)

def load(name, mode='r'): return np.load(path(name), mmap_mode=mode)

def new(name, dtype, shape=(N, N, N)): return np.lib.format.open_memmap(path(name), 'w+', dtype, shape)

def slabs(step, margin, n=N):
    """(core0, core1, lo, hi) with lo/hi the slab read with margin"""
    for a in range(0, n, step):
        b = min(a + step, n)
        yield a, b, max(a - margin, 0), min(b + margin, n)

def map_slabs(src, dst, fn, step=100, margin=8, dtype=np.float32):
    """dst[a:b] = fn(src[lo:hi])[a-lo:b-lo] slab by slab"""
    for a, b, lo, hi in slabs(step, margin):
        x = fn(np.asarray(src[lo:hi]).astype(dtype), lo)
        dst[a:b] = x[a - lo:b - lo]
    dst.flush()

class UF:
    def __init__(s, n): s.p = np.arange(n + 1, dtype=np.int64)
    def find(s, a):
        p = s.p
        r = a
        while p[r] != r: r = p[r]
        while p[a] != r: p[a], a = r, p[a]
        return r
    def union_pairs(s, A, B):
        for a, b in zip(A.tolist(), B.tolist()):
            ra, rb = s.find(a), s.find(b)
            if ra != rb: s.p[max(ra, rb)] = min(ra, rb)
    def roots(s):
        p = s.p
        for i in range(len(p)): p[i] = p[p[i]]   # p[i] < i after union by min, so one pass resolves
        return p

def label(maskfn, out_name, step=100, structure=None):
    """6-connected (default) labels of a mask given slab by slab: maskfn(a,b) -> bool array (b-a,N,N).
    Writes int32 labels to out_name; returns (number of labels, root map array, sizes per root)."""
    lab = new(out_name, np.int32)
    off = 0; uf_pairs = []; prev = None
    for a, b, _, _ in slabs(step, 0):
        m = maskfn(a, b)
        l, n = ndi.label(m, structure)
        l = l.astype(np.int32); l[l > 0] += off
        if prev is not None:
            q = (prev > 0) & (l[0] > 0)
            if q.any():
                pr = np.unique(np.stack([prev[q], l[0][q]], 1), axis=0); uf_pairs.append(pr)
        prev = l[-1].copy(); lab[a:b] = l; off += n
    uf = UF(off)
    for pr in uf_pairs: uf.union_pairs(pr[:, 0], pr[:, 1])
    root = uf.roots()
    sizes = np.zeros(off + 1, np.int64)
    for a, b, _, _ in slabs(step, 0):
        l = np.asarray(lab[a:b]); sizes += np.bincount(root[l].ravel(), minlength=off + 1)
    lab.flush()
    return off, root, sizes
