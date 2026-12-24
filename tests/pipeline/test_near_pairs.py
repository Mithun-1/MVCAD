"""pipeline/steps/s09_centerlines.py: the search by classes of radius finds the same pairs as comparing all points."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline.steps.s09_centerlines import near_pairs  # noqa: E402


class NearPairs(unittest.TestCase):
    def test_same_as_all_against_all(self):
        rng = np.random.default_rng(1)
        X = rng.random((900, 3)) * 80
        r = np.exp(rng.normal(.9, .8, 900)).clip(1, 25)
        d = np.linalg.norm(X[:, None] - X[None], axis=2)
        I, K = np.nonzero(np.triu(d < r[:, None] + r[None] + 4.3, 1))
        i, k, e = near_pairs(X, r, 4.3)
        self.assertEqual(np.c_[i, k].tolist(), np.c_[I, K].tolist())
        np.testing.assert_allclose(e, d[I, K])


if __name__ == '__main__':
    unittest.main()
