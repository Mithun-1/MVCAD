"""Segment the vessel lumen of work/vol.npy, slab by slab (BG1-2 seg_vessels.py / s0_volume.py adapted to STPT):
 1. 3D Gaussian sigma 1 um                                   -> sm1.npy (float16, also used later as the image)
 2. background per depth plane (y): grey opening of 100 um on a 4x coarser plane, blurred 5 um, subtracted
 3. normalisation: one level, the median over y>=200 of the plane 99th percentile inside tissue (STPT has no depth fall-off)
 4. hysteresis threshold (high Otsu, low 0.5 Otsu), 6-connected
 5. close 1 um gaps, fill enclosed cavities, drop objects < 1000 um^3       -> mask.npy (bool), norm.npy (float16)
"""
import time, numpy as np
from scipy import ndimage as ndi
from skimage.filters import threshold_otsu
from chunks import *
t0 = time.time()
def log(*a): print('[%5.0fs]' % (time.time() - t0), *a, flush=True)
V = load('vol.npy')
import sys
stage = sys.argv[1] if len(sys.argv) > 1 else 'all'
if stage in ('all', 'bg'):
    sm = new('sm1.npy', np.float16); bg = new('bgsub.npy', np.float16)
    for a, b, lo, hi in slabs(50, 6):
        x = ndi.gaussian_filter(np.asarray(V[lo:hi]).astype(np.float32), 1.0)[a - lo:b - lo]
        sm[a:b] = x.astype(np.float16)
        for k in range(len(x)):
            p = x[k]; q = ndi.zoom(p, 0.25, order=1)
            o = ndi.grey_opening(q, size=(25, 25)); o = ndi.zoom(o, (p.shape[0] / o.shape[0], p.shape[1] / o.shape[1]), order=1)
            x[k] = np.maximum(p - ndi.gaussian_filter(o, 5), 0)
        bg[a:b] = x.astype(np.float16)
        log('bg', a)
    sm.flush(); bg.flush()
if stage in ('all', 'norm'):
    bg = load('bgsub.npy'); sm = load('sm1.npy')
    lev = np.zeros(N); tis = np.zeros(N)
    for k in range(N):
        p = np.asarray(bg[k, ::2, ::2], np.float32); s = np.asarray(sm[k, ::2, ::2], np.float32)
        t = s > 250                      # tissue (outside the brain the raw is 0 or very dark)
        tis[k] = t.mean(); lev[k] = np.percentile(p[t], 99) if t.mean() > .05 else np.nan
    ok = tis > .9; first = int(np.argmax(ok)); log('first plane with >90% tissue', first)
    # STPT images every section at the same optical depth, so there is no fall-off with cortical depth: the plane level
    # below y 200 is flat to +-12% (vessel density), and above it the pial vessels inflate it.  Use one level for all.
    level = np.full(N, np.nanmedian(lev[200:]))
    np.save(path('level.npy'), np.c_[lev, tis, level])
    log('level top/mid/deep', level[first + 60].round(1), level[500].round(1), level[-10:].mean().round(1))
    nm = new('norm.npy', np.float16)
    for a, b, _, _ in slabs(100, 0): nm[a:b] = (np.asarray(bg[a:b], np.float32) / level[a:b, None, None]).astype(np.float16)
    nm.flush()
    smp = np.asarray(nm[::3, ::3, ::3], np.float32).ravel(); hi = threshold_otsu(smp[smp > 0.05]); np.save(path('thr.npy'), hi)
    log('otsu', hi)
if stage in ('all', 'thr'):
    nm = load('norm.npy'); hi = float(sys.argv[2]) if len(sys.argv) > 2 else float(np.load(path('thr.npy'))); lo_f = float(sys.argv[3]) if len(sys.argv) > 3 else .5
    n, root, size = label(lambda a, b: np.asarray(nm[a:b], np.float32) > lo_f * hi, 'lab.npy')
    has = np.zeros(n + 1, bool); lab = load('lab.npy')
    for a, b, _, _ in slabs(100, 0):
        l = root[np.asarray(lab[a:b])]; h = np.asarray(nm[a:b], np.float32) > hi; has[np.unique(l[h])] = True
    has[0] = False; log('hysteresis: low components', n, 'kept', has[root].sum() if False else int(has.sum()))
    m1 = new('mask1.npy', bool)
    for a, b, _, _ in slabs(100, 0): m1[a:b] = has[root[np.asarray(lab[a:b])]]
    m1.flush(); log('mask after hysteresis %.2f%%' % (100 * np.mean([m1[k].mean() for k in range(0, N, 10)])))
if stage in ('all', 'clean'):
    m1 = load('mask1.npy'); st = ndi.generate_binary_structure(3, 1)
    m2 = new('mask2.npy', bool)
    for a, b, lo, hi in slabs(100, 2):
        x = ndi.binary_closing(np.pad(np.asarray(m1[lo:hi]), 1), st)[1:-1, 1:-1, 1:-1]
        m2[a:b] = x[a - lo:b - lo] | np.asarray(m1[a:b])
    m2.flush()
    # cavities: background components that do not touch the outside of the volume
    n, root, size = label(lambda a, b: ~np.asarray(m2[a:b]), 'lab_bg.npy')
    lab = load('lab_bg.npy'); outside = np.zeros(n + 1, bool)
    for a, b, _, _ in slabs(100, 0):
        l = root[np.asarray(lab[a:b])]
        for f in (l[:, 0], l[:, -1], l[:, :, 0], l[:, :, -1]): outside[np.unique(f)] = True
        if a == 0: outside[np.unique(l[0])] = True
        if b == N: outside[np.unique(l[-1])] = True
    log('background parts', int((size[:n + 1] > 0).sum()), 'enclosed', int(((size > 0) & ~outside).sum() - 1))
    for a, b, _, _ in slabs(100, 0):
        l = root[np.asarray(lab[a:b])]; m2[a:b] = np.asarray(m2[a:b]) | ((l > 0) & ~outside[l])
    m2.flush()
    n, root, size = label(lambda a, b: np.asarray(m2[a:b]), 'lab_obj.npy')
    keep = size >= 1000; keep[0] = False
    mk = new('mask.npy', bool); lab = load('lab_obj.npy')
    for a, b, _, _ in slabs(100, 0): mk[a:b] = keep[root[np.asarray(lab[a:b])]]
    mk.flush()
    big = np.sort(size[1:])[::-1]
    log('objects', int((size[1:] > 0).sum()), 'kept', int(keep.sum()), 'largest share %.1f%%' % (100 * big[0] / size[keep].sum()),
        'vessel fraction %.2f%%' % (100 * size[keep].sum() / N ** 3))
    for y0 in range(0, N, 100): log('  y %d-%d vessel fraction %.2f%%' % (y0, y0 + 100, 100 * np.asarray(mk[y0:y0 + 100:4]).mean()))
