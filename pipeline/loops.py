"""Small closed loops of the vessel network and the size of the hole they leave (steps 04 and 10).

A real capillary loop leaves tissue in its middle. Two paths side by side in one lumen, or a triangle inside a wide
junction, close a loop without a hole: the link does not exist and is taken out.
"""
from __future__ import annotations

import networkx as nx
import numpy as np

from .common import plen
from .wide import sees


def small_loops(edges, limit):
    """{frozenset(edge ids): length around} of the shortest loop through each edge, when under `limit` um.
    edges: iterable of (id, node, node, length)"""
    g = nx.Graph()
    found = {}
    for q, u, v, L in edges:
        if u == v:
            if L < limit:
                found[frozenset([q])] = L
            continue
        if g.has_edge(u, v):
            p = g[u][v]['q']
            if L + g[u][v]['L'] < limit:
                found[frozenset((q, p))] = L + g[u][v]['L']
            if L >= g[u][v]['L']:
                continue
        g.add_edge(u, v, L=L, q=q)
    for u, v, d in list(g.edges(data=True)):
        if d['L'] >= limit:
            continue
        g.remove_edge(u, v)
        try:
            t, w = nx.single_source_dijkstra(g, u, v, cutoff=limit - d['L'], weight='L')
            if t + d['L'] < limit:
                found[frozenset([d['q']] + [g[a][b]['q'] for a, b in zip(w[:-1], w[1:])])] = t + d['L']
        except nx.NetworkXNoPath:
            pass
        g.add_edge(u, v, **d)
    return found


def hole(pts, radii):
    """diameter of the largest circle that fits in the loop, seen square to its plane (0: none).
    pts, radii: one array per edge of the loop"""
    C, R = np.concatenate(pts), np.concatenate(radii)
    c = C.mean(0)
    vt = np.linalg.svd(C - c, full_matrices=False)[2]
    P = (C - c) @ vt[:2].T
    s = np.linspace(-15, 15, 61)
    O = np.stack(np.meshgrid(s, s, indexing='ij'), -1).reshape(-1, 2)
    best = 0.
    for o in np.array_split(O, 8):
        E = P[None] - o[:, None]
        room = (np.hypot(E[..., 0], E[..., 1]) - R).min(1)
        k = room > best
        if not k.any():
            continue
        a = np.arctan2(E[k][..., 1], E[k][..., 0])           # the loop has to run around the point
        b = np.clip(((a + np.pi) / (2 * np.pi) * 16).astype(int), 0, 15)
        seen = np.zeros((len(b), 16), bool)
        seen[np.arange(len(b))[:, None], b] = True
        ok = seen.sum(1) >= 13
        if ok.any():
            best = max(best, float(room[k][ok].max()))
    return 2 * best


def parted(P, r, min_gap):
    """do the two sides of a closed line of tubes stay apart, in any direction? True when most of its points have at least
    min_gap between walls to everything more than a quarter of the way round. A hairpin that comes back along itself does not"""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    around = s[-1] + np.linalg.norm(P[0] - P[-1])
    k = np.unique(np.searchsorted(s, np.arange(0, s[-1], max(1., around / 120))))
    P, r, s = P[k], r[k], s[k]
    way = np.abs(s[:, None] - s[None])
    way = np.minimum(way, around - way)
    gap = np.linalg.norm(P[:, None] - P[None], axis=2) - r[:, None] - r[None]
    return bool((np.where(way > around / 4, gap, np.inf).min(1) > min_gap).mean() > .5)


def _round(S, D, qs):
    """points and radii of the segments qs of a loop, in order round it"""
    left, q = set(qs), qs[0]
    P, r, at = [], [], S[q]['a']
    while True:
        left.discard(q)
        p = S[q]['P'] if S[q]['a'] == at else S[q]['P'][::-1]
        at = S[q]['b'] if S[q]['a'] == at else S[q]['a']
        P.append(p)
        r.append(np.full(len(p), D[q] / 2))
        q = next((k for k in sorted(left) if at in (S[k]['a'], S[k]['b'])), None)
        if q is None:
            return np.concatenate(P), np.concatenate(r)


