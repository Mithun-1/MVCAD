"""Evidence for every dead end of the vessel network, judged on the raw z-stack.

For each free end inside the volume (degree-1 node not within 6 um of a side face or the bottom):
  - the dangling chain from the tip back to the first junction (or to another free end = isolated fragment)
  - signal metrics, normalised so 0 = local background, 1 = local vessel brightness (median on nearby centrelines):
      branch_signal  median along the dangling chain (excluding the 3 um next to the junction)
      beyond_signal  median along the straight continuation 1-8 um past the tip
  - up to 3 candidate connections A/B/C: minimal-cost paths through the raw image (cost = 1/(signal+0.05)) from the
    tip to other vessels' centrelines within a 64 um box; own chain and the parent vessel near the junction are
    blocked so a path cannot just run back along the parent. path_p10 / path_min = signal along that path.
  - a picture tile: xy max-projection (raw), same with overlay, xz side view with overlay

usage: python end_evidence.py
outputs in cleanup/: graph_v0.pkl, evidence.csv, candidates.json, sheets/group{1,2,3}/sheet_###.png
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import ndimage
from skimage.graph import MCP_Geometric

from netio import CLEAN, WORK, SHAPE, Graph, load_from_export, on_face, plen

t0 = time.time()
CLEAN.mkdir(parents=True, exist_ok=True)
log = lambda m: print(f"[{time.time() - t0:6.0f}s] {m}", flush=True)

if len(sys.argv) > 1:                       # round 2: python end_evidence.py <graph.pkl> <ends.csv> <out_dir>
    G = Graph.load(Path(sys.argv[1]))
    ONLY = set(pd.read_csv(sys.argv[2])["end_id"].astype(int))
    CLEAN = Path(sys.argv[3]); CLEAN.mkdir(parents=True, exist_ok=True)
    G.save(CLEAN / "graph_in.pkl")
else:
    G = load_from_export()
    G.save(CLEAN / "graph_v0.pkl")
    ONLY = None
nz, ny, nx = SHAPE
raw = ndimage.gaussian_filter(np.load(WORK / "raw_vessel_channel_1um.npy").astype(np.float32), 0.7)
log("graph + raw loaded")

# centreline label volume (edge id + 1)
lab = np.zeros(SHAPE, np.int32)
for e, d in G.edges.items():
    P = d["P"]
    pts = [P[:1]]
    for a, b in zip(P[:-1], P[1:]):
        k = max(int(np.linalg.norm(b - a) / 0.5), 1)
        pts.append(a + (b - a) * np.linspace(0, 1, k + 1)[1:, None])
    q = np.clip(np.round(np.vstack(pts)).astype(int), 0, [nz - 1, ny - 1, nx - 1])
    lab[tuple(q.T)] = e + 1
log("label volume built")


def sample(pts):
    return ndimage.map_coordinates(raw, np.asarray(pts, float).T, order=1, mode="nearest")


def box(c, h):
    lo = np.maximum(np.round(c).astype(int) - h, 0)
    hi = np.minimum(np.round(c).astype(int) + h + 1, SHAPE)
    return tuple(slice(a, b) for a, b in zip(lo, hi)), lo


def chain_from(n):
    """walk from free end n to the first junction (deg>=3) or another free end"""
    (e,) = G.adj[n]
    pts, es, cur = [G.path_from(e, n)], [e], G.other(e, n)
    while G.degree(cur) == 2:
        e2 = next(x for x in G.adj[cur] if x != es[-1])
        if e2 in es:
            break
        pts.append(G.path_from(e2, cur)[1:]); es.append(e2); cur = G.other(e2, cur)
    return np.vstack(pts), es, cur


def resample(P, step=1.0):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    s = np.arange(0, d[-1] + 1e-9, step) if d[-1] > 0 else np.array([0.0])
    return np.vstack([np.interp(s, d, P[:, i]) for i in range(3)]).T, d[-1]


free = [n for n in G.adj if G.degree(n) == 1]
auto_exit = [n for n in free if on_face(G.nodes[n], tol=6)]
review = [n for n in free if not on_face(G.nodes[n], tol=6)] if ONLY is None else [n for n in free if n in ONLY]
log(f"free ends: {len(free)}; within 6 um of a side face/bottom (auto 'exit'): {len(auto_exit)}; to review: {len(review)}")

rows, cands, seen_frag = [], {}, set()
H = 32
for i, n in enumerate(review):
    P, es, base = chain_from(n)
    frag = G.degree(base) == 1
    tip = P[0]
    k = min(8, len(P) - 1)
    d = tip - P[k]
    d = d / np.linalg.norm(d) if np.linalg.norm(d) > 0 else np.array([0, 0, 1.0])
    sl, lo = box(tip, 15)
    bg = float(np.percentile(raw[sl], 20))
    sl2, lo2 = box(tip, 20)
    near = lab[sl2]
    own = np.isin(near, np.array(es) + 1)
    vals = raw[sl2][(near > 0) & ~own]
    ref = float(np.median(vals)) if vals.size > 20 else float(np.percentile(raw[sl2], 99))
    scale = max(ref - bg, 1e-6)
    norm = lambda v: (v - bg) / scale
    Pr, L = resample(P)
    core = Pr[: max(len(Pr) - 3, 1)]
    branch_sig = float(np.median(norm(sample(core))))
    beyond = tip[None] + d[None] * np.arange(1, 9)[:, None]
    beyond_sig = float(np.median(norm(sample(np.clip(beyond, 0, np.array(SHAPE) - 1)))))
    parent_edges = [] if frag else [x for x in G.adj[base] if x not in es]
    parent_d = max([G.edges[x]["diam"] for x in parent_edges], default=np.nan)

    # ---- candidate connections: minimal-cost paths through the image
    slb, lob = box(tip, H)
    sub = raw[slb]
    cost = 1.0 / (np.clip((sub - bg) / scale, 0, 1.5) + 0.05)
    labb = lab[slb]
    blocked = np.isin(labb, np.array(es) + 1)
    blocked = ndimage.binary_dilation(blocked, iterations=3)
    zz, yy, xx = np.indices(sub.shape)
    tl = np.round(tip).astype(int) - lob
    tipzone = (zz - tl[0]) ** 2 + (yy - tl[1]) ** 2 + (xx - tl[2]) ** 2 <= 9
    blocked &= ~tipzone
    targ = (labb > 0) & ~np.isin(labb, np.array(es) + 1)
    if parent_edges:
        bl = np.array(G.nodes[base]) - lob
        nearbase = (zz - bl[0]) ** 2 + (yy - bl[1]) ** 2 + (xx - bl[2]) ** 2 <= 25 ** 2
        par = np.isin(labb, np.array(parent_edges) + 1)
        rpar = int(np.ceil(np.nan_to_num(np.nanmax([G.edges[x]["diam"] for x in parent_edges] + [np.nan]), nan=6.0) / 2 + 2))
        par_tube = ndimage.binary_dilation(par, iterations=min(rpar, 10)) & nearbase
        blocked |= par_tube & ~tipzone
        targ &= ~(par & nearbase)
    cost[blocked] = 1e4
    m = MCP_Geometric(cost, fully_connected=True)
    cum, _ = m.find_costs([tuple(tl)])
    tv = np.argwhere(targ)
    out = []
    if len(tv):
        tc = cum[tuple(tv.T)]
        te = labb[tuple(tv.T)] - 1
        order = np.argsort(tc)
        used = set()
        for j in order:
            if len(out) == 3 or tc[j] > 150:
                break
            if te[j] in used:
                continue
            used.add(te[j])
            path = np.array(m.traceback(tuple(tv[j]))) + lob
            if len(path) < 2:
                continue
            ps = norm(sample(path))
            inner = ps[2:-2] if len(ps) > 6 else ps
            out.append(dict(label="ABC"[len(out)], target_seg=int(te[j]), target_zyx=[float(v) for v in tv[j] + lob],
                            path=path.tolist(), path_len=round(plen(path.astype(float)), 1),
                            gap_straight=round(float(np.linalg.norm(tv[j] + lob - tip)), 1),
                            path_p10=round(float(np.percentile(inner, 10)), 2), path_min=round(float(inner.min()), 2),
                            cost=round(float(tc[j]), 1)))
    cands[int(n)] = out
    sug = ("delete" if branch_sig < 0.35 or L < 6 else
           ("connect " + out[0]["label"]) if out and out[0]["path_p10"] >= 0.3 else
           "connect " + out[0]["label"] + "?" if out else "delete?")
    if on_face(tip, tol=12):
        sug += " (near face: exit possible)"
    rows.append(dict(end_id=int(n), x=round(tip[2], 1), y=round(tip[1], 1), depth=round(tip[0], 1),
                     chain_len=round(L, 1), chain_segs=" ".join(map(str, es)), base_node=int(base),
                     isolated_fragment=frag, chain_diam=round(float(np.nanmedian([G.edges[x]["diam"] for x in es])), 1),
                     parent_diam=round(parent_d, 1) if np.isfinite(parent_d) else np.nan,
                     branch_signal=round(branch_sig, 2), beyond_signal=round(beyond_sig, 2),
                     near_face=on_face(tip, tol=12), n_candidates=len(out),
                     **{f"{c['label']}_{k}": c[k] for c in out for k in ("target_seg", "gap_straight", "path_len", "path_p10", "path_min")},
                     suggestion=sug))
    if (i + 1) % 100 == 0:
        log(f"  evidence {i + 1}/{len(review)}")

ev = pd.DataFrame(rows).sort_values("depth").reset_index(drop=True)
# three review groups with equal counts, by depth
ev["group"] = 1 + (np.arange(len(ev)) * 3 // len(ev)) if ONLY is None else 1
ev.to_csv(CLEAN / "evidence.csv", index=False)
(CLEAN / "candidates.json").write_text(json.dumps(cands))
pd.DataFrame(dict(end_id=auto_exit)).to_csv(CLEAN / "auto_exit_ends.csv", index=False)
log(f"evidence written; groups: {ev.groupby('group')['depth'].agg(['min', 'max', 'count']).to_dict('index')}")

# ---- tiles
W, ZS = 35, 12
CC = {"A": "#ff40ff", "B": "#ffa000", "C": "#40ff40"}
allpts = {e: d["P"] for e, d in G.edges.items()}
AP = np.vstack(list(allpts.values()))
AE = np.concatenate([np.full(len(P), e) for e, P in allpts.items()])


def stretch(img):
    lo_, hi_ = np.percentile(img, [1, 99.7])
    return np.clip((img - lo_) / max(hi_ - lo_, 1e-6), 0, 1)


def draw_tile(axs, r):
    n = r["end_id"]
    tip = np.array([r["depth"], r["y"], r["x"]])
    es = set(map(int, str(r["chain_segs"]).split()))
    z0, z1 = int(max(tip[0] - ZS, 0)), int(min(tip[0] + ZS + 1, nz))
    y0, y1 = int(max(tip[1] - W, 0)), int(min(tip[1] + W + 1, ny))
    x0, x1 = int(max(tip[2] - W, 0)), int(min(tip[2] + W + 1, nx))
    xy = stretch(raw[z0:z1, y0:y1, x0:x1].max(0))
    xz = stretch(raw[max(int(tip[0]) - W, 0):min(int(tip[0]) + W + 1, nz), int(max(tip[1] - ZS, 0)):int(min(tip[1] + ZS + 1, ny)), x0:x1].max(1))
    zt0 = max(int(tip[0]) - W, 0)
    axs[0].imshow(xy, cmap="gray", extent=[x0, x1, y1, y0])
    axs[1].imshow(xy, cmap="gray", extent=[x0, x1, y1, y0])
    axs[2].imshow(xz, cmap="gray", extent=[x0, x1, zt0 + xz.shape[0], zt0], aspect="equal")
    win = (np.abs(AP[:, 0] - tip[0]) <= W) & (AP[:, 1] >= y0 - 1) & (AP[:, 1] < y1 + 1) & (AP[:, 2] >= x0 - 1) & (AP[:, 2] < x1 + 1)
    for e in np.unique(AE[win]):
        P = allpts[e]
        inxy = (np.abs(P[:, 0] - tip[0]) <= ZS + 3) & (P[:, 1] >= y0) & (P[:, 1] < y1) & (P[:, 2] >= x0) & (P[:, 2] < x1)
        inxz = (np.abs(P[:, 1] - tip[1]) <= ZS + 3) & (np.abs(P[:, 0] - tip[0]) <= W) & (P[:, 2] >= x0) & (P[:, 2] < x1)
        own = e in es
        st = dict(color="#ffee00", lw=1.6) if own else dict(color="#00d8ff", lw=0.7)
        if inxy.sum() >= 2:
            Q = P.copy(); Q[~inxy] = np.nan
            axs[1].plot(Q[:, 2], Q[:, 1], **st)
        if inxz.sum() >= 2:
            Q = P.copy(); Q[~inxz] = np.nan
            axs[2].plot(Q[:, 2], Q[:, 0], **st)
    for c in cands.get(n, []):
        p = np.array(c["path"], float)
        axs[1].plot(p[:, 2], p[:, 1], ls="--", lw=1.3, color=CC[c["label"]])
        axs[2].plot(p[:, 2], p[:, 0], ls="--", lw=1.3, color=CC[c["label"]])
        axs[1].text(p[-1, 2], p[-1, 1], c["label"], color=CC[c["label"]], fontsize=9, fontweight="bold")
    for a in axs[1:]:
        a.plot(tip[2], tip[1] if a is axs[1] else tip[0], "o", ms=5, mfc="none", mec="#ff3030", mew=1.5)
    for a in axs:
        a.set_xticks([]); a.set_yticks([])
    axs[0].set_xlim(x0, x1); axs[0].set_ylim(y1, y0); axs[1].set_xlim(x0, x1); axs[1].set_ylim(y1, y0)
    axs[2].set_xlim(x0, x1)
    cs = "  ".join(f"{c['label']}:p10 {c['path_p10']:.2f} gap {c['gap_straight']:.0f}" for c in cands.get(n, []))
    axs[0].set_title(f"E{n}  depth {r['depth']:.0f}  len {r['chain_len']:.0f} µm" + ("  FRAGMENT" if r["isolated_fragment"] else ""),
                     fontsize=8, loc="left")
    axs[1].set_title(f"branch sig {r['branch_signal']:.2f}  beyond {r['beyond_signal']:.2f}" + ("  NEAR FACE" if r["near_face"] else ""),
                     fontsize=8, loc="left")
    axs[2].set_title(cs or "no candidate path", fontsize=7, loc="left")


PER = 8
for g in ((1, 2, 3) if ONLY is None else (1,)):
    sub = ev[ev["group"] == g].reset_index(drop=True)
    gdir = CLEAN / "sheets" / f"group{g}"
    gdir.mkdir(parents=True, exist_ok=True)
    for s0 in range(0, len(sub), PER):
        fig, axs = plt.subplots(4, 6, figsize=(18, 13))
        for t, r in enumerate(sub.iloc[s0:s0 + PER].to_dict("records")):
            rr, cc = divmod(t, 2)
            draw_tile(axs[rr, cc * 3:cc * 3 + 3], r)
        for a in axs.ravel():
            if not a.images:
                a.set_axis_off()
        fig.suptitle(f"Group {g} sheet {s0 // PER + 1}: per end -> [xy raw max-proj ±12 µm] [same + overlay] [xz side view]. "
                     "Yellow = dead-end chain, red circle = tip, cyan = rest of network, dashed A/B/C = candidate image paths",
                     fontsize=10)
        fig.tight_layout(rect=(0, 0, 1, 0.97))
        fig.savefig(gdir / f"sheet_{s0 // PER + 1:03d}.png", dpi=85)
        plt.close(fig)
    log(f"group {g}: {len(sub)} ends, {int(np.ceil(len(sub) / PER))} sheets")
log("done")
