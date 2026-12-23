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


def drop_filled(G, edt, log=print, limit=70., min_hole=4.5, wide=150.):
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
