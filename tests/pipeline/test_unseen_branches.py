"""Step 08: a branch that lies in its trunk from end to end does not keep the trunk's width."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pipeline.steps.s08_diameters import bulges, spurs, unseen  # noqa: E402


def reading(r, sure=True, cut=None, wide=False):
    return dict(r=r, wide=wide, flat=False, sure=sure, cut=cut)


class Unseen(unittest.TestCase):
    # trunk 0 and 1 meet branch 2 at node 1; at node 2 it splits into 3 and 4
    sn = SimpleNamespace(S=[dict(a=0, b=1, L=99), dict(a=1, b=9, L=30), dict(a=1, b=2, L=50), dict(a=2, b=3, L=80), dict(a=2, b=4, L=80)],
                         at={0: [0], 1: [0, 1, 2], 9: [1], 2: [2, 3, 4], 3: [3], 4: [4]})

    def run_on(self, m, trunk=True):
        M = [reading(20), reading(19, trunk), m, reading(3), reading(2)]
        unseen(self.sn, M, lambda *a: None)
        self.assertEqual([M[k]['r'] for k in (0, 1, 3, 4)], [20, 19, 3, 2])
        return M[2]['r']

    def test_a_branch_with_the_width_of_its_trunk_is_taken_back(self):
        self.assertAlmostEqual(self.run_on(reading(20.5, False)), 1.25 * 35 ** (1 / 3))
        self.assertEqual(self.run_on(reading(20.5, False, cut=6.)), 6)

    def test_a_confirmed_one_a_narrow_one_and_the_trunk_to_an_opening_stay(self):
        self.assertEqual(self.run_on(reading(9.)), 9)
        self.assertEqual(self.run_on(reading(4., False), trunk=False), 4)
        self.assertEqual(self.run_on(reading(8., False, wide=True)), 8)
        self.assertLess(self.run_on(reading(20., False, wide=True)), 5)

    def test_a_short_piece_inside_the_trunk_takes_the_width_of_what_it_leads_to(self):
        def width(L, r, past=19):
            sn = SimpleNamespace(S=[dict(s, L=L if q == 2 else s['L']) for q, s in enumerate(self.sn.S)], at=self.sn.at)
            M = [reading(20), reading(past), reading(r, cut=r), reading(3), reading(2)]
            spurs(sn, M, lambda *a: None)
            return M[2]['r']
        self.assertAlmostEqual(width(20, 13), 1.25 * 35 ** (1 / 3))
        self.assertEqual(width(50, 13), 13)                  # long enough to be seen beside the trunk
        self.assertEqual(width(20, 13, past=4), 13)          # the end of a wide vessel, not a branch of it

    def test_a_short_piece_is_not_wider_than_the_vessels_of_either_end(self):
        def width(r, trunk):
            sn = SimpleNamespace(S=[dict(s, L=12) for s in self.sn.S], at=self.sn.at)
            M = [reading(trunk), reading(3), reading(r), reading(3), reading(2)]
            bulges(sn, M, lambda *a: None)
            return M[2]['r']
        self.assertAlmostEqual(width(9, 4), 1.1 * 91 ** (1 / 3))
        self.assertEqual(width(9, 9), 9)


if __name__ == '__main__':
    unittest.main()
