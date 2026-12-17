"""Segment the vessel lumen (Texas Red plasma, channel 2) from the raw Fig 1a z-stack.

Steps (after Cruz Hernandez et al. 2019 Methods, adapted for depth attenuation):
 1. take channel 2 (odd TIFF pages), resample x,y to 1 um -> 1 um isotropic volume (z step is 1 um)
 2. 3D Gaussian smoothing (sigma 1 um)
 3. per-plane background removal: white top-hat with a 41 um square (keeps vessels up to ~40 um wide)
 4. per-plane contrast normalisation (robust vessel brightness, smoothed over depth) so deep planes count
 5. hysteresis threshold (high = Otsu, low = 0.5 x Otsu), close 1 um gaps (RBC shadows), fill enclosed cavities
 6. drop connected objects smaller than 1000 um^3

usage: python seg_vessels.py <stack.tif> <out_dir>
"""
import sys
import time
from pathlib import Path

import numpy as np
import tifffile
from scipy import ndimage
from skimage.filters import apply_hysteresis_threshold, threshold_otsu

UM_PX = 560 / 1024        # raw x,y pixel size (field ~560 um; see notes)
t0 = time.time()
stack, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)


def log(msg):
    print(f"[{time.time() - t0:6.0f}s] {msg}", flush=True)


# 1. channel 2 at 1 um isotropic
with tifffile.TiffFile(stack) as t:
    nz = len(t.pages) // 2
    zoom = UM_PX / 1.0
    first = ndimage.zoom(t.pages[1].asarray().astype(np.float32), zoom, order=1)
    vol = np.empty((nz,) + first.shape, np.float32)
    vol[0] = first
    for z in range(1, nz):
        vol[z] = ndimage.zoom(t.pages[2 * z + 1].asarray().astype(np.float32), zoom, order=1)
log(f"volume (z,y,x) at 1 um: {vol.shape}")
np.save(out / "raw_vessel_channel_1um.npy", vol.astype(np.uint16))

# 2. smooth
vol = ndimage.gaussian_filter(vol, 1.0)
log("smoothed")

# 3. background: per-plane grey opening (rolling-ball-like), lightly blurred
for z in range(nz):
    bg = ndimage.grey_opening(vol[z], size=(41, 41))
    vol[z] -= ndimage.gaussian_filter(bg, 5)
np.maximum(vol, 0, out=vol)
log("background removed")

# 4. depth normalisation: scale each plane by its bright-structure level, smoothed over 15 um
level = np.array([np.percentile(vol[z], 99) for z in range(nz)])
level = ndimage.uniform_filter1d(level, 15, mode="nearest")
vol /= level[:, None, None]
log(f"normalised (plane 99th-pct level: top {level[:10].mean():.1f}, mid {level[nz // 2]:.1f}, deep {level[-10:].mean():.1f})")

# 5. threshold
sample = vol[::3, ::3, ::3].ravel()
hi = threshold_otsu(sample)
mask = apply_hysteresis_threshold(vol, 0.5 * hi, hi)
log(f"hysteresis threshold low={0.5 * hi:.3f} high={hi:.3f}: {mask.mean() * 100:.2f}% of voxels")
mask = ndimage.binary_closing(mask, structure=ndimage.generate_binary_structure(3, 1), iterations=1)
mask = ndimage.binary_fill_holes(mask)
log(f"closed + filled: {mask.mean() * 100:.2f}%")

# 6. remove specks
lab, n = ndimage.label(mask)
sizes = np.bincount(lab.ravel())
keep = sizes >= 1000
keep[0] = False
mask = keep[lab]
del lab
log(f"objects kept: {keep.sum()} of {n}; vessel fraction {mask.mean() * 100:.2f}%  "
    f"(largest object = {sizes[1:].max() / max(mask.sum(), 1) * 100:.0f}% of vessel voxels)")

np.save(out / "vessel_mask_1um.npy", mask)
np.save(out / "vessel_normalised_1um.npy", vol.astype(np.float16))

# quick diameter sanity check: 2x distance-to-wall at local ridge points of the mask
edt = ndimage.distance_transform_edt(mask)
ridge = mask & (edt == ndimage.maximum_filter(edt, size=3)) & (edt >= 1)
diam = 2 * edt[ridge]
log(f"diameter at ridge points: median {np.median(diam):.1f} um, 25-75% {np.percentile(diam, 25):.1f}-"
    f"{np.percentile(diam, 75):.1f} um, 95% {np.percentile(diam, 95):.1f} um (paper capillaries ~6 um)")
for z0 in range(0, nz, 50):
    sl = slice(z0, z0 + 50)
    print(f"   depth {z0:3d}-{min(z0 + 50, nz):3d} um: vessel fraction {mask[sl].mean() * 100:5.2f}%")
