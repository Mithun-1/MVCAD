"""Vessel graph in the volume frame (depth,row,col um): nodes, edges with polylines, topology clean-up and exits.

Ported from cfd_model/scripts/s3_graph.py (InVivo1). Face names here are vol faces: z0/z1 = depth (slice) low/high,
y0/y1 = row low/high, x0/x1 = column low/high. Thresholds are the tuned ones (um).
"""
from __future__ import annotations

import itertools
from collections import defaultdict

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

from .common import plen, resample

SHAPE = np.array((53, 500, 400))  # set by configure() from the volume
PX, DZ = 1.0, 1.0                 # source pixel size and slice spacing (um), set by configure(); the volume is 1 um


def configure(shape, px=None, dz=None):
    global SHAPE, PX, DZ
    SHAPE = np.array(shape)
    if px is not None:
        PX = float(px)
    if dz is not None:
        DZ = float(dz)


RES_CAP = 1.5        # um: thick slices (5 um) must not stretch the length limits without end


def res_um():
    """the coarsest step of the source image (um), capped: what a length limit cannot resolve below"""
    return min(max(1.0, PX, DZ), RES_CAP)


class Net:
    """N: {node id: xyz}, E: {edge id: [a, b, P (n x 3)]}, adj: node -> edge ids (an edge twice for a loop)."""

    def __init__(s, nodes, edges):
        s.N = {k: np.array(v, float) for k, v in nodes.items()}
        s.E = {i: [a, b, np.array(P, float)] for i, (a, b, P) in enumerate(edges)}
        s.reindex()

    def reindex(s):
        s.adj = defaultdict(list)
        for e, (a, b, _) in s.E.items():
            s.adj[a].append(e)
            s.adj[b].append(e)
        s.N = {n: p for n, p in s.N.items() if s.adj.get(n)}
        ids = list(s.E)
        s.rising = all(x < y for x, y in zip(ids, ids[1:]))

    def deg(s, n):
        return len(s.adj.get(n, ()))

    def drop(s, es):
        for e in set(es):
            s.E.pop(e, None)
        s.reindex()

    def merge2(s):
        """join the two edges at every node of degree 2"""
        for n in list(s.N):
            if s.deg(n) != 2:
                continue
            e, f = s.adj[n]
            if e == f:
                continue
            a, b, P = s.E[e]
            c, d, Q = s.E[f]
            if b != n:
                a, b, P = b, a, P[::-1]
            if c != n:
                c, d, Q = d, c, Q[::-1]
            s.E[e] = [a, d, np.vstack([P, Q[1:]])]
            del s.E[f]
            s.adj[n] = []
            s.adj[d] = [e if x == f else x for x in s.adj[d]]
        s.reindex()

    def contract(s, e):
        """remove edge e and join its two nodes at their degree-weighted mean; the shift fades out along each vessel.
        adj has to be up to date: only the two nodes are re-indexed, which gives the same adj as reindex()"""
        a, b, P = s.E.pop(e)
        for n in (a, b):
            if n in s.adj:
                s.adj[n] = [f for f in s.adj[n] if f != e]
                if not s.adj[n]:
                    del s.adj[n]
                    s.N.pop(n, None)
        if a == b or a not in s.N or b not in s.N:
            return
        m = (s.N[a] * s.deg(a) + s.N[b] * s.deg(b)) / (s.deg(a) + s.deg(b))
        for n in (a, b):
            for f in set(s.adj[n]):
                x, y, Q = s.E[f]
                Q = Q.copy()
                L = max(plen(Q), 1e-6)
                d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
                w = min(L, max(4, 2 * np.linalg.norm(m - s.N[n])))
                if x == n:
                    Q += np.clip(1 - d / w, 0, 1)[:, None] * (m - s.N[n])
                if y == n:
                    Q += np.clip(1 - (L - d) / w, 0, 1)[:, None] * (m - s.N[n])
                s.E[f] = [a if x in (a, b) else x, a if y in (a, b) else y, Q]
        s.N[a] = m
        if not s.rising:       # edge ids out of order: only reindex() knows the order
            s.reindex()
            return
        s.adj[a] = sorted(s.adj[a] + s.adj.pop(b))
        del s.N[b]

    # storage
    def to_dict(s):
        ids = sorted(s.E)
        nid = sorted(s.N)
        return dict(node_id=np.array(nid, np.int64), node_xyz=np.array([s.N[n] for n in nid]).reshape(-1, 3),
                    edge_id=np.array(ids, np.int64), edge_a=np.array([s.E[e][0] for e in ids], np.int64),
                    edge_b=np.array([s.E[e][1] for e in ids], np.int64), edge_P=[s.E[e][2] for e in ids])

    @classmethod
    def from_dict(cls, d):
        g = cls({}, [])
        g.N = {int(n): np.array(p, float) for n, p in zip(d['node_id'], d['node_xyz'])}
        g.E = {int(e): [int(a), int(b), np.array(P, float)] for e, a, b, P in zip(d['edge_id'], d['edge_a'], d['edge_b'], d['edge_P'])}
        g.reindex()
        return g

    def length_mm(s):
        return sum(plen(P) for *_, P in s.E.values()) / 1000


