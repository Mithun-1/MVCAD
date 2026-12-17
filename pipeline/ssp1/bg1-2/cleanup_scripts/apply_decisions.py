"""Apply the dead-end review decisions, then structural clean-up, then re-measure and export.

decisions: cleanup/decisions/group{1,2,3}.csv with columns end_id, decision (delete|connect|exit), candidate (A|B|C|X),
           confidence, note.   candidate X = custom path in cleanup/custom_candidates/<end_id>.json
steps:
  1. deletions: remove the dead-end chain (tip -> first junction)
  2. connections: add the image path (tip -> target centreline), splitting the target segment there;
     if the target was deleted, re-search a path to the remaining network (accept if signal p10 >= 0.25, else delete)
  3. structural: contract segments shorter than the vessel radius at their ends (duplicate junctions inside one
     vessel), drop parallel duplicates and tiny self-loops (ladders in wide vessels), merge pass-through nodes
  4. any dead end left inside the volume -> reported (round 2)
  5. re-measure diameters (mask + FWHM) and export tables, VTK, figures, viewer to cleanup/final/

usage: python apply_decisions.py
"""
import base64
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import ndimage
from skimage.graph import MCP_Geometric

from netio import CLEAN, NET, SHAPE, WORK, Graph, on_face, plen

t0 = time.time()
log = lambda m: print(f"[{time.time() - t0:6.0f}s] {m}", flush=True)
nz, ny, nx = SHAPE
DEC_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else CLEAN / "decisions"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else CLEAN / "final"
OUT.mkdir(parents=True, exist_ok=True)

ROUND = Path(sys.argv[3]) if len(sys.argv) > 3 else CLEAN      # folder with the input graph, evidence, candidates
G = Graph.load(ROUND / ("graph_in.pkl" if (ROUND / "graph_in.pkl").exists() else "graph_v0.pkl"))
ev = pd.read_csv(ROUND / "evidence.csv")
cands = {int(k): v for k, v in json.loads((ROUND / "candidates.json").read_text()).items()}
for f in (ROUND / "custom_candidates").glob("*.json") if (ROUND / "custom_candidates").exists() else []:
    c = json.loads(f.read_text())
    cands.setdefault(int(f.stem), []).append(dict(c, label="X"))
dec = pd.concat([pd.read_csv(f) for f in sorted(DEC_DIR.glob("group*.csv"))], ignore_index=True)
dec["decision"] = dec["decision"].str.strip().str.lower()
dec["candidate"] = dec["candidate"].fillna("").astype(str).str.strip().str.upper()
dec = dec.drop_duplicates("end_id", keep="last").set_index("end_id")
missing = sorted(set(ev["end_id"]) - set(dec.index))
log(f"decisions: {len(dec)} ({dec['decision'].value_counts().to_dict()}); missing: {len(missing)}")
for n in missing:                                                     # fall back to the evidence suggestion
    s = ev.loc[ev["end_id"] == n, "suggestion"].iloc[0]
    dec.loc[n] = dict(decision="connect" if s.startswith("connect") else "delete",
                      candidate=s.split()[1].rstrip("?") if s.startswith("connect") else "", confidence="auto", note="fallback")

raw = ndimage.gaussian_filter(np.load(WORK / "raw_vessel_channel_1um.npy").astype(np.float32), 0.7)
mask = np.load(WORK / "vessel_mask_1um.npy")
edt = ndimage.distance_transform_edt(mask).astype(np.float32)
log("volumes loaded")

nid = [max(G.nodes) + 1]
eid = [max(G.edges) + 1]


def new_node(p):
    n = nid[0]; nid[0] += 1
    G.nodes[n] = np.asarray(p, float)
    return n


def add_edge(P, a, b, **kw):
    e = eid[0]; eid[0] += 1
    G.edges[e] = dict(P=np.asarray(P, float), a=a, b=b, diam=np.nan, bridge=kw.get("bridge", ""))
    G.adj[a].add(e); G.adj[b].add(e)
    return e


def del_edge(e):
    d = G.edges.pop(e)
    G.adj[d["a"]].discard(e); G.adj[d["b"]].discard(e)
    for n in (d["a"], d["b"]):
        if not G.adj[n]:
            G.adj.pop(n, None); G.nodes.pop(n, None)


