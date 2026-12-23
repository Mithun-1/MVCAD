"""Memory-light versions of the volume steps for big stacks (about 1 mm³ at 1 µm: a billion voxels).

Steps 01 and 02 switch to these when the volume has more than BIG_VOXELS voxels (or MVCAD_BIG=1; MVCAD_BIG=0 turns
them off). They give the same results as the whole-volume code up to slab edges, which sit inside margins wider than
the widest vessel radius (the SSp1 trial worked the same way):

* fill_holes: background pieces that touch no face of the box, by labelling (one pass, no iterative dilation);
* edt_slabs: wall distance slab by slab, margin 48 µm, float32;
* thin_slabs: step 02's tube and 3D thinning on the 0.5 µm raster, block by block, in worker processes;
* skel_graph_points: step 02's skeleton graph from voxel coordinates, with sorted keys and sparse matrices instead
  of a full-size index volume and a networkx graph of every skeleton voxel.

Peak memory at 980³: about 13 GB in step 01 (raw mode) and about 3 GB per worker in step 02.
"""
from __future__ import annotations

import os

import numpy as np
from scipy import ndimage as ndi

BIG_VOXELS = 250_000_000


def is_big(shape) -> bool:
    env = os.environ.get('MVCAD_BIG')
    if env in ('0', '1'):
        return env == '1'
    return int(np.prod(shape)) > BIG_VOXELS


def slabs(n, core, margin):
    """(a, b, lo, hi): core [a, b) read with margin as [lo, hi)"""
    for a in range(0, n, core):
        b = min(a + core, n)
        yield a, b, max(a - margin, 0), min(b + margin, n)


def border_labels(lab, axes_cut=()):
    """labels on the faces of a 3D label array; axes_cut lists (axis, side) faces that are slab cuts (skipped)"""
    out = []
    for ax in range(3):
        for side in (0, -1):
            if (ax, side) in axes_cut:
                continue
            out.append(np.unique(np.take(lab, side, axis=ax)))
    return np.unique(np.concatenate(out)) if out else np.zeros(0, lab.dtype)


def fill_holes(m, cut=()):
    """ndi.binary_fill_holes (6-connected background) by labelling: background pieces touching no box face are holes.
    cut: faces (axis, side) that are slab cuts, where the background continues and so does not count as outside."""
    lab, n = ndi.label(~m)
    if n == 0:
        return m
    outside = np.zeros(n + 1, bool)
    outside[border_labels(lab)] = True        # every face is outside, cut faces too: a hole cut by a slab face is
    outside[0] = True                         # left open there, as the whole-volume code would see it from outside
    out = m | ~outside[lab]
    del lab
    return out


def drop_small(m, min_vox, cut=()):
    """remove 6-connected pieces under min_vox voxels; pieces touching a slab cut face are kept (they continue)"""
    lab, n = ndi.label(m)
    if n == 0:
        return m
    keep = np.bincount(lab.ravel()) >= min_vox
    if cut:
        faces = [np.unique(np.take(lab, side, axis=ax)) for ax, side in cut]
        keep[np.concatenate(faces)] = True
    keep[0] = False
    out = keep[lab]
    del lab
    return out


def edt_slabs(m, out=None, core=96, margin=48):
    """distance to the wall of a bool volume, the outside of the box counting as vessel (edge padding), float32"""
    n = m.shape[0]
    if out is None:
        out = np.empty(m.shape, np.float32)
    for a, b, lo, hi in slabs(n, core, margin):
        sub = m[lo:hi]
        pad = ((1 if lo == 0 else 0, 1 if hi == n else 0), (1, 1), (1, 1))
        e = ndi.distance_transform_edt(np.pad(sub, pad, mode='edge'))
        e = e[pad[0][0]:e.shape[0] - pad[0][1], 1:-1, 1:-1]
        out[a:b] = e[a - lo:b - lo]
        del e
    return out


# ------------------------------------------------------------------------------------------- step 02 thinning
def _thin_slab(args):
    path, a, b, lo, hi, c, d, lo1, hi1, U, dither, n0, n1 = args
    from skimage.morphology import ball, skeletonize
    soft = np.load(path, mmap_mode='r')
    sub = np.asarray(soft[lo:hi, lo1:hi1], np.float32)
    up = ndi.zoom(sub, U, order=1, grid_mode=True, mode='nearest')     # 0.5 um raster, voxel centres kept
    del sub
    sm = ndi.gaussian_filter(up, 1.4)
    del up
    if dither:
        sm += dither * np.random.default_rng(1000 + a + 7919 * c).uniform(-1, 1, sm.shape).astype(np.float32)
    tube = sm >= 0.5
    del sm
    cut = tuple(f for f, on in (((0, 0), lo > 0), ((0, -1), hi < n0), ((1, 0), lo1 > 0), ((1, -1), hi1 < n1)) if on)
    tube = fill_holes(tube, cut)
    tube = ndi.binary_closing(tube, ball(2)) | tube
    tube = drop_small(tube, 200 * U ** 3, cut)
    core = (slice((a - lo) * U, (b - lo) * U), slice((c - lo1) * U, (d - lo1) * U))
    nt = int(tube[core].sum())
    sk = skeletonize(tube)
    del tube
    P = np.argwhere(sk[core]).astype(np.int32)
    P[:, 0] += a * U
    P[:, 1] += c * U
    return a, c, P, nt


