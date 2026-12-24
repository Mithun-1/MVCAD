"""Doubled lumens: two centerlines side by side in one vessel of the mask (pipeline/lumens.py, step 10)."""
import unittest

import numpy as np

import _paths  # noqa: F401
from pipeline import common as cm
from pipeline import lumens as lu

A = [[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 80]]       # x = col, y = slice, z = 80 - row (1 um slices)
DOMAIN = {'min': [0, 0, 0], 'max': [80, 40, 80]}


def tube_mask(shape, centres, r):
    """vessels along the column axis (model x) at (depth, row) centres"""
    d, rw = np.mgrid[:shape[0], :shape[1]]
    m = np.zeros(shape, bool)
    for c in centres:
        disc = (d - c[0]) ** 2 + (rw - c[1]) ** 2 <= r * r
        m[disc, 5:75] = True
    return m


def model(f, lines, D):
    """M with one curve per line: lines of (depth, row) in the volume frame along the column axis"""
    P, off, runs = [], [0], []
    for q, (dep, row) in enumerate(lines):
        V = np.c_[np.full(61, dep), np.full(61, row), np.arange(10, 71)].astype(float)
        P.append(f.to_model(V))
        off.append(off[-1] + 61)
        runs.append([q, 0, 60, q])
    return {'P': np.concatenate(P), 'off': np.array(off), 'runs': np.array(runs), 'D': np.array(D, float)}


class DoubledLumenTest(unittest.TestCase):
    def setUp(self):
        self.f = cm.Frame(A, domain=DOMAIN)

    def test_two_copies_in_one_lumen(self):
        mask = tube_mask((40, 80, 80), [(20, 40)], 6)
        M = model(self.f, [(20, 37), (20, 43)], [5, 5])      # 3 um either side of the middle of a 12 um vessel
        out = lu.doubled_lumens(M, mask, self.f)
        self.assertEqual([x['segs'] for x in out], [[0, 1]])
        self.assertGreater(out[0]['lumen_um'], 10)

    def test_one_centred_line(self):
        mask = tube_mask((40, 80, 80), [(20, 40)], 6)
        M = model(self.f, [(20, 40)], [12])
        self.assertEqual(lu.doubled_lumens(M, mask, self.f), [])

    def test_two_vessels_side_by_side(self):
        # two real vessels 4 um apart wall to wall, each centred in its own lumen
        mask = tube_mask((40, 80, 80), [(20, 33), (20, 47)], 5)
        M = model(self.f, [(20, 33), (20, 47)], [10, 10])
        self.assertEqual(lu.doubled_lumens(M, mask, self.f), [])

    def test_small_loop_with_one_side_off(self):
        mask = tube_mask((40, 80, 80), [(20, 40)], 6)
        M = model(self.f, [(20, 37)], [5])
        loops = [{'segs': [0, 7], 'hole_um': 1.2}]
        out = lu.doubled_lumens(M, mask, self.f, loops)
        self.assertEqual([x['segs'] for x in out], [[0, 7]])
        self.assertIn('small loop', out[0]['why'])


    def test_unclear_where_a_neighbour_fills_the_cut(self):
        # two lines on one side of a 12 um vessel: no pair "on either side of the middle". Where a wide neighbour fills
        # most cuts (no clear lumen), they are listed as unclear rather than left out
        mask = tube_mask((40, 80, 80), [(20, 40)], 6)
        M = model(self.f, [(20, 37), (20, 34.5)], [4, 4])
        self.assertEqual(lu.doubled_lumens(M, mask, self.f), [])
        mask[:, 45:, 5:56] = True
        out = lu.doubled_lumens(M, mask, self.f)
        self.assertEqual([x['segs'] for x in out], [[0, 1]])
        self.assertTrue(out[0]['unclear'])
        self.assertIn('unclear', out[0]['why'])
        self.assertEqual(lu.doubled_lumens(model(self.f, [(20, 40)], [12]), mask, self.f), [])   # one centred line

if __name__ == '__main__':
    unittest.main()
