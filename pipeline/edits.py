"""Review edits to the vessel graph, kept in JSON files so a rerun keeps them (guide step 3).

A file in <case>/edits/ named NN_something.json is either
  {"frame": "model", "edits": [ ... ]}     points in model um (what the viewer shows; the default for new files)
  {"frame": "volume", "edits": [ ... ]}    points in volume um (depth, row, col)
  [ ... ]                                  a bare list: volume frame (the format of the BG1-2 / InVivo1 edits)

Edit kinds (points are [a, b, c] in the file's frame; distances in um):
  {"op":"delete","at":P}                          remove the vessel segment nearest P (within 10 um). Refused when another
                                                  vessel is about as near (within AMBIGUOUS_UM more): two centerlines in
                                                  one lumen. Put P on the one to go, or add "force": true
  {"op":"cut","ends":[P,Q]}                       remove the vessel whose two ends are nearest P and Q
  {"op":"cutbranch","at":P,"toward":Q}            remove the vessel that leaves the junction at P toward Q
  {"op":"uncross","at":P,"keep":[A,B],"shift":v}  part the two vessels through A and B from the junction at P,
                                                  moving them by vector v (a crossing; X junction)
  {"op":"uncross","ends":[P,Q],"keep":[A,B],"shift":v}  stretched X: join the two 3-way junctions, then part
  {"op":"dissolve","at":P,"r":8,"lmax":11}        + junction or blob: take out the short links inside and pair
                                                  the vessel ends into straight through-lines
  {"op":"trace","pts":[P,...]}                    follow the bright path through the points; ends within 8 um
                                                  (or 1.3 vessel radii) of the network join it, or within
                                                  15 um when nothing else has met the end after all edits
  {"op":"line","pts":[P,...]}                     the same with straight lines
Any edit may carry "why": free text. Ported from cfd_model/scripts/edits.py (InVivo1, Dec 2026).
"""
from __future__ import annotations

import json

import numpy as np
from scipy import ndimage as ndi

from . import netgraph as ng
from .common import plen, resample

POINT_KEYS = ('at', 'toward')
POINT_LIST_KEYS = ('ends', 'pts', 'keep')
VECTOR_KEYS = ('shift',)

_S = None
_IMAGE = None
_EDT = None


def load_file(path, frame):
    """Edits of one file, in the volume frame."""
    d = json.loads(open(path, encoding='utf-8').read())
    if isinstance(d, list):
        fr, E = 'volume', d
    else:
        fr, E = d.get('frame', 'model'), d.get('edits', [])
    if fr not in ('model', 'volume'):
        raise ValueError(f'{path}: frame must be model or volume')
    if fr == 'volume':
        return [dict(e) for e in E]
    out = []
    for e in E:
        e = dict(e)
        for k in POINT_KEYS:
            if k in e:
                e[k] = frame.to_vol(np.array(e[k], float)).tolist()
        for k in POINT_LIST_KEYS:
            if k in e:
                e[k] = frame.to_vol(np.array(e[k], float)).tolist()
        for k in VECTOR_KEYS:
            if k in e:
                e[k] = frame.vec_to_vol(np.array(e[k], float)).tolist()
        out.append(e)
    return out


def to_model_file(edits_vol, frame, note=''):
    """Volume-frame edits -> the dict format in the model frame (for writing new edit files)."""
    out = []
    for e in edits_vol:
        e = dict(e)
        for k in POINT_KEYS + POINT_LIST_KEYS:
            if k in e:
                e[k] = np.round(frame.to_model(np.array(e[k], float)), 2).tolist()
        for k in VECTOR_KEYS:
            if k in e:
                e[k] = np.round(frame.vec_to_model(np.array(e[k], float)), 2).tolist()
        out.append(e)
    return {'frame': 'model', 'note': note, 'edits': out}


def image():
    global _S
    if _S is None:
        _S = ndi.gaussian_filter(_IMAGE, 1.2)
    return _S


def trace(a, b):
    SHAPE = ng.SHAPE
    from skimage.graph import route_through_array
    a, b = np.clip(np.round([a, b]).astype(int), 0, SHAPE - 1)
    lo = np.maximum(np.minimum(a, b) - 25, 0)
    hi = np.minimum(np.maximum(a, b) + 26, SHAPE)
    B = image()[tuple(slice(l, h) for l, h in zip(lo, hi))]
    p20, p99 = np.percentile(B, [30, 99])
    c = 1 / (np.clip((B - p20) / (p99 - p20), 0, 1) + .04)
    path, _ = route_through_array(c, a - lo, b - lo, fully_connected=True, geometric=True)
    P = np.array(path, float) + lo
    P = np.vstack([a, ndi.gaussian_filter1d(P, 2, axis=0, mode='nearest')[1:-1], b])
    return resample(P, 1.)