def faces(p):
    z, y, x = p
    return dict(z0=z, z1=SHAPE[0] - 1 - z, y0=y, y1=SHAPE[1] - 1 - y, x0=x, x1=SHAPE[2] - 1 - x)


NORM = dict(z0=(-1, 0, 0), z1=(1, 0, 0), y0=(0, -1, 0), y1=(0, 1, 0), x0=(0, 0, -1), x1=(0, 0, 1))
FACE = dict(z0=(0, -1), z1=(0, 1), y0=(1, -1), y1=(1, 1), x0=(2, -1), x1=(2, 1))   # (vol axis, sign)


def endtan(P, k=8):
    Q = P[:k + 1]
    t = Q[0] - Q[-1]
    return t / max(np.linalg.norm(t), 1e-6)


NEAR_Z, FAR_Z, NEAR_S, FAR_S = 5, 8, 10, 18     # how near an image face a free end must be to leave through it


def exit_face(P, r):
    """P starts at the free end. Face the vessel leaves through, or None."""
    t = endtan(resample(P, 1.0), max(8, int(2 * r)))
    best = None
    for f, d in faces(P[0]).items():
        if f[0] == 'z':
            near, far = NEAR_Z, FAR_Z
        else:
            near, far = NEAR_S, FAR_S
        c = float(np.dot(t, NORM[f]))
        dd = d - r * (1 - abs(c))
        s = None
        if d <= near and c > -0.35:
            s = d - 6 * c
        elif dd <= far and c > 0.45:
            s = d - 6 * c
        if s is not None and (best is None or s < best[0]):
            best = (s, f)
    return best and best[1]


