"""Shared I/O for the vessel network (mouse 745). Coordinates: (z=depth, y, x) in um = voxel index (1 um voxels)."""
import pickle
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

WORK = Path(r"D:\Mithun_Files\Hernandez_Fig1_pointcloud\work")
NET = Path(r"D:\Mithun_Files\Hernandez_Fig1_network")
CLEAN = Path(r"D:\Mithun_Files\Hernandez_Fig1_network\cleanup")
SHAPE = (362, 560, 560)


def load_from_export(net=NET):
    """graph from network_segments.csv / network_nodes.csv / network_centerlines.vtk (line k <-> segment row k)"""
    seg = pd.read_csv(net / "network_segments.csv", keep_default_na=False, na_values=[""])
    nod = pd.read_csv(net / "network_nodes.csv")
    txt = (net / "network_centerlines.vtk").read_text().split("\n")
    i = next(k for k, l in enumerate(txt) if l.startswith("POINTS"))
    n = int(txt[i].split()[1])
    xyz = np.array([l.split() for l in txt[i + 1:i + 1 + n]], float)
    j = next(k for k, l in enumerate(txt) if l.startswith("LINES"))
    m = int(txt[j].split()[1])
    lines = [list(map(int, l.split()))[1:] for l in txt[j + 1:j + 1 + m]]
    nodes = {int(r.node_id): np.array([r.depth_um, r.y_um, r.x_um]) for r in nod.itertuples()}
    edges = {}
    for r, L in zip(seg.itertuples(), lines):
        P = np.c_[-xyz[L, 2], xyz[L, 1], xyz[L, 0]]
        edges[int(r.seg_id)] = dict(P=P, a=int(r.node_a), b=int(r.node_b), diam=float(r.diameter_um),
                                    bridge=str(r.bridge_type or ""))
    return Graph(nodes, edges)


class Graph:
    def __init__(self, nodes, edges):
        self.nodes, self.edges = nodes, edges
        self.adj = defaultdict(set)
        for e, d in edges.items():
            self.adj[d["a"]].add(e); self.adj[d["b"]].add(e)

    def degree(self, n):
        return len(self.adj.get(n, ()))

    def other(self, e, n):
        d = self.edges[e]
        return d["b"] if d["a"] == n else d["a"]

    def path_from(self, e, n):
        """edge points oriented to start at node n"""
        d = self.edges[e]
        return d["P"] if d["a"] == n else d["P"][::-1]

    def save(self, path):
        with open(path, "wb") as f:
            pickle.dump((self.nodes, self.edges), f)

    @staticmethod
    def load(path):
        with open(path, "rb") as f:
            n, e = pickle.load(f)
        return Graph(n, e)


def on_face(p, tol=12, shape=SHAPE, top_tol=6):
    """within tol um of the x/y side faces or the bottom of the imaged volume, or within top_tol um of the top face
    (the first imaged plane cuts through the surface vessel layer, so vessels leave there too)"""
    z, y, x = p
    nz, ny, nx = shape
    return x < tol or y < tol or x > nx - 1 - tol or y > ny - 1 - tol or z > nz - 1 - tol or z < top_tol


def plen(P):
    return float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum()) if len(P) > 1 else 0.0
