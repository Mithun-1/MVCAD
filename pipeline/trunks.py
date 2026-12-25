"""Vessels that a reviewer traced by hand, drawn as one line each (step 03).

A stack that is blurred along depth shows a wide vessel 10 to 30 um deeper than it is. Thinning leaves rings and second lines
in that shell, side branches end on them instead of on the vessel, and where an artery passes over a vein the two shells touch
and get joined. For the vessels that matter most, the surface vessels and the ones that dive from them, the reviewer gives the
middle line and says artery or vein in <case>/edits/trunks.json:

  {"frame": "model", "vessels": [{"name": "V3", "type": "V", "path": [[x, y, z], ...]}, ...]}

in the order from the surface vessel to its branches. What the graph has inside the lumen of such a vessel is taken out, the
path is drawn instead, and every vessel that leaves the lumen is hung on it. A path that starts inside an earlier vessel of
the same type, or of one without a type, branches from it. An artery and a vein are never joined here, and neither are two
vessels when one of them names the other in "apart": a capillary that turns back in front of a wide vessel, for example.
"""
from __future__ import annotations

import json

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from . import netgraph as ng
from .common import plen, resample
from .geometry_core import sections, tang

RAYS = 24
REACH = 45          # um from the middle line that the lumen is looked for
WINDOW = 81         # um along the vessel: a branch, or a vessel that touches it, makes the lumen wide only for a shorter stretch
SHARE = 40          # percentile of the wall distance in that window
WALL = 2.0          # um outside the lumen that still count as inside
SKIM = 25., 6.      # um: what leaves a lumen and comes back is part of its shell when it is shorter, or stays closer
SPUR = 20.          # um; a shorter piece that ends in the tissue beside the lumen goes, too
AV = 40.            # um; an artery and a vein whose lumens are linked by a shorter piece only touch
PASS = .5           # a vessel that has no junction inside the lumen and stays outside this part of it passes by
END = 20.           # um: two vessels whose lumens touch are joined where one of them ends so near to the other
TOUCH = 8.          # um between two lumens that still count as touching
HALO = 18.          # um before and behind the lumen in depth where the blur of a bright vessel is still seen as a faint ridge
FAINT = 1.6         # a line there that is less than so many times brighter than the blur is only blur
STUB = 15., 8.      # um: a branch this short that starts so far outside the lumen is a false link if it ends on the side of a vessel
DIM = .3, 40.       # brightness (0 tissue, 1 capillary) below which nothing is there; um up to which a dim branch is a false link
SEEN = .2           # a link through the blur is real if its weakest place is so much brighter (1 = a capillary) than the usual blur there
BLUR = .65          # only links that run along the depth at least so much (cosine) can be made of blur
LINK = 35.          # um; up to this length a branch without a visible link goes when it ends on another vessel, which stays whole
FREE = 10.          # um; the log names a drawn vessel that goes on so far after its last branch and stops in the tissue
BORDER = 8.         # um: a path that ends so near to the image border goes on to it and is an opening there
RIM = 40.           # um; a branch this short from the last part of such a vessel to the same face is a second opening of the vessel itself
ROOM = 8.           # um between two branches on the same side of a vessel: two capillaries and the 3 um between walls that step 09 needs
WIDE = 3.           # um; vessels with a larger wall distance go into the table of wide vessels that steps 04 and 08 read


def read(path, frame):
    """vessels of edits/trunks.json with their paths in the volume frame"""
    d = json.loads(path.read_text(encoding='utf-8'))
    if d.get('frame', 'model') != 'model':
        raise ValueError(f'{path}: frame must be model')
    return [dict(name=str(v['name']), type=v.get('type'), apart=[str(n) for n in v.get('apart', ())], P=frame.to_vol(np.array(v['path'], float)))
            for v in d['vessels'] if len(v['path']) > 1]