def thin_slabs(soft_path, shape, U=2, dither=0.0, workers=None, core=80, margin=24, core1=240, log=print):
    """skeleton voxels (int32 N x 3, on the 1/U um raster) of step 02's tube, block by block: slabs along axis 0,
    each cut into strips of core1 um along axis 1 (memory per worker about 3 GB at 980 um wide)"""
    import concurrent.futures as cf
    n0, n1 = shape[0], shape[1]
    if n1 <= core1 + 2 * margin:
        core1 = n1
    jobs = [(str(soft_path), a, b, lo, hi, c, d, lo1, hi1, U, dither, n0, n1)
            for a, b, lo, hi in slabs(n0, core, margin) for c, d, lo1, hi1 in slabs(n1, core1, margin)]
    if workers is None:
        workers = int(os.environ.get('MVCAD_WORKERS', '0')) or max(1, min(3, (os.cpu_count() or 2) // 2))
    out, total = {}, 0
    ex = cf.ProcessPoolExecutor(workers) if workers > 1 else None
    try:
        for a, c, P, nt in (ex.map(_thin_slab, jobs) if ex else map(_thin_slab, jobs)):
            out[(a, c)] = P
            total += nt
            log('  block at %d, %d um: %d skeleton voxels' % (a, c, len(P)))
    finally:
        if ex:
            ex.shutdown()
    P = np.concatenate([out[k] for k in sorted(out)]) if out else np.zeros((0, 3), np.int32)
    return P, total


# ------------------------------------------------------------------------------------------- skeleton graph
def skel_graph_points(V, shape):
    """netgraph.skel_graph from skeleton voxel coordinates (N x 3, any order): the same nodes and edges, without a
    full-size index volume. Junction voxel clusters become one node."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    V = np.asarray(V, np.int64)
    sh = np.asarray(shape, np.int64)
    key = (V[:, 0] * sh[1] + V[:, 1]) * sh[2] + V[:, 2]
    order = np.argsort(key, kind='stable')
    V, key = V[order], key[order]
    n = len(V)
    off = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) > (0, 0, 0)]
    I, J, Wt = [], [], []
    for o in off:
        W = V + np.array(o)
        ok = ((W >= 0) & (W < sh)).all(1)
        kw = (W[:, 0] * sh[1] + W[:, 1]) * sh[2] + W[:, 2]
        pos = np.searchsorted(key, kw)
        pos = np.minimum(pos, n - 1)
        hit = ok & (key[pos] == kw)
        I.append(np.nonzero(hit)[0])
        J.append(pos[hit])
        Wt.append(np.full(hit.sum(), sum(abs(x) for x in o), np.int8))   # 1 face, 2 edge, 3 corner neighbour
    I, J, Wt = np.concatenate(I), np.concatenate(J), np.concatenate(Wt)

    def adj(sel):
        a = coo_matrix((np.ones(sel.sum(), bool), (I[sel], J[sel])), shape=(n, n)).tocsr()
        return (a + a.T).astype(bool).tocsr()
    F = adj(Wt == 1)
    FE = (F + adj(Wt == 2)).astype(bool).tocsr()
    # a diagonal edge goes when the two voxels share a neighbour closer to both (skel_graph's triangle rule);
    # longer edges are tested first there, and a test only looks at shorter edges, so the order does not matter
    keep = np.ones(len(I), bool)
    for w, A in ((3, FE), (2, F)):
        s = np.nonzero(Wt == w)[0]
        if len(s):
            common = np.asarray(A[I[s]].multiply(A[J[s]]).sum(1)).ravel()
            keep[s[common > 0]] = False
    I, J, Wt = I[keep], J[keep], Wt[keep]
    A = coo_matrix((np.ones(len(I), np.int8), (I, J)), shape=(n, n)).tocsr()
    A = (A + A.T).tocsr()
    A.data[:] = 1
    deg = np.diff(A.indptr)
    ip, ix = A.indptr, A.indices
    nb = lambda i: ix[ip[i]:ip[i + 1]]   # noqa: E731
    isJ = deg != 2
    hub = deg > 2
    # junction clusters: connected pieces of voxels with more than two neighbours
    hs = np.nonzero(hub)[0]
    lab = -np.ones(n, np.int64)
    nodes = {}
    if len(hs):
        sub = A[hs][:, hs]
        nc, cl = connected_components(sub, directed=False)
        sums = np.zeros((nc, 3))
        np.add.at(sums, cl, V[hs].astype(float))
        cnt = np.bincount(cl, minlength=nc)
        for k in range(nc):
            nodes[k] = sums[k] / cnt[k]
        lab[hs] = cl
    for i in np.nonzero(isJ & ~hub)[0]:
        k = len(nodes)
        nodes[k] = V[i].astype(float)
        lab[i] = k
    edges = []
    seen = set()
    for nn in np.nonzero(isJ)[0].tolist():
        ln = lab[nn]
        for q in nb(nn).tolist():
            if isJ[q]:
                lq = lab[q]
                if lq != ln and (q, nn) not in seen:
                    seen.add((nn, q))
                    edges.append((int(ln), int(lq), np.array([nodes[ln], nodes[lq]])))
                continue
            if (nn, q) in seen:
                continue
            path = [nn, q]
            seen.add((nn, q))
            while not isJ[path[-1]]:
                cand = nb(path[-1])
                nxt = cand[cand != path[-2]]
                if not len(nxt):
                    break
                path.append(int(nxt[0]))
            seen.add((path[-1], path[-2]))
            if isJ[path[-1]]:
                edges.append((int(ln), int(lab[path[-1]]),
                              np.vstack([nodes[ln], V[path[1:-1]].astype(float), nodes[lab[path[-1]]]])))
    return nodes, edges
