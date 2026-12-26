"""tools/review.py: regions, and the picture is in the model frame."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.review import Review  # noqa: E402


class Tool(unittest.TestCase):
    def setUp(self):
        r = self.r = Review.__new__(Review)
        r.lo, r.hi = np.zeros(3), np.full(3, 100.)
        # model x = column, y = depth, z = 99 - row
        r.fr = SimpleNamespace(to_vol=lambda p: np.c_[np.atleast_2d(p)[:, 1], 99 - np.atleast_2d(p)[:, 2], np.atleast_2d(p)[:, 0]])
        r._image = np.zeros((100, 100, 100), np.float32)
        r._image[20, 99 - 70, 40] = 1
        r._model = {5: (np.array([[30., 20, 70], [50, 20, 70]]), 4.)}

    def test_every_place_has_one_region(self):
        self.assertEqual([self.r.region(p, 2) for p in ((1, 1, 1), (99, 1, 1), (1, 99, 1), (1, 1, 99), (99, 99, 99), (100, 100, 100))],
                         [1, 2, 3, 5, 8, 8])

    def test_brightness_is_seen_at_its_model_place(self):
        for ax, place in ((0, (70, 20)), (1, (70, 40)), (2, (20, 40))):
            I = self.r.brightness(ax, np.zeros(3), np.full(3, 100.))
            self.assertEqual(np.unravel_index(I.argmax(), I.shape), place)

    def test_the_model_is_drawn_only_on_the_second_picture(self):
        raw, full = self.r.panel(1, np.zeros(3), np.full(3, 100.), 2, numbers=False)
        a, b = np.asarray(raw).astype(int), np.asarray(full).astype(int)
        v, u = np.nonzero(np.abs(a - b).max(2))
        self.assertTrue(136 <= v.min() and v.max() <= 144 and 58 <= u.min() and u.max() <= 102)

    def test_a_second_line_in_a_vessel_is_found_but_a_fork_is_not(self):
        x = np.arange(0., 81, 1)
        self.r._model = {1: (np.c_[x, 0 * x, 0 * x], 12.), 2: (np.c_[x, 0 * x + 4, 0 * x], 4.), 3: (np.array([[40., 0, 0], [40, 0, 50]]), 4.)}
        got = []
        self.r._along(lambda kind, at, segs, weight, **more: got.append((kind, segs)))
        self.assertEqual(got, [('along', [2, 1])])

    def test_spots_of_step_10_join_an_early_list_without_new_numbers(self):
        r = self.r
        r.dir = Path(tempfile.mkdtemp()) / 'review'
        spot = lambda kind, x: dict(kind=kind, at=[x, 10., 10.], segs=[], weight=1.)
        first = [dict(s) for s in r._keep([spot('split', 10.), spot('off', 40.)], 2, [])]
        both = r._keep([spot('bend', 12.), spot('close', 30.), spot('off', 25.)], 2, r.load_spots()['spots'])
        self.assertEqual([s['id'] for s in both], ['r1_split_001', 'r1_off_001', 'r1_close_001'])
        self.assertEqual([s['id'] for s in first], [s['id'] for s in both[:2]])
        self.assertEqual(both[0]['also'], ['bend'])


if __name__ == '__main__':
    unittest.main()