AMBIGUOUS_UM = 1.0   # a delete point this much nearer one vessel than any other says which one it means


def nearest_two(G, p, skip=()):
    """(d, e) of the nearest vessel and of the next one that is a different vessel there. A vessel that only touches
    the nearest one at a shared node, and is nearest p at that node, is the same place, not a rival."""
    p = np.asarray(p, float)
    hits = []
    for e, (a, b, P) in G.E.items():
        d = np.linalg.norm(P - p, axis=1)
        i = int(d.argmin())
        hits.append((float(d[i]), e, i))
    hits.sort(key=lambda h: h[0])
    if not hits:
        return None, None
    first = hits[0]
    a0, b0 = G.E[first[1]][:2]
    for d, e, i in hits[1:]:
        if e in skip:
            continue
        a, b, P = G.E[e]
        at_node = (i == 0 and a in (a0, b0)) or (i == len(P) - 1 and b in (a0, b0))
        if not at_node:
            return first, (d, e, i)
    return first, None


def nearest(G, p):
    """(distance, edge, point on it) nearest to p; of equal ones the first edge. Only edges whose box is near enough are looked at"""
    if not G.E:
        return 1e9, None, None
    seen = G.__dict__.setdefault('boxes', {})                # edge -> its points, their box
    box = []
    for e, (_, _, P) in G.E.items():
        b = seen.get(e)
        if b is None or b[0] is not P:
            seen[e] = b = P, (*P.min(0).tolist(), *P.max(0).tolist())
        box.append(b[1])
    box = np.array(box)
    least = np.linalg.norm(np.maximum(np.maximum(box[:, :3] - p, p - box[:, 3:]), 0), axis=1)
    ids, best = list(G.E), (1e9, None, None)
    for k in np.argsort(least, kind='stable').tolist():
        if least[k] > best[0]:
            break
        d = np.linalg.norm(G.E[ids[k]][2] - p, axis=1)
        i = int(d.argmin())
        if d[i] < best[0] or (d[i] == best[0] and k < best[1]):
            best = d[i], k, i
    return best[0], ids[best[1]], best[2]


def attach(G, p, edt):
    """node id at p: an existing node, a new node splitting the nearest vessel, or a new free node. At the border of the image a
    vessel that is drawn up to it leaves there: it goes on from a free end but does not join a vessel that passes by"""
    SHAPE = ng.SHAPE
    p = np.clip(np.array(p, float), 0, np.array(SHAPE) - 1)      # the model box reaches a little past the image
    d, e, i = nearest(G, p)
    tol = max(8., 1.3 * float(edt[tuple(np.clip(np.round(p).astype(int), 0, SHAPE - 1))]))
    new = max(G.N) + 1
    passing = i is not None and d > 3 and min(ng.faces(p).values()) <= 4 and not any(
        G.deg(n) == 1 and np.linalg.norm(G.N[n] - p) <= tol for n in G.E[e][:2])
    if d > tol or passing:
        G.N[new] = p
        return new, p
    return _split(G, e, i)


def _split(G, e, i):
    """(node, place) at point i of edge e: one of its ends when that is within 4 um, else a new node"""
    new = max(G.N) + 1
    a, b, P = G.E[e]
    s = plen(P[:i + 1])
    L = plen(P)
    if s < 4:
        return a, G.N[a]
    if L - s < 4:
        return b, G.N[b]
    q = P[i].copy()
    k = max(G.E) + 1
    G.N[new] = q
    G.E[e] = [a, new, P[:i + 1]]
    G.E[k] = [new, b, P[i:]]
    G.adj[new] = [e, k]
    G.adj[b] = [k if x == e else x for x in G.adj[b]] if a != b else G.adj[b]
    return new, q


