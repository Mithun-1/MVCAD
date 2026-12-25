"""The width of a traced vessel, read along its whole line."""
import unittest

import numpy as np
from scipy import ndimage as ndi

from pipeline import widths


class Widths(unittest.TestCase):
    def test_the_closest_falling_line(self):
        y = np.array([10., 10, 9, 18, 18, 9, 9, 5, 5, 6, 5, 5])
        f = widths.falling(y, np.ones(len(y)))
        self.assertTrue((np.diff(f) <= 0).all())
        self.assertLessEqual(f[4], 10)                                         # the bead does not pull
        self.assertEqual(f[-1], 5)

    def vessel(self, bead=True):
        """goes down the rows of a stack that is smeared along depth: 14 um wide, 9 um after row 120, a second vessel right behind it at row 60"""
        z, y, x = np.mgrid[:70, :200, :50].astype(np.float32)
        half = np.where(y < 120, 7, 4.5)
        I = (np.hypot(z - 35, x - 25) <= half).astype(np.float32)
        if bead:
            I = np.maximum(I, (np.hypot(z - 50, y - 60) <= 8) & (np.abs(x - 25) < 12))
        I = ndi.gaussian_filter(ndi.maximum_filter1d(I, 11, axis=0), .6) + .05
        V = (I + np.random.default_rng(0).normal(0, .01, I.shape)).astype(np.float32)
        P = np.c_[np.full(200, 35.), np.arange(200.), np.full(200, 25.), np.where(np.arange(200) < 120, 7, 4.5)]
        return V, P

    def test_a_vessel_behind_makes_no_bead(self):
        V, P = self.vessel()
        (D, s, y), = widths.read(V, [('V1', P, True, 'V')], 10.)
        self.assertTrue((np.diff(D) <= 1e-9).all())
        self.assertAlmostEqual(D[60] / 14, 1, delta=.1)
        self.assertAlmostEqual(D[20] / 14, 1, delta=.1)
        self.assertAlmostEqual(D[170] / 9, 1, delta=.1)

    def test_a_line_drawn_towards_the_surface(self):
        V, P = self.vessel(False)
        (D, *_), = widths.read(V[:, ::-1], [('sV1', np.c_[P[:, :3], P[::-1, 3]], False, 'V')], 10.)
        self.assertGreater(D[190], 1.3 * D[10])

    def test_the_vessel_it_leaves_does_not_widen_its_start(self):
        s = np.arange(10, 200, 3)
        side = np.where(s < 20, 14., 7.) + np.random.default_rng(0).normal(0, .3, len(s))
        D, _ = widths.profile(s, side, side, 200, True, 'A')
        self.assertLess(D[0], 9)
        self.assertLess(D[60], 7.5)

    def test_an_artery_is_round(self):
        s, side = np.arange(0, 200, 3), np.full(67, 15.)
        self.assertLess(widths.profile(s, side, 2 * side, 200, True, 'A')[0].max(), 16.6)
        self.assertGreater(widths.profile(s, side, 2 * side, 200, True, 'V')[0].min(), 20)

    def test_segments_on_the_line_take_its_width(self):
        V, P = self.vessel()
        parts = [P[:50, :3], P[50:70, :3], P[70:130, :3], P[130:, :3], np.c_[np.full(20, 35.), np.full(20, 100.), np.arange(25., 45)]]
        M = [dict(r=r) for r in (7., 13, 7, 4.5, 2)]
        log = []
        new = widths.traced(V, [('V1', P, True, 'V')], 10., lambda q: parts[q], M, lambda *a: log.append(a))
        self.assertEqual(sorted(new), [0, 1, 2, 3])                            # not the branch
        self.assertLess(new[1], 7.8)
        self.assertGreater(new[2], new[3])

    def test_arterioles_and_venules_are_widened_on_purpose(self):
        lines = [('A1', np.c_[np.zeros((100, 2)), np.arange(100.), np.full(100, 4.)], True, 'A'),
                 ('V1', np.c_[np.full((60, 2), 50.), np.arange(60.), np.full(60, 6.)], True, 'V')]
        axis = [np.c_[np.zeros((40, 2)), np.arange(40.)], np.c_[np.zeros((40, 2)), np.arange(50, 90.)], np.c_[np.full((30, 2), 50.), np.arange(10, 40.)]]
        axis += [np.c_[np.arange(30.), np.zeros(30), np.full(30, 20. + k)] for k in range(3)]
        D = np.array([10., 6, 12, 4, 7, 9])
        wish = dict(curve=dict(A=dict(f=2., knee=8, g=1.), V=dict(f=1.5, knee=8, g=.5)), unlabelled=[6, 8])
        on = widths.widen(D, wish, lines, axis.__getitem__, lambda *a: None)
        self.assertEqual(on, {0, 1, 2, 4, 5})
        self.assertEqual(D[:4].tolist(), [18, 12, 14, 4])                       # a capillary keeps its width
        self.assertAlmostEqual(D[4], .5 * 7 + .5 * (14 + 10.5) / 2)
        self.assertAlmostEqual(D[5], (17 + 12.5) / 2)


if __name__ == '__main__':
    unittest.main()
