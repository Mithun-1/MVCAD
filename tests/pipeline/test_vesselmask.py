"""--detect local: dim capillaries next to vessels ten times brighter."""
import sys
import unittest
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline import bigvol as bv  # noqa: E402
from pipeline import vesselmask as vm  # noqa: E402

N = (70, 120, 120)
Z, Y, X = np.mgrid[:N[0], :N[1], :N[2]].astype(np.float32)


def tube(a, b, r):
    a, b = np.array(a, float), np.array(b, float)
    u = b - a
    n = np.linalg.norm(u)
    u /= n
    t = np.clip((Z - a[0]) * u[0] + (Y - a[1]) * u[1] + (X - a[2]) * u[2], 0, n)
    return (Z - a[0] - t * u[0]) ** 2 + (Y - a[1] - t * u[1]) ** 2 + (X - a[2] - t * u[2]) ** 2 <= r * r


class LocalMask(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.big = tube((35, -20, 30), (35, 140, 30), 11)
        cls.axis = {'branch': ((35, 40, 30), (35, 50, 119), 2175), 'dim branch': ((35, 80, 30), (50, 100, 110), 1300)}
        raw = np.full(N, 600, np.float32)
        truth = cls.big.copy()
        for a, b, peak in cls.axis.values():
            t = tube(a, b, 2)
            truth |= t
            raw = np.maximum(raw, 600 + t * peak * 2.2)
        raw = np.maximum(raw, 600 + cls.big * 21000)
        raw = ndi.gaussian_filter(raw, (2.2, 1, 1))
        raw += ndi.gaussian_filter(np.random.default_rng(0).normal(size=N), 1.2).astype(np.float32) * 900
        b = ndi.gaussian_filter(raw, 1.0)
        for k in range(N[0]):
            b[k] -= ndi.gaussian_filter(ndi.grey_opening(b[k], size=(41, 41)), 5)
        cls.b, cls.truth = np.maximum(b, 0), truth
        cls.mask = vm.vessel_mask(cls.b, np.ones(N, bool))

    def test_capillaries_are_found_and_reach_the_big_vessel(self):
        lab, _ = ndi.label(self.mask)
        for name, (a, b, _) in self.axis.items():
            P = np.linspace(a, b, 200).round().astype(int)
            P = P[~self.big[tuple(P.T)] & (P[:, 2] < N[2] - 3)]
            self.assertGreater((lab[tuple(P.T)] == lab[35, 60, 30]).mean(), .97, name)

    def test_nothing_swells(self):
        far = ndi.distance_transform_edt(~self.truth) > 3
        self.assertLess((self.mask & far).sum(), 20)
        self.assertLess(abs(int(self.mask[35, 65, 10:50].sum()) - 22), 4)

    def test_glow_rule_spares_a_capillary_beside_a_brighter_one(self):
        """two capillaries 7 um apart, one four times brighter: neither is glow"""
        a, b = ((35, 30, 5), (35, 30, 115)), ((35, 37, 5), (35, 37, 115))
        x = 8000. * tube(*a, 2) + 2000. * tube(*b, 2)
        x = np.maximum(ndi.gaussian_filter(x.astype(np.float32), (2.2, 1.4, 1.4)), 0)
        m = vm.candidates(x, np.zeros(N[0]), np.full(N[0], 40.))[0]
        self.assertTrue(m[35, 30, 10:110].all())
        self.assertTrue(m[35, 37, 10:110].all())

    def test_slabs_give_the_same_candidates(self):
        med, noise = np.full(N[0], 186.), np.full(N[0], 85.)
        one = vm.candidates(self.b, med, noise)[0]
        for a, b, lo, hi in bv.slabs(N[0], 20, vm.MARGIN):
            part = vm.candidates(self.b[lo:hi], med[lo:hi], noise[lo:hi], 2)[0]
            self.assertTrue((part[a - lo:b - lo] == one[a:b]).all())


if __name__ == '__main__':
    unittest.main()