class Lumen:
    """middle line and wall of one vessel: the wall distance in RAYS directions at every um of the line"""

    def __init__(s, P, edt, image=None):
        top = np.array(edt.shape) - 1
        P = _even(np.clip(P, 0, top))
        for turn in range(3):                          # the reviewer's line, then moved to the middle of the lumen twice
            s.P, s.T = P, tang(P, 5)
            s.across = np.median(np.abs(s.T[:, 0])) <= .75      # not along the depth, where a vessel is blurred along itself
            ref = np.array([1., 0, 0]) if s.across else np.array([0, 0, 1.])
            u = ref - (s.T @ ref)[:, None] * s.T
            ok = np.linalg.norm(u, axis=1) > .2
            k = np.arange(len(P))
            for a in range(3):                         # where the line runs along ref for a moment: the direction of the nearest place
                u[:, a] = np.interp(k, k[ok], u[ok, a]) if ok.any() else ref[a]
            u -= (u * s.T).sum(1)[:, None] * s.T
            s.u = u / np.maximum(np.linalg.norm(u, axis=1), 1e-9)[:, None]
            s.v = np.cross(s.T, s.u)
            wall = s._walls(edt, top)
            if turn == 2 or len(P) < 12:
                break
            r = _along(wall, 41)
            g = np.arange(RAYS) * 2 * np.pi / RAYS
            area = np.maximum(1.5 * (r ** 2).sum(1), 1e-9)
            go = ((r ** 3 * np.cos(g)).sum(1) / area)[:, None] * s.u + ((r ** 3 * np.sin(g)).sum(1) / area)[:, None] * s.v
            go = ndi.gaussian_filter1d(go, 8, axis=0, mode='nearest')
            go[0], go[-1] = 0, 0
            P = _even(np.clip(P + go * np.minimum(1, np.minimum(k, k[::-1]) / 10.)[:, None], 0, top))
        s.wall = _along(wall, WINDOW)
        s.tree = cKDTree(s.P)
        s.blur = None
        if image is None or not s.across:
            return
        k = np.arange(-REACH, REACH + 1)
        X = np.round(s.P[:, None, None] + s.u[:, None, None] * k[None, :, None, None] + s.v[:, None, None] * np.array([-1, 0, 1])[None, None, :, None]).astype(int)
        inside = ((X >= 0) & (X <= top)).all(-1)
        X = np.clip(X, 0, top)
        q = np.where(inside, np.asarray(image[X[..., 0], X[..., 1], X[..., 2]], np.float32), np.nan).mean(2)
        # the usual brightness before and behind this vessel at each distance: branches and neighbours are there only for a short way
        s.blur = np.nan_to_num(_pick(*_windows(q, WINDOW, 5), 50))

    def _walls(s, edt, top):
        """distance from the line to the edge of the mask in RAYS directions, nan where the image border cuts the lumen off"""
        g = np.arange(RAYS) * 2 * np.pi / RAYS
        d = np.cos(g)[None, :, None] * s.u[:, None] + np.sin(g)[None, :, None] * s.v[:, None]
        X = np.round(s.P[:, None, None] + d[:, :, None] * np.arange(REACH + 1)[None, None, :, None]).astype(int)
        inside = ((X >= 0) & (X <= top)).all(-1)
        X = np.clip(X, 0, top)
        wet = np.asarray(edt[X[..., 0], X[..., 1], X[..., 2]]) > 0
        wall = np.where(wet.all(-1), REACH, np.argmin(wet, -1)).astype(float)
        wall[~wet[:, :, 0]] = np.nan                   # the line is outside the mask there
        wall[wall >= np.where(inside.all(-1), REACH + 1, np.argmin(inside, -1))] = np.nan
        return wall

    def true(s, i):
        """half the width of the vessel at the places i, from its sides, where it is not blurred"""
        q = RAYS // 4
        return np.minimum(s.wall[i, q], s.wall[i, 3 * q]) if s.across else s.wall[i].min(-1)

    def haze(s, Q, light):
        """which points of Q (brightness light) lie before or behind the lumen in depth and show no more than its blur"""
        out = np.zeros(len(Q), bool)
        if s.blur is None:
            return out
        d, i = s.tree.query(Q, distance_upper_bound=REACH)
        k = np.nonzero(np.isfinite(d))[0]
        i = i[k]
        o = Q[k] - s.P[i]
        a, b, along = (o * s.u[i]).sum(1), (o * s.v[i]).sum(1), np.abs((o * s.T[i]).sum(1))
        q = RAYS // 4
        side = np.where(b >= 0, s.wall[i, q], s.wall[i, 3 * q]) + WALL + 1
        deep = np.where(a >= 0, s.wall[i, 0], s.wall[i, 2 * q]) + HALO
        blur = s.blur[np.minimum(i // 5, len(s.blur) - 1), np.clip(np.round(a).astype(int) + REACH, 0, 2 * REACH)]
        out[k] = (along <= 3) & (np.abs(b) <= side) & (np.abs(a) <= deep) & (light[k] < FAINT * blur)
        return out

    def depth(s, Q):
        """(how far out each point of Q lies: 0 on the middle line, 1 at the wall, inf beside the ends; index on the line)"""
        d, i = s.tree.query(Q, distance_upper_bound=REACH + 5)
        out = np.full(len(Q), np.inf)
        k = np.nonzero(np.isfinite(d))[0]
        i[~np.isfinite(d)] = 0
        o = Q[k] - s.P[i[k]]
        along = np.abs((o * s.T[i[k]]).sum(1))
        a = (np.arctan2((o * s.v[i[k]]).sum(1), (o * s.u[i[k]]).sum(1)) / (2 * np.pi) * RAYS) % RAYS
        lo = np.floor(a).astype(int) % RAYS
        f = a - np.floor(a)
        W = s.wall[i[k]]
        w = W[np.arange(len(k)), lo] * (1 - f) + W[np.arange(len(k)), (lo + 1) % RAYS] * f + WALL
        end = (i[k] == 0) | (i[k] == len(s.P) - 1)
        out[k] = np.where(end & (along > 3), np.inf, d[k] / w)
        return out, i


def _to_border(P, shape):
    """the path with its ends led straight on to the image border where they stop just before it, and which ends (first, last) lie there"""
    at = []
    for side in (0, 1):
        P = P[::-1]                                    # the last end first
        q = P[0]
        far = {f: d for f, d in ng.faces(q).items()}
        f = min(far, key=far.get)
        at.append(far[f] < BORDER)
        if far[f] < BORDER and len(P) > 1:
            n = np.array(ng.NORM[f], float)
            t = -_out(P)
            t = t if t @ n > .4 else n
            P = np.vstack([np.clip(q + t * max(far[f], 0) / (t @ n), 0, np.array(shape) - 1), P])
    return P, at[::-1]


def _even(P):
    """the line at every um, lightly smoothed"""
    P = resample(P, 1.)
    if len(P) > 12:
        Q = ndi.gaussian_filter1d(P, 2, axis=0, mode='nearest')
        Q[0], Q[-1] = P[0], P[-1]
        P = resample(Q, 1.)
    return P


def _windows(q, window, every=1):
    """sorted values of each column of q in a window along the rows, nan last, and how many are finite"""
    h = window // 2
    p = np.pad(q, ((h, h), (0, 0)), constant_values=np.nan)
    w = np.sort(np.lib.stride_tricks.sliding_window_view(p, 2 * h + 1, axis=0)[::every], axis=-1)
    return w, np.isfinite(w).sum(-1)


def _pick(w, n, share):
    """that percentile of the n finite values in each sorted row of w, nan where there is none"""
    at = np.maximum(n - 1, 0) * share / 100.
    lo = np.floor(at).astype(int)
    a, b = (np.nan_to_num(np.take_along_axis(w, k[..., None], -1)[..., 0]) for k in (lo, np.minimum(lo + 1, np.maximum(n - 1, 0))))
    return np.where(n > 0, a + (b - a) * (at - lo), np.nan)


def _along(wall, window):
    """SHARE percentile of the wall distances in a window along the line, per direction. A direction without a wall takes the
    middle value of the others"""
    v = _pick(*_windows(wall, window), SHARE)
    w = np.sort(v, 1)
    mid = _pick(w, np.isfinite(w).sum(1), 50)
    return np.maximum(np.where(np.isfinite(v), v, np.where(np.isfinite(mid), mid, 3.)[:, None]), 2.)


def brightness(image, Q):
    """mean of the 3 x 3 x 3 voxels round each point"""
    top = np.array(image.shape) - 1
    X, out = np.round(Q).astype(int), np.zeros(len(Q), np.float32)
    for o in np.ndindex(3, 3, 3):
        out += np.asarray(image[tuple(np.clip(X + np.array(o) - 1, 0, top).T)], np.float32)
    return out / 27


def _off(s, q):
    """um from the point q to the wall of the lumen s"""
    r, i = s.depth(q[None])
    d = float(np.linalg.norm(q - s.P[i[0]]))
    return d * (1 - 1 / max(float(r[0]), 1.)) if np.isfinite(r[0]) else d


def _out(P, um=12.):
    """direction in which the line P leaves its first point"""
    k = min(len(P) - 1, int(np.searchsorted(np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))], um)))
    t = P[k] - P[0]
    return t / max(np.linalg.norm(t), 1e-9)


