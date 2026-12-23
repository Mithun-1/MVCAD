"""Frame conversion, the .npz store and edit-file frames (pipeline/common.py, pipeline/edits.py)."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

import _paths  # noqa: F401
from pipeline import common as cm
from pipeline import edits as ed

# Armaan InVivo1: x = col + 10.5, y = slice*1.5 + 9, z = 509.5 - row
A_INVIVO = [[1, 0, 0, 10.5], [0, 0, 1.5, 9], [0, -1, 0, 509.5]]
DOMAIN = {'min': [0, 0, 0], 'max': [420, 70, 520]}


class FrameTest(unittest.TestCase):
    def setUp(self):
        self.f = cm.Frame(A_INVIVO, domain=DOMAIN)

    def test_vol_to_model(self):
        # vol (depth um, row um, col um) with 1 um voxels: depth = slice*1.5
        x = self.f.to_model([[3.0, 100.0, 20.0]])
        np.testing.assert_allclose(x, [[30.5, 12.0, 409.5]])
        np.testing.assert_allclose(self.f.to_vol(x), [[3.0, 100.0, 20.0]])

    def test_vectors_and_faces(self):
        np.testing.assert_allclose(self.f.vec_to_model([1, 0, 0]), [0, 1, 0])    # depth -> +y
        np.testing.assert_allclose(self.f.vec_to_model([0, 1, 0]), [0, 0, -1])   # row -> -z
        np.testing.assert_allclose(self.f.vec_to_vol(self.f.vec_to_model([1, 2, 3])), [1, 2, 3])
        self.assertEqual(self.f.face_name(0, +1), 'ymax')
        self.assertEqual(self.f.face_name(1, +1), 'zmin')
        self.assertEqual(self.f.face_name(2, -1), 'xmin')

    def test_domain_in_vol(self):
        np.testing.assert_allclose(self.f.LO, [-9, -10.5, -10.5])
        np.testing.assert_allclose(self.f.HI, [61, 509.5, 409.5])

    def test_rejects_bad_frames(self):
        with self.assertRaises(ValueError):
            cm.Frame([[1, 0, 0, 0], [0, 0, -1.5, 0], [0, -1, 0, 0]])     # mirror
        with self.assertRaises(ValueError):
            cm.Frame([[1, 1, 0, 0], [0, 0, 1.5, 0], [0, -1, 0, 0]])      # not a permutation


class StoreTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory(prefix='mvcad store ') as t:
            p = Path(t) / 'x.npz'
            obj = {'a': np.arange(6.0).reshape(2, 3), 'rag': [np.zeros((2, 3)), np.ones((0, 3)), np.ones((4, 3))],
                   'meta': {'k': [1, 2], 'f': np.float32(2.5)}, 'name': 'n', 'none': None}
            cm.save(p, obj)
            b = cm.load(p)
            np.testing.assert_array_equal(b['a'], obj['a'])
            self.assertEqual([len(x) for x in b['rag']], [2, 0, 4])
            np.testing.assert_array_equal(b['rag'][2], np.ones((4, 3)))
            self.assertEqual(b['meta'], {'k': [1, 2], 'f': 2.5})
            self.assertEqual((b['name'], b['none']), ('n', None))
            with np.load(p, allow_pickle=False) as z:     # no pickles anywhere
                self.assertIn('__meta__', z.files)

    def test_resample_and_length(self):
        P = np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0]], float)
        self.assertAlmostEqual(cm.plen(P), 20.0)
        Q = cm.resample(P, 1.0)
        self.assertAlmostEqual(cm.plen(Q), 20.0, delta=0.75)
        np.testing.assert_allclose(Q[[0, -1]], P[[0, -1]])


class EditFileTest(unittest.TestCase):
    def setUp(self):
        self.f = cm.Frame(A_INVIVO, domain=DOMAIN)
        self.tmp = tempfile.TemporaryDirectory(prefix='mvcad edits ')
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_bare_list_is_volume(self):
        E = [{'op': 'cut', 'ends': [[1, 2, 3], [4, 5, 6]]}]
        (self.d / '20.json').write_text(json.dumps(E))
        self.assertEqual(ed.load_file(self.d / '20.json', self.f), E)

    def test_model_round_trip(self):
        E = [{'op': 'uncross', 'at': [3, 100, 20], 'keep': [[3, 90, 20], [3, 110, 22]], 'shift': [1.5, 0, 0],
              'why': 'X'},
             {'op': 'trace', 'pts': [[1, 2, 3], [4, 5, 6], [7, 8, 9]]},
             {'op': 'cutbranch', 'at': [5, 5, 5], 'toward': [6, 6, 6]}]
        M = ed.to_model_file(E, self.f, note='t')
        self.assertEqual(M['frame'], 'model')
        np.testing.assert_allclose(M['edits'][0]['at'], [30.5, 12.0, 409.5])
        np.testing.assert_allclose(M['edits'][0]['shift'], [0, 1.5, 0])      # a vector: no offset
        (self.d / '21.json').write_text(json.dumps(M))
        back = ed.load_file(self.d / '21.json', self.f)
        for a, b in zip(E, back):
            self.assertEqual(a['op'], b['op'])
            for k in ('at', 'toward', 'keep', 'pts', 'shift', 'ends'):
                if k in a:
                    np.testing.assert_allclose(b[k], a[k], atol=0.01)
        self.assertEqual(back[0]['why'], 'X')

    def test_bad_frame(self):
        (self.d / '22.json').write_text(json.dumps({'frame': 'image', 'edits': []}))
        with self.assertRaises(ValueError):
            ed.load_file(self.d / '22.json', self.f)


class HumanEditTest(unittest.TestCase):
    def test_delete_whole_vessel(self):
        # A - m - B is one vessel on the screen (m only bends it); three others keep A and B junctions
        from pipeline import netgraph as ng
        ng.configure((60, 60, 60))
        N = {0: [5, 5, 10], 1: [5, 5, 25], 2: [5, 5, 40], 3: [5, 20, 5], 4: [20, 5, 5], 5: [5, 20, 45], 6: [20, 5, 45]}
        E = [(0, 1), (1, 2), (0, 3), (0, 4), (2, 5), (2, 6)]

        def net():
            return ng.Net(N, [(a, b, cm.resample(np.array([N[a], N[b]], float), 1.)) for a, b in E])

        for whole, left in ((False, 5), (True, 4)):
            G, n, failed = ed.apply(net(), [('27_human.json', {'op': 'delete', 'whole': whole, 'at': [5, 5, 14]})], None, None, lambda *a: None)
            self.assertEqual((n, failed, len(G.E)), (1, [], left))

    def test_diameters_by_hand(self):
        from types import SimpleNamespace
        from pipeline.steps.s08_diameters import set_by_hand
        from tools import mvcad_case as mc
        with tempfile.TemporaryDirectory(prefix='mvcad case ') as t:
            mc.init_case(t, name='x', frame={'image_to_model': A_INVIVO}, domain=DOMAIN)
            c = cm.Case(t)
            f = cm.Frame(A_INVIVO, domain=DOMAIN)
            sn = SimpleNamespace(S=[{'P': np.array([[3., 100, 20], [3, 100, 40]])}, {'P': np.array([[30., 100, 20], [30, 100, 40]])}])
            D = np.array([5., 6.])
            self.assertEqual(set_by_hand(c, sn, f, D, print), (set(), 0))
            at = lambda p: f.to_model([p])[0].tolist()
            (c.edits / 'diameters.json').write_text(json.dumps({'frame': 'model', 'segments': [
                {'at': at([3., 101, 22]), 'd': 7}, {'at': at([3., 100, 38]), 'd': 8}, {'at': at([3., 300, 20]), 'd': 9}]}))
            self.assertEqual(set_by_hand(c, sn, f, D, lambda *a: None), ({0}, 1))
            np.testing.assert_allclose(D, [8, 6])
            # the vessel is removed: its new diameter must not go to the vessel beside it
            (c.edits / '27_human.json').write_text(json.dumps({'frame': 'model', 'edits': [{'op': 'delete', 'at': at([3., 100, 23])}]}))
            D = np.array([5., 6.])
            set_by_hand(c, sn, f, D, lambda *a: None)
            np.testing.assert_allclose(D, [8, 6])


class CaseEditOrderTest(unittest.TestCase):
    def test_only_numbered_files_are_edits(self):
        from tools import mvcad_case as mc
        with tempfile.TemporaryDirectory(prefix='mvcad case ') as t:
            mc.init_case(t, name='x', frame={'image_to_model': A_INVIVO}, domain=DOMAIN)
            c = cm.Case(t)
            for n in ('labels.json', '21_b.json', '20_a.json', 'audit_proposed.json', 'drop_links.json'):
                (c.edits / n).write_text('[]')
            self.assertEqual([p.name for p in c.edit_files()], ['20_a.json', '21_b.json'])
            self.assertEqual([p.name for p in c.edit_files(upto='20_a.json')], ['20_a.json'])


if __name__ == '__main__':
    unittest.main()


class StuckEditTest(unittest.TestCase):
    def test_audit_does_not_repropose_failed_edits(self):
        from tools import mvcad_case as mc
        from pipeline.steps.s07_audit import drop_stuck
        with tempfile.TemporaryDirectory(prefix='mvcad case ') as t:
            mc.init_case(t, name='x', frame={'image_to_model': A_INVIVO}, domain=DOMAIN)
            c = cm.Case(t)
            P = [{'op': 'dissolve', 'at': [2.2, 376.0, 330.0], 'r': 9.7},
                 {'op': 'cut', 'ends': [[1, 1, 1], [5, 5, 5]]}]
            self.assertEqual(drop_stuck(P, c), (P, []))            # no net.npz yet
            cm.save(c.w('net.npz'), {'failed_edits': [['26_audit_r2.json', {'op': 'dissolve', 'at': [2.0, 377.0, 330.5]}],
                                                      ['20_crossings.json', {'op': 'cut', 'ends': [[1, 1, 1], [5, 5, 5]]}]]})
            keep, stuck = drop_stuck(P, c)
            self.assertEqual([e['op'] for e in stuck], ['dissolve'])   # only failed *audit* edits count
            self.assertEqual([e['op'] for e in keep], ['cut'])
