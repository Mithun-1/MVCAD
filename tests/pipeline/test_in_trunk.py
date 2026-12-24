"""A branch starts on the axis of its trunk: what lies inside the trunk counts neither as a bend nor as a close place."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline.steps.s10_checks import bends, close_vessels, inside_trunk  # noqa: E402


def model(paths, D, joints):
    P = [np.array(p, float) for p in paths]
    off = np.r_[0, np.cumsum([len(p) for p in P])]
    return dict(P=np.concatenate(P), off=off, runs=np.array([(c, 0, len(p) - 1, c) for c, p in enumerate(P)]), D=np.array(D, float),
                J=np.array(joints, int).reshape(-1, 4))


def branch(y, kink=0.):
    """from the trunk's axis at x = 0 out to x = 40, with a kink at x = kink"""
    x = np.arange(0., 41)
    return np.c_[x, y * np.clip(x / 25, 0, 1) + 1.5 * (np.abs(x - kink) < .5), 0 * x]


class InTrunk(unittest.TestCase):
    trunk = np.c_[np.zeros(81), np.zeros(81), np.arange(-40., 41)]

    def test_only_the_start_of_the_branch_is_inside(self):
        M = model([self.trunk, branch(0)], [20, 4], [(0, 0, 40, 0), (0, 1, 0, 1)])
        got = np.nonzero(inside_trunk(M))[0] - 81
        self.assertEqual(got.tolist(), list(range(1, 9)))

    def test_a_kink_counts_outside_only(self):
        worst = lambda kink: next(b['ratio'] for b in bends(model([self.trunk, branch(0, kink)], [20, 4], [(0, 0, 40, 0), (0, 1, 0, 1)])) if b['seg'] == 1)
        self.assertGreater(worst(5.), 100)
        self.assertLess(worst(20.), 1)

    def test_a_vessel_inside_another_from_end_to_end_is_not_excused(self):
        inner = np.c_[np.full(61, 2.), np.zeros(61), np.arange(-30., 31)]
        self.assertFalse(inside_trunk(model([self.trunk, inner], [20, 4], [])).any())
        self.assertTrue(close_vessels(model([self.trunk, inner], [20, 4], [])))


if __name__ == '__main__':
    unittest.main()