def _straight_on(G, n, e):
    """does a vessel run straight through node n, with e as its side branch?"""
    t = [_out(G.E[f][2] if G.E[f][0] == n else G.E[f][2][::-1]) for f in G.adj[n] if f != e]
    return any(t[i] @ t[j] < -.6 for i in range(len(t)) for j in range(i))


def _end(runs, x):
    """(place, direction away from the wide vessel) of the loose end x"""
    P = runs[x[0]][2]
    P = P if x[1] == 0 else P[::-1]
    return P[0], _out(P)


def _lead_to(run, side, n, q):
    """carry a loose end straight on to the place q of node n"""
    P = run[2] if side == 0 else run[2][::-1]
    P = np.vstack([resample(np.vstack([q, P[0]]), 1.)[:-1], P]) if np.linalg.norm(q - P[0]) > .5 else np.vstack([q, P[1:]])
    run[side], run[2] = n, P if side == 0 else P[::-1]


def _spare_junctions(G, ids, at, own, best):
    """junctions of other vessels in the blur beside a lumen, with no line to the lumen itself, stay as they are"""
    row = {e: n for n, e in enumerate(ids)}
    hazy = {}
    for n, e in enumerate(ids):
        for k, i in ((G.E[e][0], at[n]), (G.E[e][1], at[n + 1] - 1)):
            if own[i] >= 0 and best[i] > 1.00001:
                hazy[k] = own[i]
    seen = set()
    for n in hazy:
        if n in seen:
            continue
        group, todo, edges, core, out = {n}, [n], set(), False, 0
        while todo:
            m = todo.pop()
            for e in G.adj[m]:
                if e in edges:
                    continue
                edges.add(e)
                k = slice(at[row[e]], at[row[e] + 1])
                core |= bool((best[k] <= 1.00001).any())
                out += bool((own[k] < 0).any())
                for o in G.E[e][:2]:
                    if o in hazy and o not in group:
                        group.add(o)
                        todo.append(o)
        seen |= group
        if not core and out > 1:
            for e in edges:
                k = slice(at[row[e]], at[row[e] + 1])
                own[k], best[k] = -1, np.inf