def simplify(G, edt, log=print, keep=()):
    """contract tiny links, drop duplicate paths, small triangles and short spurs (repeat until stable); free ends in `keep` are no spurs"""
    R = lambda p: float(edt[tuple(np.clip(np.round(p).astype(int), 0, SHAPE - 1))])
    Re = lambda P: float(np.median([R(q) for q in P[::2]]))
    for rnd in range(12):
        n0 = (len(G.N), len(G.E))
        G.merge2()
        G.drop([e for e, (a, b, P) in G.E.items() if a == b and plen(P) < 40])
        for e in sorted(G.E, key=lambda e: plen(G.E[e][2])):
            if e not in G.E:
                continue
            a, b, P = G.E[e]
            if a != b and G.deg(a) > 1 and G.deg(b) > 1 and np.linalg.norm(G.N[a] - G.N[b]) < max(3.0, .7 * max(R(G.N[a]), R(G.N[b]))) \
                    and plen(P) < max(5.0, 1.2 * max(R(G.N[a]), R(G.N[b]))):
                G.contract(e)
        G.merge2()
        pairs = defaultdict(list)
        for e, (a, b, P) in G.E.items():
            pairs[(min(a, b), max(a, b))].append(e)
        kill = []
        for k, es in pairs.items():
            for e, f in itertools.combinations(es, 2):
                if e in kill or f in kill or k[0] == k[1]:
                    continue
                P, Q = resample(G.E[e][2]), resample(G.E[f][2])
                m = max(cKDTree(Q).query(P)[0].max(), cKDTree(P).query(Q)[0].max())
                if m < Re(P) + Re(Q) + 2 or (plen(P) + plen(Q) < 24):
                    kill.append(e if plen(P) > plen(Q) else f)
        G.drop(kill)
        G.merge2()
        # small triangles
        H = nx.Graph((a, b, dict(e=e, L=plen(P))) for e, (a, b, P) in G.E.items() if a != b)
        kill = set()
        for a, b in list(H.edges):
            for c in nx.common_neighbors(H, a, b):
                es = [H[a][b]['e'], H[b][c]['e'], H[a][c]['e']]
                Ls = [H[a][b]['L'], H[b][c]['L'], H[a][c]['L']]
                if not kill & set(es) and sum(Ls) < max(24, 6 * max(R(G.N[a]), R(G.N[b]), R(G.N[c]))):
                    kill.add(es[int(np.argmax(Ls))])
        G.drop(kill)
        G.merge2()
        # spurs
        kill = []
        for e, (a, b, P) in G.E.items():
            for n, m in ((a, b), (b, a)):
                # a wall bump: shorter than the parent's radius + a few um. Near a face it may be a vessel that
                # leaves there; prune() decides those (FACE_SPURS_TO_PRUNE), else they go here too.
                if G.deg(n) == 1 and n not in keep and G.deg(m) > 2 and plen(P) < 1.4 * R(G.N[m]) + 5:
                    Q = P if a == n else P[::-1]
                    if not (FACE_SPURS_TO_PRUNE and exit_face(Q, R(Q[len(Q) // 2])) and plen(P) > R(G.N[m]) + 4):
                        kill.append(e)
        G.drop(kill)
        G.merge2()
        if (len(G.N), len(G.E)) == n0:
            break
    log('after simplification', len(G.N), len(G.E), round(G.length_mm(), 2), 'mm')
    return G


STEEP = 0.0          # optional, off: 0.25 (sin 14.5 deg) drops a short branch that lies along the first or last slice and
                     # rises less. It costs a few real vessel ends, so set it only for a stack that needs it.
FACE_SPURS_TO_PRUNE = True   # simplify() leaves short branches near a face to prune()


def stub_um(r_parent):
    """a branch up to this long that runs to a face must show it reaches the face (2 parent diameters + 10 steps)"""
    return 4 * r_parent + 10 * res_um()


def bump_um(r_parent, r_own):
    """a branch shorter than this is a bump in the parent's wall: parent radius + own diameter + 2 steps (>= 5 um)"""
    return r_parent + max(5.0, 2 * r_own + 2 * res_um())


def reaches(Q, face, edt, fill=0.8):
    """does the vessel go on inside the mask from its free end Q[0] to the image border, straight on or square to
    the face? (shared rule with the 1 mm build, ec438f3)"""
    d, out = faces(Q[0])[face], np.array(NORM[face], float)
    inside = lambda X, m: np.asarray(edt[tuple(np.clip(X, m, SHAPE - 1 - m).T)]) > 0
    best = 0.
    for t in (endtan(Q), out):
        c = float(t @ out)
        if c > .2:
            k = np.arange(int(np.ceil(max(d, 0) / c)) + 1)
            X = np.round(Q[0] + k[:, None] * t).astype(int)
            # mask in the outer layer or the one inside it (some volumes leave the outer layer empty)
            best = max(best, float((inside(X, 0) | inside(X, 1)).mean()))
    return best >= fill


def short_opening(Q, f, L, r_parent, r_own, edt):
    """Q from the free end. For a branch shorter than stub_um: None when it is an opening, else the reason."""
    if L < bump_um(r_parent, r_own):
        return 'bump in the wall'
    if not reaches(resample(Q, 1.), f, edt):
        return 'mask does not reach the face'
    if f[0] == 'z' and STEEP > 0:                    # depth face: a vessel lying along the end slice only touches it
        k = max(3, int(round(2 * r_own + 4)))
        Qr = resample(Q, 1.)
        t = endtan(Qr, k=k)
        lying = max(faces(q)[f] for q in Qr[:k + 1]) < r_own + res_um()   # its end stays within its radius of the face
        if lying and abs(t[0]) < STEEP:
            return 'lies flat in the end slice'
    return None


def same_lumen(G, ex, edt):
    """exit branches whose tips sit on one patch of mask on the same face, closer than their two diameters + 4
    steps: one vessel end, cut by the face (thinning forks there). Returns the shorter ones."""
    from scipy import ndimage as ndi
    R = lambda p: float(edt[tuple(np.clip(np.round(p).astype(int), 0, SHAPE - 1))])
    groups = defaultdict(list)
    labs = {}
    for n, f in ex.items():
        e = G.adj[n][0]
        a, b, P = G.E[e]
        Q = P if a == n else P[::-1]
        ax, sg = FACE[f]
        if f not in labs:
            lay = 1 if sg < 0 else SHAPE[ax] - 2
            labs[f] = ndi.label(np.take(edt, lay, axis=ax) > 0)[0]
        lb = labs[f]
        o = [k for k in range(3) if k != ax]
        c = np.clip(np.round(Q[0][o]).astype(int), 0, np.array(lb.shape) - 1)
        r_own = float(np.median([R(q) for q in Q[::2]]))
        w = int(np.ceil(r_own + 1))
        win = lb[max(0, c[0] - w):c[0] + w + 1, max(0, c[1] - w):c[1] + w + 1]
        if not (win > 0).any():
            continue
        groups[(f, int(np.bincount(win[win > 0]).argmax()))].append((plen(P), e, n, r_own))
    out = []
    for v in groups.values():
        v = sorted(v, key=lambda x: -x[0])
        keep = [v[0]]
        for x in v[1:]:
            if all(np.linalg.norm(G.N[x[2]] - G.N[k[2]]) > 2 * (x[3] + k[3]) + 4 * res_um() for k in keep):
                keep.append(x)
            else:
                out.append(x[1])
    return out


def prune(G, edt, log=print, min_piece_um=60.0, axis=None, drawn=()):
    """Remove dead ends (free ends that do not leave through a face) until none is left, then pieces with fewer
    than 2 openings or under min_piece_um. Returns G, exits {node: face}, removed polylines.
    Openings (shared rule): a free end near a face (exit_face) is an opening, except a branch from a junction
    shorter than stub_um that is a bump in the wall, whose mask does not reach the face, or (only with STEEP > 0)
    that lies flat in the first or last slice; of two such branches at one junction only the shorter goes per round (the other may be
    where the vessel goes on). Then one opening per vessel end cut by a face (same_lumen).
    axis: lines of the wide vessels (wide.py); one that reaches the border inside a dead end ends there, and what hangs on
    behind goes. drawn: nodes at the border that a reviewer drew a vessel to, openings in any case."""
    R = lambda p: float(edt[tuple(np.clip(np.round(p).astype(int), 0, SHAPE - 1))])
    cut = 0.
    cuts = []
    why = defaultdict(int)
    twins = shown = 0
    A = np.asarray(axis, float).reshape(-1, 6) if axis is not None else np.zeros((0, 6))
    A = A[A[:, 3] > 3.5]
    T = cKDTree(A[:, :3]) if len(A) else None

    def cut_back(e, a, b, n):
        """shorten the dead end e to the place where a wide vessel in it reaches the border"""
        P = G.E[e][2]
        Q = P if a == n else P[::-1]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
        on = np.nonzero((T.query(Q)[0] < 2.5) & (s[-1] - s > 15) & (s > 0))[0]
        on = on[[min(faces(q).values()) <= 3 for q in Q[on]]] if len(on) else on
        if not len(on):
            return None
        i = int(on[np.argmin([min(faces(q).values()) for q in Q[on]])])
        W = Q[i:]
        f = exit_face(W, R(W[len(W) // 2])) or min(faces(W[0]), key=faces(W[0]).get)
        G.N[n] = W[0].copy()
        G.E[e] = [a, b, W if a == n else W[::-1]]
        cuts.append(Q[:i + 1])
        return f
    kept = {n: min(faces(G.N[n]), key=faces(G.N[n]).get) for n in drawn if n in G.N}   # and wide vessels cut back to the border
    while True:
        kill = []
        bump = {}
        ex = {}
        for n in list(G.N):
            if G.deg(n) != 1:
                continue
            e = G.adj[n][0]
            a, b, P = G.E[e]
            Q = P if a == n else P[::-1]
            f = kept.get(n) or exit_face(Q, R(Q[len(Q) // 2]))
            o = b if a == n else a
            if f and n not in kept and G.deg(o) >= 3:
                L = plen(P)
                rp = R(G.N[o])
                if L < stub_um(rp):
                    w = short_opening(Q, f, L, rp, float(np.median([R(q) for q in Q[::2]])), edt)
                    if w:
                        if o not in bump or L < plen(G.E[bump[o][0]][2]):
                            bump[o] = (e, w)
                        continue
            if not f and T is not None:
                f = cut_back(e, a, b, n)
                if f:
                    kept[n] = f
                    shown += 1
            if f:
                ex[n] = f
            else:
                kill.append(e)
        for e, w in bump.values():
            kill.append(e)
            why[w] += 1
        if not kill:
            tw = [e for e in same_lumen(G, ex, edt) if not set(G.E[e][:2]) & set(kept)]
            if not tw:
                break
            twins += len(tw)
            kill = tw
        for e in set(kill):
            cut += plen(G.E[e][2])
            cuts.append(G.E[e][2])
        G.drop(kill)
        G.merge2()
    log('short branches to a face that are no opening: %s; second branch on one vessel end at a face: %d; wide vessels cut back to the border: %d' % (dict(why), twins, shown))
    log('dead-end vessels removed: %.2f mm in %d pieces' % (cut / 1000, len(cuts)))
    H = nx.Graph((a, b) for a, b, _ in G.E.values())
    small = []
    for c in nx.connected_components(H):
        L = sum(plen(G.E[e][2]) for e in {e for n in c for e in G.adj[n]})
        k = sum(n in ex for n in c)
        if k < 2 or L < min_piece_um:
            small += [e for n in c for e in G.adj[n]]
    log('isolated bits removed', round(sum(plen(G.E[e][2]) for e in set(small)) / 1000, 3), 'mm')
    G.drop(small)
    ex = {n: f for n, f in ex.items() if n in G.N}
    return G, ex, cuts


def skel_graph(sk):
    """voxel skeleton -> (nodes, edges): junction voxel clusters become one node"""
    V = np.argwhere(sk)
    idx = -np.ones(sk.shape, int)
    idx[tuple(V.T)] = np.arange(len(V))
    off = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) > (0, 0, 0)]
    G = nx.Graph()
    G.add_nodes_from(range(len(V)))
    for o in off:
        W = V + o
        ok = ((W >= 0) & (W < np.array(sk.shape))).all(1)
        j = np.full(len(V), -1)
        j[ok] = idx[tuple(W[ok].T)]
        G.add_weighted_edges_from((i, int(q), float(np.linalg.norm(o))) for i, q in enumerate(j) if q >= 0)
    # drop diagonal shortcuts in triangles
    for i, j, d in sorted(G.edges(data='weight'), key=lambda t: -t[2]):
        if d > 1.01 and any(G[i][k]['weight'] < d and G[j][k]['weight'] < d for k in nx.common_neighbors(G, i, j)):
            G.remove_edge(i, j)
    J = [n for n in G if G.degree(n) != 2]
    jc = [c for c in nx.connected_components(G.subgraph([n for n in J if G.degree(n) > 2]))]
    lab = {}
    nodes = {}
    for c in jc:
        k = len(nodes)
        nodes[k] = V[list(c)].mean(0)
        for n in c:
            lab[n] = k
    for n in J:
        if n not in lab:
            k = len(nodes)
            nodes[k] = V[n].astype(float)
            lab[n] = k
    edges = []
    seen = set()
    for n in lab:
        for q in G[n]:
            if q in lab:
                if lab[q] != lab[n] and (q, n) not in seen:
                    seen.add((n, q))
                    edges.append((lab[n], lab[q], np.array([nodes[lab[n]], nodes[lab[q]]])))
                continue
            if (n, q) in seen:
                continue
            path = [n, q]
            seen.add((n, q))
            while path[-1] not in lab:
                nb = [x for x in G[path[-1]] if x != path[-2]]
                if not nb:
                    break
                path.append(nb[0])
            seen.add((path[-1], path[-2]))
            if path[-1] in lab:
                edges.append((lab[n], lab[path[-1]], np.vstack([nodes[lab[n]], V[path[1:-1]], nodes[lab[path[-1]]]])))
    return nodes, edges
