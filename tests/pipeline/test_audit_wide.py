"""07_audit: small branches of a wide vessel are no crossing."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline.segnet import SegNet  # noqa: E402
from pipeline.steps.s07_audit import Audit  # noqa: E402

C = np.array([50., 50., 50.])


def seg(to, D, start=C):
    to = np.array(to, float)
    n = int(np.linalg.norm(to - start)) + 1
    return dict(a=0, b=1, P=np.linspace(start, to, n), D=D, L=float(n))


def kind(*S):
    n = np.zeros((3, 3, 3))
    return Audit(SegNet(list(S), C[None], {}, {}, np.array(['-'] * len(S))), n > 0, n).on_wide(C, list(range(len(S))))


class OnWide(unittest.TestCase):
    trunk = [seg((50, 0, 50), 24.), seg((50, 100, 50), 22.)]

    def test_branches_on_its_two_sides(self):
        self.assertEqual(kind(*self.trunk, seg((50, 50, 0), 4.), seg((50, 50, 100), 4.)), 'sides')

    def test_two_branches_on_one_side(self):
        self.assertEqual(kind(*self.trunk, seg((50, 40, 0), 4.), seg((50, 60, 0), 5.)), 'sides')

    def test_a_small_vessel_passing_beside_it(self):
        past = [seg((60, 50, z), 4., np.array([60., 50, 50])) for z in (0, 100)]
        self.assertEqual(kind(*self.trunk, *past), 'past')

    def test_thin_crossing_and_two_wide_vessels_stay_with_the_other_rules(self):
        self.assertEqual(kind(seg((50, 0, 50), 5.), seg((50, 100, 50), 5.), seg((50, 50, 0), 4.), seg((50, 50, 100), 4.)), '')
        self.assertEqual(kind(*self.trunk, seg((50, 50, 0), 18.), seg((50, 50, 100), 18.)), '')


if __name__ == '__main__':
    unittest.main()