def join_loose(G, ends, log=print, reach=15.):
    """nodes where a traced vessel still ends in the tissue after all edits: join them to the nearest other line within reach.
    A reviewer reads the points off the smooth model, whose lines lie up to 10 um from those of the graph"""
    n, left = 0, []
    for k in ends:
        if k not in G.N or G.deg(k) != 1 or min(ng.faces(G.N[k]).values()) < 8:
            continue
        own = G.adj[k][0]
        best = (reach, None, None)
        for e, (a, b, P) in G.E.items():
            if e != own:
                d = np.linalg.norm(P - G.N[k], axis=1)
                if d.min() < best[0]:
                    best = (float(d.min()), e, int(d.argmin()))
        if best[1] is None:
            left.append(np.round(G.N[k], 1).tolist())
            continue
        m, q = _split(G, *best[1:])
        a, b, P = G.E[own]
        step = resample(np.array([G.N[k], q]), 1.)[1:]
        G.E[own] = [m if a == k else a, m if b == k else b, np.vstack([step[::-1], P]) if a == k else np.vstack([P, step])]
        del G.N[k]
        G.reindex()
        n += 1
    if n or left:
        log('ends of traced vessels joined to a line up to %.0f um away: %d; still loose (volume um):' % (reach, n), left)
    return n


def _move_end(G, e, n, new_id, q):
    """re-point the end of vessel e that sits on node n to node new_id at q, fading the shift out along the vessel"""
    x, y, Q = G.E[e]
    Q = Q.copy()
    L = max(plen(Q), 1e-6)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))]
    w = min(L, max(4, 2 * np.linalg.norm(q - G.N[n])))
    if x == n:
        Q += np.clip(1 - d / w, 0, 1)[:, None] * (q - Q[0])
        x = new_id
    elif y == n:
        Q += np.clip(1 - (L - d) / w, 0, 1)[:, None] * (q - Q[-1])
        y = new_id
    G.E[e] = [x, y, Q]


def _out(G, e, n, d0, d1):
    a, b, P = G.E[e]
    P = P if a == n else P[::-1]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    t = P[min(len(P) - 1, int(np.searchsorted(s, d1)))] - P[0]
    k = (s >= d0) & (s <= d1)
    return t / max(np.linalg.norm(t), 1e-9), (P[k].mean(0) if k.any() else P[-1])


def pairings(xs):
    """all ways to pair the items of xs, with at most one left over"""
    if len(xs) < 2:
        yield [], xs
        return
    a = xs[0]
    for i in range(1, len(xs)):
        for p, l in pairings(xs[1:i] + xs[i + 1:]):
            yield [(a, xs[i])] + p, l
    if len(xs) % 2:
        for p, l in pairings(xs[1:]):
            if not l:
                yield p, [a]