class Light:
    """brightness of the stack in units of a capillary over the tissue (0 tissue, 1 capillary)"""

    def __init__(s, G, edt, image):
        s.image = image
        thin = np.vstack([P[::9] for *_, P in G.E.values()])
        r = np.asarray(edt[tuple(np.clip(np.round(thin).astype(int), 0, np.array(edt.shape) - 1).T)])
        some = np.random.default_rng(1).integers(0, edt.shape, (20000, 3))
        s.tissue = float(np.median(brightness(image, some[np.asarray(edt[tuple(some.T)]) == 0])))
        s.one = max(float(np.median(brightness(image, thin[(r >= 1) & (r <= 3)][:20000]))) - s.tissue, 1e-9)

    def __call__(s, Q):
        return (brightness(s.image, Q.reshape(-1, 3)).reshape(Q.shape[:-1]) - s.tissue) / s.one

    def seen(s, Q, T, end=4):
        """how much brighter than the usual blur the weakest place of the path Q is. The blur looks the same all along the wide
        vessel (direction T), so the same place 10 to 30 um further along it shows what is there without a branch. The path may
        slide up to 14 um along the vessel; it ends within `end` um of the last point of Q"""
        t = np.arange(-32, 33, 2)
        g = Q[-1] - Q[0]
        n = np.cross(g / max(np.linalg.norm(g), 1e-9), T)
        X = Q[:, None, None] + t[None, :, None, None] * T + np.array([-2, 0, 2])[None, None, :, None] * n
        q = s(X).max(2)
        usual = np.percentile(q[:, np.abs(t) >= 10], 40, axis=1)
        if (usual <= 1).sum() < 4:                     # too close to the bright vessel to see a branch
            return np.inf
        q = ndi.uniform_filter1d(q - usual[:, None], 3, axis=0, mode='nearest')
        q[usual > 1] = np.inf
        q = q[:, np.abs(t) <= 14]
        best = q[0]
        for row in q[1:]:
            p = np.pad(best, 1, constant_values=-np.inf)
            best = np.minimum(row, np.maximum(np.maximum(p[:-2], p[2:]), p[1:-1]))
        return float(best[np.abs(t[np.abs(t) <= 14]) <= end].max())


def _link(s, Q, light):
    """how well the image shows that the branch Q (from its loose end outwards) reaches the lumen s; inf where that can't be told"""
    a = s.P[s.tree.query(Q[0])[1]]
    if np.linalg.norm(Q[0] - a) > 1:
        Q = np.vstack([resample(np.vstack([a, Q[0]]), 1.)[:-1], Q])
    Q = resample(Q, 1.) if plen(Q) > 2 else Q
    r, i = s.depth(Q)
    d = np.linalg.norm(Q - s.P[i], axis=1)
    off = np.where(np.isfinite(r), d * (1 - 1 / np.maximum(r, 1)), d)
    k = np.nonzero(off > 2)[0]                         # from 4 um outside the wall
    if not s.across or not len(k):
        return np.inf
    m = k[0] + (int(np.argmax(off[k[0]:] > 18)) if (off[k[0]:] > 18).any() else len(Q))
    Q, i = Q[k[0]:min(m, k[0] + 30)], i[k[0]]
    if len(Q) < 4:
        return np.inf
    g = Q[-1] - s.P[i]
    if abs(g @ s.u[i]) < BLUR * np.linalg.norm(g):
        return np.inf
    return light.seen(Q, s.T[i])