def split_edge_at(e, p):
    """split edge e at the path point nearest to p; return the node there"""
    d = G.edges[e]
    P = d["P"]
    k = int(np.argmin(np.linalg.norm(P - p, axis=1)))
    if k <= 1:
        return d["a"]
    if k >= len(P) - 2:
        return d["b"]
    m = new_node(P[k])
    a, b, br = d["a"], d["b"], d["bridge"]
    del_edge(e)
    G.nodes[m] = P[k]
    add_edge(P[:k + 1], a, m, bridge=br); add_edge(P[k:], m, b, bridge=br)
    G.nodes[a] = G.nodes.get(a, P[0]); G.nodes[b] = G.nodes.get(b, P[-1])
    return m


def find_edge_near(p, exclude=()):
    best, be = 1e9, None
    for e, d in G.edges.items():
        if e in exclude:
            continue
        P = d["P"]
        if np.abs(P[:, 0] - p[0]).min() > 6:
            continue
        dd = np.linalg.norm(P - p, axis=1).min()
        if dd < best:
            best, be = dd, e
    return be, best


def chain_edges(n):
    if n not in G.adj or len(G.adj[n]) != 1:
        return [], None
    (e,) = G.adj[n]
    es, cur = [e], G.other(e, n)
    while G.degree(cur) == 2:
        e2 = next(x for x in G.adj[cur] if x != es[-1])
        if e2 in es:
            break
        es.append(e2); cur = G.other(e2, cur)
    return es, cur


# ------------------------------------------------------------------ 1. deletions
stats = defaultdict(int)
for n, r in dec.iterrows():
    if r["decision"] == "delete":
        es, _ = chain_edges(n)
        for e in es:
            if e in G.edges:
                del_edge(e)
        stats["deleted_chains"] += 1
        stats["deleted_length_um"] += 0
log(f"deletions applied: {stats['deleted_chains']}")

# ------------------------------------------------------------------ 2. connections
lab = np.zeros(SHAPE, np.int32)


def rebuild_lab():
    lab[:] = 0
    for e, d in G.edges.items():
        P = d["P"]
        pts = [P[:1]]
        for a, b in zip(P[:-1], P[1:]):
            k = max(int(np.linalg.norm(b - a) / 0.5), 1)
            pts.append(a + (b - a) * np.linspace(0, 1, k + 1)[1:, None])
        q = np.clip(np.round(np.vstack(pts)).astype(int), 0, [nz - 1, ny - 1, nx - 1])
        lab[tuple(q.T)] = e + 1


def research(n, H=32):
    """minimal-cost image path from free end n to any other network centreline (fallback)"""
    es, base = chain_edges(n)
    tip = G.nodes[n]
    lo = np.maximum(np.round(tip).astype(int) - H, 0)
    hi = np.minimum(np.round(tip).astype(int) + H + 1, SHAPE)
    sl = tuple(slice(a, b) for a, b in zip(lo, hi))
    sub = raw[sl]
    bg = np.percentile(sub, 20)
    ref = np.median(raw[lab > 0][:1]) if False else np.percentile(sub, 99)
    scale = max(ref - bg, 1e-6)
    cost = 1.0 / (np.clip((sub - bg) / scale, 0, 1.5) + 0.05)
    lb = lab[sl]
    own = ndimage.binary_dilation(np.isin(lb, np.array(es) + 1), iterations=3)
    tl = np.round(tip).astype(int) - lo
    zz, yy, xx = np.indices(sub.shape)
    own &= ((zz - tl[0]) ** 2 + (yy - tl[1]) ** 2 + (xx - tl[2]) ** 2) > 9
    if base is not None and base in G.nodes:
        bl = G.nodes[base] - lo
        own |= ((zz - bl[0]) ** 2 + (yy - bl[1]) ** 2 + (xx - bl[2]) ** 2) <= 15 ** 2
    cost[own] = 1e4
    targ = (lb > 0) & ~np.isin(lb, np.array(es) + 1) & ~own
    if not targ.any():
        return None
    m = MCP_Geometric(cost, fully_connected=True)
    cum, _ = m.find_costs([tuple(tl)])
    tv = np.argwhere(targ)
    j = int(np.argmin(cum[tuple(tv.T)]))
    path = np.array(m.traceback(tuple(tv[j]))) + lo
    ps = (ndimage.map_coordinates(raw, path.T.astype(float), order=1) - bg) / scale
    inner = ps[2:-2] if len(ps) > 6 else ps
    return dict(path=path.tolist(), target_seg=int(lb[tuple(tv[j])] - 1), target_zyx=(tv[j] + lo).tolist(),
                path_p10=float(np.percentile(inner, 10)))