def dissolve(G, E, log, auto=False):
    """a blob or + junction: the vessels that meet there pass over or under each other. Take out the short links inside,
    pair the outer vessels into straight through-lines, and leave at most one real junction (odd count). auto: an edit of the
    audit, which must not part the two halves of a wide vessel"""
    SHAPE = ng.SHAPE
    at = np.array(E['at'], float)
    r = E.get('r', 8.)
    lmax = E.get('lmax', 11.)
    for grown in (1., 1.4, 1.9):   # the audit saw the graph after step 04, where the links are shorter than here
        J = _junctions(G, at, r * grown)
        if not J:
            continue
        c = {min(J, key=lambda k: np.linalg.norm(G.N[k] - at))}
        grow = True
        while grow:
            grow = False
            for n in list(c):
                for e in G.adj[n]:
                    a, b, P = G.E[e]
                    o = b if a == n else a
                    if o not in c and o in J and plen(P) < lmax * grown:
                        c.add(o)
                        grow = True
        inner = sorted({e for n in c for e in G.adj[n] if G.E[e][0] in c and G.E[e][1] in c and plen(G.E[e][2]) < lmax * grown})
        arms = [(e, n) for n in c for e in G.adj[n] if e not in inner]
        if len(arms) >= 4:
            break
    if not J:
        log('  dissolve: no junction near', E['at'])
        return False
    if len({e for e, _ in arms}) != len(arms) or len(arms) < 4:
        log('  dissolve: odd cluster at', E['at'], len(arms))
        return False
    if len(arms) > 10:
        log('  dissolve: too many vessels (%d) at' % len(arms), E['at'])
        return False
    T = {}
    Z = {}
    Dm = {}
    for e, n in arms:
        T[e], f = _out(G, e, n, 3, 10)
        Z[e] = _out(G, e, n, 5, 12)[1][0]
        a_, b_, P = G.E[e]
        P = P if a_ == n else P[::-1]
        s_ = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        k = (s_ >= 4) & (s_ <= 20)
        Q = np.clip(np.round(P[k] if k.any() else P), 0, SHAPE - 1).astype(int)
        Dm[e] = 2 * float(np.median(_EDT[tuple(Q.T)]))   # a vessel keeps its size: pair like with like
    qs = [e for e, _ in arms]
    end = dict(arms)
    oth = {e: (G.E[e][1] if G.E[e][0] == end[e] else G.E[e][0]) for e in qs}  # never pair two vessels that end on the same node: that makes a closed loop
    best = min(((sum(float(T[a] @ T[b]) + .03 * abs(Z[a] - Z[b]) + .25 * abs(Dm[a] - Dm[b]) + (10 if oth[a] == oth[b] else 0) for a, b in p), p, l)
                for p, l in pairings(qs) if len(l) <= 1), key=lambda z: z[0])
    _, p, l = best
    if E.get('mother_first') and len(qs) == 4:   # the straightest pair is the mother vessel; the other two are one vessel crossing it
        m = min(((float(T[a] @ T[b]) + .25 * abs(Dm[a] - Dm[b]) - .05 * min(Dm[a], Dm[b]) + (10 if oth[a] == oth[b] else 0), (a, b))
                 for i, a in enumerate(qs) for b in qs[i + 1:]), key=lambda z: z[0])[1]
        o = tuple(x for x in qs if x not in m)
        p = [m, o]
        l = []
    if auto:
        big = {e for e, n in arms if _width(G, e, n) >= WIDE}
        if len(big) == 2 and not any({a, b} == big for a, b in p):
            log('  dissolve: would part a wide vessel, left alone', np.round(E['at'], 1).tolist())
            return False
    for e in inner:
        G.E.pop(e)
    nodes = []
    for a, b in p:
        k = max(G.N) + 1
        m = (G.N[end[a]] + G.N[end[b]]) / 2
        m[0] = .5 * m[0] + .5 * (Z[a] + Z[b]) / 2
        m = np.clip(m, 0, SHAPE - 1)
        G.N[k] = m
        _move_end(G, a, end[a], k, m)
        _move_end(G, b, end[b], k, m)
        nodes.append((k, a, b))
    for e in l:
        k = min(nodes, key=lambda z: np.linalg.norm(G.N[z[0]] - G.N[end[e]]) + abs(G.N[z[0]][0] - Z[e]))[0]
        _move_end(G, e, end[e], k, G.N[k])
    G.reindex()
    log('  dissolve', np.round(E['at'], 1).tolist(), 'junctions', len(c), 'vessels', len(arms), 'lines',
        [(a, b, round(Dm[a], 1), round(Dm[b], 1)) for _, a, b in nodes], 'branch' if l else '')
    return True


WIDE = 7.             # um; the audit takes apart no junction of three vessels as wide as this, and never parts two


def _width(G, e, n=None):
    """diameter by wall distance of edge e: along all of it, or 20 to 40 um from its end n (the start of a branch lies in its trunk)"""
    a, _, P = G.E[e]
    if n is not None:
        P = P if a == n else P[::-1]
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
        k = (s >= min(20, .5 * s[-1])) & (s <= 40)
        P = P[k] if k.any() else P
    return 2 * float(np.median(_EDT[tuple(np.clip(np.round(P), 0, ng.SHAPE - 1).astype(int).T)]))


def _wide_junction(G, E):
    """would the audit's edit E part vessels where three or more wide ones meet, or cut a wide one? Capillaries cross by chance,
    but large veins that lie in one lumen join there, and parting them leaves a whole vein without an end"""
    if E['op'] == 'cut':
        e = _nearest_link(G, E['ends'])[1]
        if _width(G, e) < WIDE:
            return False
        # a short bridge from a wide vessel to a thin one that crosses over or under it lies in the wide lumen and reads
        # wide; it may go when all the other vessels at one of its ends are thin. A stretch of a wide vessel has wide ones at both
        for n in G.E[e][:2]:
            arms = [f for f in set(G.adj[n]) if f != e]
            if arms and all(_width(G, f, n) < WIDE for f in arms):
                return False
        return True
    if E['op'] not in ('dissolve', 'uncross'):
        return False
    at = np.mean(E['ends'], 0) if 'ends' in E else np.array(E['at'], float)
    c = _junctions(G, at, E.get('r', 8.))
    arms = [(e, n) for n in c for e in set(G.adj[n]) if not (G.E[e][0] in c and G.E[e][1] in c)]
    return sum(_width(G, e, n) >= WIDE for e, n in arms) >= 3


def _nodes(G, p):
    """(ids of all nodes, their distances to p)"""
    ids = list(G.N)
    return ids, np.linalg.norm(np.array(list(G.N.values())) - p, axis=1)


