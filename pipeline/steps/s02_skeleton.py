"""Step 2a (guide step 2): mask -> voxel skeleton graph on a 0.5 um raster, so one lumen gives one path.

    python -m pipeline.steps.s02_skeleton CASE

The soft mask is upsampled 2x, smoothed by --smooth um (default 1.0: wall bumps; 0.7 left 724 bump branches on
one in vivo scan against 441), thresholded at 0.5, holes filled and 2-voxel gaps
closed; pieces under 200 um3 go. Writes work/skel_raw.npz and stage 02_skeleton (raw centerlines).
Safety net: 3D thinning (Lee) can delete a whole branch whose cross-section is the same along it (seen on synthetic
masks: a perfectly straight, axis-aligned tube). If mask parts thicker than 1.5 um lie farther than r + 2.5 um from
the skeleton (r: wall distance at the nearest skeleton point), the thinning is repeated with a +-0.01 dither of the smoothed mask and the better result kept.
Memory: about 40 bytes per 1 um voxel of the volume (8 sub-voxels). Ported from cfd_model/scripts/a1_skeleton.py.
Big volumes (pipeline/bigvol.py, about 1 mm3): the same, block by block with 24 um margins in worker processes
(MVCAD_WORKERS, default 3), about 4 GB per worker at 980^3. The skeleton voxels are kept in work/skel_vox.npy and used
again while the mask is older. Instead of thinning twice, a path is traced through each thin vessel left empty.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi

from .. import bigvol as bv
from .. import netgraph as ng
from ..common import Case, Log, load_volume, mc, plen, save, step_main
from ..stageio import net_polylines

ID, TITLE = '02_skeleton', 'Centerline extraction (raw skeleton)'
U = 2


def add_args(ap):
    ap.add_argument('--smooth', type=float, default=1.0, help='smoothing before thinning, um (sigma)')
    pass


def lost_parts(sk, mask, edt, margin=2.5, min_vox=60):
    """volumes (um3) of mask pieces thicker than 1.5 um that lie farther than r + margin from the skeleton.
    sk: the skeleton on the 1/U raster, as a bool volume or as voxel coordinates (N x 3)"""
    from scipy.spatial import cKDTree
    S = ((np.argwhere(sk) if sk.ndim == 3 else np.asarray(sk)) + .5) / U - .5
    V = np.argwhere(mask)
    if not len(S):
        return [int(mask.sum())]
    Rs = edt[tuple(np.clip(np.round(S).astype(int), 0, np.array(edt.shape) - 1).T)]   # vessel radius at the skeleton
    d, i = cKDTree(S).query(V, distance_upper_bound=40, workers=-1)
    far = ~np.isfinite(d) | (d > Rs[np.minimum(i, len(S) - 1)] + margin)
    F = np.zeros(mask.shape, bool)
    F[tuple(V[far].T)] = True
    lab, n = ndi.label(F)
    if not n:
        return []
    sz = np.bincount(lab.ravel())[1:]
    mx = ndi.maximum(edt, lab, index=np.arange(1, n + 1))
    return [int(v) for v, m in zip(sz, mx) if v >= min_vox and m >= 1.5]


def tube(soft, smooth=1.0, dither=0.0):
    """the mask thinning works on: soft mask upsampled U x, smoothed by `smooth` um (sigma), thresholded at 0.5
    (with a +-dither noise), holes filled, 2-voxel gaps closed, pieces under 200 um3 dropped. Returns (tube, parts)."""
    from skimage.morphology import ball
    sm = ndi.gaussian_filter(ndi.zoom(soft, U, order=1), U * smooth)
    t = sm >= 0.5 if not dither else sm + dither * np.random.default_rng(0).uniform(-1, 1, sm.shape).astype(np.float32) >= 0.5
    del sm
    t = ndi.binary_fill_holes(t)
    t = ndi.binary_closing(t, ball(2)) | t
    lab, n = ndi.label(t)
    k = np.bincount(lab.ravel()) >= 200 * U ** 3
    k[0] = False
    return k[lab], int(k.sum())


def run(case: Case, args=None):
    from skimage.morphology import skeletonize
    log = Log(case, ID)
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE) as st:
        shape = np.load(case.w('soft.npy'), mmap_mode='r').shape
        if bv.is_big(shape):
            log('big volume', shape, ': slab by slab')
            vox, soft = case.w('skel_vox.npy'), case.w('soft.npy')
            if vox.exists() and vox.stat().st_mtime > soft.stat().st_mtime:      # the long part, kept from an earlier run
                sk = np.load(vox)
                log('skeleton voxels', len(sk), 'from work/skel_vox.npy (newer than the mask)')
            else:
                sk, nt = bv.thin_slabs(soft, shape, U, log=log)
                np.save(vox, sk)
                log('tube voxels', nt, 'skeleton voxels', len(sk))
            mask, edt = load_volume(case, 'mask', 'edt')
            sk, lost = bv.trace_lost(sk, mask, edt, U, log=log)
            del mask, edt
            st.stats(lost_mask_parts=len(lost))
            nodes, edges = bv.skel_graph_points(sk, tuple(n * U for n in shape))
            nodes = {k: (v + .5) / U - .5 for k, v in nodes.items()}
            edges = [(a, b, (p + .5) / U - .5) for a, b, p in edges]
            L = sum(plen(p) for *_, p in edges) / 1000
            log('raw skeleton graph', len(nodes), 'nodes', len(edges), 'edges', round(L, 2), 'mm')
            G = ng.Net(nodes, edges)
            save(case.w('skel_raw.npz'), G.to_dict())
            st.centerlines(net_polylines(G, fr), nodes=len(nodes), edges=len(edges), length_mm=round(L, 2))
            log.close()
            return
        V = load_volume(case, 'soft')
        smooth = getattr(args, 'smooth', 1.0)

        def thin(dither=0.0):
            t, parts = tube(V, smooth, dither)
            log('tube voxels', int(t.sum()), 'parts', parts)
            return skeletonize(t)
        sk = thin()
        log('skeleton voxels', int(sk.sum()))
        mask, edt = load_volume(case, 'mask', 'edt')
        lost = lost_parts(sk, mask, edt)
        if lost:
            log('thinning lost %d mask parts (%d um3); trying again with a dithered threshold' % (len(lost), sum(lost)))
            sk2 = thin(0.01)
            lost2 = lost_parts(sk2, mask, edt)
            log('dithered: lost %d parts (%d um3)' % (len(lost2), sum(lost2)))
            if sum(lost2) < sum(lost):
                sk, lost = sk2, lost2
        del V
        st.stats(lost_mask_parts=len(lost))
        nodes, edges = ng.skel_graph(sk)
        nodes = {k: (v + .5) / U - .5 for k, v in nodes.items()}
        edges = [(a, b, (p + .5) / U - .5) for a, b, p in edges]
        L = sum(plen(p) for *_, p in edges) / 1000
        log('raw skeleton graph', len(nodes), 'nodes', len(edges), 'edges', round(L, 2), 'mm')
        G = ng.Net(nodes, edges)
        save(case.w('skel_raw.npz'), G.to_dict())
        st.centerlines(net_polylines(G, fr), nodes=len(nodes), edges=len(edges), length_mm=round(L, 2))
    log.close()


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
