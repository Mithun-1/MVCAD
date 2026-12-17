# Per-slice brightness and slice-to-slice xy shift of the raw crop, to find the 50 um section boundaries
# and any step offsets between physical sections.  Writes work/slices.csv
import os, numpy as np, pandas as pd
from scipy import ndimage as ndi
from skimage.registration import phase_cross_correlation
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
A = np.load(os.path.join(ROOT, 'raw', 'crop.npy'), mmap_mode='r')
S0 = 1404
rows = []
prev = None
for k in range(A.shape[0]):
    im = np.asarray(A[k], np.float32)
    c = im[200:1480, 200:1450]
    med, p99, p999 = np.percentile(c[::2, ::2], [50, 99, 99.9])
    hp = c - ndi.gaussian_filter(c, 8)
    sh = (np.nan, np.nan); err = np.nan
    if prev is not None:
        s, e, _ = phase_cross_correlation(prev, hp, upsample_factor=4, normalization=None)
        sh = s; err = e
        cc = np.corrcoef(prev[::2, ::2].ravel(), hp[::2, ::2].ravel())[0, 1]
    else:
        cc = np.nan
    rows.append(dict(slice=S0 + k, med=med, p99=p99, p999=p999, dr=sh[0], dc=sh[1], corr=cc, zero=float((im == 0).mean())))
    prev = hp
D = pd.DataFrame(rows)
D.to_csv(os.path.join(ROOT, 'work', 'slices.csv'), index=False)
pd.set_option('display.width', 200); pd.set_option('display.max_rows', 300)
print(D.round(3).to_string())
