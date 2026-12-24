"""Step 09 --mend: only the surroundings of a bad place change, and it comes out clean."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline import geometry_core as gc  # noqa: E402
from pipeline.mend import mend, pack, unpack  # noqa: E402


def line(*corners):
    p = np.array(corners, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    u = np.linspace(0, s[-1], int(s[-1] / 1.2) + 1)
    return np.c_[[np.interp(u, s, p[:, k]) for k in range(3)]].T


def network():
    """vessel 0 (two stretches, branch 2 between them) and vessel 3, which passes it 1 um too near at x = 200"""
    curves = [[[0, line((0, 100, 100), (100, 100, 100))], [1, line((100, 100, 100), (300, 100, 100))]],
              [[2, line((100, 100, 100), (100, 200, 100))]], [[3, line((200, 0, 105), (200, 200, 105))]]]
    M = dict(D=np.full(4, 4.), open=np.array([(0, 0), (0, 1), (1, 1), (2, 0), (2, 1)], np.int32), box_min=np.zeros(3), box_max=np.array([300., 200., 200.]),
             jnode=np.array([0]), drop=np.zeros(0, int))
    M = pack(M, curves, {(0, 1): 0, (1, 0): 0})
    return dict(M, P0=M['P'].copy())


class Mend(unittest.TestCase):
    def test_pack_is_the_opposite_of_unpack(self):
        M = network()
        N = pack(M, *unpack(M))
        for k in ('P', 'off', 'runs', 'J'):
            np.testing.assert_array_equal(M[k], N[k])

    def test_two_vessels_that_touch_are_parted_and_the_rest_stays(self):
        gc.configure((200, 200, 300), (0, 0, 0), (300, 200, 200), gap=3.3)
        M = network()
        N = mend(M, M, [], lambda *a: None, workers=2)
        a, b = ({q: p for R in unpack(X)[0] for q, p in R} for X in (M, N))
        gap = np.linalg.norm(b[1][:, None] - b[3][None], axis=2).min() - 4
        self.assertGreater(gap, 3)
        np.testing.assert_array_equal(a[0], b[0])
        np.testing.assert_array_equal(a[2], b[2])
        np.testing.assert_allclose(b[1][[0, -1]], a[1][[0, -1]])
        self.assertLess(np.abs(b[3] - [200, 0, 105])[:, [0, 2]].max(), 5)


if __name__ == '__main__':
    unittest.main()
