import unittest

import numpy as np
from scipy import ndimage as ndi

from pipeline import bridge as br
from pipeline import netgraph as ng


def quiet(*a):
    pass


def tube(shape, axis, at, r=2.2):
    g = np.mgrid[tuple(slice(n) for n in shape)]
    o = [k for k in range(3) if k != axis]
    return (g[o[0]] - at[0]) ** 2 + (g[o[1]] - at[1]) ** 2 <= r * r


class BridgeTest(unittest.TestCase):
    shape = (50, 60, 120)

    def scene(self, gap_level):
        """one vessel along x with a gap at x 55..64 of the given brightness; background 0, noise 1"""
        ng.configure(self.shape)
        body = tube(self.shape, 2, (25, 30))
        gap = body.copy()
        gap[:, :, :55] = gap[:, :, 65:] = False
        b = np.where(body, 60., 0.)
        b[gap] = gap_level
        image = ndi.gaussian_filter(b, .8) + np.random.default_rng(0).normal(0, 1, self.shape) + 10
        mask = body & ~gap
        edt = ndi.distance_transform_edt(np.pad(mask, 1, mode='edge'))[1:-1, 1:-1, 1:-1]
        line = lambda a, c: np.c_[np.full(c - a, 25.), np.full(c - a, 30.), np.arange(a, c)]
        N = {0: [25, 30, 0], 1: [25, 30, 54], 2: [25, 30, 65], 3: [25, 30, 119]}
        return ng.Net(N, [(0, 1, line(0, 55)), (2, 3, line(65, 120))]), edt, image, mask

    def test_a_dim_gap_is_joined_and_a_dark_one_is_not(self):
        for level, edges in ((12., 1), (0., 2)):
            G, edt, image, mask = self.scene(level)
            joins = br.bridge(G, edt, image, mask, quiet)
            self.assertEqual((len(joins), len(G.E)), (2 - edges, edges))
        G, edt, image, mask = self.scene(12.)
        P = br.bridge(G, edt, image, mask, quiet)[0][0]
        self.assertLess(np.abs(P[:, :2] - [25, 30]).max(), 1.6)

    def test_a_stub_is_not_tied_back_into_its_own_vessel(self):
        ng.configure(self.shape)
        body = tube(self.shape, 2, (25, 30), 5)
        image = np.where(body, 60., 0.) + np.random.default_rng(0).normal(0, 1, self.shape)
        edt = ndi.distance_transform_edt(np.pad(body, 1, mode='edge'))[1:-1, 1:-1, 1:-1]
        line = lambda y, a, c: np.c_[np.full(c - a, 25.), np.full(c - a, float(y)), np.arange(a, c)]
        N = {0: [25, 30, 0], 1: [25, 30, 40], 2: [25, 30, 119], 3: [25, 33, 52]}
        G = ng.Net(N, [(0, 1, line(30, 0, 41)), (1, 2, line(30, 40, 120)), (1, 3, np.vstack([[25, 30, 40], line(33, 43, 53)]))])
        self.assertEqual(br.bridge(G, edt, image, body, quiet), [])
        self.assertEqual(len(G.E), 3)


if __name__ == '__main__':
    unittest.main()
