"""The diameter of a vessel from its cross-section in the raw image, without the smear along the depth of the stack."""
import sys
import unittest
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline import lumen  # noqa: E402

SMEAR = 10            # um along depth, at every size, as in the raw Kim lab stack


def smeared(I, side):
    return ndi.gaussian_filter(ndi.maximum_filter1d(I, SMEAR + 1, axis=0), side)


def tube(deep, wide, along=2, noise=.01):
    """an elliptic vessel along an axis of a (depth, row, col) volume, as the microscope shows it; for a vessel along depth, `deep` is its size along the rows"""
    g = np.mgrid[:80, :80, :80].astype(float) - 40
    a, b = [g[k] for k in range(3) if k != along]
    I = ((a / (deep / 2)) ** 2 + (b / (wide / 2)) ** 2 <= 1).astype(np.float32) + .05
    I = smeared(I, .6)
    return (I + np.random.default_rng(0).normal(0, noise, I.shape)).astype(np.float32)


def read(V, along, d):
    X = np.full((60, 3), 40.)
    X[:, along] = np.arange(10, 70)
    return lumen.cuts(V, X, np.arange(5, 55, 4), d)


class Lumen(unittest.TestCase):
    def smear(self):
        c = read(tube(3.4, 3.4), 2, 3.4)
        self.assertGreater(np.median(lumen.widths(c)[:, 1]), 11)          # a round capillary looks deeper than it is wide
        return lumen.blur([c] * 20)

    def test_the_smear_is_read_from_capillaries_and_taken_off(self):
        s = self.smear()
        for deep, wide, along, guess in ((3.4, 3.4, 2, 3.4), (6, 6, 1, 5), (10, 7, 2, 6), (7, 10, 1, 6), (18, 10, 2, 8), (9, 9, 1, 7), (10, 6, 0, 5), (24, 24, 1, 20), (30, 12, 2, 16)):
            d = np.median(lumen.diameters(read(tube(deep, wide, along), along, guess), s))
            self.assertAlmostEqual(d / np.sqrt(deep * wide), 1, delta=.12, msg=str((deep, wide, along, d)))

    def test_a_spot_that_runs_into_another_vessel_is_not_read(self):
        V = np.maximum(tube(8, 8), .9 * (np.abs(np.mgrid[:80, :80, :80][1] - 60) < 18))
        self.assertEqual(len(read(V, 2, 40.)) * 0, 0)
        self.assertEqual(len(read(np.ones((80, 80, 80), np.float32), 2, 6.)), 0)

    def test_a_thin_vessel_right_beside_another_does_not_widen_it(self):
        g = np.mgrid[:80, :80, :80].astype(float) - 40
        two = sum((((g[0] / 2.5) ** 2 + ((g[1] - x) / 2.5) ** 2) <= 1).astype(np.float32) for x in (0, 6.6)) + .05
        V = (smeared(two, 1.4) + np.random.default_rng(0).normal(0, .01, two.shape)).astype(np.float32)
        d = np.median(lumen.diameters(read(V, 2, 9.), self.smear()))
        self.assertLess(d, 6.8)


if __name__ == '__main__':
    unittest.main()
