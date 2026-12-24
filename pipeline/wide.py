"""One centerline per wide vessel (step 03, raw stacks).

The thinned mask of a wide vessel is not one line: pits and tunnels in its wall leave a ladder of paths side by side in
one lumen, and each would become a tube of its own. Here every lumen with a wall distance over CORE um is traced again
(the TEASAR way): from the end that is farthest away, the most central path back to what is already traced, then the next
end that is still uncovered, until the whole lumen is covered. Surface veins are often pressed flat (12 x 60 um), so a
path is moved to the middle of its cross-section, and it covers every place that sees it through open lumen from not too
far. The rest of the graph is cut where it comes into such a lumen, or into sight of the line, and joined to the line:
the straight way when that stays inside the lumen, else the short way through it.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

from . import netgraph as ng
from .common import plen, resample
from .geometry_core import sections

VERSION = 16         # of the lines this makes; step 03 keeps its start graph until it changes
CORE = 3.5          # um, wall distance: vessels over about 7 um across. At 5 the ladders of thinner ones all ran into one point
LOW = 2.5           # um, down to this wall distance the lumen of such a vessel is followed, so its line does not stop short
MIN_CORE = 200      # voxels; a smaller core is a junction blob, not a vessel
BROAD = 60.         # um to the side that one line can stand for, in a vessel that is pressed flat (up to 100 um wide)
OWN = 6             # um that a branch must run outside the vessel it leaves, or it is a corner of that vessel's lumen
SLIP, DIM = 25., .35  # um that wide vessels may shift between two sections; brightness of an end against what it is joined to
GHOST = .25, 35       # a wide line this dim against what lies up to so many um before or behind it in depth is that vessel's glow
WIDE_END = 4.       # um, radius from which on a loose end counts as that of a wide vessel
RIM = 12.           # um from the middle part of a flat vessel within which old lines in its plane are part of its rim
WALL = 1.5          # um outside the lumen that still count as inside
OFF = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) > (0, 0, 0)]


def _voxel_graph(V, shape):
    """26-neighbour pairs (i, j, distance) of the voxels V (sorted as np.argwhere gives them)"""
    key = np.ravel_multi_index(V.T, shape)
    I, J, L = [], [], []
    for o in OFF:
        W = V + o
        ok = ((W >= 0) & (W < shape)).all(1)
        k = np.ravel_multi_index(W[ok].T, shape)
        j = np.searchsorted(key, k)
        j[j == len(key)] = 0
        hit = key[j] == k
        I.append(np.nonzero(ok)[0][hit])
        J.append(j[hit])
        L.append(np.full(int(hit.sum()), np.linalg.norm(o)))
    return np.concatenate(I), np.concatenate(J), np.concatenate(L)


def reach(r):
    """um from which a place may belong to the line of a vessel with wall distance r (flat vessels are wide to the side)"""
    return np.maximum(np.minimum(4 * r + 5, 35), 1.5 * r + 5)


def half_width(edt, P):
    """distance from the path P to the farthest side of its cross-section. A branch makes a cross-section wide only for as long
    as it is thick, so the middle value along the path leaves it out"""
    return ndi.median_filter(np.nan_to_num(sections(edt, P, int(BROAD), 4.)[1]), 61, mode='nearest')


def sees(P, Q, edt, room=1.0):
    """does the straight line from each P to its Q stay inside the lumen (wall distance >= room)?"""
    out = np.ones(len(P), bool)
    if not len(P):
        return out
    d = np.linalg.norm(Q - P, axis=1)
    n = max(2, int(np.ceil(d.max())) + 1)
    top = np.array(edt.shape) - 1
    for f in np.linspace(0, 1, n):
        i = np.nonzero(out)[0]
        x = np.clip(np.round(P[i] + (Q[i] - P[i]) * f).astype(int), 0, top)
        out[i] = np.asarray(edt[tuple(x.T)]) >= room
    return out


def trace_core(V, r, I, J, L, edt):
    """tree of central paths through one piece of core voxels V (wall distance r) -> list of voxel index paths; every
    path after the first starts on an earlier one. Second value: the voxel positions, moved to the middle of the lumen.
    Third: for every voxel the next one on the short way through the lumen to a path, -1 on a path"""
    n = len(V)
    way = csr_matrix((L, (I, J)), shape=(n, n))
    far = lambda s: dijkstra(way, directed=False, indices=s)
    D = far(int(np.argmax(r)))
    root = int(np.argmax(D))
    T = cKDTree(V)

    def centre(i, D, broad=False):
        """the middle of the lumen at the end voxel i: from the widest voxel near it that is not farther back than half
        its width to the middle of the cross-section there (broad: also of a flat vessel up to 100 um wide)"""
        k = np.array(T.query_ball_point(V[i], 1.5 * r[i] + 6))
        k = k[D[k] >= D[i] - .5 * r[i] - 2]
        i = int(k[np.argmax(r[k])])
        for _ in range(3 if broad else 1):
            k = np.array(T.query_ball_point(V[i], max(reach(r[i]), min(8 * r[i] + 5, BROAD)) if broad else reach(r[i])))
            k = k[np.abs(D[k] - D[i]) < np.maximum(.5 * np.linalg.norm(V[k] - V[i], axis=1), 1.5)]
            k = k[::max(1, len(k) // 2000)]
            k = k[sees(V[k].astype(float), np.repeat(V[i:i + 1].astype(float), len(k), 0), edt)]
            m = int(k[np.argmin(np.linalg.norm(V[k] - V[k].mean(0), axis=1))])
            done, i = np.linalg.norm(V[m] - V[i]) < 2, m
            if done:
                break
        # and from there straight on to where the lumen ends
        k = np.array(T.query_ball_point(V[i], 30.))
        back = k[(D[k] < D[i] - 8) & (D[k] > D[i] - 20)]
        back = back[np.linalg.norm(V[back] - V[i], axis=1) < 24]
        if not len(back):
            return i
        t = V[i] - V[back].mean(0)
        t = t / max(np.linalg.norm(t), 1e-9)
        go = (V[k] - V[i]) @ t
        k = k[(go >= 0) & (np.linalg.norm(V[k] - V[i] - go[:, None] * t, axis=1) < 2) & (r[k] >= .6 * r[i])]
        return int(k[np.argmax((V[k] - V[i]) @ t)]) if len(k) else i
    root = centre(root, D, True)
    D = far(root)
    w = L * (10. / (.5 * (r[I] + r[J]))) ** 4
    _, pred = dijkstra(csr_matrix((w, (I, J)), shape=(n, n)), directed=False, indices=root, return_predecessors=True)
    covered = np.zeros(n, bool)
    inner = np.full(n, -1)                # in the cross-section of a path: its voxel there
    on = np.zeros(n, bool)
    on[root] = True
    paths, lines, halves = [], [], []
    X = V.astype(float)

    def around(P):
        """the voxels that can lie within BROAD (or 4 radii) of the points P"""
        m = max(BROAD, 4 * r.max() + 5) + 1
        return np.nonzero(((V >= P.min(0) - m) & (V <= P.max(0) + m)).all(1))[0]

    def beside(p, A):
        """voxels in the cross-sections of path p and the path index each belongs to: close to it, or (flat vessel) farther
        off to the side but not farther along, in sight through the lumen (another vessel can run beside this one); a
        branch leads away from the root and stays uncovered"""
        broad = np.maximum(4 * r[p] + 5, np.minimum(1.1 * half_width(edt, V[p].astype(float)) + 4, BROAD))
        d, k = cKDTree(V[p]).query(V[A], distance_upper_bound=broad.max())
        i = np.isfinite(d)
        d, k, i = d[i], k[i], A[i]
        ahead = np.abs(D[i] - D[p[k]])
        # the voxel path length grows by 0.41 um per um to the side, and by 1 along a branch
        ok = (d <= 1.2 * r[p[k]] + 3) | ((d <= broad[k]) & (ahead < .5 * d))
        q = np.nonzero(ok & (d > 1.5))[0]
        ok[q] = sees(V[i[q]].astype(float), V[p[k[q]]].astype(float), edt)
        side = ok & (ahead < np.maximum(.5 * d, 1.5))
        return i[ok], i[side], k[side]
    for i in np.argsort(-D, kind='stable'):
        if covered[i]:
            continue
        tip = centre(i, D, not paths)
        if covered[tip]:                  # a corner of a lumen that has its line
            covered[T.query_ball_point(V[i], 3.)] = True
            continue
        p, lead = [tip], 0
        while not on[p[-1]] and pred[p[-1]] >= 0:
            p.append(int(pred[p[-1]]))
            if inner[p[-1]] >= 0:         # inside the vessel it joins: straight to the line, not beside it to the root
                q = int(inner[p[-1]])
                lead = -len(p)
                m = int(np.ceil(np.linalg.norm(X[q] - V[p[-1]])))
                if m > 1:
                    row = T.query(V[p[-1]] + (X[q] - V[p[-1]]) * (np.arange(1, m) / m)[:, None])[1]
                    p += [int(x) for x in dict.fromkeys(row.tolist()) if x != p[-1] and x != q]
                if p[-1] != q:
                    p.append(q)
                lead += len(p)            # so many voxels of the path lie inside the other vessel
                break
        p = np.array(p[::-1])
        long = np.linalg.norm(np.diff(V[p], axis=0), axis=1).sum() if len(p) > 1 else 0
        A = around(V[p])
        near, side, k = beside(p, A)
        covered[near] = True
        covered[i] = True
        if long < 1.5 * r[p[0]] + 5 and (paths or long < 10):
            continue                      # a bulge of the wall
        n_at = np.bincount(k, minlength=len(p)).astype(float)
        mid = np.stack([np.bincount(k, weights=V[side, a], minlength=len(p)) for a in range(3)], 1)
        w7 = np.ones(7)
        n_at = np.convolve(n_at, w7, 'same')
        mid = np.stack([np.convolve(mid[:, a], w7, 'same') for a in range(3)], 1) / np.maximum(n_at, 1)[:, None]
        mid[n_at == 0] = V[p[n_at == 0]]
        if len(p) > 6:                     # only to the side, so the ends stay where the lumen ends
            wide = max(4., float(np.median(r[p])))
            mid = ndi.gaussian_filter1d(mid, wide, axis=0, mode='nearest')
            t = np.gradient(ndi.gaussian_filter1d(V[p].astype(float), wide, axis=0, mode='nearest'), axis=0)
            t /= np.maximum(np.linalg.norm(t, axis=1), 1e-9)[:, None]
            step = mid - V[p]
            mid = V[p] + step - (step * t).sum(1)[:, None] * t
        first = 1 if paths else 0          # a branch starts where its parent runs
        if paths:                          # a corner of the parent's lumen, such as the slanted end of a wide vessel at the image border
            d, k = cKDTree(np.vstack(lines)).query(mid)
            if (d > np.concatenate(halves)[k] + 1).sum() < OWN:
                continue
        X[p[first:]] = mid[first:]
        if lead > 1:
            X[p[1:lead]] = X[p[0]] + (X[p[lead]] - X[p[0]]) * (np.arange(1, lead) / lead)[:, None]
        on[p] = True
        paths.append(p)
        line = cKDTree(X[p])
        todo = A[~covered[A]]
        d, k = line.query(V[todo], distance_upper_bound=max(BROAD, 5 + 1.5 * r[p].max()) + 1)
        ok = np.isfinite(d)
        full = ndi.maximum_filter1d(r[p], 31)      # the lumen tapers at its ends: a corner there is no vessel of its own
        half = half_width(edt, X[p])
        lines.append(X[p])
        halves.append(half)
        ok[ok] = d[ok] <= np.maximum(reach(full), np.minimum(1.1 * half + 4, BROAD))[k[ok]]
        todo, k = todo[ok], k[ok]
        covered[todo[sees(V[todo].astype(float), X[p[k]], edt)]] = True
        i = A[inner[A] < 0]
        d, k = line.query(V[i], distance_upper_bound=BROAD)
        ok = np.isfinite(d)
        ok[ok] = d[ok] <= half[k[ok]]
        i, k = i[ok], k[ok]
        ok = sees(V[i].astype(float), X[p[k]], edt)
        inner[i[ok]] = p[k[ok]]
    if not paths:
        return paths, X, None
    _, back, _ = dijkstra(way, directed=False, indices=np.nonzero(on)[0], min_only=True, return_predecessors=True)
    back[on] = -1
    return paths, X, back


def retrace(G, edt, log=print):
    """replace what G has inside wide lumens by one centerline per vessel. Returns a new graph"""
    from .bridge import _attach
    core = np.asarray(edt) > LOW
    V = np.argwhere(core)
    del core
    if not len(V):
        return G
    r = np.asarray(edt[tuple(V.T)], float)
    I, J, L = _voxel_graph(V, edt.shape)
    _, lab = connected_components(csr_matrix((np.ones(len(I), bool), (I, J)), shape=(len(V),) * 2), directed=False)
    size = np.bincount(lab)
    top_r = np.zeros(len(size))
    np.maximum.at(top_r, lab, r)
    order = np.argsort(lab, kind='stable')
    start = np.r_[0, np.cumsum(size)]
    eo = np.argsort(lab[I], kind='stable')
    es = np.r_[0, np.cumsum(np.bincount(lab[I], minlength=len(size)))]
    new = np.empty(len(V), np.int64)
    new[order] = np.arange(len(V)) - np.repeat(start[:-1], size)
    N, E, path = {}, [], []             # path: number of the line that each new edge is a piece of
    kept, nxt, n_kept = [], [], 0
    for c in np.nonzero((size >= MIN_CORE) & (top_r > CORE))[0]:
        v, e = order[start[c]:start[c + 1]], eo[es[c]:es[c + 1]]
        paths, X, back = trace_core(V[v], r[v], new[I[e]], new[J[e]], L[e], edt)
        if not paths:
            continue
        kept.append(v)
        nxt.append(np.where(back >= 0, back + n_kept, -1))
        n_kept += len(v)
        cut = {int(q) for p in paths for q in (p[0], p[-1])}
        node = {}
        for number, p in enumerate(paths, max(path, default=-1) + 1):      # split at the voxels where later paths begin
            k = [i for i, q in enumerate(p.tolist()) if q in cut]
            for a, b in zip(k[:-1], k[1:]):
                for q in (int(p[a]), int(p[b])):
                    if q not in node:
                        node[q] = len(N)
                        N[node[q]] = X[q]
                P = X[p[a:b + 1]]
                E.append((node[int(p[a])], node[int(p[b])], P))
                path.append(number)
    if not kept:
        return G
    n_tree = len(E)
    wide_mm = sum(plen(P) for *_, P in E) / 1000
    T = cKDTree(V[np.concatenate(kept)])
    nxt = np.concatenate(nxt)
    line = np.vstack([P for *_, P in E])
    Tl = cKDTree(line)
    top = np.array(edt.shape) - 1
    rl = np.asarray(edt[tuple(np.clip(np.round(line).astype(int), 0, top).T)])
    flat = [sections(edt, P, int(BROAD), 4., plane=True) for *_, P in E]
    half = np.concatenate([np.nan_to_num(f[1]) for f in flat])
    thick = np.concatenate([np.nan_to_num(f[2]) for f in flat])
    thin = np.nan_to_num(np.vstack([f[3] for f in flat]))
    area = np.concatenate([np.nan_to_num(f[0]) for f in flat])
    piece = np.repeat(path, [len(P) for *_, P in E])
    for q in np.unique(piece):             # along the whole line: a section at a branch takes in part of the branch
        k = np.nonzero(piece == q)[0]
        first = np.nonzero(piece < q)[0]
        if len(first):                     # the start of a later line lies in the vessel that it joins: a section there is of that one
            d, i = cKDTree(line[first]).query(line[k])
            own = np.nonzero(d > half[first[i]] + 1)[0]
            if len(own):
                near = own[np.abs(np.arange(len(k))[:, None] - own[None]).argmin(1)]
                half[k], thick[k], area[k], thin[k] = half[k[near]], thick[k[near]], area[k[near]], thin[k[near]]
            else:
                half[k] = thick[k] = area[k] = np.minimum(rl[k], 3.)
        half[k], thick[k], area[k] = (ndi.median_filter(x[k], 61, mode='nearest') for x in (half, thick, area))
    axis = np.c_[line, np.where(area > 3, np.maximum(area, rl), area), half, piece]
    to_side = np.maximum(reach(rl), np.minimum(1.1 * half + 4, BROAD))
    old_mm = 0.
    base = len(N)
    ids = {}

    def keep(n):
        if n not in ids:
            ids[n] = base + len(ids)
            N[ids[n]] = G.N[n]
        return ids[n]
    loose = []                             # (edge index, side) to be joined to the new lines
    extra = 10 ** 9
    for a, b, P in G.E.values():
        d = T.query(P, distance_upper_bound=RIM)[0]
        inside = d <= LOW + WALL
        dl, k = Tl.query(P)
        near = np.nonzero(~inside & (dl <= to_side[k]))[0]
        inside[near] = sees(P[near], line[k[near]], edt)
        # the rim of a flat vessel is frayed, with slits that hide it from the line: what lies in the plane of the vessel there
        # belongs to it, too
        up = np.abs(((P - line[k]) * thin[k]).sum(1))
        flush = (half[k] > 1.7 * thick[k]) & (up <= thick[k] + 1) & (dl <= half[k] + 4)
        inside |= flush & (d < RIM)
        if not inside.any():
            E.append((keep(a), keep(b), P))
            continue
        out = np.nonzero(~inside)[0]
        old_mm += plen(P)
        for run in np.split(out, np.nonzero(np.diff(out) > 1)[0] + 1) if len(out) else ():
            i, j = int(run[0]), int(run[-1])
            old_mm -= plen(P[i:j + 1])
            ca, cb = i > 0, j < len(P) - 1
            long = plen(P[i:j + 1])
            if ca and cb and (long < 20 or (long < 60 and d[i:j + 1].max() < np.inf)):
                continue                   # only skims the wall, or goes round a pit in it
            if ca and cb and flush[i:j + 1].all():
                continue                   # along the rim and back, behind a longer slit
            if ca != cb and long < 20 and G.deg(b if ca else a) == 1 and d[i:j + 1].max() < np.inf:
                continue                   # a thread of the frayed rim
            Q = P[max(i - 1, 0):j + 2]
            if len(Q) < 2:
                continue
            na, nb = (extra, extra + 1)
            extra += 2
            if ca:
                N[na] = Q[0]
                loose.append((len(E), 0))
            else:
                na = keep(a)
            if cb:
                N[nb] = Q[-1]
                loose.append((len(E), -1))
            else:
                nb = keep(b)
            E.append((na, nb, Q))
    H = ng.Net(N, E)
    pts = [(e, H.E[e][2]) for e in range(n_tree)]
    own = np.repeat([e for e, _ in pts], [len(P) for _, P in pts])
    C = cKDTree(np.vstack([P for _, P in pts]))
    pieces = {}
    for e, side in loose:
        P = H.E[e][2] if side == -1 else H.E[e][2][::-1]
        p = P[-1]
        d, k = C.query(p)
        turn = np.zeros((0, 3))
        near = np.array(C.query_ball_point(p, min(1.6 * d + 10, max(d, BROAD)) + .1))
        near = near[sees(C.data[near], np.repeat(p[None], len(near), 0), edt)]
        if len(near):                      # the nearest place on a line in sight, rather ahead than back beside itself
            ahead = p - P[max(len(P) - 9, 0)]
            v = C.data[near] - p
            d = np.linalg.norm(v, axis=1)
            cos = (v @ ahead) / np.maximum(d * np.linalg.norm(ahead), 1e-9)
            k = int(near[np.argmin(d * (1 + 1.5 * (1 - cos)))])
        else:                              # the nearest line is another vessel's: go through the lumen
            v = [int(T.query(p)[1])]
            while nxt[v[-1]] >= 0:
                v.append(int(nxt[v[-1]]))
            # as far as it takes to see the line: the path itself ends where the line was before it was moved to the middle
            v = T.data[v]
            k = C.query(v)[1]
            seen = np.nonzero(sees(v, C.data[k], edt))[0]
            m = int(seen[0]) if len(seen) else len(v) - 1
            k = int(k[m])
            turn = ndi.gaussian_filter1d(v[:m + 1], 2, axis=0, mode='nearest')[1:]
        m, qm = _attach(H, pieces.setdefault(int(own[k]), [int(own[k])]), C.data[k])
        a, b, P = H.E[e]
        way = np.vstack([p, turn, qm])
        way = resample(way, 1.0) if plen(way) > 1e-6 else way
        old = a if side == 0 else b
        H.E[e] = [m, b, np.vstack([way[::-1], P[1:]])] if side == 0 else [a, m, np.vstack([P, way[1:]])]
        H.adj[old] = [x for x in H.adj[old] if x != e]
        H.adj[m].append(e)
    H.reindex()
    H = ng.Net({k: v for k, v in H.N.items()}, [tuple(x) for x in H.E.values()])
    H.axis = axis
    log('wide vessels traced again: %d pieces, %.2f mm of centerline (%.2f mm before), %d branches joined to them'
        % (len(kept), wide_mm, old_mm / 1000, len(loose)))
    return H


def drop_glow(G, image, log=print):
    """take out the wide lines that follow the glow of a bright vessel. Every 50 um a section is cut off and imaged on its own,
    and the glow of a bright vessel under the cut shows in the next section: as wide as the vessel, straight before or behind it in
    depth, and a tenth as bright, dimmer than a capillary. A real vessel over 7 um is about as bright as its neighbours.
    Capillaries that crossed the glow lose their piece in it; the gap joining that follows finds it again. Changes G and G.axis"""
    A = np.asarray(getattr(G, 'axis', np.zeros((0, 6))), float)
    if not len(A):
        return 0
    T = cKDTree(A[:, :3])
    top = np.array(image.shape) - 1
    gone, mm = [], 0.
    for e, (_, _, P) in G.E.items():
        if plen(P) < 10 or (T.query(P)[0] < 2.5).mean() < .6:
            continue
        Q = np.clip(np.round(resample(P, 4.)).astype(int), 0, top)
        own = np.median([float(image[tuple(q)]) for q in Q])
        lo, hi = np.maximum(Q - (GHOST[1], 3, 3), 0), Q + (GHOST[1] + 1, 4, 4)
        if own < GHOST[0] * np.median([float(np.max(image[a[0]:b[0], a[1]:b[1], a[2]:b[2]])) for a, b in zip(lo, hi)]):
            gone.append(e)
            mm += plen(P) / 1000
    if gone:
        glow = cKDTree(np.vstack([resample(G.E[e][2], 1.) for e in gone]))
        G.axis = A[glow.query(A[:, :3])[0] > 2.5]
        G.drop(gone)
        G.merge2()
    log('lines in the glow of bright vessels dropped %d, %.2f mm' % (len(gone), mm))
    return len(gone)


def join_ends(G, edt, image, log=print):
    """join the loose end of a wide vessel to the wide vessel that it runs at. The block was cut into 50 um sections before it was
    imaged, and near the pia the tissue shifts a little from one section to the next: there a vein stops, and goes on some 20 um
    to the side. No capillary-sized path through the image shows that, but two wide ends that face each other do, or an end in
    front of a wide line. The glow of a bright vessel in the next section is wide too, but much dimmer than any vessel it could
    join. Changes G; returns the number of joins"""
    from .bridge import _attach
    A = np.asarray(getattr(G, 'axis', np.zeros((0, 6))), float)
    if not len(A):
        return 0
    TA = cKDTree(A[:, :3])
    top = np.array(edt.shape) - 1

    def bright(P):
        return float(np.median(np.asarray(image[tuple(np.clip(np.round(P).astype(int), 0, top).T)], np.float32)))
    rows, own = [], []                                # points of the wide lines as they are in G now
    for e, (_, _, P) in G.E.items():
        d, k = TA.query(P)
        on = np.nonzero((d < 2.5) & (A[k, 3] > WIDE_END))[0]
        rows.append(np.c_[P[on], A[k[on], 4]])
        own += [e] * len(on)
    rows, own = np.vstack(rows), np.array(own)
    if not len(rows):
        return 0
    TL = cKDTree(rows[:, :3])
    ends = {}
    for n in G.N:
        if G.deg(n) != 1:
            continue
        e = G.adj[n][0]
        a, _, P = G.E[e]
        Q = P if a == n else P[::-1]
        d, k = TA.query(resample(Q, 1.)[:25])             # a wide vessel tapers where the section cuts it
        k = k[d < 3]
        if len(k) and d[0] < 3 and A[k, 3].max() > WIDE_END and not ng.exit_face(Q, float(A[k, 3].max())):
            ends[n] = Q[0], ng.endtan(resample(Q, 1.), 15), A[k, 4].max(), e, bright(Q[:30])
    found = []
    for n, (p, t, h, e, b) in ends.items():
        for m, (q, u, g, f, c) in ends.items():
            v = q - p
            d = np.linalg.norm(v)
            if n < m and e != f and 0 < d <= SLIP + .5 * (h + g) and min(v @ t, -v @ u) > .15 * d and min(b, c) > DIM * max(b, c):
                found.append((d - .5 * (h + g), n, m, None))
        k = np.array(TL.query_ball_point(p, SLIP + rows[:, 3].max()), int)
        k = k[own[k] != e]
        if len(k):
            v = rows[k, :3] - p
            d = np.linalg.norm(v, axis=1)
            gap = d - rows[k, 3]
            ok = (gap <= .6 * SLIP) & (v @ t > .5 * d)
            if ok.any():
                i = np.nonzero(ok)[0][np.argmin((d * (2 - v @ t / np.maximum(d, 1e-9)))[ok])]
                q = rows[k[i], :3]
                c = bright(rows[k[i]:k[i] + 1, :3])
                if min(b, c) > DIM * max(b, c):
                    found.append((max(gap[i], 0) + 5, n, None, q))
    used, joins = set(), []
    pieces = {}
    for _, n, m, q in sorted(found, key=lambda x: x[:2]):
        if n in used or m in used:
            continue
        used |= {n, m} - {None}
        if m is None:                                 # the piece of the line that holds q by now
            k = int(TL.query(q)[1])
            m, q = _attach(G, pieces.setdefault(int(own[k]), [int(own[k])]), q)
        P = np.vstack([G.N[n], G.N[m]])
        if plen(P) > 1e-6:
            e = max(G.E) + 1
            G.E[e] = [n, m, resample(P, 1.)]
            G.adj[n].append(e)
            G.adj[m].append(e)
            joins.append(plen(P))
    G.reindex()
    G.merge2()
    log('ends of wide vessels %d, joined to the wide vessel ahead %d%s' % (len(ends), len(joins), ' (up to %.0f um)' % max(joins) if joins else ''))
    return len(joins)
