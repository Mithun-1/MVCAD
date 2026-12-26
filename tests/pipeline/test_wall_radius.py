"""The wall narrows over a stretch past a joint, and kinks the smoothing leaves are redrawn with that radius in mind."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline.geometry_core import wall_radius  # noqa: E402
from pipeline.steps.s09_centerlines import taper, unkink  # noqa: E402


class WallRadius(unittest.TestCase):
    def test_the_change_is_centred_on_the_joint_and_reaches_into_the_narrow_vessel(self):
        s = np.arange(0., 201)
        r = wall_radius(s, [0, 100, 200], [15., 5.])
        self.assertAlmostEqual(r[100], 10)
        self.assertAlmostEqual(r[50], 15)
        self.assertAlmostEqual(r[150], 5)
        self.assertGreater(r[110], 7)
        self.assertTrue((np.diff(r) <= 1e-9).all())
        np.testing.assert_allclose(wall_radius(s, [0, 200], [4.]), 4)

    def test_a_short_stretch_limits_the_change(self):
        r = wall_radius(np.arange(0., 121), [0, 100, 110, 120], [15., 5., 5.])
        self.assertAlmostEqual(r[105], 5)

    def test_a_cusp_is_redrawn_and_the_rest_stays(self):
        X = np.c_[np.arange(0., 61), np.zeros(61), np.zeros(61)]
        X[30, 1] = 1.5
        old = X.copy()
        self.assertEqual(unkink(X, np.arange(61), np.full(61, 3.), [0, 60]), (1, 1))
        self.assertLess(np.abs(X[:, 1]).max(), .5)
        np.testing.assert_array_equal(X[:20], old[:20])
        np.testing.assert_array_equal(X[41:], old[41:])

    def test_a_kink_at_a_junction_is_left(self):
        X = np.c_[np.arange(0., 61), np.zeros(61), np.zeros(61)]
        X[30, 1] = 1.5
        found, done = unkink(X, np.arange(61), np.full(61, 3.), [0, 30, 60])
        self.assertGreater(found, 0)
        self.assertEqual(X[30, 1], 1.5)

    def test_a_short_wide_piece_before_a_capillary_gets_narrower(self):
        D = np.array([38.5, 4.6, 30., 12.])
        got = taper([[(0, 13.), (1, 60.)], [(2, 80.), (3, 90.)]], D)
        self.assertEqual([q for q, *_ in got], [0])
        self.assertTrue(15 < D[0] < 30)
        s = np.arange(0., 74)
        self.assertLess(-np.diff(wall_radius(s, [0, 13, 73], D[[0, 1]] / 2)).min(), .56)


if __name__ == '__main__':
    unittest.main()
