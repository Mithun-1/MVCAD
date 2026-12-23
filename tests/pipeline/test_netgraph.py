import copy
import unittest

import numpy as np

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


if __name__ == '__main__':
    unittest.main()
