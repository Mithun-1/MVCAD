"""Labels pinned to positions do not shift when the diameters change (step 05, edits/labels_pinned.json)."""
import unittest

import numpy as np

import _paths  # noqa: F401
from pipeline import common as cm
from pipeline.steps import s05_labels as s05

A = [[1, 0, 0, 10.5], [0, 0, 1.5, 9], [0, -1, 0, 509.5]]
DOMAIN = {'min': [0, 0, 0], 'max': [420, 70, 520]}


def seg(a, b, d):
    return {'P': cm.resample(np.array([a, b], float), 1.), 'D': d, 'L': float(np.linalg.norm(np.subtract(b, a)))}


class PinnedLabelTest(unittest.TestCase):
    def setUp(self):
        self.f = cm.Frame(A, domain=DOMAIN)

    def test_round_trip_and_narrower(self):
        S = [seg([10, 100, 20], [10, 100, 120], 9.0), seg([30, 200, 20], [30, 200, 120], 8.0), seg([20, 300, 20], [20, 300, 60], 4.0)]
        cls = np.array(['V', 'A', '-'])
        pinned = s05.pin(S, cls, self.f)
        self.assertEqual([L['label'] for L in pinned['lines']], ['V', 'A'])
        # the same vessels, 10 % narrower (under a dmin of 7.5 now), split in two, and drawn 1 um to the side
        S2 = [seg([10, 101, 20], [10, 101, 70], 8.1), seg([10, 101, 70], [10, 101, 120], 7.0),
              seg([30, 200, 20], [30, 200, 120], 7.2), seg([20, 300, 20], [20, 300, 60], 3.6)]
        got, n = s05.by_pins(S2, pinned, self.f)
        self.assertEqual(got.tolist(), ['V', 'V', 'A', '-'])
        self.assertEqual(n, 3)

    def test_crossing_vessel_is_not_taken(self):
        S = [seg([10, 100, 20], [10, 100, 120], 9.0)]
        pinned = s05.pin(S, np.array(['V']), self.f)
        across = seg([10, 50, 70], [10, 150, 70], 5.0)      # crosses the pinned vein at one point
        got, n = s05.by_pins([across], pinned, self.f)
        self.assertEqual((got.tolist(), n), (['-'], 0))


if __name__ == '__main__':
    unittest.main()
