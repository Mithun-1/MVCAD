"""Centreline network + per-vessel diameters from the segmented vessel mask (Fig 1a stack, mouse 745).

1. skeletonize the (lightly smoothed) mask in 3D (Lee 1994)
2. build a graph: junction clusters -> nodes, skeleton runs between them -> segments (ordered voxel paths)
3. clean: prune short spurs from wall bumps, merge degree-2 nodes, drop tiny isolated pieces;
   flag nodes cut by the volume faces as boundary nodes (inlets/outlets)
4. diameter along every segment, sampled every 2 um:
   a. mask method (as in the paper): 2 x distance from centreline to vessel wall
   b. intensity FWHM: 12 rays in the plane perpendicular to the vessel, radius where the raw
      (lightly smoothed) intensity falls to half way between peak and local background;
      rays tilted > ~37 deg towards z are skipped (axial PSF is ~2-3x wider)
   per segment: median over samples away from the junctions
5. outputs: CSV tables, per-point CSV, VTK polydata, figures, 3D viewer

usage: python network.py <work_dir> <out_dir> <panel_root>
"""
import json
import base64
import sys
import time
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree
from skimage.morphology import skeletonize

t0 = time.time()
work, out, panel = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)


def log(m):
    print(f"[{time.time() - t0:6.0f}s] {m}", flush=True)


mask = np.load(work / "vessel_mask_1um.npy")
nz, ny, nx = mask.shape
edt = ndimage.distance_transform_edt(mask).astype(np.float32)
log(f"mask {mask.shape}")

# ------------------------------------------------------------------ 1. skeleton
skf = work / "skeleton_1um.npy"
if skf.exists():
    skel = np.load(skf)
else:
    sm = ndimage.gaussian_filter(mask.astype(np.float32), 0.7) > 0.5      # smooth wall bumps, keep 2 um tubes
    skel = skeletonize(sm, method="lee").astype(bool)
    np.save(skf, skel)
log(f"skeleton voxels: {skel.sum():,}")

# ------------------------------------------------------------------ 2. raw graph
S26 = np.ones((3, 3, 3), bool)
OFFS = np.array([(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) != (0, 0, 0)])
nb = ndimage.convolve(skel.astype(np.uint8), np.ones((3, 3, 3), np.uint8), mode="constant") - 1
junc = skel & (nb >= 3)
jl, nj = ndimage.label(junc, structure=S26)
segv = skel & ~junc
sl, ns = ndimage.label(segv, structure=S26)
log(f"junction clusters {nj:,}, raw segments {ns:,}")

jc = np.argwhere(junc)
jlab = jl[tuple(jc.T)]
jcent = np.zeros((nj + 1, 3))
np.add.at(jcent, jlab, jc)
jcent[1:] /= np.bincount(jlab, minlength=nj + 1)[1:, None]

sc = np.argwhere(segv)                       # (z, y, x)
slab = sl[tuple(sc.T)]
order = np.argsort(slab, kind="stable")
sc, slab = sc[order], slab[order]
starts = np.r_[0, np.flatnonzero(np.diff(slab)) + 1]
ends = np.r_[starts[1:], len(slab)]

# junction ids adjacent to each segment voxel
adjj = defaultdict(set)
for off in OFFS:
    q = sc + off
    ok = (q >= 0).all(1) & (q[:, 0] < nz) & (q[:, 1] < ny) & (q[:, 2] < nx)
    j = np.zeros(len(sc), np.int64)
    j[ok] = jl[tuple(q[ok].T)]
    for i in np.flatnonzero(j):
        adjj[i].add(int(j[i]))

nodes = {}            # id -> [xyz (z,y,x float), kind]
for k in range(1, nj + 1):
    nodes[k] = [jcent[k], "junction"]
next_node = nj + 1
edges = {}            # id -> [pts (n,3) zyx, a, b]


def order_path(c):
    """order the voxels of one 26-connected run into a path"""
    if len(c) == 1:
        return c
    key = {tuple(v): i for i, v in enumerate(c)}
    nbrs = [[key[t] for t in map(tuple, v + OFFS) if t in key] for v in c]
    deg = np.array([len(n) for n in nbrs])
    cur = int(np.argmin(deg))
    path, seen = [cur], {cur}
    while True:
        cand = [n for n in nbrs[cur] if n not in seen]
        if not cand:
            break
        # prefer face neighbours (shortest step) to stay on the line
        cur = min(cand, key=lambda n: np.abs(c[n] - c[cur]).sum())
        path.append(cur)
        seen.add(cur)
    return c[path], np.array([starts_g + p for p in path])


