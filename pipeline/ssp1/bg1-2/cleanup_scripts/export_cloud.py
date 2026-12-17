"""Export the segmented vessel mask as point clouds + an interactive 3D viewer + static renders.

Outputs in <out_dir>:
  vessels_all_voxels.ply      every vessel voxel (1 um grid), x y z in um, depth, intensity, radius_um
  vessels_surface.ply         only voxels on the vessel wall (lighter, shows tube shape)
  vessel_mask_1um.tif         binary mask stack (z, y, x), 1 um voxels, for Fiji / Imaris / ParaView
  vessels_3D_viewer.html      rotatable WebGL viewer (subsampled surface points)
  vessels_3D_renders.png      static views (top, side, oblique)
  segmentation_check.png      raw vs mask at several depths

usage: python export_cloud.py <work_dir> <out_dir>
"""
import base64
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import tifffile
from scipy import ndimage

work, out = Path(sys.argv[1]), Path(sys.argv[2])
mask = np.load(work / "vessel_mask_1um.npy")
raw = np.load(work / "raw_vessel_channel_1um.npy", mmap_mode="r")
nz, ny, nx = mask.shape
print("mask", mask.shape, f"{mask.sum():,} vessel voxels")

# radius: distance to wall, then spread the centreline value across each tube cross-section
edt = ndimage.distance_transform_edt(mask).astype(np.float32)
# centreline (ridge) voxels = local maxima of distance-to-wall; each vessel voxel takes the radius of its
# nearest centreline voxel. Done in overlapping z-chunks to limit memory.
ridge = mask & (edt == ndimage.maximum_filter(edt, size=3)) & (edt >= 1)
radius = np.zeros_like(edt)
CH, PAD = 50, 15
for z0 in range(0, nz, CH):
    a, b = max(z0 - PAD, 0), min(z0 + CH + PAD, nz)
    _, ind = ndimage.distance_transform_edt(~ridge[a:b], return_indices=True)
    r = edt[a:b][ind[0], ind[1], ind[2]]
    radius[z0:min(z0 + CH, nz)] = r[z0 - a:z0 - a + min(CH, nz - z0)]
    del ind, r
radius = np.where(mask, radius, 0).astype(np.float32)   # approx local vessel radius (um) at every vessel voxel
rr = radius[ridge]
print(f"centreline radius: median {np.median(rr):.1f} um, 95th pct {np.percentile(rr, 95):.1f} um")

surface = mask & ~ndimage.binary_erosion(mask)


def write_ply(path, sel):
    z, y, x = np.nonzero(sel)
    rec = np.empty(len(x), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
                                  ("intensity", "<f4"), ("radius_um", "<f4")])
    rec["x"], rec["y"], rec["z"] = x, y, -z.astype(np.float32)          # z up, surface at 0
    rec["intensity"] = raw[z, y, x]
    rec["radius_um"] = radius[z, y, x]
    hdr = ("ply\nformat binary_little_endian 1.0\n"
           "comment Cruz Hernandez et al. 2019 Fig 1a, mouse 745, vessel channel segmented; units um, "
           "z = -depth below first imaged plane\n"
           f"element vertex {len(rec)}\n"
           "property float x\nproperty float y\nproperty float z\n"
           "property float intensity\nproperty float radius_um\nend_header\n")
    with open(path, "wb") as f:
        f.write(hdr.encode())
        f.write(rec.tobytes())
    print(f"{path.name}: {len(rec):,} points, {path.stat().st_size / 1e6:.0f} MB")
    return x, y, z


write_ply(out / "vessels_all_voxels.ply", mask)
sx, sy, sz = write_ply(out / "vessels_surface.ply", surface)
tifffile.imwrite(out / "vessel_mask_1um.tif", (mask * 255).astype(np.uint8), imagej=True,
                 resolution=(1.0, 1.0), metadata={"spacing": 1.0, "unit": "um", "axes": "ZYX"},
                 compression="zlib")
print("vessel_mask_1um.tif written")

