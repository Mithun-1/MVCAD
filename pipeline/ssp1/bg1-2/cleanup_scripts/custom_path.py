"""Custom connection for a dead end: minimal-cost image path from the tip to the network centreline nearest a point
you choose (x y depth in um). Saved as candidate 'X' (use decision=connect, candidate=X).

usage: python custom_path.py <end_id> <x> <y> <depth>
writes cleanup/custom_candidates/<end_id>.json and prints the path signal (p10/min, 0 = background, 1 = vessel)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import numpy as np
import pandas as pd
from scipy import ndimage
from skimage.graph import MCP_Geometric

from netio import CLEAN, SHAPE, WORK, Graph, plen

n = int(sys.argv[1]); goal = np.array([float(sys.argv[4]), float(sys.argv[3]), float(sys.argv[2])])
if len(sys.argv) > 5:                       # optional round folder (round 2 uses its own graph/evidence)
    CLEAN = Path(sys.argv[5])
ev = pd.read_csv(CLEAN / "evidence.csv").set_index("end_id")
r = ev.loc[n]
G = Graph.load(CLEAN / ("graph_in.pkl" if (CLEAN / "graph_in.pkl").exists() else "graph_v0.pkl"))
es = set(map(int, str(r["chain_segs"]).split()))
tip = np.array([r["depth"], r["y"], r["x"]])
best, tgt, te = 1e9, None, None
for e, d in G.edges.items():
    if e in es:
        continue
    dd = np.linalg.norm(d["P"] - goal, axis=1)
    k = int(dd.argmin())
    if dd[k] < best:
        best, tgt, te = dd[k], d["P"][k], e
if best > 8:
    sys.exit(f"no network centreline within 8 um of that point (nearest {best:.1f} um)")
raw = np.load(WORK / "raw_vessel_channel_1um.npy", mmap_mode="r")
lo = np.maximum(np.floor(np.minimum(tip, tgt)).astype(int) - 12, 0)
hi = np.minimum(np.ceil(np.maximum(tip, tgt)).astype(int) + 13, SHAPE)
sub = ndimage.gaussian_filter(np.asarray(raw[tuple(slice(a, b) for a, b in zip(lo, hi))], np.float32), 0.7)
bg = np.percentile(sub, 20); scale = max(np.percentile(sub, 99) - bg, 1e-6)
cost = 1.0 / (np.clip((sub - bg) / scale, 0, 1.5) + 0.05)
m = MCP_Geometric(cost, fully_connected=True)
s = tuple(np.round(tip).astype(int) - lo); t = tuple(np.clip(np.round(tgt).astype(int) - lo, 0, np.array(sub.shape) - 1))
m.find_costs([s], [t])
path = np.array(m.traceback(t)) + lo
ps = (ndimage.map_coordinates(sub, (path - lo).T.astype(float), order=1) - bg) / scale
inner = ps[2:-2] if len(ps) > 6 else ps
c = dict(target_seg=int(te), target_zyx=[float(v) for v in tgt], path=path.tolist(), path_len=round(plen(path.astype(float)), 1),
         gap_straight=round(float(np.linalg.norm(tgt - tip)), 1), path_p10=round(float(np.percentile(inner, 10)), 2),
         path_min=round(float(inner.min()), 2))
(CLEAN / "custom_candidates").mkdir(exist_ok=True)
(CLEAN / "custom_candidates" / f"{n}.json").write_text(json.dumps(c))
print(json.dumps({k: v for k, v in c.items() if k != "path"}))