def _same_opening(s, sides, q):
    """does the free end q lie on the face where the lumen s ends, close to that end?"""
    for x in sides:
        p = s.P[-x]
        f = min(ng.faces(p), key=ng.faces(p).get)
        if ng.faces(q)[f] < BORDER and np.linalg.norm(q - p) < RIM:
            return True
    return False


def _pass_by(runs, loose, L, weak=(), light=None):
    """pairs of loose ends that are one vessel running past a wide one in its blur, outside the true width of the wide vessel:
    each goes on straight in the other or, for ends without a visible link to the wide vessel (weak), the image shows the way"""
    found = []
    ends = [_end(runs, x) for x in loose]
    by = {}
    for i, x in enumerate(loose):
        by.setdefault(x[2], []).append(i)
    for c, I in by.items():
        for m, i in enumerate(I):
            for j in I[:m]:
                v = ends[j][0] - ends[i][0]
                d = np.linalg.norm(v)
                if loose[i][0] == loose[j][0] or not 1 < d < 50:
                    continue
                go = min(-(ends[i][1] @ v), ends[j][1] @ v) / d
                if go < (.75 if not {i, j} & set(weak) else .2):
                    continue
                Q = ends[i][0] + v * np.linspace(0, 1, 25)[:, None]
                r, k = L[c].tree.query(Q)
                if (r - L[c].true(k)).min() <= 2.5:
                    continue
                if go < .75 and light.seen(resample(Q, 1.) if d > 4 else Q[::6], L[c].T[k[12]]) < SEEN:
                    continue
                found.append((go - d / 100, i, j))
    used, out = set(), []
    for _, i, j in sorted(found, reverse=True):
        if not used & {i, j}:
            used |= {i, j}
            out.append((loose[i], loose[j]))
    return out


def _spread(s, hang, lo, hi, room):
    """places on the line s for branches that leave it in the directions hang = [(index, direction)]: two on the same side at least
    `room` um apart, none moved further than 1.5 times the width there"""
    at = np.array([float(i) for i, _ in hang])
    D = np.array([d for _, d in hang])
    far = np.maximum(1.5 * s.true(np.array([i for i, _ in hang])), 4.)
    lo_, hi_ = np.maximum(at - far, lo), np.minimum(at + far, hi)
    lo_, hi_ = np.minimum(lo_, hi), np.maximum(hi_, lo)
    at = np.clip(at, lo_, hi_)
    same = np.argwhere(np.triu(D @ D.T > 0, 1))
    for _ in range(60):
        gap = at[same[:, 1]] - at[same[:, 0]] if len(same) else np.zeros(0)
        close = np.abs(gap) < room - .5
        if not close.any():
            break
        for (i, j), g in zip(same[close], gap[close]):
            if abs(at[j] - at[i]) < room:
                push = (room - abs(at[j] - at[i])) / 4 * (1 if at[j] > at[i] or (at[j] == at[i] and j > i) else -1)
                at[i] -= push
                at[j] += push
        at = np.clip(at, lo_, hi_)
    return np.round(at).astype(int)