eid = 0
for s0, s1 in zip(starts, ends):
    c = sc[s0:s1]
    starts_g = s0
    if len(c) == 1:
        pts, gi = c, np.array([s0])
    else:
        pts, gi = order_path(c)
        if len(pts) < len(c) * 0.8:               # branched run without junction voxels: keep longest walk
            pass
    ja, jb = adjj.get(int(gi[0]), set()), adjj.get(int(gi[-1]), set())
    if len(gi) == 1 and len(ja) >= 2:
        a, b = sorted(ja)[:2]
    else:
        a = min(ja) if ja else None
        b = min(jb - ({a} if len(jb) > 1 else set())) if jb else None
    if a is None:
        a = next_node; nodes[a] = [pts[0].astype(float), "end"]; next_node += 1
    if b is None:
        b = next_node; nodes[b] = [pts[-1].astype(float), "end"]; next_node += 1
    P = pts.astype(float)
    if nodes[a][1] == "junction":
        P = np.vstack([nodes[a][0], P])
    if nodes[b][1] == "junction":
        P = np.vstack([P, nodes[b][0]])
    edges[eid] = [P, a, b, 0.0, ""]
    eid += 1

# direct junction-junction contacts (two clusters touching diagonally are one cluster, so none)
adj = defaultdict(set)
for e, (P, a, b, *_) in edges.items():
    adj[a].add(e); adj[b].add(e)
log(f"raw graph: {len(nodes):,} nodes, {len(edges):,} edges")


def plen(P):
    return np.linalg.norm(np.diff(P, axis=0), axis=1).sum() if len(P) > 1 else 0.0


def node_r(n):
    z, y, x = np.clip(np.round(nodes[n][0]).astype(int), 0, [nz - 1, ny - 1, nx - 1])
    return float(edt[z, y, x])


def on_boundary(n, tol=4):
    z, y, x = nodes[n][0]
    return x < tol or y < tol or x > nx - 1 - tol or y > ny - 1 - tol or z < tol or z > nz - 1 - tol


def merge_deg2():
    changed = True
    while changed:
        changed = False
        for n in list(adj):
            es = adj.get(n)
            if not es or len(es) != 2 or nodes[n][1] != "junction":
                continue
            e1, e2 = list(es)
            P1, a1, b1, g1, t1 = edges[e1]; P2, a2, b2, g2, t2 = edges[e2]
            if a1 == b1 or a2 == b2:
                continue
            if b1 != n: P1, a1, b1 = P1[::-1], b1, a1
            if a2 != n: P2, a2, b2 = P2[::-1], b2, a2
            edges[e1] = [np.vstack([P1, P2[1:]]), a1, b2, g1 + g2, "+".join(sorted({t1, t2} - {""}))]
            del edges[e2]
            adj[b2].discard(e2); adj[b2].add(e1)
            del adj[n]
            changed = True


merge_deg2()
log(f"after merging pass-through junctions: {len(edges):,} edges")

# ------------------------------------------------------------------ 3. prune spurs, drop specks
for it in range(6):
    removed = 0
    for e in list(edges):
        if e not in edges:
            continue
        P, a, b = edges[e][:3]
        da, db = len(adj[a]), len(adj[b])
        L = plen(P)
        for tip, base, dtip, dbase in ((a, b, da, db), (b, a, db, da)):
            if dtip == 1 and dbase >= 3 and not on_boundary(tip):
                if L < 1.5 * node_r(base) + 4:
                    del edges[e]; adj[base].discard(e); del adj[tip]; removed += 1
                break
        else:
            if da == 1 and db == 1 and L < 20:                 # isolated short piece
                del edges[e]; del adj[a]; del adj[b]; removed += 1
    merge_deg2()
    log(f"prune pass {it + 1}: removed {removed}, edges now {len(edges):,}")
    if removed == 0:
        break

# ------------------------------------------------------------------ 3b. bridge gaps, judged on the z-stack
raw = ndimage.gaussian_filter(np.load(work / "raw_vessel_channel_1um.npy").astype(np.float32), 0.7)
log("raw volume loaded")


def components():
    lab, c = {}, 0
    for n in adj:
        if n in lab:
            continue
        c += 1
        st = [n]; lab[n] = c
        while st:
            m = st.pop()
            for e in adj[m]:
                for o in edges[e][1:3]:
                    if o not in lab:
                        lab[o] = c; st.append(o)
    return lab


def line_profile(p, q, step=0.5):
    L = np.linalg.norm(q - p)
    t = np.arange(1.0, max(L - 1.0, 1.0) + 1e-9, step) / max(L, 1e-6)
    pts = p[None] + (q - p)[None] * t[:, None]
    return ndimage.map_coordinates(raw, pts.T, order=1, mode="nearest")


def local_bg(p, h=15):
    z, y, x = np.round(p).astype(int)
    box = raw[max(z - h, 0):z + h + 1, max(y - h, 0):y + h + 1, max(x - h, 0):x + h + 1]
    return float(np.percentile(box, 20))


def end_info(n):
    """position, outward direction and vessel brightness at a free end node"""
    (e,) = adj[n]
    P, a, b = edges[e][:3]
    if a != n:
        P = P[::-1]
    k = min(6, len(P) - 1)
    d = P[0] - P[k]
    d = d / np.linalg.norm(d) if np.linalg.norm(d) > 0 else np.zeros(3)
    iv = float(np.median(ndimage.map_coordinates(raw, P[:min(10, len(P))].T, order=1)))
    return P[0], d, iv, e