# ------------------------------------------------------------ viewer (subsampled surface)
rng = np.random.default_rng(0)
N = 700_000
idx = rng.choice(len(sx), size=min(N, len(sx)), replace=False)
pts = np.c_[sx[idx] - nx / 2, -(sz[idx]) + nz / 2, sy[idx] - ny / 2].astype(np.float32)   # three.js: y up
rad = radius[sz[idx], sy[idx], sx[idx]].astype(np.float32)
inten = raw[sz[idx], sy[idx], sx[idx]].astype(np.float32)
inten = np.clip(inten / np.percentile(inten, 99.5), 0, 1).astype(np.float32)
b64 = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()
stats = dict(n_all=int(mask.sum()), n_surf=int(surface.sum()), n_shown=int(len(idx)),
             nx=nx, ny=ny, nz=nz, rmax=float(np.percentile(rad, 99)))
html = (Path(__file__).with_name("viewer_template.html").read_text(encoding="utf-8")
        .replace("__POS__", b64(pts)).replace("__RAD__", b64(rad)).replace("__INT__", b64(inten))
        .replace("__STATS__", json.dumps(stats)))
(out / "vessels_3D_viewer.html").write_text(html, encoding="utf-8")
print(f"viewer: {len(idx):,} points, {(out / 'vessels_3D_viewer.html').stat().st_size / 1e6:.0f} MB")

# ------------------------------------------------------------ static renders
idx2 = rng.choice(len(sx), size=min(400_000, len(sx)), replace=False)
X, Y, Z = sx[idx2], ny - sy[idx2], -sz[idx2]          # y flipped so the top view matches the image
C = np.clip(radius[sz[idx2], sy[idx2], sx[idx2]], 1, 10)
order = np.argsort(C)                                    # draw big vessels last
X, Y, Z, C = X[order], Y[order], Z[order], C[order]
fig = plt.figure(figsize=(24, 8.5), facecolor="black")
for k, (elev, azim, title) in enumerate([(90, -90, "Top view"), (0, -90, "Side view"), (22, -60, "Oblique view")]):
    ax = fig.add_axes([0.005 + k * 0.31, 0.02, 0.32, 0.88], projection="3d", facecolor="black")
    sc = ax.scatter(X, Y, Z, c=C, s=0.35, cmap="turbo", vmin=1, vmax=10, linewidths=0, alpha=0.8)
    ax.view_init(elev=elev, azim=azim)
    ax.set_box_aspect((nx, ny, nz), zoom=1.35 if k else 1.25)
    ax.set_axis_off()
    ax.set_title(title, color="white", fontsize=14)
cax = fig.add_axes([0.945, 0.2, 0.01, 0.55])
cb = fig.colorbar(sc, cax=cax)
cb.set_label("approx. local vessel radius (µm)", color="white")
cb.ax.yaxis.set_tick_params(color="white", labelcolor="white")
fig.suptitle(f"Vessels segmented from the raw z-stack (mouse 745, {nx}×{ny}×{nz} µm) — vessel-wall points",
             color="white", fontsize=14)
fig.savefig(out / "vessels_3D_renders.png", dpi=110, facecolor="black")
plt.close(fig)

# ------------------------------------------------------------ segmentation check
depths = [10, 60, 120, 180, 240, 300, min(345, nz - 1)]
fig, ax = plt.subplots(2, len(depths), figsize=(3.2 * len(depths), 6.8))
for j, d in enumerate(depths):
    im = raw[d].astype(float)
    lo, hi = np.percentile(im, [1, 99.7])
    ax[0, j].imshow(np.clip((im - lo) / (hi - lo), 0, 1), cmap="gray")
    ax[1, j].imshow(np.clip((im - lo) / (hi - lo), 0, 1), cmap="gray")
    ax[1, j].contour(mask[d], levels=[0.5], colors="#ff3030", linewidths=0.5)
    ax[0, j].set_title(f"depth {d} µm")
    for a in ax[:, j]:
        a.set_axis_off()
ax[0, 0].text(-40, 280, "raw", rotation=90, va="center", fontsize=12)
ax[1, 0].text(-40, 280, "mask outline", rotation=90, va="center", fontsize=12)
fig.suptitle("Segmentation check: single 1 µm planes of the vessel channel, with the vessel mask outlined in red")
fig.tight_layout()
fig.savefig(out / "segmentation_check.png", dpi=100)
plt.close(fig)
print("renders done")
