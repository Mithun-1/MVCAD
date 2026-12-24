"""Unit tests for tools/mvcad_case.py (the case-folder helper agents use).

Run from the kit root:  python -m pytest tests/pipeline    or    python -m unittest discover -s tests/pipeline
"""
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import numpy as np

import _paths  # noqa: F401
from tools import mvcad_case as mc

FRAME = {'note': 'test', 'image_to_model': [[1, 0, 0, 0.5], [0, 0, 1.5, 0.75], [0, -1, 0, 99.5]]}


class CaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='mvcad test ')   # a space in the path on purpose
        self.case = Path(self.tmp.name) / 'my case'
        mc.init_case(self.case, name='T', domain=([0, 0, 0], [100, 30, 100]), frame=FRAME, mesh_size_um=0.4,
                     dx_um=0.4)

    def tearDown(self):
        self.tmp.cleanup()

    def test_init_layout(self):
        for sub in ('reference/stack', 'stages', 'views', 'review', 'model/full'):
            self.assertTrue((self.case / sub).is_dir(), sub)
        d = mc.read_case(self.case)
        self.assertEqual(d['name'], 'T')
        self.assertEqual(d['grid']['N'], [250, 76, 250])
        self.assertEqual(mc.read_stages(self.case), [])
        self.assertEqual(mc.read_flags(self.case), [])
        # init again keeps what is there and merges new fields
        mc.init_case(self.case, Lstar_um=5.2)
        d = mc.read_case(self.case)
        self.assertEqual(d['name'], 'T')
        self.assertEqual(d['Lstar_um'], 5.2)

    def test_image_to_model(self):
        A = mc.image_to_model(self.case)
        self.assertEqual(A.shape, (3, 4))
        x = mc.apply_affine(A, [[0, 0, 0], [10, 20, 2]])
        np.testing.assert_allclose(x, [[0.5, 0.75, 99.5], [10.5, 3.75, 79.5]])

    def test_atomic_write_json(self):
        p = self.case / 'x.json'
        mc.write_json(p, {'a': np.float32(1.5), 'b': np.arange(3), 'c': Path('q')})
        self.assertEqual(json.loads(p.read_text()), {'a': 1.5, 'b': [0, 1, 2], 'c': 'q'})
        self.assertEqual([q.name for q in self.case.glob('*.tmp*')], [])
        self.assertIsNone(mc.read_json(self.case / 'missing.json'))

    def test_stage_context(self):
        with mc.stage(self.case, '02_x', 'X') as st:
            st.centerlines(mc.centerlines_from_polylines([[[0, 0, 0], [1, 0, 0]]]), segments=1)
            st.notes('fine')
        s = {x['id']: x for x in mc.read_stages(self.case)}['02_x']
        self.assertEqual(s['status'], 'done')
        self.assertEqual(s['notes'], 'fine')
        self.assertEqual(s['stats']['segments'], 1)
        self.assertTrue((self.case / 'stages' / s['file']).exists())
        with self.assertRaises(RuntimeError):
            with mc.stage(self.case, '03_y', 'Y'):
                raise RuntimeError('boom')
        s = {x['id']: x for x in mc.read_stages(self.case)}['03_y']
        self.assertEqual(s['status'], 'failed')
        self.assertIn('boom', s['notes'])
        mc.remove_stage(self.case, '02_x')
        self.assertNotIn('02_x', [x['id'] for x in mc.read_stages(self.case)])

    def test_centerlines_shared_ends_and_junction(self):
        a = [[0, 0, 0], [5, 0, 0], [10, 0, 0]]
        b = [[10, 0, 0], [15, 5, 0]]
        c = [[10, 0, 0], [15, -5, 0]]
        d = mc.centerlines_from_polylines([a, b, c], diameters=[6, 4, np.nan], labels=['A', 'A', None],
                                          openings=[{'xyz': [0.1, 0, 0], 'face': 'xmin', 'n': 1}])
        P = np.asarray(d['points']).reshape(-1, 3)   # stage files store points flat
        self.assertEqual(len(P), 5)        # 3 + 1 + 1 points; the junction is shared
        self.assertEqual(len(d['junctions']), 1)
        np.testing.assert_allclose(P[d['junctions'][0]], [10, 0, 0])
        self.assertEqual(d['segments'][0]['d'], 6)
        self.assertNotIn('d', d['segments'][2])
        self.assertEqual(d['openings'][0]['face'], 'xmin')
        np.testing.assert_allclose(P[d['openings'][0]['p']], [0, 0, 0])
        mc.write_stage_file(self.case, 'c', d, title='c')
        P2, S2, _ = mc.read_centerlines(self.case, 'c')
        np.testing.assert_allclose(P2, P, atol=1e-4)
        self.assertEqual(len(S2), 3)

    def test_stl_round_trip(self):
        V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
        F = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
        p = mc.write_stl(self.case / 'stages' / 't.stl', V, F)
        self.assertEqual(p.stat().st_size, 84 + 50 * 4)
        V2, F2 = mc.read_stl(p)
        self.assertEqual(len(V2), 4)
        np.testing.assert_allclose(np.sort(V2[F2].reshape(-1, 3), 0), np.sort(V[F].reshape(-1, 3), 0), atol=1e-6)

    def test_surface_from_volume_budget_and_frame(self):
        z, y, x = np.mgrid[:40, :40, :40]
        ball = ((z - 20) ** 2 + (y - 20) ** 2 + (x - 20) ** 2 < 12 ** 2).astype(np.float32)
        V, F = mc.surface_from_volume(ball, 0.5, None, max_triangles=10 ** 6)
        T = V[F]
        self.assertGreater(np.einsum('ij,ij->i', T[:, 0], np.cross(T[:, 1], T[:, 2])).sum(), 0)
        r = np.linalg.norm(V - 20, axis=1)
        self.assertLess(abs(np.median(r) - 12), 0.7)
        V2, F2 = mc.surface_from_volume(ball, 0.5, None, max_triangles=800)
        self.assertLessEqual(len(F2), 800)
        self.assertLess(abs(np.median(np.linalg.norm(V2 - 20, axis=1)) - 12), 1.5)
        A = np.array([[0, 0, 1, 5.0], [0, 1, 0, 0], [1, 0, 0, 0]])   # swaps axes: det < 0, winding flipped
        V3, F3 = mc.surface_from_volume(ball, 0.5, A, max_triangles=10 ** 6)
        np.testing.assert_allclose(V3.mean(0), [25, 20, 20], atol=0.3)
        T = V3[F3]   # outward normals: positive signed volume
        vol = np.einsum('ij,ij->i', T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() / 6
        self.assertGreater(vol, 0)

    def test_png_is_valid(self):
        img = (np.arange(12 * 7) % 256).reshape(7, 12).astype(np.uint8)
        b = mc.png_gray(self.case / 'a.png', img).read_bytes()
        self.assertEqual(b[:8], b'\x89PNG\r\n\x1a\n')
        w, h = struct.unpack('>II', b[16:24])
        self.assertEqual((w, h), (12, 7))
        i = b.index(b'IDAT')
        n = struct.unpack('>I', b[i - 4:i])[0]
        raw = zlib.decompress(b[i + 4:i + 4 + n])
        rows = np.frombuffer(raw, np.uint8).reshape(7, 13)
        self.assertTrue((rows[:, 0] == 0).all())
        np.testing.assert_array_equal(rows[:, 1:], img)

    def test_stack_reference(self):
        S = [np.full((5, 6), k * 20, np.uint8) for k in range(4)]
        p = mc.write_stack_reference(self.case, S, FRAME['image_to_model'])
        meta = json.loads(p.read_text())
        self.assertEqual((meta['count'], meta['width'], meta['height']), (4, 6, 5))
        self.assertEqual(meta['slice_axis_model'], 'y')
        self.assertTrue(all((p.parent / f).exists() for f in meta['files']))
        refs = mc.read_json(self.case / 'reference' / 'references.json')['items']
        self.assertEqual(refs[0]['kind'], 'stack')
        with self.assertRaises(ValueError):
            mc.write_stack_reference(self.case, [np.zeros((2, 2)), np.zeros((3, 2))], FRAME['image_to_model'])

    def test_views(self):
        v = mc.focus_view('audit_now_00', 'Crossing', [10, 5, 20], '04_geometry', clip_thickness=8, slice_index=3)
        self.assertEqual(v['right']['source'], 'stage:04_geometry')
        self.assertEqual(v['left']['source'], 'reference:mask_surface')
        self.assertEqual(v['clip']['axis'], 'y')
        mc.write_view(self.case, v)
        mc.write_view(self.case, {'id': 'other', 'layout': 'single'})
        self.assertEqual(sorted(x['id'] for x in mc.list_views(self.case)), ['audit_now_00', 'other'])
        mc.remove_views(self.case, 'audit_now_')
        self.assertEqual([x['id'] for x in mc.list_views(self.case)], ['other'])
        with self.assertRaises(ValueError):
            mc.write_view(self.case, {'id': '../bad'})
        with self.assertRaises(ValueError):
            mc.write_view(self.case, {'id': 'ok', 'layout': 'grid'})

    def test_flags(self):
        c = mc.add_flag(self.case, 'blob here?', position=[1, 2, 3], author='human', stage='04_geometry')
        self.assertEqual([x['id'] for x in mc.open_flags(self.case)], [c['id']])
        mc.mark_seen(self.case, mc.open_flags(self.case))
        self.assertTrue(mc.open_flags(self.case)[0]['seen'])
        r = mc.reply(self.case, c['id'], 'dissolved it in edits/21.json')
        self.assertEqual(r['status'], 'addressed')
        self.assertEqual(r['replies'][-1]['text'], 'dissolved it in edits/21.json')
        self.assertEqual(mc.open_flags(self.case), [])
        mc.set_flag_status(self.case, c['id'], 'resolved')
        self.assertEqual(mc.read_flags(self.case, 'resolved')[0]['id'], c['id'])
        with self.assertRaises(KeyError):
            mc.reply(self.case, 'nope', 'x')
        with self.assertRaises(ValueError):
            mc.set_flag_status(self.case, c['id'], 'maybe')

    def test_flag_numbers(self):
        p = Path(self.case) / 'review' / 'flags.json'
        p.parent.mkdir(parents=True, exist_ok=True)
        # a file from before numbers
        p.write_text(json.dumps({'flags': [{'id': 'f_a', 'status': 'open', 'text': 'x'}, {'id': 'f_b', 'status': 'open', 'text': 'same as #1'}]}))
        self.assertEqual([f['n'] for f in mc.read_flags(self.case)], [1, 2])
        c = mc.add_flag(self.case, 'new')
        self.assertEqual(c['n'], 3)
        r = mc.reply(self.case, '#2', 'fixed it like #1', status='resolved')
        self.assertEqual((r['id'], r['status'], r['resolved_by']), ('f_b', 'resolved', 'agent'))
        r = mc.reply(self.case, 1, 'which vessel do you mean?', status='needs_you')
        self.assertEqual(r['status'], 'addressed')
        self.assertEqual([f['id'] for f in mc.read_flags(self.case, 'needs_you')], ['f_a'])
        self.assertEqual([f['n'] for f in json.loads(p.read_text())['flags']], [1, 2, 3])

    def test_tubes_mesh(self):
        d = mc.centerlines_from_polylines([[[0, 0, 0], [10, 0, 0]], [[10, 0, 0], [10, 10, 0]]], diameters=[4, 2])
        V, F = mc.tubes_mesh(d['points'], d['segments'], sides=6)
        self.assertGreater(len(F), 0)
        self.assertLess(np.abs(V).max(), 20)


if __name__ == '__main__':
    unittest.main()
