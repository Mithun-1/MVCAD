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

    def test_a_vein_100_um_wide_gets_one_line_and_its_branch_goes_straight_to_it(self):
        z, y, x = np.mgrid[:150, :50, :260]
        vein = ((z - 60) / 50) ** 4 + ((y - 25) / 9) ** 2 <= 1
        branch = ((x - 130) / 14) ** 2 + ((y - 25) / 7) ** 2 <= 1
        ng.configure(vein.shape)
        edt = ndi.distance_transform_edt(np.pad(vein | (branch & (z > 60)), 1, mode='edge'))[1:-1, 1:-1, 1:-1].astype(np.float32)
        N = {k: (z, 25, x) for k, (z, x) in enumerate(((30, 0), (30, 259), (85, 0), (85, 259)))}
        G = wide.retrace(ng.Net(N, [(0, 1, line(N[0], N[1])), (2, 3, line(N[2], N[3]))]), edt, lambda *a: None)
        self.assertEqual(sorted(G.deg(n) for n in G.N), [1, 1, 1, 3])
        hub = next(G.N[n] for n in G.N if G.deg(n) == 3)
        self.assertLess(np.linalg.norm(np.asarray(hub) - (60, 25, 130)), 15)
        for *_, P in G.E.values():
            if P[:, 0].max() < 130:                                       # the vein: in the middle of its wide side
                self.assertLess(np.abs(P[:, 0] - 60).max(), 20)

    def slipped(self, dim=1.):
        """a 24 um vein along depth, whose second half lies 22 um to the side; (graph with its lines, wall distance, image)"""
        z, y, x = np.mgrid[:140, :60, :120]
        a = (z < 70) & ((y - 30) ** 2 + (x - 45) ** 2 <= 100)
        b = (z >= 71) & ((y - 30) ** 2 + (x - 69) ** 2 <= 100)
        ng.configure(a.shape)
        edt = ndi.distance_transform_edt(np.pad(a | b, 1, mode='edge'))[1:-1, 1:-1, 1:-1].astype(np.float32)
        N = {0: (0, 30, 45), 1: (69, 30, 45), 2: (72, 30, 69), 3: (139, 30, 69)}
        G = wide.retrace(ng.Net(N, [(0, 1, line(N[0], N[1])), (2, 3, line(N[2], N[3]))]), edt, lambda *a: None)
        return G, edt, a + dim * b

    def test_a_vein_that_goes_on_beside_its_end_in_the_next_section_is_one_vein(self):
        G, edt, image = self.slipped()
        before = [len(G.E), sorted(G.deg(n) for n in G.N)]
        self.assertEqual(before, [2, [1, 1, 1, 1]])
        self.assertEqual(wide.join_ends(G, edt, image, lambda *a: None), 1)
        self.assertEqual([len(G.E), sorted(G.deg(n) for n in G.N)], [1, [1, 1]])
        P = next(iter(G.E.values()))[2]
        self.assertGreater(np.ptp(P[:, 0]), 130)

    def test_the_glow_of_a_vein_in_the_next_section_is_not_joined_to_it(self):
        G, edt, image = self.slipped(.15)
        self.assertEqual(wide.join_ends(G, edt, image, lambda *a: None), 0)

    def test_the_glow_of_a_vein_in_the_next_section_gets_no_line(self):
        """the glow lies straight behind the vein in depth, as wide as the vein and a tenth as bright"""
        z, y, x = np.mgrid[:80, :60, :120]
        vein, glow = [((z - c) / 9) ** 2 + ((y - 30) / 9) ** 2 <= 1 for c in (25, 55)]
        ng.configure(vein.shape)
        edt = ndi.distance_transform_edt(np.pad(vein | glow, 1, mode='edge'))[1:-1, 1:-1, 1:-1].astype(np.float32)
        N = {0: (25, 30, 0), 1: (25, 30, 119), 2: (55, 30, 0), 3: (55, 30, 119)}
        for dim, left in ((.1, 1), (.6, 2)):
            G = wide.retrace(ng.Net(N, [(0, 1, line(N[0], N[1])), (2, 3, line(N[2], N[3]))]), edt, lambda *a: None)
            wide.drop_glow(G, (vein + dim * glow).astype(np.float32), lambda *a: None)
            self.assertEqual(len(G.E), left)
        self.assertGreater(len(G.axis), 200)

    def test_a_corner_of_the_lumen_behind_a_slit_gets_no_line(self):
        """beside the end of the line such a line would bend it back, and the vein would be taken for a dead end"""
        z, y, x = np.mgrid[:60, :60, :160]
        vein = ((z - 30) / 20) ** 2 + ((y - 30) / 9) ** 2 <= 1
        vein &= ~((np.abs(z - 38) < 1) & (x < 14))
        ng.configure(vein.shape)
        edt = ndi.distance_transform_edt(np.pad(vein, 1, mode='edge'))[1:-1, 1:-1, 1:-1].astype(np.float32)
        G = wide.retrace(ng.Net({0: (30, 30, 0), 1: (30, 30, 159)}, [(0, 1, line((30, 30, 0), (30, 30, 159)))]), edt, lambda *a: None)
        self.assertEqual(sorted(G.deg(n) for n in G.N), [1, 1])

    def test_a_graph_without_wide_vessels_is_not_changed(self):
        edt = np.minimum(self.edt, 3)
        G = ng.Net({0: (35, 20, 0), 1: (35, 20, 159)}, [(0, 1, line((35, 20, 0), (35, 20, 159)))])
        self.assertIs(wide.retrace(G, edt, lambda *a: None), G)


if __name__ == '__main__':
    unittest.main()
