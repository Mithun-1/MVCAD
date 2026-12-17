"""Thin side-view slab: raw MIP, mask outline and full-resolution centrelines (from the VTK).
usage: python side_check.py <work_dir> <network_dir> y0 y1"""
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy import ndimage

work, net = Path(sys.argv[1]), Path(sys.argv[2])
y0, y1 = int(sys.argv[3]), int(sys.argv[4])
mask = np.load(work / "vessel_mask_1um.npy")
raw = ndimage.gaussian_filter(np.load(work / "raw_vessel_channel_1um.npy").astype(np.float32), 0.7)
txt = (net / "network_centerlines.vtk").read_text().split("\n")
i = next(k for k, l in enumerate(txt) if l.startswith("POINTS"))
n = int(txt[i].split()[1])
pts = np.array([list(map(float, l.split())) for l in txt[i + 1:i + 1 + n]])        # x, y, -depth
j = next(k for k, l in enumerate(txt) if l.startswith("LINES"))
m = int(txt[j].split()[1])
lines = [list(map(int, l.split()))[1:] for l in txt[j + 1:j + 1 + m]]

fig, ax = plt.subplots(2, 1, figsize=(16, 15))
img = raw[:, y0:y1, :].max(1)
lo, hi = np.percentile(img, [1, 99.7])
for a in ax:
    a.imshow(np.clip((img - lo) / (hi - lo), 0, 1), cmap="gray", aspect="equal")
ax[1].contour(mask[:, y0:y1, :].max(1), levels=[0.5], colors="#ff4040", linewidths=0.6)
for L in lines:
    Q = pts[L]
    inside = (Q[:, 1] >= y0) & (Q[:, 1] < y1)
    if inside.sum() >= 1:
        Qn = Q.copy(); Qn[~inside] = np.nan
        ax[1].plot(Qn[:, 0], -Qn[:, 2], color="#00e5ff", lw=0.9)
        ax[1].plot(Q[inside, 0], -Q[inside, 2], ".", color="#00e5ff", ms=1.5)
ax[0].set_title(f"Raw vessel channel, max projection over y = {y0}-{y1} µm")
ax[1].set_title("Same slab: mask outline (red) and full-resolution centrelines inside the slab (cyan)")
fig.tight_layout()
fig.savefig(net / f"side_check_y{y0}-{y1}.png", dpi=90)
