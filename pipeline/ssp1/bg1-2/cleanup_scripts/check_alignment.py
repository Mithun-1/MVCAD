"""Does the extracted centreline network line up with the raw image?

usage: python check_alignment.py <work_dir> <network_dir>
"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import ndimage

work, net = Path(sys.argv[1]), Path(sys.argv[2])
mask = np.load(work / "vessel_mask_1um.npy")
raw = ndimage.gaussian_filter(np.load(work / "raw_vessel_channel_1um.npy").astype(np.float32), 0.7)
edt = ndimage.distance_transform_edt(mask).astype(np.float32)
nz, ny, nx = mask.shape
pts = pd.read_csv(net / "network_centerline_points.csv")
seg = pd.read_csv(net / "network_segments.csv", keep_default_na=False, na_values=[""])
P = pts[["depth_um", "y_um", "x_um"]].to_numpy(float)
iz = np.clip(np.round(P).astype(int), 0, [nz - 1, ny - 1, nx - 1])

# tangents per segment
T = np.zeros_like(P)
for s, g in pts.groupby("seg_id").indices.items():
    Q = P[g]
    T[g] = np.gradient(Q, axis=0) if len(Q) > 1 else [1, 0, 0]
T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-6)
ref = np.where(np.abs(T[:, 0:1]) < 0.9, np.array([[1.0, 0, 0]]), np.array([[0, 1.0, 0]]))
u = np.cross(T, ref); u /= np.linalg.norm(u, axis=1, keepdims=True)
v = np.cross(T, u)

# 1. inside the vessel?
inside = mask[tuple(iz.T)]
# 2. centring: half-max edge on 6 opposite ray pairs in the cross-section; offset = half the difference
ANG = np.linspace(0, np.pi, 6, endpoint=False)
R = np.arange(0, 20.01, 0.25)
off = np.full(len(P), np.nan)
rad = np.full(len(P), np.nan)
ctr = np.full(len(P), np.nan)
CH = 15000
for c0 in range(0, len(P), CH):
    p, uu, vv = P[c0:c0 + CH], u[c0:c0 + CH], v[c0:c0 + CH]
    d = np.cos(ANG)[None, :, None] * uu[:, None] + np.sin(ANG)[None, :, None] * vv[:, None]
    dirs = np.concatenate([d, -d], 1)                                           # (n,12,3), pair i <-> i+6
    co = p[:, None, None, :] + dirs[:, :, None, :] * R[None, None, :, None]
    prof = ndimage.map_coordinates(raw, co.reshape(-1, 3).T, order=1, mode="nearest").reshape(co.shape[:3])
    peak = prof[:, :, :3].max(2, keepdims=True)
    bg = prof.min(2, keepdims=True)
    half = bg + 0.5 * (peak - bg)
    below = prof < half
    has = below.any(2)
    k = np.clip(below.argmax(2), 1, len(R) - 1)
    p1 = np.take_along_axis(prof, (k - 1)[..., None], 2)[..., 0]
    p2 = np.take_along_axis(prof, k[..., None], 2)[..., 0]
    r = R[k - 1] + (p1 - half[..., 0]) / np.maximum(p1 - p2, 1e-6) * 0.25
    lateral = np.abs(dirs[:, :, 0]) < 0.6
    r = np.where(has & lateral, r, np.nan)
    pair_off = np.abs(r[:, :6] - r[:, 6:]) / 2
    with np.errstate(all="ignore"):
        off[c0:c0 + CH] = np.nanmax(np.where(np.isfinite(pair_off), pair_off, np.nan), 1)
        rad[c0:c0 + CH] = np.nanmedian(r, 1)
    # 3. contrast: centreline brightness vs ring at 1.5 x radius + 2 um
    rr = np.nan_to_num(rad[c0:c0 + CH], nan=3.0)[:, None, None] * 1.5 + 2
    ring = p[:, None, :] + dirs * rr[:, :, 0][:, :, None]
    ring_i = ndimage.map_coordinates(raw, ring.reshape(-1, 3).T, order=1, mode="nearest").reshape(ring.shape[:2])
    ctr[c0:c0 + CH] = prof[:, 0, 0] / np.maximum(np.median(ring_i, 1), 1e-6)

# 4. coverage of the segmented vessel by the network (distance to nearest centreline <= local radius + 2 um)
cl = np.zeros_like(mask)
dense = []
for s, g in pts.groupby("seg_id").indices.items():
    Q = P[g]
    for a, b in zip(Q[:-1], Q[1:]):
        n = max(int(np.linalg.norm(b - a) / 0.5), 1)
        dense.append(a + (b - a) * np.linspace(0, 1, n + 1)[:, None])
dense = np.vstack(dense)
di = np.clip(np.round(dense).astype(int), 0, [nz - 1, ny - 1, nx - 1])
cl[tuple(di.T)] = True
dcl, ind = ndimage.distance_transform_edt(~cl, return_indices=True)
local_r = edt[ind[0], ind[1], ind[2]]                       # radius at the nearest centreline voxel
covered = mask & (dcl <= local_r + 2)
del ind

res = {
    "centreline_points": int(len(P)),
    "inside_vessel_mask_pct": round(float(inside.mean() * 100), 1),
    "median_offset_from_cross_section_centre_um": round(float(np.nanmedian(off)), 2),
    "p90_offset_um": round(float(np.nanpercentile(off, 90)), 2),
    "median_offset_relative_to_radius": round(float(np.nanmedian(off / rad)), 2),
    "median_centreline_to_ring_brightness_ratio": round(float(np.nanmedian(ctr)), 2),
    "points_brighter_than_surroundings_pct": round(float(np.mean(ctr > 1.2) * 100), 1),
    "segmented_vessel_voxels_covered_pct": round(float(covered.sum() / mask.sum() * 100), 1),
}
for z0 in range(0, nz, 50):
    s = slice(z0, z0 + 50)
    res[f"covered_pct_depth_{z0}_{min(z0 + 50, nz)}"] = round(float(covered[s].sum() / max(mask[s].sum(), 1) * 100), 1)
dep = P[:, 0]
for z0 in range(0, nz, 100):
    m = (dep >= z0) & (dep < z0 + 100)
    res[f"median_offset_um_depth_{z0}_{z0 + 100}"] = round(float(np.nanmedian(off[m])), 2)
(net / "alignment_check.json").write_text(json.dumps(res, indent=2))
print(json.dumps(res, indent=2))

# figure: metrics + where the segmented vessel is not covered + orthogonal slab overlays
fig = plt.figure(figsize=(22, 13))
gs = fig.add_gridspec(2, 4)
a = fig.add_subplot(gs[0, 0])
a.hist(off[np.isfinite(off)], bins=np.arange(0, 6.1, 0.2), color="#4c72b0")
a.axvline(np.nanmedian(off), color="k", ls="--")
a.set_xlabel("centreline offset from cross-section centre (µm)"); a.set_ylabel("sample points")
a.set_title(f"Centring: median {np.nanmedian(off):.2f} µm\n(worst of 6 lateral directions per point)")
a = fig.add_subplot(gs[0, 1])
a.hist(np.clip(ctr, 0, 8), bins=np.arange(0, 8.1, 0.2), color="#55a868")
a.axvline(1, color="k", ls=":")
a.set_xlabel("brightness on centreline / brightness just outside wall"); a.set_title(
    f"Contrast: {np.mean(ctr > 1.2) * 100:.0f}% of points clearly brighter than surroundings")
a = fig.add_subplot(gs[0, 2:])
miss = (mask & ~covered).max(0); hit = covered.max(0)
a.imshow(np.dstack([miss & ~hit, hit * 0.8, cl.max(0)]).astype(float))
a.set_title(f"Top view: green = vessel covered by network, red = segmented vessel with no centreline, blue = centrelines "
            f"({res['segmented_vessel_voxels_covered_pct']}% covered)", fontsize=10)
a.set_axis_off()
lc = dict(color="#00e5ff", lw=0.6)
for j, (y0, y1) in enumerate([(150, 170), (380, 400)]):
    a = fig.add_subplot(gs[1, 2 * j:2 * j + 2])
    img = raw[:, y0:y1, :].max(1)
    lo, hi = np.percentile(img, [1, 99.7])
    a.imshow(np.clip((img - lo) / (hi - lo), 0, 1), cmap="gray", aspect="auto")
    for s, g in pts.groupby("seg_id").indices.items():
        Q = P[g]
        m = (Q[:, 1] >= y0) & (Q[:, 1] < y1)
        if m.sum() >= 2:
            Qn = Q.copy(); Qn[~m] = np.nan
            a.plot(Qn[:, 2], Qn[:, 0], **lc)
    a.set_title(f"Side view: 20 µm slab (y {y0}-{y1} µm) of the raw vessel channel with centrelines (cyan)")
    a.set_xlabel("x (µm)"); a.set_ylabel("depth (µm)")
fig.tight_layout()
fig.savefig(net / "network_alignment_check.png", dpi=95)
print("figure written")
