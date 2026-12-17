"""Join a dead end to the network across a short gap, only where the image shows vessel signal all along the gap.
(BG1-2 did this in network.py step 3b plus a dead-end review.)  Rules:
 - candidate = nearest point of another vessel (or another dead end) within GAPMAX um, ahead of the end
   (angle to the end direction under ~70 deg), not across the vessel's own path;
 - the straight bridge must stay on signal: the 10th percentile of norm.npy along it >= MINSIG (the mask used 0.3,
   background is ~0.06-0.1), so a dark gel-fill gap or a vessel that simply fades out is NOT bridged;
 - a bridge never runs inside the end's own vessel (first 3 um excluded) and an end joins at most one place."""
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from s3_graph import plen, resample, SHAPE, exit_face, O
GAPMAX = 14.0; MINSIG = 0.16
_NM = None
def norm():
    global _NM
    if _NM is None: _NM = np.load(O + r'\norm.npy', mmap_mode='r')
    return _NM
def profile(p, q, h=0.5):
    n = max(2, int(np.linalg.norm(q - p) / h) + 1); L = np.linspace(p, q, n)
    lo = np.maximum(np.floor(L.min(0)).astype(int) - 2, 0); hi = np.minimum(np.ceil(L.max(0)).astype(int) + 3, SHAPE)
    B = np.asarray(norm()[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]], np.float32)
    return ndi.map_coordinates(B, (L - lo).T, order=1, mode='nearest')
def bridge(G, edt, log=print):
    from edits import attach
    R = lambda p: float(edt[tuple(np.clip(np.round(p).astype(int), 0, SHAPE - 1))])
    ends = []
    for n in list(G.N):
        if G.deg(n) != 1: continue
        e = G.adj[n][0]; a, b, P = G.E[e]; Q = P if a == n else P[::-1]
        if exit_face(Q, R(Q[len(Q) // 2])): continue
        ends.append((n, e, Q))
    pts = []; own = []
    for e, (a, b, P) in G.E.items():
        Q = resample(P, 1.0); pts.append(Q); own += [e] * len(Q)
    pts = np.vstack(pts); own = np.array(own); T = cKDTree(pts)
    plan = []
    for n, e, Q in ends:
        p = Q[0]; Qr = resample(Q, 1.0); k = min(6, len(Qr) - 1); t = Qr[0] - Qr[k]; t /= max(np.linalg.norm(t), 1e-6)
        best = None
        for i in T.query_ball_point(p, GAPMAX):
            if own[i] == e: continue
            q = pts[i]; d = q - p; L = np.linalg.norm(d)
            if L < 0.5: continue
            c = float(d @ t) / L
            if c < 0.35: continue
            pr = profile(p, q)
            sig = float(np.percentile(pr, 10))
            if sig < MINSIG: continue
            score = L * (1.6 - c) / (0.5 + sig)
            if best is None or score < best[0]: best = (score, q, L, sig, int(own[i]))
        if best: plan.append((n, best))
    done = 0; used = set(); lens = []
    for n, (score, q, L, sig, f) in sorted(plan, key=lambda x: x[1][0]):
        if n not in G.N or G.deg(n) != 1 or n in used: continue
        try:
            m, qm = attach(G, q, edt)
        except Exception as x:
            continue
        if m == n: continue
        used.add(m); used.add(n)
        P = np.linspace(G.N[n], qm, max(2, int(np.linalg.norm(qm - G.N[n])) + 1))
        G.E[max(G.E) + 1] = [n, m, P]; G.reindex(); done += 1; lens.append(L)
    log('dead ends %d, bridged %d (gap median %.1f um, max %.1f)' % (len(ends), done, np.median(lens) if lens else 0, max(lens) if lens else 0))
    return G