lab = components()
pidx, pedge, pnode_end = [], [], []
for e, (P, a, b, *_) in edges.items():
    pidx.append(P); pedge.append(np.c_[np.full(len(P), e), np.arange(len(P))])
pall = np.vstack(pidx); pedge = np.vstack(pedge)
tree = cKDTree(pall)
free = [n for n in adj if len(adj[n]) == 1 and not on_boundary(n)]
free_set = set(free)
log(f"free ends inside the volume before bridging: {len(free):,} (components: {len(set(lab.values())):,})")

bridges, rejected, used_targets = [], [], set()
for n in free:
    if n in used_targets:
        continue
    p, d, iv, e0 = end_info(n)
    base = edges[e0][1] if edges[e0][2] == n else edges[e0][2]
    banned = adj[base] | {e0}
    cand = tree.query_ball_point(p, 20.0)
    best = []
    for c in cand:
        e, k = pedge[c]
        if e in banned or e not in edges:
            continue
        q = pall[c]
        v = q - p
        dist = np.linalg.norm(v)
        if dist < 1.5:
            continue
        ang = np.degrees(np.arccos(np.clip(v @ d / dist, -1, 1)))
        if ang > 60:
            continue
        best.append((dist * (1 + ang / 60), dist, ang, e, k, q))
    # keep the best point per target edge
    seen, short = set(), []
    for item in sorted(best, key=lambda t: t[0]):
        if item[3] not in seen:
            seen.add(item[3]); short.append(item)
    accepted = None
    for cost, dist, ang, e, k, q in short[:6]:
        P, a, b = edges[e][:3]
        tgt_node = a if k == 0 else b if k == len(P) - 1 else None
        bg = local_bg((p + q) / 2)
        q_iv = float(np.median(ndimage.map_coordinates(raw, P[max(k - 3, 0):k + 4].T, order=1)))
        ref = min(iv, q_iv) - bg
        prof = (line_profile(p, q) - bg) / max(ref, 1e-6)
        sig = float(np.percentile(prof, 10)) if len(prof) else 1.0
        rec = dict(n=n, p=p, q=q, dist=dist, ang=ang, sig=sig, e=e, k=int(k), tgt=tgt_node)
        if ref > 0 and sig >= 0.30:
            accepted = dict(rec, kind="signal")
            break
        if tgt_node is not None and tgt_node in free_set and tgt_node not in used_targets and dist <= 12:
            _, d2, _, _ = end_info(tgt_node)
            ang2 = np.degrees(np.arccos(np.clip(-(q - p) @ d2 / dist, -1, 1)))
            if ang <= 35 and ang2 <= 35:
                accepted = dict(rec, kind="dark_gap")
                break
        rejected.append(rec)
    if accepted:
        bridges.append(accepted)
        used_targets.add(n)
        if accepted["tgt"] is not None:
            used_targets.add(accepted["tgt"])

# apply: split target edges where bridges land mid-segment, then add bridge edges
by_edge = defaultdict(list)
for i, br in enumerate(bridges):
    if br["tgt"] is None:
        by_edge[br["e"]].append(i)
next_e = max(edges) + 1
for e, idxs in by_edge.items():
    P, a, b, g, t = edges.pop(e)
    adj[a].discard(e); adj[b].discard(e)
    ks = sorted({bridges[i]["k"] for i in idxs})
    new_nodes = {}
    for k in ks:
        nodes[next_node] = [P[k].astype(float), "junction"]
        new_nodes[k] = next_node; next_node += 1
    cuts = [0] + ks + [len(P) - 1]
    ends_ = [a] + [new_nodes[k] for k in ks] + [b]
    for s0, s1, na, nb_ in zip(cuts[:-1], cuts[1:], ends_[:-1], ends_[1:]):
        edges[next_e] = [P[s0:s1 + 1], na, nb_, g if s0 == 0 else 0.0, t]
        adj[na].add(next_e); adj[nb_].add(next_e); next_e += 1
    for i in idxs:
        bridges[i]["tgt"] = new_nodes[bridges[i]["k"]]
for br in bridges:
    n, m = br["n"], br["tgt"]
    Pb = np.vstack([nodes[n][0], nodes[m][0]])
    edges[next_e] = [Pb, n, m, float(np.linalg.norm(Pb[1] - Pb[0])), br["kind"]]
    adj[n].add(next_e); adj[m].add(next_e); next_e += 1
    nodes[n][1] = "junction"
    if nodes[m][1] == "end":
        nodes[m][1] = "junction"
merge_deg2()
lab2 = components()
nb_sig = sum(b["kind"] == "signal" for b in bridges)
log(f"bridges added: {len(bridges)} ({nb_sig} signal-supported, {len(bridges) - nb_sig} dark-gap end-to-end); "
    f"rejected candidates tested: {len(rejected)}; components {len(set(lab.values()))} -> {len(set(lab2.values()))}")