rebuild_lab()
# which dead end owns each original chain segment (to stop two ends that chose each other from double-linking)
seg_to_end = {int(s): int(r.end_id) for r in ev.itertuples() for s in str(r.chain_segs).split()}
conn_target_end = {}
for n, r in dec.iterrows():
    if r["decision"] != "connect" or n not in G.adj or len(G.adj[n]) != 1:
        continue
    c = next((c for c in cands.get(n, []) if c["label"] == r["candidate"]), None)
    if c is not None:
        m_end = seg_to_end.get(int(c["target_seg"]))
        if m_end is not None and conn_target_end.get(m_end) == n:
            stats["skipped_mutual_duplicate"] += 1          # m already linked into n's chain
            continue
        conn_target_end[n] = m_end
    es, base = chain_edges(n)
    if c is not None and c["target_seg"] in G.edges:
        tgt_e, tgt_p = c["target_seg"], np.array(c["target_zyx"], float)
    else:
        e2, dist = find_edge_near(np.array(c["target_zyx"], float), exclude=es) if c else (None, 1e9)
        if c is not None and e2 is not None and dist <= 3:
            tgt_e, tgt_p = e2, np.array(c["target_zyx"], float)
        else:
            alt = research(n)
            if alt is None or alt["path_p10"] < 0.25:
                for e in es:
                    if e in G.edges:
                        del_edge(e)
                stats["connect_target_gone_deleted"] += 1
                continue
            c, tgt_e, tgt_p = alt, alt["target_seg"], np.array(alt["target_zyx"], float)
            stats["connect_retargeted"] += 1
    if tgt_e in es:
        continue
    m = split_edge_at(tgt_e, tgt_p)
    path = np.array(c["path"], float)
    path = np.vstack([G.nodes[n], path[1:-1], G.nodes[m]]) if len(path) > 2 else np.vstack([G.nodes[n], G.nodes[m]])
    if len(path) > 5:                                     # smooth the voxel staircase
        k = np.ones(5) / 5
        sm = np.vstack([np.convolve(np.pad(path[:, i], 2, mode="edge"), k, "valid") for i in range(3)]).T
        sm[0], sm[-1] = path[0], path[-1]
        path = sm
    add_edge(path, n, m, bridge="image_path")
    stats["connected"] += 1
    rebuild_lab() if stats["connected"] % 50 == 0 else None
log(f"connections applied: {dict(stats)}")


# ------------------------------------------------------------------ 3. structural clean-up
def node_r(n):
    z, y, x = np.clip(np.round(G.nodes[n]).astype(int), 0, [nz - 1, ny - 1, nx - 1])
    return float(edt[z, y, x])


def merge_deg2():
    changed = True
    while changed:
        changed = False
        for n in list(G.adj):
            es = G.adj.get(n)
            if not es or len(es) != 2:
                continue
            e1, e2 = list(es)
            d1, d2 = G.edges[e1], G.edges[e2]
            if d1["a"] == d1["b"] or d2["a"] == d2["b"]:
                continue
            P1 = G.path_from(e1, n)[::-1]; o1 = G.other(e1, n)
            P2 = G.path_from(e2, n); o2 = G.other(e2, n)
            br = "+".join(sorted({d1["bridge"], d2["bridge"]} - {""}))
            del_edge(e1); del_edge(e2)
            if o1 not in G.nodes: G.nodes[o1] = P1[0]
            if o2 not in G.nodes: G.nodes[o2] = P2[-1]
            add_edge(np.vstack([P1, P2[1:]]), o1, o2, bridge=br)
            changed = True


def contract(e):
    d = G.edges[e]
    a, b = d["a"], d["b"]
    ra, rb = node_r(a), node_r(b)
    keep, gone = (a, b) if (G.degree(a), ra) >= (G.degree(b), rb) else (b, a)
    del_edge(e)
    if gone not in G.nodes:
        return
    pk = G.nodes[keep]
    for e2 in list(G.adj.get(gone, ())):
        d2 = G.edges[e2]
        P = d2["P"].copy()
        if d2["a"] == gone:
            P[0] = pk; d2["a"] = keep
        if d2["b"] == gone:
            P[-1] = pk; d2["b"] = keep
        d2["P"] = P
        G.adj[keep].add(e2)
    G.adj.pop(gone, None); G.nodes.pop(gone, None)