def _junctions(G, p, r):
    ids, d = _nodes(G, p)
    return [ids[k] for k in np.nonzero(d < r)[0] if G.deg(ids[k]) >= 3]


def _nearest_link(G, ends):
    pa, pb = np.array(ends, float)
    ids, da = _nodes(G, pa)
    db = _nodes(G, pb)[1]
    row = dict(zip(ids, range(len(ids))))
    a, b = np.array([(row[a], row[b]) for a, b, _ in G.E.values()]).T
    d = np.minimum(da[a] + db[b], da[b] + db[a])
    k = int(d.argmin())
    return float(d[k]), list(G.E)[k]


def _whole(G, e):
    """e and the edges that continue it, up to the next junction or free end: an earlier edit can leave a node in the
    middle of what is one vessel on the screen"""
    chain = [e]
    for n in G.E[e][:2]:
        while G.deg(n) == 2:
            on = [k for k in G.adj[n] if k not in chain]
            if not on:
                break
            chain.append(on[0])
            a, b = G.E[on[0]][:2]
            n = b if a == n else a
    return chain


def _ring(G, n):
    """does the vessel that runs through the 2-way node n come back to the junction it left?"""
    ends = []
    for e in G.adj[n][:2]:
        at = n
        while True:
            a, b, _ = G.E[e]
            at = b if a == at else a
            if at == n:
                return True
            if G.deg(at) != 2:
                break
            e = next(k for k in G.adj[at] if k != e) if len(set(G.adj[at])) > 1 else e
        ends.append(at)
    return len(ends) == 2 and ends[0] == ends[1]


def _part(G, nn, E, auto=False):
    """move the two vessels nearest E['keep'] off node nn onto a new node shifted by E['shift']. auto: an edit of the audit,
    which must not close a vessel into a ring that hangs on one junction: nothing flows there"""
    SHAPE = ng.SHAPE
    es = list(set(G.adj[nn]))
    pick = [min(es, key=lambda e: np.linalg.norm(G.E[e][2] - np.array(p, float), axis=1).min()) for p in E['keep']]
    if len(set(pick)) < 2:
        return False
    k = max(G.N) + 1
    q = np.clip(G.N[nn] + E['shift'], 0, SHAPE - 1)
    G.N[k] = q
    was = {e: G.E[e] for e in pick}
    for e in pick:
        a, b, P = G.E[e]
        P = P.copy()
        P[0 if a == nn else -1] = q
        G.E[e] = [k if a == nn else a, k if a != nn else b, P]
    G.reindex()
    if auto and any(G.deg(n) == 2 and _ring(G, n) for n in (k, nn)):
        G.E.update(was)
        del G.N[k]
        G.reindex()
        return False
    return True


