"""tools/spots.py: a box cut out of a project holds the vessels near it, unchanged, in its own frame."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.spots import cutout  # noqa: E402


class Cutout(unittest.TestCase):
    def test_only_vessels_near_the_box_stay_and_shared_points_stay_shared(self):
        X = np.array([[0, 100, 100], [100, 100, 100], [200, 100, 100], [100, 180, 100], [0, 500, 500], [90, 500, 500]], float)
        node = dict(point=np.array([0, 1, 2, 1, 3, 4, 5]), id=list('abcdefg'), diameter=np.array([np.nan, 5, 6, np.nan, 7, np.nan, 8]))
        doc = dict(document=dict(curves=[dict(id='c0', count=3), dict(id='c1', count=2), dict(id='c2', count=2)], pointSets=[dict(count=6)],
                                 planes=[dict(id=k, offset=600.) for k in 'xyz'], boundingBox=dict(planeIds=list('xyz'))),
                   xyz=X, node=node, curve_start=np.array([0, 3, 5, 7]))
        got = cutout(doc, np.array([80., 80, 80]), np.array([40., 40, 40]))
        self.assertEqual([c['id'] for c in got['document']['curves']], ['c0', 'c1'])
        self.assertEqual([p['offset'] for p in got['document']['planes']], [40, 40, 40])
        self.assertEqual(got['node']['point'][1], got['node']['point'][3])
        np.testing.assert_allclose(got['xyz'][got['node']['point'][1]], [20, 20, 20])
        np.testing.assert_array_equal(got['node']['diameter'][[1, 2, 4]], [5, 6, 7])
        self.assertEqual(doc['document']['planes'][0]['offset'], 600)


if __name__ == '__main__':
    unittest.main()
