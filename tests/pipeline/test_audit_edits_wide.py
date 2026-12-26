"""The audit's own edits never part a place where wide vessels meet; a human's edit does what it says."""
import unittest

import numpy as np
from scipy import ndimage as ndi

from pipeline import edits as ed
from pipeline import netgraph as ng


class WideJunction(unittest.TestCase):
    def cross(self, r):
        """four vessels of radius r that meet at (30, 60, 60)"""
        z, y, x = np.mgrid[:60, :120, :120]
        M = ((z - 30) ** 2 + (y - 60) ** 2 <= r * r) | ((z - 30) ** 2 + (x - 60) ** 2 <= r * r)
        ng.configure(M.shape)
        N = {0: (30, 60, 60), 1: (30, 60, 0), 2: (30, 60, 119), 3: (30, 0, 60), 4: (30, 119, 60)}
        G = ng.Net(N, [(0, k, np.linspace(N[0], N[k], 60)) for k in (1, 2, 3, 4)])
        return G, ndi.distance_transform_edt(np.pad(M, 1, mode='edge'))[1:-1, 1:-1, 1:-1], M.astype(np.float32)

    def test_only_the_audit_leaves_wide_vessels_together(self):
        for r, src, parted in ((6, '20_audit_r1.json', 0), (2.5, '20_audit_r1.json', 1), (6, '31_review_r1.json', 1)):
            G, edt, image = self.cross(r)
            G, n, failed = ed.apply(G, [(src, dict(op='dissolve', at=[30, 60, 60], r=6., lmax=11.))], edt, image, lambda *a: None)
            self.assertEqual((n, len(failed)), (parted, 1 - parted), (r, src))
            self.assertEqual(max(G.deg(k) for k in G.N), 2 if parted else 4)

    def test_the_two_halves_of_a_wide_vessel_stay_together(self):
        """a wide vessel that turns a corner where two capillaries leave in line with its halves"""
        z, y, x = np.mgrid[:60, :120, :120]
        wide = ((z - 30) ** 2 + (y - 60) ** 2 <= 17) & (x <= 64) | ((z - 30) ** 2 + (x - 60) ** 2 <= 17) & (y <= 64)
        thin = ((z - 30) ** 2 + (y - 60) ** 2 <= 7) | ((z - 30) ** 2 + (x - 60) ** 2 <= 7)
        G, _, _ = self.cross(3)
        edt = ndi.distance_transform_edt(np.pad(wide | thin, 1, mode='edge'))[1:-1, 1:-1, 1:-1]
        E = dict(op='dissolve', at=[30, 60, 60], r=6., lmax=11.)
        G, n, _ = ed.apply(G, [('20_audit_r1.json', E)], edt, wide.astype(np.float32), lambda *a: None)
        together = [k for k in G.N if {1, 3} <= {b for e in G.adj[k] for b in G.E[e][:2]}]
        self.assertEqual(len(together), 1)

    def bridge(self, r_far):
        """a vein of radius 6 along x at y = 40 and a vessel of radius r_far along x at y = 52, joined by a bridge at x = 60"""
        z, y, x = np.mgrid[:40, :100, :120]
        M = ((z - 20) ** 2 + (y - 40) ** 2 <= 36) | ((z - 20) ** 2 + (y - 52) ** 2 <= r_far * r_far) | ((z - 20) ** 2 + (x - 60) ** 2 <= 36) & (y >= 40) & (y <= 52)
        ng.configure(M.shape)
        N = {0: (20, 40, 60), 1: (20, 52, 60), 2: (20, 40, 0), 3: (20, 40, 119), 4: (20, 52, 0), 5: (20, 52, 119)}
        E = [(0, 1, np.linspace(N[0], N[1], 13))] + [(a, b, np.linspace(N[a], N[b], 60)) for a, b in ((0, 2), (0, 3), (1, 4), (1, 5))]
        edt = ndi.distance_transform_edt(np.pad(M, 1, mode='edge'))[1:-1, 1:-1, 1:-1]
        return ng.Net(N, E), edt, M.astype(np.float32)

    def test_a_bridge_to_a_capillary_under_a_wide_vein_is_cut_but_one_between_wide_vessels_is_not(self):
        for r_far, cut in ((2.5, 1), (6, 0)):
            G, edt, image = self.bridge(r_far)
            E = dict(op='cut', ends=[[20, 40, 60], [20, 52, 60]])
            G, n, failed = ed.apply(G, [('20_audit_r1.json', E)], edt, image, lambda *a: None)
            self.assertEqual((n, len(failed)), (cut, 1 - cut), r_far)


if __name__ == '__main__':
    unittest.main()