def apply(G, edits, edt, image_vol, log=print):
    """Apply a list of (source name, volume-frame edit) to G in order. A failed edit is logged and skipped."""
    global _EDT, _IMAGE, _S
    _EDT = edt
    if _IMAGE is not image_vol:
        _IMAGE, _S = image_vol, None
    n = 0
    failed, traced = [], []
    for src, E in edits:
        try:
            op = E['op']
            ok = True
            if '_audit' in src and _wide_junction(G, E):
                log('  %s: wide vessels meet here, left alone' % op, np.round(E.get('at', E.get('ends')), 1).tolist(), src)
                ok = False
            elif op == 'delete':
                d, e, _ = nearest(G, np.array(E['at'], float))
                rival = None
                if d <= 10 and not E.get('force'):
                    first, rival = nearest_two(G, np.array(E['at'], float), skip=_whole(G, e) if E.get('whole') else ())
                    rival = rival if rival is not None and rival[0] - d < AMBIGUOUS_UM else None
                if d > 10:
                    log('  delete: nothing near', np.round(E['at'], 1).tolist(), src)
                    ok = False
                elif rival is not None:
                    why = ('two vessels are about as near (%.1f and %.1f um): put the point on the one to go, or add '
                           '"force": true' % (d, rival[0]))
                    log('  delete: refused at', np.round(E['at'], 1).tolist(), src, '-', why)
                    E = dict(E, refused=why)
                    ok = False
                else:
                    for k in _whole(G, e) if E.get('whole') else [e]:
                        G.E.pop(k)
                    G.reindex()
            elif op == 'cut':      # the vessel whose two ends are nearest the two given points
                d, e = _nearest_link(G, E['ends'])
                if d > 12:
                    log('  cut: no vessel between', np.round(E['ends'], 1).tolist(), round(d, 1), src)
                    ok = False
                else:
                    G.E.pop(e)
                    G.reindex()
            elif op == 'cutbranch':   # remove the vessel that leaves the junction at `at` toward the point `toward`
                J = [k for k in G.N if G.deg(k) >= 3]
                nn = min(J, key=lambda k: np.linalg.norm(G.N[k] - E['at']))
                if np.linalg.norm(G.N[nn] - E['at']) > 8:
                    log('  cutbranch: no junction near', np.round(E['at'], 1).tolist(), src)
                    ok = False
                else:
                    e = min(set(G.adj[nn]), key=lambda e: np.linalg.norm(G.E[e][2] - np.array(E['toward'], float), axis=1).min())
                    if np.linalg.norm(G.E[e][2] - np.array(E['toward'], float), axis=1).min() > 5:
                        log('  cutbranch: no vessel toward', np.round(E['toward'], 1).tolist(), src)
                        ok = False
                    else:
                        G.E.pop(e)
                        G.reindex()
            elif op == 'dissolve':
                ok = dissolve(G, E, log, '_audit' in src)
            elif op == 'uncross' and 'ends' in E:     # an X stretched over a short link: join its two ends, then part the two vessels
                d, e = _nearest_link(G, E['ends'])
                if d > 12:
                    log('  uncross: no link between', np.round(E['ends'], 1).tolist(), src)
                    ok = False
                else:
                    a, b, _ = G.E[e]
                    if G.deg(a) != 3 or G.deg(b) != 3:
                        log('  uncross: link ends not both 3-way', np.round(E['ends'], 1).tolist(), src)
                        ok = False
                    else:
                        G.contract(e)
                        if not _part(G, a, E, '_audit' in src):
                            log('  uncross: same vessel, or it would close a ring', src)
                            ok = False
            elif op == 'uncross':
                ids, d = _nodes(G, np.array(E['at'], float))
                nn = ids[int(d.argmin())]
                if np.linalg.norm(G.N[nn] - E['at']) > 6:
                    log('  uncross: no junction near', np.round(E['at'], 1).tolist(), src)
                    ok = False
                else:
                    for _ in range(3):      # two junctions a few um apart are one crossing: join them first
                        sh = [e for e in set(G.adj[nn]) if G.E[e][0] != G.E[e][1] and plen(G.E[e][2]) < E.get('join', 6)
                              and np.linalg.norm((G.N[G.E[e][0]] + G.N[G.E[e][1]]) / 2 - E['at']) < max(4, E.get('join', 6) / 2 + 2)
                              and G.deg(G.E[e][0]) >= 3 and G.deg(G.E[e][1]) >= 3]
                        if not sh:
                            break
                        G.contract(sh[0])
                        nn = min(G.N, key=lambda k: np.linalg.norm(G.N[k] - E['at']))
                    if G.deg(nn) < 4:
                        log('  uncross: junction of degree', G.deg(nn), 'at', np.round(E['at'], 1).tolist(), src)
                        ok = False
                    elif not _part(G, nn, E, '_audit' in src):
                        log('  uncross: same vessel, or it would close a ring', np.round(E['at'], 1).tolist(), src)
                        ok = False
            elif op in ('trace', 'line'):
                pts = [np.array(p, float) for p in E['pts']]
                a, pa = attach(G, pts[0], edt)
                pts[0] = pa
                G.N[a] = pa
                b, pb = attach(G, pts[-1], edt)
                pts[-1] = pb
                N = dict(G.N)
                P = np.vstack([(trace(x, y) if op == 'trace' else resample(np.array([x, y]), 1.))[(1 if k else 0):]
                               for k, (x, y) in enumerate(zip(pts[:-1], pts[1:]))])
                P[0] = pa
                P[-1] = pb
                G.E[max(G.E) + 1] = [a, b, P]
                G.N = N
                G.reindex()
                traced += [a, b]
            else:
                log('  unknown edit op', op, src)
                ok = False
            if ok:
                n += 1
            else:
                failed.append((src, E))
        except Exception as x:  # keep going: one bad edit must not stop a rebuild
            log('  edit failed', src, E, repr(x))
            G.reindex()        # it may have stopped halfway
            failed.append((src, E))
    join_loose(G, dict.fromkeys(traced), log)
    G.drawn = {n for n in traced if n in G.N and G.deg(n) == 1 and min(ng.faces(G.N[n]).values()) <= 4}     # openings drawn by hand
    log('edits applied', n, 'of', len(edits))
    return G, n, failed