def without_hole(S, D, limit=110., min_hole=3.):
    """segments to leave out, because with their final diameters D the walls of a small loop close its hole: per loop the
    link that is long and thin. S: segments of a SegNet. Links that meet in a point where nothing else is left go together,
    so no vessel ends inside. A vessel that comes back to the junction it left carries no flow, whatever its size: it goes,
    and so does what only led to it. Returns [(segments, length around, hole)]"""
    link = {q: ([q], s['a'], s['b']) for q, s in enumerate(S)}
    out, holes = [], {}
    ends = {}
    for s in S:
        for n in (s['a'], s['b']):
            ends[n] = ends.get(n, 0) + 1
    while True:
        at = {}
        for k, (_, a, b) in link.items():
            at.setdefault(a, []).append(k)
            at.setdefault(b, []).append(k)
        idle = [k for k, (_, a, b) in link.items() if a == b and len(at[a]) > 2 or any(len(at[n]) == 1 and ends[n] > 1 for n in (a, b))]
        if idle:
            out += [(link[k][0], sum(S[q]['L'] for q in link[k][0]), 0.) for k in idle]
            for k in idle:
                link.pop(k)
            continue
        joined = False
        for n, ks in at.items():                                 # a plain vessel runs through n: one link
            if out and len(ks) == 2 and ks[0] != ks[1] and any(n in (S[q]['a'], S[q]['b']) for q in out[-1][0]):
                (p, a, b), (r, c, d) = link[ks[0]], link.pop(ks[1])
                link[ks[0]] = (p + r, b if a == n else a, d if c == n else c)
                joined = True
                break
        if joined:
            continue
        L = {k: sum(S[q]['L'] for q in v[0]) for k, v in link.items()}
        for s, around in sorted(small_loops([(k, a, b, L[k]) for k, (_, a, b) in link.items()], limit).items(), key=lambda z: (z[1], sorted(z[0]))):
            qs = sorted(q for k in s for q in link[k][0])
            h = holes.get(tuple(qs))
            if h is None:
                h = holes[tuple(qs)] = hole([S[q]['P'] for q in qs], [np.full(len(S[q]['P']), D[q] / 2) for q in qs])
            if h < min_hole:
                k = max(sorted(s), key=lambda k: L[k] ** 3 / sum(S[q]['L'] * D[q] for q in link[k][0]) ** 2)       # length / width^2
                if parted(*_round(S, D, qs), min_hole):      # a bent loop seen from its edge: the walls do part
                    holes[tuple(qs)] = 99.
                    continue
                out.append((link.pop(k)[0], around, h))
                break
        else:
            return out


def drop_filled(G, edt, log=print, limit=70., min_hole=4.5, wide=400.):
    """take one link out of every small loop of the graph (netgraph.Net) that leaves no hole in the image: the longest
    one, as the straighter paths follow the vessel. Loops from `limit` to `wide` um around go only when the mask fills them
    (two lines in one flat vein). Repeated, as loops share links. Returns the number of links."""
    top = np.array(edt.shape) - 1

    def radius(P):
        return edt[tuple(np.clip(np.round(P).astype(int), 0, top).T)]

    def filled(s):
        P = np.concatenate([G.E[q][2] for q in s])[::2]
        return bool(sees(P, np.repeat(P.mean(0)[None], len(P), 0), edt).all())
    n = 0
    holes = {}
    while True:
        E = [(e, a, b, plen(P)) for e, (a, b, P) in G.E.items()]
        ln = {q: L for q, _, _, L in E}
        kill, busy = [], set()
        for s, around in sorted(small_loops(E, wide).items(), key=lambda z: (z[1], sorted(z[0]))):
            if s & busy:
                continue
            key = (s, tuple(round(ln[q], 3) for q in sorted(s)))
            if key not in holes:
                pts = [G.E[q][2] for q in sorted(s)]
                holes[key] = (0. if filled(s) else 99.) if around >= limit else hole(pts, [radius(P) for P in pts])
            if holes[key] < min_hole:
                kill.append(max(sorted(s), key=lambda q: ln[q]))
                busy |= s
        if not kill:
            break
        n += len(kill)
        G.drop(kill)
        G.merge2()
    log('links of small loops without a hole dropped', n)
    return n