def draw(G, vessels, edt, image=None, log=print):
    """take out of G what lies inside the lumens of the vessels, draw their paths, hang the branches on them -> new graph.
    vessels: [{name, type, apart, P}], paths in the volume frame, type and apart optional. With the image also what is only their
    blur goes: lines that follow it, and links through it to capillaries that pass in front of or behind a vessel. The new graph
    has .axis like wide.retrace, .drawn, the nodes where a vessel reaches the image border, and .lines: (name, line at every um with
    half the width as 4th column, does it start at another vessel, type) for step 08 (widths.py)"""
    light = Light(G, edt, image) if image is not None else None
    paths = [_to_border(np.asarray(v['P'], float), edt.shape) for v in vessels]
    L = [Lumen(P, edt, image) for P, _ in paths]
    kind = [v.get('type') for v in vessels]
    name = [v['name'] for v in vessels]

    def never(a, b):
        """an artery and a vein, or two vessels that the reviewer keeps apart"""
        return {kind[a], kind[b]} == {'A', 'V'} or name[a] in vessels[b].get('apart', ()) or name[b] in vessels[a].get('apart', ())
    ids = list(G.E)
    pts = np.vstack([G.E[e][2] for e in ids])
    at = np.r_[0, np.cumsum([len(G.E[e][2]) for e in ids])]
    best = np.full(len(pts), np.inf)
    own = np.full(len(pts), -1)
    for k, s in enumerate(L):
        lo, hi = s.P.min(0) - REACH, s.P.max(0) + REACH
        q = np.nonzero(((pts >= lo) & (pts <= hi)).all(1))[0]
        d, _ = s.depth(pts[q])
        on = d < np.minimum(best[q], 1.0001)
        best[q[on]], own[q[on]] = d[on], k
        if image is not None:
            q = q[own[q] < 0]
            near = s.tree.query(pts[q], distance_upper_bound=REACH)[0] < np.inf
            q = q[near]
            q = q[s.haze(pts[q], brightness(image, pts[q]))]
            best[q], own[q] = 1.00005, k               # any lumen it lies in goes first
    # the vessels' own lines, each from where it leaves the one it branches from
    joins = [dict() for _ in L]                        # per vessel: index on its line -> node
    N, E = {}, []
    fresh = max(G.N) + 1

    def node(k, i):
        nonlocal fresh
        if i not in joins[k]:
            joins[k][i] = fresh
            N[fresh] = L[k].P[i].copy()
            fresh += 1
        return joins[k][i]
    span, lead = [], []
    for k, s in enumerate(L):
        a, b = 0, len(s.P) - 1
        for side in (0, 1):
            Q = s.P if side == 0 else s.P[::-1]
            to = None
            for h in range(k):
                if never(h, k):
                    continue
                d, i = L[h].depth(Q)
                m = int(np.argmax(d > 1)) if (d > 1).any() else len(Q)
                if m and (to is None or m > to[0]):
                    to = m, h, int(i[min(m, len(Q)) - 1])
            if to:
                m = min(to[0], len(Q) - 1)
                if side == 0:
                    a = m
                else:
                    b = len(Q) - 1 - m
                lead.append((k, side, to[1], to[2]))
        span.append((a, b))
    dead = [k for k, (a, b) in enumerate(span) if b - a < 3]
    led = {x[:2] for x in lead}
    border = {(k, side) for k, (_, at_) in enumerate(paths) for side in (0, 1) if at_[side] and (k, side) not in led and k not in dead}

    def limits(c):
        """first and last place on line c where something may hang: not on the last bit before an opening, which has to stay a free end"""
        lo, hi = (0, len(L[c].P) - 1) if c in dead else span[c]
        for x in (0, 1):
            if (c, x) in border:
                i = lo if x == 0 else hi
                room = int(min(1.4 * float(edt[tuple(np.round(L[c].P[i]).astype(int))]) + 8, (hi - lo) / 3))
                lo, hi = (lo + room, hi) if x == 0 else (lo, hi - room)
        return lo, hi
    for k, side, h, i in lead:
        if k in dead:
            continue
        i, j = int(np.clip(i, *limits(h))), span[k][side]
        P = np.vstack([L[h].P[i], L[k].P[j]])
        E.append((node(h, i), node(k, j), resample(P, 1.) if plen(P) > 1e-6 else P))
    # the rest of the graph: what stays of each old line outside the lumens
    _spare_junctions(G, ids, at, own, best)
    gone, loops, kept, false, crossings = 0., 0, 0, [], []
    runs, loose = [], []                               # [node a, node b, line]; loose ends (run, side, vessel)
    touch = {}                                         # pair of vessels -> places where an old line goes from one to the other
    for n, e in enumerate(ids):
        a, b, P = G.E[e]
        o, d = own[at[n]:at[n + 1]], best[at[n]:at[n + 1]]
        if (o < 0).all():
            E.append((a, b, P))
            continue
        if o[0] < 0 and o[-1] < 0 and d.min() > PASS and (o >= 0).sum() < 60:
            E.append((a, b, P))                        # no junction inside: it passes by
            kept += 1
            continue
        out = np.nonzero(o < 0)[0]
        left = plen(P)
        for i in np.nonzero((o[:-1] >= 0) & (o[1:] >= 0) & (o[:-1] != o[1:]))[0]:
            touch.setdefault(tuple(sorted((int(o[i]), int(o[i + 1])))), []).append(P[i])
        for run in np.split(out, np.nonzero(np.diff(out) > 1)[0] + 1) if len(out) else ():
            i, j = int(run[0]), int(run[-1])
            ca, cb = (int(o[i - 1]) if i else -1), (int(o[j + 1]) if j < len(P) - 1 else -1)
            Q = P[max(i - 1, 0):j + 2]
            long = plen(Q)
            far = b if ca >= 0 else a                  # the end that is not in a lumen, if there is one
            if ca >= 0 and cb >= 0:
                if ca == cb:
                    r, near = L[ca].depth(P[i:j + 1])
                    gap = np.linalg.norm(P[i:j + 1] - L[ca].P[near], axis=1)
                    if long < SKIM[0] or np.where(np.isfinite(r), gap * (1 - 1 / np.maximum(r, 1)), gap).max() < SKIM[1]:
                        continue
                    loops += 1
                elif long < TOUCH:
                    touch.setdefault(tuple(sorted((ca, cb))), []).append(P[(i + j) // 2])
                    continue
                elif never(ca, cb) and long < AV:
                    crossings.append((name[ca], name[cb], np.round(P[(i + j) // 2], 1).tolist()))
                    continue
            elif long < SPUR and G.deg(far) == 1 and min(ng.faces(G.N[far]).values()) > 4:
                continue
            elif long < RIM and G.deg(far) == 1 and _same_opening(L[max(ca, cb)], [x for x in (0, 1) if (max(ca, cb), x) in border], G.N[far]):
                continue
            if len(Q) < 2:
                continue
            if light and long < DIM[1] and (min(ca, cb) >= 0 or G.deg(far) > 2) and (light(P[i:j + 1]) < DIM[0]).mean() > .3:
                false.append(len(runs))
            elif min(ca, cb) < 0 and long < STUB[0] and G.deg(far) > 2 and _straight_on(G, far, e) \
                    and _off(L[max(ca, cb)], Q[0] if ca >= 0 else Q[-1]) > STUB[1]:
                false.append(len(runs))                # from the blur of the wide vessel to the side of one that runs past it
            left -= long
            for side, c in ((0, ca), (1, cb)):
                if c >= 0:
                    loose.append((len(runs), side, c))
            runs.append([a if ca < 0 else None, b if cb < 0 else None, Q])
        gone += left
    ends_at = {}                                       # what is left at the junctions outside
    for a, b, _ in E + [tuple(r) for r in runs]:
        for n in (a, b):
            if n is not None:
                ends_at[n] = ends_at.get(n, 0) + 1
    drop = set()

    def let_go(r):
        """take out run r, unless a vessel outside would end where it was"""
        n = [n for n in runs[r][:2] if n is not None]
        if any(ends_at[m] <= 2 for m in n):
            return False
        for m in n:
            ends_at[m] -= 1
        drop.add(r)
        return True
    dim = sum(let_go(r) for r in false)
    seen = [_link(L[c], runs[r][2] if side == 0 else runs[r][2][::-1], light) if light else np.inf for r, side, c in loose]
    weak = [k for k, v in enumerate(seen) if v < SEEN and loose[k][0] not in drop]
    past = _pass_by(runs, [x if x[0] not in drop else (x[0], x[1], -1 - k) for k, x in enumerate(loose)], L, weak, light)
    taken = {z[:2] for x in past for z in x}
    hazy = []                                          # branches without a visible link: they go, or stay hung if a vessel would end there
    for k in sorted(weak, key=lambda k: seen[k]):
        r, side, c = loose[k]
        if (r, side) in taken or r in drop:
            continue
        a, b, Q = runs[r]
        both = runs[r][1 - side] is None               # the other end is in a lumen, too
        ok = (r, 1 - side) not in taken and (not both or any(loose[m][0] == r and m != k for m in weak))
        if not (ok and plen(Q) < LINK and let_go(r)):
            hazy.append((name[c], np.round(Q[0 if side == 0 else -1], 1).tolist(), round(plen(Q)), round(seen[k], 2)))
    for x, y in past:                                  # they go on in one another, at a new node half-way
        q = (_end(runs, x)[0] + _end(runs, y)[0]) / 2
        N[fresh] = q
        for r, side, _ in (x, y):
            _lead_to(runs[r], side, fresh, q)
        fresh += 1
    by = {}
    for r, side, c in loose:
        if (r, side) in taken or r in drop:
            continue
        q, away = _end(runs, (r, side, c))
        m = int(L[c].tree.query(q)[1])
        if c not in dead:
            m = min(max(m, span[c][0]), span[c][1])
        o = q - L[c].P[m]
        o = o if np.linalg.norm(o) > 1 else away
        o = o - (o @ L[c].T[m]) * L[c].T[m]
        by.setdefault(c, []).append((r, side, m, o / max(np.linalg.norm(o), 1e-9), len(runs[r][2])))
    hung = 0
    for c, B in by.items():
        for (r, side, *_), m in zip(B, _spread(L[c], [x[2:4] for x in B], *limits(c), ROOM)):
            _lead_to(runs[r], side, node(c, int(m)), L[c].P[int(m)])
            hung += 1
    E += [tuple(r) for k, r in enumerate(runs) if k not in drop]
    done = {tuple(sorted((k, h))) for k, _, h, _ in lead if k not in dead}
    joined, beside = 0, []
    for (k, h), at_ in touch.items():
        if (k, h) in done or k in dead or h in dead:
            continue
        if never(k, h):
            crossings.append((name[k], name[h], np.round(at_[0], 1).tolist()))
            continue
        ends = []
        for a, b in ((k, h), (h, k)):                  # an end of a at the side of b
            for x, i in enumerate(span[a]):
                if (a, x) not in border:
                    j = int(np.clip(L[b].tree.query(L[a].P[i])[1], *limits(b)))
                    ends.append((min(np.linalg.norm(L[a].P[i] - q) for q in at_), a, i, b, j))
        d, a, i, b, j = min(ends, default=(np.inf,) * 5)
        if d > END:
            beside.append((name[k], name[h], np.round(at_[0], 1).tolist()))
            continue
        P = np.vstack([L[a].P[i], L[b].P[j]])
        E.append((node(a, i), node(b, j), resample(P, 1.) if plen(P) > 1e-6 else P))
        joined += 1
    mm = 0.
    for k, s in enumerate(L):
        if k in dead and not joins[k]:
            continue
        a, b = (0, len(s.P) - 1) if k in dead else span[k]
        cut = sorted({a, b} | {i for i in joins[k] if a <= i <= b})
        for i, j in zip(cut[:-1], cut[1:]):
            E.append((node(k, i), node(k, j), s.P[i:j + 1]))
        mm += plen(s.P[a:b + 1])
    for a, b, _ in E:
        for n in (a, b):
            if n not in N:
                N[n] = G.N[n]
    H = ng.Net(N, E)
    H.drawn = sorted(joins[k][span[k][x]] for k, x in border)
    H.lines = [(name[k], np.c_[s.P, s.true(np.arange(len(s.P)))][span[k][0]:span[k][1] + 1], (k, 0) in led, kind[k]) for k, s in enumerate(L) if k not in dead]
    H.axis = _axis(getattr(G, 'axis', None), L, [None if k in dead else span[k] for k in range(len(L))], edt)
    log('vessels drawn by hand: %d, %.2f mm; %.2f mm of old lines in their lumens taken out; %d branches hung on them; %d + %d vessels pass by; false links dropped: %d dim, %d through the blur, %d such kept '
        '(a vessel would end there); %d loops kept; %d joined end to side; artery and vein, or vessels to keep apart, parted at %d places' % (
            len(L), mm / 1000, gone / 1000, hung, kept, len(past), dim, len(drop) - dim, len(hazy), loops, len(done) + joined, len(crossings)), crossings)
    log('  touch side by side, left apart:', beside)
    log('  branches kept without a visible link (vessel, place z y x in the volume, length, contrast):', hazy)
    free = []                                          # drawn vessels that stop in the tissue, with the piece after their last branch
    for k, s in enumerate(L):
        for x in (0, 1):
            if k in dead or (k, x) in border or (k, x) in led or H.deg(joins[k][span[k][x]]) > 1:
                continue
            i = span[k][x]
            rest = min((abs(j - i) for j in joins[k] if j != i), default=0)
            if rest > FREE:
                free.append((name[k], np.round(s.P[i], 1).tolist(), rest))
    log('  drawn vessels that stop in the tissue: that piece goes as a dead end unless the path is led on (vessel, place z y x, length):', free)
    if dead:
        log('  not drawn, inside the lumen of an earlier vessel:', [name[k] for k in dead])
    return H


def _axis(old, L, span, edt):
    """the table of the lines of wide vessels (see geometry_core.Trunks) with the vessels drawn here in place of what was in them"""
    A = np.asarray(old, float).reshape(-1, 6) if old is not None else np.zeros((0, 6))
    n = int(A[:, 5].max()) + 1 if len(A) else 0
    new = []
    for s, ab in zip(L, span):
        if len(A):
            q = np.nonzero(((A[:, :3] >= s.P.min(0) - REACH) & (A[:, :3] <= s.P.max(0) + REACH)).all(1))[0]
            inside = s.depth(A[q, :3])[0] <= 1
            A = np.delete(A, q[inside], 0)
        if ab is None or ab[1] - ab[0] < 8:
            continue
        P = s.P[ab[0]:ab[1] + 1]
        r = np.asarray(edt[tuple(np.clip(np.round(P).astype(int), 0, np.array(edt.shape) - 1).T)], float)
        if np.median(r) <= WIDE:
            continue
        area, half = (ndi.median_filter(np.nan_to_num(x), 61, mode='nearest') for x in sections(edt, P, 60, 4.))
        new.append(np.c_[P, np.maximum(area, r), half, np.full(len(P), n)])
        n += 1
    return np.vstack([A] + new)
