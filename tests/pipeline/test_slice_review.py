"""tools/slice_review.py: pictures of each vessel on its raw slices, doubtful ones first, decisions that last."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

import _paths  # noqa: F401
from tools import mvcad_case as mc
from tools import slice_review as sr

# x = col + 0.5, y = 2 * slice + 1, z = 79.5 - row
FRAME = {'note': 'test', 'image_to_model': [[1, 0, 0, 0.5], [0, 0, 2, 1], [0, -1, 0, 79.5]]}


def stack():
    """A bright vessel along the columns at row 70, slice 10, 3 px wide, and a dim one in the deep layer (row 30,
    slice 17: 70 on tissue of 20, where one threshold for the whole stack would call it dark)."""
    rr, zz = np.mgrid[0:80, 0:20]
    bright = ((rr - 70) ** 2 + ((zz - 10) * 2) ** 2) <= 9
    dim = ((rr - 30) ** 2 + ((zz - 17) * 2) ** 2) <= 9
    S = np.where(bright, 200, np.where(dim, 70, 20)).T[:, :, None]
    return np.broadcast_to(S, (20, 80, 100)).astype(np.uint8).copy()


def network(shift=0):
    """A1, A2: the real vessel, split at a junction; B: a 9.5 um sprout from that junction to the z = 0 face over dark
    tissue; C: a free vessel over dark tissue; D: the dim deep vessel, face to face."""
    lines = {
        0: [[0.0, 21, 9.5], [25.5, 21, 9.5], [50.5, 21, 9.5]],
        1: [[50.5, 21, 9.5], [75.5, 21, 9.5], [101.0, 21, 9.5]],
        2: [[50.5, 21, 9.5], [50.5, 21, 4.5], [50.5, 21, 0.0]],
        3: [[20.5, 21, 30.0], [30.5, 21, 30.0], [40.5, 21, 30.0]],
        4: [[0.0, 35, 49.5], [50.5, 35, 49.5], [101.0, 35, 49.5]],
    }
    pts, segs, index = [], [], {}
    for sid, line in lines.items():
        p = []
        for q in line:
            key = tuple(q)
            if key not in index:
                index[key] = len(pts)
                pts.append(q)
            p.append(index[key])
        segs.append({'id': sid + shift, 'p': p, 'd': 3.0})
    return {'schema': 1, 'points': [v for q in pts for v in q], 'segments': segs}


class SliceReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='mvcad review ')
        self.case = Path(self.tmp.name) / 'my case'
        mc.init_case(self.case, name='T', domain=([0, 0, 0], [101, 41, 80]), frame=FRAME, mesh_size_um=0.4, dx_um=0.4)
        mc.write_stack_reference(self.case, stack(), FRAME['image_to_model'], lo=0, hi=255, threshold=110)
        mc.write_stage_file(self.case, '09_centerlines', network())

    def tearDown(self):
        self.tmp.cleanup()

    def index(self, stage='09_centerlines'):
        return json.loads((self.case / 'work' / 'slice_review' / stage / 'index.json').read_text())

    def test_pictures_and_doubts(self):
        sr.render(self.case)
        idx = self.index()
        rows = {r['segment']: r for r in idx['vessels']}
        self.assertEqual(rows[0]['ends'], ['opening', 'junction'])
        self.assertGreater(rows[0]['on_lumen'], 0.9)
        self.assertGreater(rows[0]['contrast'], 100)
        self.assertEqual(rows[0]['doubtful'], [])
        self.assertTrue(any('short branch' in r for r in rows[2]['doubtful']), rows[2])
        self.assertEqual(rows[4]['doubtful'], [], 'a dim deep vessel is judged against its own slice')
        self.assertGreater(rows[4]['on_lumen'], 0.9)
        self.assertTrue(any('free end' in r for r in rows[3]['doubtful']))
        self.assertEqual(rows[3]['on_lumen'], 0.0)
        self.assertEqual(idx['shown'][:2], [3, 2], 'the doubtful ones first, the least on the lumen first')
        self.assertTrue(all((self.case / r['picture']).exists() for r in idx['vessels']))
        self.assertTrue(idx['sheets'] and (self.case / idx['sheets'][0]).exists())
        prog = sr.read_review(self.case)['progress']
        self.assertEqual((prog['vessels'], prog['decided'], prog['doubtful_open']), (5, 0, 2))

    def test_decisions_follow_the_vessel(self):
        sr.decide(self.case, 2, 'remove', 'no lumen between the vessel and the face')
        sr.decide(self.case, 0, 'keep', 'clear lumen')
        edit = json.loads((self.case / 'edits' / '01_slice_review.json').read_text())['edits']
        self.assertEqual(edit[0]['op'], 'delete')
        np.testing.assert_allclose(edit[0]['at'], [50.5, 21, 4.75])
        with self.assertRaises(SystemExit):
            sr.decide(self.case, 3, 'maybe', 'x')
        with self.assertRaises(SystemExit):
            sr.decide(self.case, 3, 'keep', ' ')
        # only the undecided ones are drawn
        sr.render(self.case)
        self.assertEqual(sorted(self.index()['shown']), [1, 3, 4])
        # a rebuild numbers the vessels anew: the decisions stay with them
        mc.write_stage_file(self.case, '12_model', network(shift=100))
        sr.render(self.case)
        rows = {r['segment']: r['decision'] for r in self.index('12_model')['vessels']}
        self.assertEqual(rows, {100: 'keep', 101: None, 102: 'remove', 103: None, 104: None})
        prog = sr.read_review(self.case)['progress']
        self.assertEqual((prog['stage'], prog['decided'], prog['remove']), ('12_model', 2, 1))
        # a vessel that moved is a new vessel
        moved = network(shift=200)
        moved['points'] = [v + (10 if k % 3 == 2 else 0) for k, v in enumerate(moved['points'])]
        mc.write_stage_file(self.case, '13_moved', moved)
        sr.render(self.case, '13_moved')
        self.assertTrue(all(r['decision'] is None for r in self.index('13_moved')['vessels']))


if __name__ == '__main__':
    unittest.main()