# gallery of bridge decisions on the raw image
rng = np.random.default_rng(1)
pick = [bridges[i] for i in rng.choice(len(bridges), min(10, len(bridges)), replace=False)] if bridges else []
pickd = [b for b in bridges if b["kind"] == "dark_gap"][:3]
pickr = [rejected[i] for i in rng.choice(len(rejected), min(5, len(rejected)), replace=False)] if rejected else []
gal = [(b, "signal" if b["kind"] == "signal" else "dark gap") for b in pick[:7]] + [(b, "dark gap") for b in pickd] + \
      [(b, "rejected") for b in pickr]
if gal:
    cols_ = 5
    rows_ = int(np.ceil(len(gal) / cols_))
    fig, axs = plt.subplots(rows_, cols_, figsize=(4 * cols_, 4.3 * rows_))
    for a_, (b, why) in zip(np.ravel(axs), gal):
        c = (b["p"] + b["q"]) / 2
        z0 = int(max(min(b["p"][0], b["q"][0]) - 3, 0)); z1 = int(min(max(b["p"][0], b["q"][0]) + 4, nz))
        H = 25
        y0, x0 = int(c[1]) - H, int(c[2]) - H
        img = raw[z0:z1, max(y0, 0):y0 + 2 * H, max(x0, 0):x0 + 2 * H].max(0)
        lo, hi = np.percentile(img, [1, 99.8])
        a_.imshow(np.clip((img - lo) / max(hi - lo, 1e-6), 0, 1), cmap="gray",
                  extent=[max(x0, 0), max(x0, 0) + img.shape[1], max(y0, 0) + img.shape[0], max(y0, 0)])
        for e_, (P, *_r) in list(edges.items()):
            m_ = (np.abs(P[:, 1] - c[1]) < H) & (np.abs(P[:, 2] - c[2]) < H) & (P[:, 0] >= z0) & (P[:, 0] < z1)
            if m_.sum() >= 2:
                Q = P.copy(); Q[~m_] = np.nan
                a_.plot(Q[:, 2], Q[:, 1], color="#00e5ff", lw=0.8)
        colr = {"signal": "#33ff33", "dark gap": "#ffaa00", "rejected": "#ff3333"}[why]
        a_.plot([b["p"][2], b["q"][2]], [b["p"][1], b["q"][1]], color=colr, lw=2, ls="--" if why == "rejected" else "-")
        a_.plot(b["p"][2], b["p"][1], "o", color=colr, ms=4)
        a_.set_title(f"{why}: gap {b['dist']:.0f} µm, signal {b['sig']:.2f}\ndepth {z0}-{z1} µm", fontsize=9)
        a_.set_axis_off()
    for a_ in np.ravel(axs)[len(gal):]:
        a_.set_axis_off()
    fig.suptitle("Gap-bridging decisions on the raw z-stack (max projection over the gap's depth range). Cyan = extracted "
                 "centrelines; green = bridged (signal along gap); orange = bridged end-to-end across a dark gap; "
                 "red dashed = rejected", fontsize=11)
    fig.tight_layout()
    fig.savefig(out / "network_bridging_gallery.png", dpi=100)
    plt.close(fig)
bridge_stats = dict(bridges=len(bridges), signal=nb_sig, dark_gap=len(bridges) - nb_sig,
                    free_ends_before=len(free), components_before=len(set(lab.values())),
                    components_after=len(set(lab2.values())))

# drop isolated components shorter than 30 um total
lab = {}
comp = 0
for n in adj:
    if n in lab:
        continue
    comp += 1
    stack = [n]
    lab[n] = comp
    while stack:
        m = stack.pop()
        for e in adj[m]:
            for o in edges[e][1:3]:
                if o not in lab:
                    lab[o] = comp; stack.append(o)
clen = defaultdict(float)
for e, (P, a, b, *_) in edges.items():
    clen[lab[a]] += plen(P)
small = {c for c, L in clen.items() if L < 30}
for e in [e for e, (P, a, b, *_) in edges.items() if lab[a] in small]:
    P, a, b, *_ = edges.pop(e); adj[a].discard(e); adj[b].discard(e)
for n in [n for n in adj if not adj[n]]:
    del adj[n]
big = max(clen, key=clen.get)
log(f"components: {len(clen) - len(small)} kept (largest = {clen[big] / sum(clen[c] for c in clen if c not in small) * 100:.1f}% of length)")

# ------------------------------------------------------------------ 4. diameters


