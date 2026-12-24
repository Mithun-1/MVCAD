"""Edits that could hit the wrong vessel: a delete between two centerlines, a drop_links entry after a rebuild."""
import unittest

import numpy as np

import _paths  # noqa: F401
from pipeline import common as cm
from pipeline import edits as ed
from pipeline import netgraph as ng
from pipeline.steps import s09_centerlines as s09

A_INVIVO = [[1, 0, 0, 10.5], [0, 0, 1.5, 9], [0, -1, 0, 509.5]]
DOMAIN = {'min': [0, 0, 0], 'max': [420, 70, 520]}
quiet = lambda *a: None


def twins():
    """two vessels side by side, 1.6 um apart (two centerlines in one lumen), plus one far away"""
    ng.configure((60, 60, 60))
    N = {0: [10, 10, 5], 1: [10, 10, 40], 2: [10, 11.6, 5], 3: [10, 11.6, 40], 4: [30, 30, 5], 5: [30, 30, 40]}
    return ng.Net(N, [(a, b, cm.resample(np.array([N[a], N[b]], float), 1.)) for a, b in ((0, 1), (2, 3), (4, 5))])


class DeleteTest(unittest.TestCase):
    def test_refused_between_two(self):
        G, n, failed = ed.apply(twins(), [('25.json', {'op': 'delete', 'at': [10, 10.8, 20]})], None, None, quiet)
        self.assertEqual((n, len(failed), len(G.E)), (0, 1, 3))

    def test_on_one_is_fine(self):
        G, n, failed = ed.apply(twins(), [('25.json', {'op': 'delete', 'at': [10, 10, 20]})], None, None, quiet)
        self.assertEqual((n, failed, len(G.E)), (1, [], 2))
        self.assertTrue(all(abs(P[:, 1] - 11.6).max() < 1e-6 or P[0, 0] == 30 for _, _, P in G.E.values()))

    def test_refusal_is_marked(self):
        _, _, failed = ed.apply(twins(), [('25.json', {'op': 'delete', 'at': [10, 10.8, 20]})], None, None, quiet)
        self.assertIn('two vessels', failed[0][1]['refused'])

    def test_force(self):
        G, n, failed = ed.apply(twins(), [('25.json', {'op': 'delete', 'force': True, 'at': [10, 10.8, 20]})],
                                None, None, quiet)
        self.assertEqual((n, failed, len(G.E)), (1, [], 2))

    def test_at_a_junction(self):
        # the vessels that meet the nearest one at its end are the same place, not rivals
        ng.configure((60, 60, 60))
        N = {0: [10, 10, 5], 1: [10, 10, 30], 2: [10, 25, 40], 3: [10, -5, 40]}
        G = ng.Net(N, [(a, b, cm.resample(np.array([N[a], N[b]], float), 1.)) for a, b in ((0, 1), (1, 2), (1, 3))])
        G, n, failed = ed.apply(G, [('25.json', {'op': 'delete', 'at': [10, 10, 29.5]})], None, None, quiet)
        self.assertEqual((n, failed, len(G.E)), (1, [], 2))


class DropLinksTest(unittest.TestCase):
    def setUp(self):
        self.f = cm.Frame(A_INVIVO, domain=DOMAIN)
        seg = lambda a, b: {'P': cm.resample(np.array([a, b], float), 1.), 'L': float(np.linalg.norm(np.subtract(b, a)))}
        # volume frame (depth, row, col): a 12 um link and a 90 um vessel
        self.S = [seg([10, 100, 20], [10, 100, 32]), seg([20, 100, 20], [20, 100, 110])]
        self.m = lambda p: self.f.to_model(np.array(p, float)).tolist()

    def test_ends_and_length(self):
        e = {'ends': [self.m([10, 100, 32.5]), self.m([10, 101, 20])], 'length_um': 12.5}
        self.assertEqual(s09.match_drops([e], self.S, self.f, quiet), ({0}, []))

    def test_wrong_length_is_reported(self):
        e = {'ends': [self.m([20, 100, 20]), self.m([20, 100, 110])], 'length_um': 40}
        drop, bad = s09.match_drops([e], self.S, self.f, quiet)
        self.assertEqual((drop, len(bad)), (set(), 1))

    def test_old_entry_only_cuts_a_small_link(self):
        short = {'at': self.m([10, 100, 26])}
        long_ = {'at': self.m([20, 100, 65])}
        far = {'at': self.m([50, 300, 300])}
        drop, bad = s09.match_drops([short, long_, far], self.S, self.f, quiet)
        self.assertEqual(drop, {0})
        self.assertEqual([b['why'][:7] for b in bad], ['segment', 'no segm'])


class PrunedDeadEndTest(unittest.TestCase):
    def test_visible_ones_are_listed(self):
        from pipeline.steps import s03_graph as s03
        f = cm.Frame(A_INVIVO, domain=DOMAIN)
        edt = np.zeros((40, 60, 60), np.float32)
        edt[10, 10:15, 10:50] = 2.5          # a wide vessel 40 um long
        edt[20, 30, 10:16] = 2.5             # a wide stub only 6 um long: a sprout
        edt[30, 40, 10:50] = 0.6             # a long thin trace
        line = lambda a, b: cm.resample(np.array([a, b], float), 1.)
        cuts = [line([10, 12, 10], [10, 12, 49]), line([20, 30, 10], [20, 30, 15]), line([30, 40, 10], [30, 40, 49])]
        out = s03.visible_cuts(cuts, edt, f)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]['length_um'], 39, delta=0.5)
        self.assertEqual(out[0]['d_um'], 5.0)
        np.testing.assert_allclose(out[0]['ends'][0], f.to_model(np.array([10., 12, 10])), atol=0.01)

    def test_bright_long_ones_first(self):
        from pipeline.steps import s03_graph as s03
        f = cm.Frame(A_INVIVO, domain=DOMAIN)
        edt = np.zeros((40, 60, 60), np.float32)
        img = np.full(edt.shape, 0.1, np.float32)
        line = lambda a, b: cm.resample(np.array([a, b], float), 1.)
        edt[10, 12, 10:50] = 2.0
        img[10, 12, 10:50] = 0.9            # bright, 40 um
        edt[20, 30, 10:56] = 2.0
        img[20, 30, 10:56] = 0.15           # longer but barely brighter than around: haze
        cuts = [line([20, 30, 10], [20, 30, 55]), line([10, 12, 10], [10, 12, 49])]
        out = s03.visible_cuts(cuts, edt, f, img)
        self.assertEqual([round(x['length_um']) for x in out], [39, 45])
        self.assertGreater(out[0]['on'] - out[0]['around'], 0.7)
        self.assertLess(out[1]['on'] - out[1]['around'], 0.1)

    def test_edit_beside_it_is_named(self):
        from pipeline.steps import s03_graph as s03
        f = cm.Frame(A_INVIVO, domain=DOMAIN)
        edt = np.zeros((40, 60, 60), np.float32)
        edt[10, 12, 10:50] = 2.0
        line = lambda a, b: cm.resample(np.array([a, b], float), 1.)
        cut = [line([10, 12, 10], [10, 12, 49])]
        pts = s03.edit_points([('25_review.json', {'op': 'delete', 'at': [10, 15, 30]}),
                               ('26_far.json', {'op': 'cut', 'ends': [[30, 50, 10], [30, 50, 40]]})])
        out = s03.visible_cuts(cut, edt, f, None, pts)
        self.assertEqual(out[0]['edits'], ['25_review.json'])


if __name__ == '__main__':
    unittest.main()
