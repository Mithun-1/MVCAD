import copy
import unittest

import numpy as np
from scipy import ndimage as ndi

from pipeline import netgraph as ng


class ContractTest(unittest.TestCase):
    def test_contract_keeps_the_index_a_full_reindex_gives(self):
        rng = np.random.default_rng(3)
        N = {k: rng.uniform(0, 50, 3) for k in range(40)}
        pairs = rng.integers(0, 40, (90, 2)).tolist() + [[3, 3], [4, 5], [5, 4], [4, 5]]    # with a loop and doubles
        G = ng.Net(N, [(a, b, np.linspace(N[a], N[b], 5)) for a, b in pairs])
        for e in rng.permutation(len(pairs)).tolist():
            if e not in G.E:
                continue
            G.contract(e)
            H = copy.deepcopy(G)
            H.reindex()
            self.assertEqual({n: v for n, v in G.adj.items() if v}, dict(H.adj))
            self.assertEqual(list(G.N), list(H.N))
        self.assertEqual(len(G.E), 0)


class Border(unittest.TestCase):
    """which free ends near the image border are openings"""

    def net(self, vessels, N, E):
        z, y, x = np.mgrid[:60, :60, :120]
        M = np.zeros(z.shape, bool)
        for f in vessels:
            M |= f(z, y, x)
        ng.configure(M.shape)
        line = lambda p, q: np.linspace(p, q, int(np.abs(np.subtract(q, p)).max()) + 1)
        edt = ndi.distance_transform_edt(np.pad(M, 1, mode='edge'))[1:-1, 1:-1, 1:-1].astype(np.float32)
        return ng.Net(N, [(a, b, np.vstack([line(N[p], N[q]) for p, q in zip(way, way[1:])]) if way else line(N[a], N[b])) for a, b, way in E]), edt

    def test_a_bump_beside_the_border_is_no_opening_but_a_branch_to_it_is(self):
        main = lambda z, y, x: (z - 30) ** 2 + (y - 14) ** 2 <= 9
        side = lambda z, y, x: ((z - 30) ** 2 + (x - 80) ** 2 <= 9) & (y < 14)
        N = {0: (30, 14, 0), 1: (30, 14, 40), 2: (30, 14, 80), 3: (30, 14, 119), 4: (30, 8, 40), 5: (30, 0, 80)}
        G, edt = self.net([main, side], N, [(0, 1, 0), (1, 2, 0), (2, 3, 0), (1, 4, 0), (2, 5, 0)])
        G, ex, _ = ng.prune(G, edt, lambda *a: None)
        self.assertEqual(sorted(ex.values()), ['x0', 'x1', 'y0'])

    def test_a_wide_vessel_that_touches_the_border_ends_there(self):
        """its line goes on for a bit in the glow behind the border, back into the volume"""
        vein = lambda z, y, x: (y - 30) ** 2 + (z - 30 + .5 * x) ** 2 <= 40
        N = {0: (30, 30, 0), 1: (0, 30, 60), 2: (12, 30, 75)}
        G, edt = self.net([vein], N, [(0, 2, (0, 1, 2))])
        P = G.E[0][2][:61]
        axis = np.c_[P, np.full(len(P), 6.), np.full(len(P), 6.), np.zeros(len(P))]
        self.assertEqual(ng.prune(ng.Net(*[G.N, [tuple(e) for e in G.E.values()]]), edt, lambda *a: None)[1], {})
        G, ex, _ = ng.prune(G, edt, lambda *a: None, axis=axis)
        self.assertEqual(sorted(ex.values()), ['x0', 'z0'])


if __name__ == '__main__':
    unittest.main()
