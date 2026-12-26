"""Surface veins lie pressed flat in the block: their diameter comes from the area of the cross-section."""
import sys
import unittest
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline.geometry_core import flat_r  # noqa: E402


class Flat(unittest.TestCase):
    def lumen(self, a, b):
        z, y, _ = np.mgrid[:90, :140, :60]
        return ndi.distance_transform_edt(((z - 45) / a) ** 2 + ((y - 70) / b) ** 2 <= 1)

    def line(self):
        return np.c_[np.full(60, 45.), np.full(60, 70.), np.arange(60.)]

    def test_a_flat_vein_gets_the_area_of_its_cross_section(self):
        r = flat_r(self.lumen(7, 30), self.line(), np.ones(60, bool), 6.8)
        self.assertAlmostEqual(r, np.sqrt(7 * 30), delta=.8)

    def test_a_capillary_beside_it_does_not_count(self):
        E = self.lumen(7, 30)
        M = E > 0
        M[43:46, 98:125] = True
        r = flat_r(ndi.distance_transform_edt(M), self.line(), np.ones(60, bool), 6.8)
        self.assertAlmostEqual(r, np.sqrt(7 * 30), delta=.9)

    def test_round_and_thin_vessels_keep_their_reading(self):
        self.assertIsNone(flat_r(self.lumen(9, 9), self.line(), np.ones(60, bool), 9.))
        self.assertIsNone(flat_r(self.lumen(2, 4), self.line(), np.ones(60, bool), 2.4))


if __name__ == '__main__':
    unittest.main()