def smooth_path(P, w=5):
    if len(P) < w + 2:
        return P
    k = np.ones(w) / w
    Q = np.vstack([np.convolve(np.pad(P[:, i], w // 2, mode="edge"), k, "valid") for i in range(3)]).T
    Q[0], Q[-1] = P[0], P[-1]
    return Q


def resample(P, step):
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    if d[-1] < step:
        s = np.array([d[-1] / 2])
    else:
        s = np.arange(step / 2, d[-1], step)
    return np.vstack([np.interp(s, d, P[:, i]) for i in range(3)]).T, s, d[-1]


eids = sorted(edges)
smP, samp, sarc, slen, owner = {}, [], [], {}, []
for e in eids:
    Q = smooth_path(edges[e][0])
    smP[e] = Q
    S, s, L = resample(Q, 2.0)
    slen[e] = L
    samp.append(S); sarc.append(s); owner.append(np.full(len(S), e))
samp, sarc, owner = np.vstack(samp), np.concatenate(sarc), np.concatenate(owner)
log(f"{len(samp):,} sample points every 2 um along {len(eids):,} segments, total length {sum(slen.values()) / 1000:.1f} mm")

# tangents from the smoothed path
tang = np.zeros_like(samp)
for e in eids:
    Q = smP[e]
    i = owner == e
    if len(Q) < 2:
        tang[i] = [1, 0, 0]
        continue
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
    s = sarc[i]
    a = np.vstack([np.interp(np.clip(s - 3, 0, d[-1]), d, Q[:, k]) for k in range(3)]).T
    b = np.vstack([np.interp(np.clip(s + 3, 0, d[-1]), d, Q[:, k]) for k in range(3)]).T
    tang[i] = b - a
tang /= np.maximum(np.linalg.norm(tang, axis=1, keepdims=True), 1e-6)

# (a) mask method
iz = np.clip(np.round(samp).astype(int), 0, [nz - 1, ny - 1, nx - 1])
d_mask = 2 * edt[tuple(iz.T)] - 1                           # voxel-centre distance -> wall at half voxel

# (b) FWHM on rays perpendicular to the vessel
ref = np.where(np.abs(tang[:, 0:1]) < 0.9, np.array([[1.0, 0, 0]]), np.array([[0, 1.0, 0]]))
u = np.cross(tang, ref); u /= np.linalg.norm(u, axis=1, keepdims=True)
v = np.cross(tang, u)
ANG = np.linspace(0, 2 * np.pi, 12, endpoint=False)
R = np.arange(0, 20.01, 0.25)
d_fwhm = np.full(len(samp), np.nan)
CH = 15000
for c0 in range(0, len(samp), CH):
    p, uu, vv = samp[c0:c0 + CH], u[c0:c0 + CH], v[c0:c0 + CH]
    dirs = np.cos(ANG)[None, :, None] * uu[:, None] + np.sin(ANG)[None, :, None] * vv[:, None]   # (n,12,3)
    coords = p[:, None, None, :] + dirs[:, :, None, :] * R[None, None, :, None]                   # (n,12,R,3)
    prof = ndimage.map_coordinates(raw, coords.reshape(-1, 3).T, order=1, mode="nearest").reshape(coords.shape[:3])
    peak = prof[:, :, :5].max(2)
    pk_i = prof[:, :, :5].argmax(2)
    bg = prof.min(2)
    half = bg + 0.5 * (peak - bg)
    below = prof < half[:, :, None]
    below &= np.arange(len(R))[None, None, :] > pk_i[:, :, None]
    has = below.any(2)
    k = np.where(has, below.argmax(2), 0)
    kk = np.clip(k, 1, len(R) - 1)
    p1 = np.take_along_axis(prof, (kk - 1)[..., None], 2)[..., 0]
    p2 = np.take_along_axis(prof, kk[..., None], 2)[..., 0]
    r = R[kk - 1] + (p1 - half) / np.maximum(p1 - p2, 1e-6) * 0.25
    good = has & (np.abs(dirs[:, :, 0]) < 0.6) & (peak - bg > 0)
    r = np.where(good, r, np.nan)
    nvalid = good.sum(1)
    with np.errstate(all="ignore"):
        d_fwhm[c0:c0 + CH] = np.where(nvalid >= 4, 2 * np.nanmedian(r, 1), np.nan)
log("FWHM profiles done")

# ------------------------------------------------------------------ per-segment summary
seg_rows, pt_rows = [], []
for e in eids:
    P, a, b, gap, btype = edges[e]
    i = np.flatnonzero(owner == e)
    s = sarc[i]
    L = slen[e]
    ra = node_r(a) if nodes[a][1] == "junction" else 0
    rb = node_r(b) if nodes[b][1] == "junction" else 0
    core = (s > ra + 1) & (s < L - rb - 1)
    use = i[core] if core.sum() >= 2 else i
    dm, df = d_mask[use], d_fwhm[use]
    Q = smP[e]
    chord = np.linalg.norm(Q[-1] - Q[0])
    seg_rows.append(dict(
        seg_id=e, node_a=a, node_b=b, length_um=round(L, 2),
        diam_mask_um=round(float(np.median(dm)), 2),
        diam_fwhm_um=round(float(np.nanmedian(df)), 2) if np.isfinite(df).any() else np.nan,
        diam_fwhm_iqr_um=round(float(np.subtract(*np.nanpercentile(df, [75, 25]))), 2) if np.isfinite(df).sum() > 1 else np.nan,
        n_samples=len(use), n_fwhm_valid=int(np.isfinite(df).sum()),
        mean_depth_um=round(float(Q[:, 0].mean()), 1),
        tortuosity=round(L / chord, 3) if chord > 0 else np.nan,
        touches_boundary=bool(on_boundary(a) or on_boundary(b)),
        gap_bridged_um=round(gap, 1), bridge_type=btype))
    for j in i:
        pt_rows.append((e, samp[j, 2], samp[j, 1], samp[j, 0], d_mask[j], d_fwhm[j]))

import pandas as pd

seg = pd.DataFrame(seg_rows)
seg["diameter_um"] = seg["diam_fwhm_um"].fillna(seg["diam_mask_um"])
seg["class"] = np.where(seg["diameter_um"] >= 10, "large (>=10 um)", "capillary (<10 um)")
deg = {n: len(adj[n]) for n in adj}
nod = pd.DataFrame([dict(node_id=n, x_um=round(nodes[n][0][2], 2), y_um=round(nodes[n][0][1], 2),
                         depth_um=round(nodes[n][0][0], 2), degree=deg[n],
                         kind=("boundary" if on_boundary(n) else ("end" if deg[n] == 1 else "junction")))
                    for n in sorted(adj)])
pts = pd.DataFrame(pt_rows, columns=["seg_id", "x_um", "y_um", "depth_um", "diam_mask_um", "diam_fwhm_um"]).round(2)
seg.to_csv(out / "network_segments.csv", index=False)
nod.to_csv(out / "network_nodes.csv", index=False)
pts.to_csv(out / "network_centerline_points.csv", index=False)

# full-resolution centreline paths as VTK polydata (ParaView): x, y, -depth; per-point and per-cell diameter
allP, lines, pd_m = [], [], []
o = 0
for e in eids:
    Q = smP[e]
    allP.append(np.c_[Q[:, 2], Q[:, 1], -Q[:, 0]])
    lines.append(np.r_[len(Q), np.arange(o, o + len(Q))])
    o += len(Q)
allP = np.vstack(allP)
pr = np.clip(np.round(np.c_[-allP[:, 2], allP[:, 1], allP[:, 0]]).astype(int), 0, [nz - 1, ny - 1, nx - 1])
with open(out / "network_centerlines.vtk", "w") as f:
    f.write("# vtk DataFile Version 3.0\nvessel centrelines from raw z-stack, mouse 745 (um; z = -depth)\nASCII\nDATASET POLYDATA\n")
    f.write(f"POINTS {len(allP)} float\n")
    np.savetxt(f, allP, fmt="%.2f")
    f.write(f"LINES {len(lines)} {sum(len(l) for l in lines)}\n")
    for l in lines:
        f.write(" ".join(map(str, l)) + "\n")
    f.write(f"CELL_DATA {len(lines)}\nSCALARS diameter_um float 1\nLOOKUP_TABLE default\n")
    np.savetxt(f, seg["diameter_um"].values, fmt="%.2f")
    f.write("SCALARS length_um float 1\nLOOKUP_TABLE default\n")
    np.savetxt(f, seg["length_um"].values, fmt="%.2f")
    f.write(f"POINT_DATA {len(allP)}\nSCALARS mask_radius_um float 1\nLOOKUP_TABLE default\n")
    np.savetxt(f, edt[tuple(pr.T)], fmt="%.2f")
log("tables + VTK written")

# ------------------------------------------------------------------ summary numbers
cap = seg[seg["class"].str.startswith("capillary")]
tot = seg["length_um"].sum()
deg_counts = nod["degree"].value_counts().sort_index()
summary = {
    **{f"bridging_{k}": v for k, v in bridge_stats.items()},
    "segments_containing_a_bridge": int((seg["bridge_type"] != "").sum()),
    "segments": len(seg), "nodes": len(nod), "total_length_mm": round(tot / 1000, 1),
    "junction_degrees": {int(k): int(v) for k, v in deg_counts.items()},
    "boundary_nodes": int((nod["kind"] == "boundary").sum()),
    "free_end_nodes_inside": int((nod["kind"] == "end").sum()),
    "median_segment_length_um": round(float(seg["length_um"].median()), 1),
    "capillary_segments": len(cap),
    "capillary_diam_fwhm_mean_um": round(float(cap["diam_fwhm_um"].mean()), 2),
    "capillary_diam_fwhm_median_um": round(float(cap["diam_fwhm_um"].median()), 2),
    "capillary_diam_mask_mean_um": round(float(cap["diam_mask_um"].mean()), 2),
    "capillary_diam_mask_paper_filter_mean_um": round(float(cap["diam_mask_um"][(cap["diam_mask_um"] >= 4) & (cap["diam_mask_um"] <= 20)].mean()), 2),
    "large_segments": int((seg["class"] != cap["class"].iloc[0]).sum()),
    "fwhm_missing_segments": int(seg["diam_fwhm_um"].isna().sum()),
    "length_weighted_capillary_diam_fwhm_um": round(float(np.average(cap["diam_fwhm_um"].fillna(cap["diam_mask_um"]), weights=cap["length_um"])), 2),
}

# ------------------------------------------------------------------ validation vs the .fig tracing (aligned earlier)
try:
    import scipy.io
    m = scipy.io.loadmat(next((panel / "Hernandez_etal_NatureNeurosci_Fig1e").glob("*.fig")), squeeze_me=True, struct_as_record=False)
    fl = []

    def walk(h):
        if getattr(h, "type", None) == "graph2d.lineseries":
            p = h.properties
            fl.append(np.c_[-np.atleast_1d(p.ZData) + 12, np.atleast_1d(p.XData) - 6, np.atleast_1d(p.YData) + 4].astype(float))  # z,y,x
        for k in np.atleast_1d(getattr(h, "children", [])):
            walk(k)

    walk(m["hgS_070000"])
    figpts = np.vstack([resample(l, 1.0)[0] for l in fl if len(l) > 1])
    ourpts = np.vstack([resample(smP[e], 1.0)[0] for e in eids])
    d1, _ = cKDTree(ourpts).query(figpts)
    d2, _ = cKDTree(figpts).query(ourpts)
    summary["fig_tracing_points_within_8um_of_new_centreline_pct"] = round(float(np.mean(d1 < 8) * 100), 1)
    summary["new_centreline_points_within_8um_of_fig_tracing_pct"] = round(float(np.mean(d2 < 8) * 100), 1)
except Exception as ex:  # validation is optional
    summary["fig_validation_error"] = str(ex)
(out / "network_summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))

# ------------------------------------------------------------------ figures
cmap = plt.get_cmap("turbo")
from mpl_toolkits.mplot3d.art3d import Line3DCollection
from matplotlib.collections import LineCollection

segsP = [smP[e] for e in eids]
dia = seg["diameter_um"].values
norm = plt.Normalize(3, 15)
fig = plt.figure(figsize=(24, 8.5), facecolor="black")
for k, (elev, azim, title) in enumerate([(90, -90, "Top view"), (0, -90, "Side view"), (22, -60, "Oblique view")]):
    ax = fig.add_axes([0.005 + k * 0.31, 0.02, 0.32, 0.88], projection="3d", facecolor="black")
    o = np.argsort(dia)
    lc = Line3DCollection([np.c_[segsP[i][:, 2], ny - segsP[i][:, 1], -segsP[i][:, 0]] for i in o],
                          colors=cmap(norm(dia[o])), linewidths=np.clip(dia[o] / 6, 0.4, 3))
    ax.add_collection3d(lc, autolim=False)
    ax.set_xlim(0, nx); ax.set_ylim(0, ny); ax.set_zlim(-nz, 0)
    ax.view_init(elev=elev, azim=azim)
    ax.set_box_aspect((nx, ny, nz), zoom=1.35 if k else 1.25)
    ax.set_axis_off()
    ax.set_title(title, color="white", fontsize=14)
cax = fig.add_axes([0.945, 0.2, 0.01, 0.55])
cb = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax)
cb.set_label("segment diameter (µm, FWHM)", color="white")
cb.ax.yaxis.set_tick_params(color="white", labelcolor="white")
fig.suptitle(f"Centreline network from the raw z-stack: {len(seg):,} segments, {tot / 1000:.0f} mm of vessel "
             f"(line width and colour = diameter)", color="white", fontsize=14)
fig.savefig(out / "network_3D_by_diameter.png", dpi=110, facecolor="black")
plt.close(fig)

fig, ax = plt.subplots(1, 3, figsize=(20, 5.8))
bins = np.arange(0, 30.5, 0.5)
ax[0].hist(seg["diam_fwhm_um"].dropna(), bins=bins, weights=seg.loc[seg["diam_fwhm_um"].notna(), "length_um"] / 1000,
           color="#4c72b0", alpha=0.85, label="intensity FWHM")
ax[0].hist(seg["diam_mask_um"], bins=bins, weights=seg["length_um"] / 1000, histtype="step", color="#dd5555", lw=1.8,
           label="mask (2 × distance to wall)")
ax[0].axvline(6.3, color="k", ls="--", lw=1); ax[0].axvline(5.8, color="k", ls=":", lw=1)
ax[0].text(6.5, ax[0].get_ylim()[1] * 0.92, "paper: 6.3 flowing /\n5.8 stalled (mean)", fontsize=9)
ax[0].set_xlabel("segment diameter (µm)"); ax[0].set_ylabel("vessel length (mm)")
ax[0].set_title("Diameter distribution (length-weighted)"); ax[0].legend()
ok = seg["diam_fwhm_um"].notna()
ax[1].scatter(seg.loc[ok, "diam_mask_um"], seg.loc[ok, "diam_fwhm_um"], s=4, alpha=0.35, color="#4c72b0")
ax[1].plot([0, 30], [0, 30], "k--", lw=1)
ax[1].set_xlim(0, 30); ax[1].set_ylim(0, 30)
ax[1].set_xlabel("mask diameter (µm)"); ax[1].set_ylabel("FWHM diameter (µm)")
ax[1].set_title("Two diameter methods, one point per segment")
ax[2].hist(seg["length_um"], bins=np.arange(0, 300, 5), color="#777")
ax[2].set_xlabel("segment length (µm)"); ax[2].set_ylabel("segments")
ax[2].set_title(f"Segment lengths (median {seg['length_um'].median():.0f} µm)")
fig.tight_layout()
fig.savefig(out / "network_diameter_stats.png", dpi=110)
plt.close(fig)

# check: centrelines on 30 um slabs of the raw image
slabs = [(0, 30), (60, 90), (150, 180), (240, 270), (320, 350)]
fig, ax = plt.subplots(1, len(slabs), figsize=(5 * len(slabs), 5.4))
for a, (z0, z1) in zip(ax, slabs):
    img = raw[z0:z1].max(0)
    lo, hi = np.percentile(img, [1, 99.7])
    a.imshow(np.clip((img - lo) / (hi - lo), 0, 1), cmap="gray")
    segs2, cols = [], []
    for i, Q in enumerate(segsP):
        inside = (Q[:, 0] >= z0) & (Q[:, 0] < z1)
        if inside.sum() >= 2:
            Qi = Q.copy(); Qi[~inside] = np.nan
            segs2.append(Qi[:, [2, 1]]); cols.append(cmap(norm(dia[i])))
    a.add_collection(LineCollection(segs2, colors=cols, linewidths=0.8))
    a.set_title(f"depth {z0}-{z1} µm"); a.set_axis_off()
fig.suptitle("Check: extracted centrelines (coloured by diameter) on 30 µm max-projection slabs of the raw vessel channel")
fig.tight_layout()
fig.savefig(out / "network_centerline_check.png", dpi=100)
plt.close(fig)

# zoomed check with diameter circles
fig, ax = plt.subplots(1, 2, figsize=(16, 8))
for a, (z0, y0, x0) in zip(ax, [(100, 300, 250), (20, 40, 200)]):
    W = 120
    img = raw[z0:z0 + 10, y0:y0 + W, x0:x0 + W].max(0)
    lo, hi = np.percentile(img, [1, 99.8])
    a.imshow(np.clip((img - lo) / (hi - lo), 0, 1), cmap="gray", extent=[x0, x0 + W, y0 + W, y0])
    sel = (samp[:, 0] >= z0) & (samp[:, 0] < z0 + 10) & (samp[:, 1] >= y0) & (samp[:, 1] < y0 + W) & (samp[:, 2] >= x0) & (samp[:, 2] < x0 + W)
    for p, d in zip(samp[sel][::2], d_fwhm[sel][::2]):
        if np.isfinite(d):
            a.add_patch(plt.Circle((p[2], p[1]), d / 2, fill=False, color="#ffcc00", lw=0.7))
    a.plot(samp[sel, 2], samp[sel, 1], ".", ms=1.5, color="#00e5ff")
    a.set_xlim(x0, x0 + W); a.set_ylim(y0 + W, y0)
    a.set_title(f"zoom {W}×{W} µm, depth {z0}-{z0 + 10} µm: centreline (cyan), FWHM diameter (yellow circles)")
fig.tight_layout()
fig.savefig(out / "network_diameter_zoom_check.png", dpi=100)
plt.close(fig)

# ------------------------------------------------------------------ 3D line viewer
pos, col, segid = [], [], []
for i, e in enumerate(eids):
    Q = smP[e][:: max(1, len(smP[e]) // 60)] if len(smP[e]) > 120 else smP[e]
    if len(Q) < 2:
        continue
    A = np.c_[Q[:-1, 2] - nx / 2, nz / 2 - Q[:-1, 0], Q[:-1, 1] - ny / 2]
    B = np.c_[Q[1:, 2] - nx / 2, nz / 2 - Q[1:, 0], Q[1:, 1] - ny / 2]
    pos.append(np.stack([A, B], 1).reshape(-1, 3))
    segid.append(np.full(2 * len(A), i))
pos = np.vstack(pos).astype(np.float32)
segid = np.concatenate(segid)
vd = dia[segid].astype(np.float32)
vdep = (nz / 2 - pos[:, 1]).astype(np.float32)
b64 = lambda a: base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()
st = dict(nx=nx, ny=ny, nz=nz, nseg=len(seg), length_mm=round(tot / 1000, 1),
          capd=summary["capillary_diam_fwhm_mean_um"])
html = (Path(__file__).with_name("network_viewer_template.html").read_text(encoding="utf-8")
        .replace("__POS__", b64(pos)).replace("__DIA__", b64(vd)).replace("__STATS__", json.dumps(st)))
(out / "network_3D_viewer.html").write_text(html, encoding="utf-8")
log(f"viewer written ({(out / 'network_3D_viewer.html').stat().st_size / 1e6:.1f} MB); done")