merge_deg2()
# leftover tip stubs (e.g. the far tip of a facing pair after the first end linked into its chain)
def prune_stubs():
    total = 0
    for it in range(5):
        cut = 0
        for e in list(G.edges):
            if e not in G.edges:
                continue
            d = G.edges[e]
            for tip, base in ((d["a"], d["b"]), (d["b"], d["a"])):
                if G.degree(tip) == 1 and G.degree(base) >= 3 and not on_face(G.nodes[tip], 6) \
                        and plen(d["P"]) < max(8.0, node_r(base) + 4):
                    del_edge(e); cut += 1
                    break
        merge_deg2()
        total += cut
        if not cut:
            break
    return total


stats["leftover_stubs_trimmed"] = prune_stubs()
log(f"leftover stubs trimmed: {stats['leftover_stubs_trimmed']}")
for it in range(10):
    n_c = n_par = n_loop = 0
    for e in sorted(G.edges, key=lambda e: plen(G.edges[e]["P"])):
        if e not in G.edges:
            continue
        d = G.edges[e]
        if d["a"] == d["b"]:
            continue
        L = plen(d["P"])
        if L < min(node_r(d["a"]), node_r(d["b"])) + 1.5 and G.degree(d["a"]) >= 3 and G.degree(d["b"]) >= 3:
            contract(e); n_c += 1
    # self-loops and parallel duplicates
    for e in list(G.edges):
        if e not in G.edges:
            continue
        d = G.edges[e]
        if d["a"] == d["b"] and plen(d["P"]) < 4 * node_r(d["a"]) + 12:
            del_edge(e); n_loop += 1
    pairs = defaultdict(list)
    for e, d in G.edges.items():
        if d["a"] != d["b"]:
            pairs[tuple(sorted((d["a"], d["b"])))].append(e)
    for (a, b), es in pairs.items():
        if len(es) < 2:
            continue
        r = max(node_r(a), node_r(b))
        es = sorted(es, key=lambda e: -float(np.mean(edt[tuple(np.clip(np.round(G.edges[e]["P"]).astype(int), 0, [nz - 1, ny - 1, nx - 1]).T)])))
        L0 = plen(G.edges[es[0]]["P"])
        for e in es[1:]:
            L = plen(G.edges[e]["P"])
            if L < 1.6 * L0 + 2 * r and L < 8 * r + 20:          # same vessel traced twice
                del_edge(e); n_par += 1
    merge_deg2()
    log(f"structural pass {it + 1}: contracted {n_c}, parallel removed {n_par}, self-loops removed {n_loop}; "
        f"edges {len(G.edges)}")
    if n_c + n_par + n_loop == 0:
        break

# isolated small pieces left over
comp, cl = {}, 0
for n in list(G.adj):
    if n in comp:
        continue
    cl += 1; st = [n]; comp[n] = cl
    while st:
        m = st.pop()
        for e in G.adj[m]:
            o = G.other(e, m)
            if o not in comp:
                comp[o] = cl; st.append(o)
clen = defaultdict(float)
for e, d in G.edges.items():
    clen[comp[d["a"]]] += plen(d["P"])
main = max(clen, key=clen.get)
for e in [e for e, d in G.edges.items() if clen[comp[d["a"]]] < 40]:
    del_edge(e)
merge_deg2()
G.save(OUT / "graph_v1.pkl")

dead = [n for n in G.adj if G.degree(n) == 1 and not on_face(G.nodes[n], tol=6)]
pd.DataFrame([dict(end_id=n, depth=G.nodes[n][0], y=G.nodes[n][1], x=G.nodes[n][2]) for n in dead]).to_csv(
    OUT / "remaining_dead_ends.csv", index=False)
log(f"after clean-up: {len(G.edges)} edges, {len(G.nodes)} nodes, dead ends left inside: {len(dead)}, "
    f"components {len(set(comp[G.edges[e]['a']] for e in G.edges))}")

# ------------------------------------------------------------------ 5. measure + export
exec((Path(__file__).parent / "measure_export.py").read_text(encoding="utf-8-sig"))
