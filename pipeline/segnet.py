"""Segment graph (the old net_lab.pkl): one entry per vessel segment between junctions or openings, volume frame.

S[q]: curve, a, b (node numbers), P (points, volume um), s (arc length), r (radius per point), L, D (length-weighted
mean diameter), Dh (hydraulic diameter), lab ('A', 'V' or ''). X: node positions, at: node -> segments,
open: node -> opening number (from 0), cls: 'A' | 'V' | '-' per segment.
Ported from v2/example/graph_from_geom.py.
"""
from __future__ import annotations

import numpy as np
from collections import Counter

from .common import load, save


class SegNet:
    def __init__(self, S, X, at, open_, cls):
        self.S, self.X, self.at, self.open, self.cls = S, X, at, open_, cls

    @classmethod
    def from_geo(cls, g):
        """Geo (after the first geometry) -> segment graph. Openings are numbered face by face (column low/high,
        row low/high, slice low/high), then by position, as in BG1-2 and InVivo1."""
        X = g.X
        R = g.R
        deg = Counter()
        for c in g.C:
            for a, b in zip(c[:-1], c[1:]):
                deg[int(a)] += 1
                deg[int(b)] += 1
        key = {i for i in deg if deg[i] != 2}
        S = []
        for k, c in enumerate(g.C):
            cut = [0] + [q for q in range(1, len(c) - 1) if int(c[q]) in key] + [len(c) - 1]
            for a, b in zip(cut[:-1], cut[1:]):
                I = np.array(c[a:b + 1])
                P = X[I]
                m = np.linalg.norm(np.diff(P, axis=0), axis=1)
                s = np.r_[0, np.cumsum(m)]
                r = R[I]
                w = (r[1:] + r[:-1]) / 2
                S.append(dict(curve=k, a=int(I[0]), b=int(I[-1]), P=P, s=s, r=r, L=s[-1], D=2 * (w * m).sum() / m.sum(),
                              Dh=2 * (m.sum() / (m / w ** 4).sum()) ** .25, lab=''))
        N = sorted({s[e] for s in S for e in 'ab'})
        num = {v: i for i, v in enumerate(N)}
        at = {}
        for q, s in enumerate(S):
            for e in 'ab':
                s[e] = num[s[e]]
                at.setdefault(s[e], []).append(q)
        ends = []
        for x in g.exits:
            c = g.C[x['curve']]
            i = int(c[0] if x['end'] == 0 else c[-1])
            img = X[i][::-1]   # (col, row, slice) order for the numbering
            ends.append((2 - x['axis'], x['sign'], *img.round(3), num[i]))
        openings = {e[-1]: k for k, e in enumerate(sorted(ends))}
        free = [n for n in at if len(at[n]) == 1]
        if set(free) != set(openings):
            raise ValueError('%d free ends, %d exits: every free end must leave through a face' % (len(free), len(openings)))
        return cls(S, X[N], at, openings, np.array(['-'] * len(S)))

    def summary(self):
        return '%d segments, %d nodes, %d openings, %.2f mm, diameter 5/50/95%% %s' % (
            len(self.S), len(self.X), len(self.open), sum(s['L'] for s in self.S) / 1e3,
            np.percentile([s['D'] for s in self.S], [5, 50, 95]).round(1).tolist())

    def save(self, path):
        S = self.S
        save(path, dict(curve=np.array([s['curve'] for s in S]), a=np.array([s['a'] for s in S]), b=np.array([s['b'] for s in S]),
                        P=[s['P'] for s in S], s=[s['s'] for s in S], r=[s['r'] for s in S], L=np.array([s['L'] for s in S]),
                        D=np.array([s['D'] for s in S]), Dh=np.array([s['Dh'] for s in S]), lab=[s['lab'] for s in S],
                        X=self.X, open_node=np.array(sorted(self.open), np.int64),
                        open_num=np.array([self.open[n] for n in sorted(self.open)], np.int64), cls=[str(c) for c in self.cls]))

    @classmethod
    def load(cls, path):
        d = load(path)
        S = [dict(curve=int(d['curve'][q]), a=int(d['a'][q]), b=int(d['b'][q]), P=d['P'][q], s=d['s'][q], r=d['r'][q],
                  L=float(d['L'][q]), D=float(d['D'][q]), Dh=float(d['Dh'][q]), lab=d['lab'][q]) for q in range(len(d['a']))]
        at = {}
        for q, s in enumerate(S):
            for e in 'ab':
                at.setdefault(s[e], []).append(q)
        op = {int(n): int(k) for n, k in zip(d['open_node'], d['open_num'])}
        return cls(S, d['X'], at, op, np.array(d['cls'], dtype='<U1'))
