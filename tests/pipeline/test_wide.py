import unittest

import numpy as np
from scipy import ndimage as ndi

from pipeline import netgraph as ng
from pipeline import wide


def line(p, q):
    n = int(np.abs(np.subtract(q, p)).max()) + 1
    return np.linspace(p, q, n)


class WideTest(unittest.TestCase):
    def setUp(self):
        """a flat vein (16 x 48 um) along x, with a capillary leaving it along y"""
        self.shape = (70, 80, 160)
        ng.configure(self.shape)
        z, y, x = np.mgrid[:70, :80, :160]
        vein = ((z - 35) / 24) ** 2 + ((y - 20) / 8) ** 2 <= 1
        cap = (z - 35) ** 2 + (x - 80) ** 2 <= 5
        self.edt = ndi.distance_transform_edt(np.pad(vein | (cap & (y >= 20)), 1, mode='edge'))[1:-1, 1:-1, 1:-1].astype(np.float32)

    def test_a_ladder_in_a_flat_vein_becomes_one_line_in_its_middle(self):
        N = {0: (25, 20, 0), 1: (25, 20, 80), 2: (25, 20, 159), 3: (47, 21, 0), 4: (47, 21, 80), 5: (47, 21, 159), 6: (35, 79, 80)}
        E = [(a, b, line(N[a], N[b])) for a, b in ((0, 1), (1, 2), (3, 4), (4, 5), (1, 4))]
        E.append((4, 6, np.vstack([line(N[4], (35, 26, 80)), line((35, 27, 80), N[6])])))
        G = ng.simplify(wide.retrace(ng.Net(N, E), self.edt, lambda *a: None), self.edt, lambda *a: None)
        self.assertEqual(sorted(G.deg(n) for n in G.N), [1, 1, 1, 3])     # two ends, the capillary's end, one junction
        P = np.vstack([P for *_, P in G.E.values()])
        vein = P[P[:, 1] < 26]
        off = np.abs(vein[:, 0] - 35)                                     # from the middle of the 48 um wide side
        inner = (vein[:, 2] > 8) & (vein[:, 2] < 151)
        self.assertLess(off[inner].max(), 5)
        self.assertLess(off.max(), 10)                                    # the very tips may sit a little aside
        self.assertLess(np.ptp(vein[:, 2]), 160)
        self.assertGreater(np.ptp(vein[:, 2]), 145)                       # over the whole length
        self.assertGreater(P[:, 1].max(), 75)                             # the capillary still runs to the edge

    def test_a_graph_without_wide_vessels_is_not_changed(self):
        edt = np.minimum(self.edt, 3)
        G = ng.Net({0: (35, 20, 0), 1: (35, 20, 159)}, [(0, 1, line((35, 20, 0), (35, 20, 159)))])
        self.assertIs(wide.retrace(G, edt, lambda *a: None), G)


if __name__ == '__main__':
    unittest.main()
