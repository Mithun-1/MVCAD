"""pipeline/edits.py: a traced vessel whose end misses the network by a few um still joins it, but not at the border."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline import edits as ed  # noqa: E402
from pipeline import netgraph as ng  # noqa: E402


class TraceEnds(unittest.TestCase):
    def run_line(self, *ends):
        ng.configure((60, 100, 100))
        x = np.arange(0., 100)
        N = {k: np.array([30., y, x_]) for k, (y, x_) in enumerate([(20, 0), (20, 99), (70, 0), (70, 99)])}
        G = ng.Net(N, [(0, 1, np.c_[0 * x + 30, 0 * x + 20, x]), (2, 3, np.c_[0 * x + 30, 0 * x + 70, x])])
        edits = [('31_review_r1.json', dict(op='line', pts=[list(p) for p in e])) for e in ends]
        return ed.apply(G, edits, np.full((60, 100, 100), 2., np.float32), np.zeros((60, 100, 100), np.float32), lambda *a: None)[0]

    def test_an_end_12_um_off_joins(self):
        G = self.run_line([(30, 20, 50), (30, 58, 50)])
        self.assertEqual(sorted(G.deg(n) for n in G.N), [1, 1, 1, 1, 3, 3])
        for a, b, P in G.E.values():
            np.testing.assert_allclose([P[0], P[-1]], [G.N[a], G.N[b]])
            self.assertLess(np.linalg.norm(np.diff(P, axis=0), axis=1).max(), 2.5)

    def test_an_end_20_um_off_stays_loose(self):
        G = self.run_line([(30, 20, 50), (30, 50, 50)])
        self.assertEqual(sorted(G.deg(n) for n in G.N), [1, 1, 1, 1, 1, 3])

    def test_an_end_at_the_border_and_one_met_by_a_later_trace_stay(self):
        G = self.run_line([(30, 20, 50), (1, 20, 50)], [(30, 20, 20), (30, 60, 20)], [(30, 62, 20), (30, 62, 60), (30, 70, 60)])
        self.assertEqual(sum(G.deg(n) == 1 for n in G.N), 5)

    def test_a_vessel_drawn_to_the_border_past_another_is_an_opening(self):
        G = self.run_line([(30, 70, 50), (20, 26, 50), (20, 26, 2)])
        self.assertEqual(sum(G.deg(n) == 1 for n in G.N), 5)
        self.assertEqual(len(G.drawn), 1)
        G, ex, _ = ng.prune(G, np.full((60, 100, 100), 2., np.float32), lambda *a: None, drawn=G.drawn)
        self.assertEqual(len(ex), 5)

    def test_a_vessel_drawn_on_from_an_open_end_goes_on_there(self):
        G = self.run_line([(30, 23, 99), (30, 45, 60), (30, 70, 50)])
        self.assertEqual(sorted(G.deg(n) for n in G.N), [1, 1, 1, 2, 3])


if __name__ == '__main__':
    unittest.main()
