"""Classify the dead ends left after applying decisions.
usage: python remaining_ends.py [final_dir]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import numpy as np
import pandas as pd
from scipy import ndimage

from netio import CLEAN, SHAPE, WORK, Graph, on_face, plen

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else CLEAN / "final"
G = Graph.load(OUT / "graph_v1.pkl")
G0 = Graph.load(CLEAN / "graph_v0.pkl")
dec = pd.concat([pd.read_csv(f) for f in sorted((CLEAN / "decisions").glob("group*.csv"))]).set_index("end_id")
raw = ndimage.gaussian_filter(np.load(WORK / "raw_vessel_channel_1um.npy").astype(np.float32), 0.7)
rows = []
for n in G.adj:
    if G.degree(n) != 1 or on_face(G.nodes[n], 6):
        continue
    p = G.nodes[n]
    (e,) = G.adj[n]
    P = G.path_from(e, n)
    L = plen(P)
    base = G.other(e, n)
    # was this node an original dead end with a decision?
    orig = n in G0.adj and G0.degree(n) == 1
    d = dec.loc[n, "decision"] if n in dec.index else ""
    sl = tuple(slice(max(int(c) - 15, 0), int(c) + 16) for c in p)
    bg = np.percentile(raw[sl], 20)
    ref = np.percentile(raw[sl], 99)
    sig = np.median((ndimage.map_coordinates(raw, P[: max(len(P) - 3, 1)].T, order=1) - bg) / max(ref - bg, 1e-6))
    kind = ("agent_exit" if d == "exit" else "agent_connect_failed" if d == "connect" else
            "original_end_undecided" if orig else "new_end_after_cleanup")
    rows.append(dict(end_id=n, depth=round(p[0], 1), y=round(p[1], 1), x=round(p[2], 1), length=round(L, 1),
                     base_degree=G.degree(base), signal=round(float(sig), 2), kind=kind,
                     dist_face=round(float(min(p[2], p[1], SHAPE[2] - 1 - p[2], SHAPE[1] - 1 - p[1], SHAPE[0] - 1 - p[0], p[0])), 1)))
df = pd.DataFrame(rows)
df.to_csv(OUT / "remaining_dead_ends.csv", index=False)
print(df["kind"].value_counts())
print(df.groupby("kind")[["length", "signal", "dist_face"]].median())
print((df["length"] < 15).sum(), "shorter than 15 um;", (df["signal"] < 0.35).sum(), "with signal < 0.35")
