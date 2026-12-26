"""pipeline/edits.py: an uncross of the audit does not close a vessel into a ring that hangs on one junction."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline import edits as ed  # noqa: E402
from pipeline import netgraph as ng  # noqa: E402


class Rings(unittest.TestCase):
    def run_edit(self, name, ring):
        """a crossing X at (30, 50, 50). Two of its arms lead to J (ring) or to the border"""
        ng.configure((60, 100, 100))
        p = lambda *q: np.concatenate([np.linspace(a, b, 40) for a, b in zip(q[:-1], q[1:])])
        X, J = (30, 50, 50), (30, 50, 80)
        N = {0: X, 1: J, 2: (30, 0, 50), 3: (30, 99, 50), 4: (30, 50, 99), 5: (30, 30, 99)}
        E = [(0, 1, p(X, (30, 40, 65), J)), (0, 1 if ring else 5, p(X, (30, 65, 65), J) if ring else p(X, (30, 30, 99))),
             (2, 0, p((30, 0, 50), X)), (0, 3, p(X, (30, 99, 50))), (1, 4, p(J, (30, 50, 99)))]
        G = ng.Net({k: np.array(v, float) for k, v in N.items()}, E)
        edit = dict(op='uncross', at=list(X), keep=[[30, 45, 57.5], [30, 57.5, 57.5] if ring else [30, 45, 62]], shift=[1, 0, 0])
        G, n, failed = ed.apply(G, [(name, edit)], np.full((60, 100, 100), 2., np.float32), np.zeros((60, 100, 100), np.float32), lambda *a: None)
        return n, sorted(G.deg(k) for k in G.N)

    def test_the_audit_may_not_close_a_ring_a_reviewer_may(self):
        self.assertEqual(self.run_edit('20_audit_r1.json', True), (0, [1, 1, 1, 3, 4]))
        self.assertEqual(self.run_edit('31_review_r1.json', True)[0], 1)

    def test_a_plain_crossing_is_parted(self):
        self.assertEqual(self.run_edit('20_audit_r1.json', False)[0], 1)


if __name__ == '__main__':
    unittest.main()
