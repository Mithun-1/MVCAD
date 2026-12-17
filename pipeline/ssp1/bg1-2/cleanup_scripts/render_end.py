"""Closer look at one dead end: single 1 um z-planes through the tip region + wide xy / xz / yz max projections.

usage: python render_end.py <end_id> [half_width_um=45] [out_png]
default output: cleanup/closeups/E<end_id>.png
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import ndimage

from netio import CLEAN, SHAPE, WORK, Graph

n = int(sys.argv[1])
W = int(sys.argv[2]) if len(sys.argv) > 2 else 45
out = Path(sys.argv[3]) if len(sys.argv) > 3 else CLEAN / "closeups" / f"E{n}.png"
out.parent.mkdir(parents=True, exist_ok=True)
ev = pd.read_csv(CLEAN / "evidence.csv").set_index("end_id")
r = ev.loc[n]
cands = json.loads((CLEAN / "candidates.json").read_text()).get(str(n), [])
G = Graph.load(CLEAN / "graph_v0.pkl")
raw = np.load(WORK / "raw_vessel_channel_1um.npy", mmap_mode="r")
nz, ny, nx = SHAPE
tip = np.array([r["depth"], r["y"], r["x"]])
es = set(map(int, str(r["chain_segs"]).split()))
z0, z1 = int(max(tip[0] - W, 0)), int(min(tip[0] + W + 1, nz))
y0, y1 = int(max(tip[1] - W, 0)), int(min(tip[1] + W + 1, ny))
x0, x1 = int(max(tip[2] - W, 0)), int(min(tip[2] + W + 1, nx))
vol = ndimage.gaussian_filter(np.asarray(raw[z0:z1, y0:y1, x0:x1], np.float32), 0.7)
lo, hi = np.percentile(vol, [1, 99.8])
S = lambda im: np.clip((im - lo) / max(hi - lo, 1e-6), 0, 1)
CC = {"A": "#ff40ff", "B": "#ffa000", "C": "#40ff40", "X": "#ffffff"}

fig = plt.figure(figsize=(20, 11))
gs = fig.add_gridspec(2, 6)
tz = int(tip[0]) - z0
planes = [tz + k for k in (-6, -4, -2, 0, 2, 4)]
for i, pz in enumerate(planes):
    a = fig.add_subplot(gs[0, i])
    pz = int(np.clip(pz, 0, vol.shape[0] - 1))
    a.imshow(S(vol[pz]), cmap="gray", extent=[x0, x1, y1, y0])
    a.plot(tip[2], tip[1], "o", mfc="none", mec="#ff3030", ms=8)
    a.set_title(f"single plane depth {z0 + pz} µm", fontsize=9)
    a.set_xticks([]); a.set_yticks([])


def overlay(a, ix, iy, sel):
    for e, d in G.edges.items():
        P = d["P"]
        m = sel(P)
        if m.sum() >= 2:
            Q = P.copy(); Q[~m] = np.nan
            a.plot(Q[:, ix], Q[:, iy], color="#ffee00" if e in es else "#00d8ff", lw=1.5 if e in es else 0.6)
    for c in cands:
        p = np.array(c["path"], float)
        a.plot(p[:, ix], p[:, iy], "--", color=CC[c["label"]], lw=1.3)
        a.text(p[-1, ix], p[-1, iy], c["label"], color=CC[c["label"]], fontweight="bold")


inbox = lambda P: (P[:, 0] >= z0) & (P[:, 0] < z1) & (P[:, 1] >= y0) & (P[:, 1] < y1) & (P[:, 2] >= x0) & (P[:, 2] < x1)
slab = 10
a = fig.add_subplot(gs[1, 0:2])
zs = slice(max(tz - slab, 0), tz + slab + 1)
a.imshow(S(vol[zs].max(0)), cmap="gray", extent=[x0, x1, y1, y0]); a.set_title(f"xy max-proj ±{slab} µm around tip, overlay")
overlay(a, 2, 1, lambda P: inbox(P) & (np.abs(P[:, 0] - tip[0]) <= slab + 3))
a = fig.add_subplot(gs[1, 2:4])
ys = slice(max(int(tip[1]) - y0 - slab, 0), int(tip[1]) - y0 + slab + 1)
a.imshow(S(vol[:, ys, :].max(1)), cmap="gray", extent=[x0, x1, z1, z0]); a.set_title("xz side view (depth down), overlay")
overlay(a, 2, 0, lambda P: inbox(P) & (np.abs(P[:, 1] - tip[1]) <= slab + 3))
a = fig.add_subplot(gs[1, 4:6])
xs = slice(max(int(tip[2]) - x0 - slab, 0), int(tip[2]) - x0 + slab + 1)
a.imshow(S(vol[:, :, xs].max(2)), cmap="gray", extent=[y0, y1, z1, z0]); a.set_title("yz side view (depth down), overlay")
overlay(a, 1, 0, lambda P: inbox(P) & (np.abs(P[:, 2] - tip[2]) <= slab + 3))
fig.suptitle(f"E{n}: tip at x {tip[2]:.0f}, y {tip[1]:.0f}, depth {tip[0]:.0f} µm; chain {r['chain_len']:.0f} µm, "
             f"branch signal {r['branch_signal']:.2f}, beyond {r['beyond_signal']:.2f}. Yellow = dead-end chain, "
             "cyan = network, dashed = candidate paths", fontsize=11)
fig.tight_layout()
fig.savefig(out, dpi=80)
print(out)
