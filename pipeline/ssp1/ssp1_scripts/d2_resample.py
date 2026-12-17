# Resample the raw crop to 1 um voxels in the SSp1 box frame.
# Array order is (s, r, c) as in BG1-2:  s = y (depth, voxel centre y = s+0.5),
#                                        r = 1000 - z (z = 999.5 - r),  c = x (x = c+0.5)
# so model frame (box grown 10 um on x and z) is X = c+10.5, Y = s+0.5, Z = 1009.5-r.
# Image point P = (col,row,zum) = o + ex*(x-500) + ey*y + ez*(z-500), zum = 5*(slice-1450)+2.5
# Per-slice gain and xy shift from work/slice_corr.csv (columns slice,gain,dr,dc) are applied if present.
# Output: work/vol.npy float16 (1000,1000,1000), brightness relative to the slice level.
import os, sys, numpy as np, pandas as pd
from scipy import ndimage as ndi
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
A = np.load(os.path.join(ROOT, 'raw', 'crop.npy'), mmap_mode='r')
S0, R0, C0 = 1404, 1780, 1580
o = np.array([2041.9449, 2257.6169, 506.7037])
ex = np.array([0.70224310, -0.71180529, 0.01370626])
ey = np.array([0.69818893, 0.68478914, -0.20879669])
ez = np.array([0.13923669, 0.15619559, 0.97786302])
N = 1000
corr = os.path.join(ROOT, 'work', 'slice_corr.csv')
ns = A.shape[0]
gain = np.ones(ns); dr = np.zeros(ns); dc = np.zeros(ns)
if os.path.exists(corr):
    C = pd.read_csv(corr).set_index('slice')
    k = np.arange(S0, S0 + ns)
    gain = C.loc[k, 'gain'].values; dr = C.loc[k, 'dr'].values; dc = C.loc[k, 'dc'].values
    print('using slice corrections: gain', gain.min().round(3), gain.max().round(3), 'shift max', np.abs(dr).max(), np.abs(dc).max())
out = np.lib.format.open_memmap(os.path.join(ROOT, 'work', 'vol.npy'), 'w+', np.float16, (N, N, N))
x = np.arange(N) + 0.5
z = 999.5 - np.arange(N)
SL = 20
for s0 in range(0, N, SL):
    y = np.arange(s0, s0 + SL) + 0.5
    Y, Zr, X = np.meshgrid(y, z, x, indexing='ij')          # (s,r,c)
    P = o + (X[..., None] - 500) * ex + Y[..., None] * ey + (Zr[..., None] - 500) * ez
    col = P[..., 0] - C0; row = P[..., 1] - R0; sl = (P[..., 2] - 2.5) / 5 + 1450 - S0
    k0 = max(int(np.floor(sl.min())) - 1, 0); k1 = min(int(np.ceil(sl.max())) + 2, ns)
    r0 = max(int(np.floor(row.min())) - 4, 0); r1 = min(int(np.ceil(row.max())) + 5, A.shape[1])
    c0 = max(int(np.floor(col.min())) - 4, 0); c1 = min(int(np.ceil(col.max())) + 5, A.shape[2])
    B = np.empty((k1 - k0, r1 - r0, c1 - c0), np.float32)
    for k in range(k0, k1):
        im = np.asarray(A[k, r0:r1, c0:c1], np.float32) * gain[k]
        if dr[k] or dc[k]:
            im = ndi.shift(im, (dr[k], dc[k]), order=1, mode='nearest')
        B[k - k0] = im
    v = ndi.map_coordinates(B, [sl - k0, row - r0, col - c0], order=1, mode='nearest')
    out[s0:s0 + SL] = v.astype(np.float16)
    print(s0, B.shape, round(float(v.mean()), 1), flush=True)
out.flush()
print('done')
