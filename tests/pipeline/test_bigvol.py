"""The slab-by-slab code for big volumes (pipeline/bigvol.py) gives the same results as the whole-volume code.

Run from the kit root:  python -m pytest tests/pipeline/test_bigvol.py
"""
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

import _paths  # noqa: F401
from pipeline import bigvol as bv
from pipeline import netgraph as ng
from tools import mvcad_case as mc


def blobs(shape=(90, 80, 70), seed=3, level=0.02):
    rng = np.random.default_rng(seed)
    return ndi.gaussian_filter(rng.normal(size=shape), 3) > level


class BigVolTest(unittest.TestCase):
    def test_fill_holes_and_drop_small(self):
        m = blobs()
        self.assertTrue(np.array_equal(bv.fill_holes(m), ndi.binary_fill_holes(m)))
        lab, n = ndi.label(m)
        k = np.bincount(lab.ravel()) >= 50
        k[0] = False
        self.assertTrue(np.array_equal(bv.drop_small(m, 50), k[lab]))

    def test_edt_slabs(self):
        m = blobs()
        whole = ndi.distance_transform_edt(np.pad(m, 1, mode='edge'))[1:-1, 1:-1, 1:-1]
        slab = bv.edt_slabs(m, core=20, margin=12)
        self.assertLess(float(np.abs(whole - slab).max()), 1e-4)

    def test_skel_graph_points(self):
        from skimage.morphology import skeletonize
        sk = skeletonize(blobs((70, 70, 70), seed=5)).astype(bool)
        n1, e1 = ng.skel_graph(sk)
        P = np.argwhere(sk)
        np.random.default_rng(0).shuffle(P)
        n2, e2 = bv.skel_graph_points(P, sk.shape)

        def sig(nodes, edges):
            out = []
            for a, b, p in edges:
                A, B = tuple(np.round(nodes[a], 3)), tuple(np.round(nodes[b], 3))
                out.append((min(A, B), max(A, B), round(float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()), 3), len(p)))
            return sorted(out)
        self.assertEqual(len(n1), len(n2))
        self.assertEqual(sig(n1, e1), sig(n2, e2))

    def test_thin_slabs_matches_one_slab(self):
        soft = blobs((60, 50, 50), seed=7).astype(np.float16)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'soft.npy'
            np.save(p, soft)
            one, _ = bv.thin_slabs(p, soft.shape, workers=1, core=60, margin=0, log=lambda *a: None)
            many, _ = bv.thin_slabs(p, soft.shape, workers=1, core=20, margin=20, log=lambda *a: None)
            blocks, _ = bv.thin_slabs(p, soft.shape, workers=1, core=20, margin=20, core1=8, log=lambda *a: None)
        a = {tuple(x) for x in one.tolist()}
        b = {tuple(x) for x in many.tolist()}
        c = {tuple(x) for x in blocks.tolist()}
        self.assertGreater(len(a), 100)
        self.assertGreater(len(a & b) / len(a | b), 0.97)   # slab cuts may move a few voxels at the margins
        self.assertGreater(len(a & c) / len(a | c), 0.97)

    def test_trace_lost_restores_a_thin_vessel_only(self):
        z, y, x = np.mgrid[:60, :60, :90]
        flat = ((z - 30) / 8) ** 2 + ((y - 20) / 16) ** 2 <= 1          # a wide, flat vessel along x
        thin = (z - 30) ** 2 + (x - 45) ** 2 <= 5                       # a capillary leaving it along y
        m = flat | (thin & (y >= 20))
        edt = bv.edt_slabs(m)
        off = np.array([[60, 24, k] for k in range(180)], np.int32)  # skeleton of the flat vessel, off centre
        sk, left = bv.trace_lost(off, m, edt, log=lambda *a: None)
        self.assertEqual(left, [])
        new = {tuple(v) for v in sk.tolist()} - {tuple(v) for v in off.tolist()}
        P = np.array(sorted(new)).reshape(-1, 3) / 2
        self.assertGreater(P[:, 1].max(), 56)                           # reaches the end of the capillary
        out = P[P[:, 1] > 37]
        self.assertLess(np.abs(out[:, [0, 2]] - [30, 45]).max(), 1.6)   # along its middle
        nodes, edges = bv.skel_graph_points(sk, tuple(2 * n for n in m.shape))
        self.assertEqual(len(edges), 3)                                 # one branch, joined, no spurs in the flat vessel
        flat_only = bv.trace_lost(off, flat, bv.edt_slabs(flat), log=lambda *a: None)[0]
        self.assertEqual(len(flat_only), len(off))

    def test_tiles_cover_the_surface(self):
        m = blobs((60, 60, 60), seed=9)
        with tempfile.TemporaryDirectory() as d:
            mc.init_case(Path(d) / 'c', name='t')
            M = np.array([[0, 0, 1, 0.5], [1, 0, 0, 0.5], [0, -1, 0, 59.5]], float)
            f = mc.write_mask_tiles(Path(d) / 'c', m, M, tile=20, log=lambda *a: None)
            meta = mc.read_json(f)
            self.assertEqual(len(meta['tiles']), 27)
            self.assertTrue((Path(d) / 'c' / 'reference' / 'mask_tiles' / meta['tiles'][0]['file']).exists())
            self.assertGreater(meta['triangles'], 0)


if __name__ == '__main__':
    unittest.main()
