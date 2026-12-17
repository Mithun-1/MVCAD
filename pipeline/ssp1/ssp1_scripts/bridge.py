"""Join a dead end to the network along the bright image path, only where the image shows vessel signal all the way.
Mithun's rule (17 Dec 2026): no vessel may end inside the geometry. Each interior end either joins the network where
the image shows it does, or is removed (s3_graph.prune does that, repeatedly).  Rules here:
 - candidates: points of other vessels (or other dead ends) within GAPMAX um, ahead of the end (cos >= COSMIN);
 - the path is the cheapest route through the smoothed image (cost 1/(norm+0.04), as edits.trace), from the end to
   the candidate, inside a block around both;
 - accepted only if the 10th percentile of norm.npy along the path >= MINSIG (mask level 0.3, background 0.06-0.1)
   and the path is at most 1.6x the straight distance: a dark gel-fill gap or a vessel that fades out is NOT joined;
 - an end joins at most one place; each join is recorded in work/bridges.pkl for review pictures."""
import numpy as np, pickle
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from skimage.graph import route_through_array
from s3_graph import plen, resample, SHAPE, exit_face, O
GAPMAX = 20.0; MINSIG = 0.20; COSMIN = 0.4
_NM = None
def norm():
    global _NM
    if _NM is None: _NM = np.load(O + r'\norm.npy', mmap_mode='r')
    return _NM
def route(p, q, pad=6):
    lo = np.maximum(np.floor(np.minimum(p, q)).astype(int) - pad, 0); hi = np.minimum(np.ceil(np.maximum(p, q)).astype(int) + pad + 1, SHAPE)
    B = np.asarray(norm()[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]], np.float32)
    a = np.clip(np.round(p).astype(int) - lo, 0, np.array(B.shape) - 1); b = np.clip(np.round(q).astype(int) - lo, 0, np.array(B.shape) - 1)
    path, _ = route_through_array(1 / (np.clip(B, 0, 2) + .04), a, b, fully_connected=True, geometric=True)
    P = np.array(path, float) + lo
    sig = ndi.map_coordinates(B, (P - lo).T, order=1, mode='nearest')
    if len(P) > 4: P = np.vstack([P[:1], ndi.gaussian_filter1d(P, 1.5, axis=0, mode='nearest')[1:-1], P[-1:]])
    P[0] = p; P[-1] = q
    return P, sig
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
        cand = []
        for i in T.query_ball_point(p, GAPMAX):
            if own[i] == e: continue
            d = pts[i] - p; L = np.linalg.norm(d)
            if L < 0.5: continue
            c = float(d @ t) / L
            if c >= COSMIN: cand.append((L * (1.5 - c), i, L, c))
        best = None
        for _, i, L, c in sorted(cand)[:4]:
            P, sig = route(p, pts[i])
            s10 = float(np.percentile(sig, 10)); pl = plen(P)
            if s10 < MINSIG or pl > 1.6 * L + 2: continue
            score = pl * (1.6 - c) / (0.5 + s10)
            if best is None or score < best[0]: best = (score, pts[i], pl, s10, P)
        if best: plan.append((n, best))
    done = 0; used = set(); lens = []; rec = []
    for n, (score, q, L, sig, P) in sorted(plan, key=lambda x: x[1][0]):
        if n not in G.N or G.deg(n) != 1 or n in used: continue
        try: m, qm = attach(G, q, edt)
        except Exception: continue
        if m == n: continue
        used.add(m); used.add(n); P = P.copy(); P[0] = G.N[n]; P[-1] = qm
        G.E[max(G.E) + 1] = [n, m, P]; G.reindex(); done += 1; lens.append(L); rec.append((P, L, sig))
    log('interior dead ends %d, joined along the image %d (path median %.1f um, max %.1f)' % (len(ends), done, np.median(lens) if lens else 0, max(lens) if lens else 0))
    pickle.dump(rec, open(O + r'\bridges.pkl', 'wb'))
    return G
