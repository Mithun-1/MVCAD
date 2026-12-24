"""pipeline/loops.py without_hole: loops that the final diameters close lose one link, real loops and all other vessels stay."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline.loops import parted, without_hole  # noqa: E402


def seg(a, b, *pts):
    p = np.array(pts, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    u = np.linspace(0, s[-1], int(s[-1]) + 2)
    return dict(a=a, b=b, P=np.c_[tuple(np.interp(u, s, p[:, k]) for k in range(3))], L=float(s[-1]))


def triangle(size):
    """a trunk from the left through 1 and 2 to the right, and a way round over the point 3, from which a branch leaves"""
    A, B, C = (0, 0, 0), (size, 0, 0), (size / 2, size * .8, 0)
    return [seg(0, 1, (-40, 0, 0), A), seg(1, 2, A, B), seg(2, 4, B, (size + 40, 0, 0)), seg(1, 3, A, C), seg(3, 2, C, B), seg(3, 5, C, (size / 2, size + 40, 0))]


class WithoutHole(unittest.TestCase):
    def test_a_triangle_inside_a_wide_junction_loses_one_link(self):
        got = without_hole(triangle(12), np.array([14, 14, 14, 8, 8, 8.]))
        self.assertEqual(len(got), 1)
        self.assertIn(got[0][0], ([3], [4]))

    def test_a_capillary_loop_stays(self):
        self.assertEqual(without_hole(triangle(20), np.full(6, 4.)), [])

    def test_no_vessel_ends_inside_after_two_loops_share_a_point(self):
        S = triangle(12) + [seg(3, 6, (6, 9.6, 0), (12, 9.6, 0)), seg(6, 2, (12, 9.6, 0), (12, 0, 0))]
        S[5]['a'] = 6
        gone = {q for s in without_hole(S, np.full(len(S), 12.)) for q in s[0]}
        deg = {}
        for q, s in enumerate(S):
            if q not in gone:
                for n in (s['a'], s['b']):
                    deg[n] = deg.get(n, 0) + 1
        self.assertEqual({n for n, k in deg.items() if k == 1}, {0, 4, 5})

    def test_a_bent_loop_is_not_taken_for_a_closed_one(self):
        """two legs side by side seen from one direction, 30 um apart in depth"""
        S = [seg(0, 1, (-40, 0, 0), (0, 0, 0)), seg(1, 2, (0, 0, 0), (15, 0, 15), (30, 0, 0)), seg(1, 2, (0, 0, 0), (15, 0, -15), (30, 0, 0)),
             seg(2, 3, (30, 0, 0), (70, 0, 0))]
        self.assertEqual(without_hole(S, np.full(4, 6.)), [])

    def test_a_hairpin_back_along_itself_is_no_loop(self):
        t = np.linspace(0, 2 * np.pi, 80)
        ring = np.c_[15 * np.cos(t), 15 * np.sin(t), 6 * np.sin(2 * t)]
        self.assertTrue(parted(ring, np.full(80, 3.), 3.))
        self.assertFalse(parted(ring * [1, .3, .3], np.full(80, 3.), 3.))

    def test_a_vessel_back_to_its_own_junction_goes_with_what_led_to_it(self):
        ring = [(6 + 60 * np.sin(t), 100 - 60 * np.cos(t), 0) for t in np.linspace(0, 2 * np.pi, 40)]
        S = triangle(20)
        S[5] = seg(3, 5, (10, 16, 0), ring[0])
        S += [seg(5, 5, *ring)]
        self.assertEqual(sorted(q for s in without_hole(S, np.full(7, 4.)) for q in s[0]), [5, 6])


if __name__ == '__main__':
    unittest.main()
