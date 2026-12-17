"""skel.npy -> raw graph (nodes, edges) as in BG1-2 s2_rebuild.skel_graph, vectorised for ~1M skeleton voxels.
Junction voxel clusters become one node; runs of degree-2 voxels become edges.  Coordinates (s,r,c) voxel index.
Writes work/skel_raw.pkl"""
import time, pickle, numpy as np
from collections import defaultdict
from scipy import sparse
from scipy.sparse.csgraph import connected_components
from chunks import *
t0 = time.time()
def log(*a): print('[%5.0fs]' % (time.time() - t0), *a, flush=True)
K = load('skel.npy')
V = np.concatenate([np.argwhere(np.asarray(K[a:b])) + [a, 0, 0] for a, b, _, _ in slabs(100, 0)]).astype(np.int64)
key = (V[:, 0] * N + V[:, 1]) * N + V[:, 2]          # argwhere order is already sorted
n = len(V); log('skeleton voxels', n)
offs = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) > (0, 0, 0)]
I, J, Wt = [], [], []
for o in offs:
    W2 = V + o; ok = ((W2 >= 0) & (W2 < N)).all(1); k2 = (W2[:, 0] * N + W2[:, 1]) * N + W2[:, 2]
    j = np.searchsorted(key, k2); j = np.minimum(j, n - 1); hit = ok & (key[j] == k2)
    I.append(np.flatnonzero(hit)); J.append(j[hit]); Wt.append(np.full(hit.sum(), np.linalg.norm(o)))
I = np.concatenate(I); J = np.concatenate(J); Wt = np.concatenate(Wt)
log('voxel links', len(I))
# drop diagonal shortcuts of triangles: link i-j (longer than 1) when a k touches both with shorter links
adj = defaultdict(dict)
for i, j, w in zip(I.tolist(), J.tolist(), Wt.tolist()): adj[i][j] = w; adj[j][i] = w
order = np.argsort(-Wt); removed = 0
for q in order:
    if Wt[q] <= 1.01: break
    i, j = int(I[q]), int(J[q]); d = Wt[q]
    if j not in adj[i]: continue
    for k in adj[i].keys() & adj[j].keys():
        if adj[i][k] < d and adj[j][k] < d:
            del adj[i][j]; del adj[j][i]; removed += 1; break
log('diagonal shortcuts removed', removed)
deg = np.array([len(adj[i]) for i in range(n)])
log('degree counts', np.bincount(deg)[:8])
# junction clusters
jv = np.flatnonzero(deg > 2); jset = set(jv.tolist())
rows = [(i, j) for i in jv.tolist() for j in adj[i] if j in jset]
m = len(jv); loc = {v: k for k, v in enumerate(jv.tolist())}
if rows:
    r = np.array([loc[i] for i, j in rows]); c = np.array([loc[j] for i, j in rows])
    G = sparse.coo_matrix((np.ones(len(r)), (r, c)), shape=(m, m))
    nc, cl = connected_components(G, directed=False)
else:
    nc, cl = m, np.arange(m)
lab = {}; nodes = {}
acc = np.zeros((nc, 3)); cnt = np.zeros(nc); np.add.at(acc, cl, V[jv]); np.add.at(cnt, cl, 1)
for k in range(nc): nodes[k] = acc[k] / cnt[k]
for v, k in zip(jv.tolist(), cl.tolist()): lab[v] = k
for v in np.flatnonzero(deg <= 1).tolist():
    k = len(nodes); nodes[k] = V[v].astype(float); lab[v] = k
log('nodes', len(nodes))
edges = []; seen = set()
for v0 in lab:
    for q in adj[v0]:
        if q in lab:
            if lab[q] != lab[v0] and (q, v0) not in seen:
                seen.add((v0, q)); edges.append((lab[v0], lab[q], np.array([nodes[lab[v0]], nodes[lab[q]]])))
            continue
        if (v0, q) in seen: continue
        path = [v0, q]; seen.add((v0, q))
        while path[-1] not in lab:
            nb = [x for x in adj[path[-1]] if x != path[-2]]
            if not nb: break
            path.append(nb[0])
            if len(path) > 200000: break
        seen.add((path[-1], path[-2]))
        if path[-1] in lab:
            edges.append((lab[v0], lab[path[-1]], np.vstack([nodes[lab[v0]], V[path[1:-1]], nodes[lab[path[-1]]]]).astype(float)))
# closed loops of degree-2 voxels with no junction are dropped (isolated rings)
L = sum(float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum()) for *_, P in edges)
log('raw skeleton graph: nodes', len(nodes), 'edges', len(edges), 'length %.1f mm' % (L / 1000))
import chunks; pickle.dump((nodes, edges), open(chunks.path('skel_raw.pkl'), 'wb'))
