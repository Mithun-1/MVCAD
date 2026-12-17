"""Distance to wall (edt.npy, float16) and 1 um skeleton (skel.npy, bool) of mask.npy, in overlapping slabs.
The skeleton of each slab is kept only in its core; the margin (40 um) is wider than the widest vessel radius so the
thinning near a slab border sees the whole vessel."""
import time, numpy as np
from scipy import ndimage as ndi
from skimage.morphology import skeletonize
from chunks import *
t0 = time.time()
def log(*a): print('[%5.0fs]' % (time.time() - t0), *a, flush=True)
M = load('mask.npy')
E = new('edt.npy', np.float16)
for a, b, lo, hi in slabs(100, 50):
    m = np.asarray(M[lo:hi])
    # outside the volume counts as vessel continuing (edge padding), as in BG1-2 s0_volume.py
    e = ndi.distance_transform_edt(np.pad(m, 1, mode='edge'))[1:-1, 1:-1, 1:-1]
    E[a:b] = e[a - lo:b - lo].astype(np.float16)
log('edt done, max', float(np.max([np.asarray(E[k]).max() for k in range(0, N, 25)])))
E.flush()
K = new('skel.npy', bool)
for a, b, lo, hi in slabs(80, 40):
    m = np.asarray(M[lo:hi])
    sm = ndi.gaussian_filter(m.astype(np.float32), 0.7) > 0.5            # smooth wall bumps (network.py)
    sk = skeletonize(np.pad(sm, 1, mode='edge')).astype(bool)[1:-1, 1:-1, 1:-1]
    K[a:b] = sk[a - lo:b - lo]
    log('skeleton', a, int(sk[a - lo:b - lo].sum()))
K.flush()
