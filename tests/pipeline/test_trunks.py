import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from pipeline import netgraph as ng
from pipeline import trunks

SHAPE = (120, 160, 120)          # depth, row, column


def line(*pts):
    out = [np.linspace(p, q, int(np.abs(np.subtract(q, p)).max()) + 1) for p, q in zip(pts[:-1], pts[1:])]
    return np.vstack([out[0]] + [x[1:] for x in out[1:]])


def tube(P, r):
    m = np.ones(SHAPE, bool)
    m[tuple(np.round(P).astype(int).T)] = False
    return ndi.distance_transform_edt(m) <= r


class TrunksTest(unittest.TestCase):
    """a wide vessel straight down the rows whose blur along depth reaches 25 um to each side of it, as in a sectioned stack"""

    def setUp(self):
        ng.configure(SHAPE)
        z, y, x = np.mgrid[:120, :160, :120]
        side = np.abs(x - 60) <= 8
        core = side & (np.abs(z - 60) <= 14)
        self.trunk = line((60, 0, 60), (60, 159, 60))
        self.branch = line((60, 50, 60), (60, 50, 119))                       # leaves the vessel sideways
        self.behind = line((92, 100, 0), (92, 100, 119))                      # passes 32 um behind it
        bright = 500 + 16000 * core + 1500 * (side & ~core) * np.clip(1 - (np.abs(z - 60) - 14) / 24, 0, 1)
        for P in (self.branch, self.behind):
            bright = np.maximum(bright, 500 + 2100 * tube(P, 2.2))
        noise = np.random.default_rng(0).normal(0, 20, SHAPE)
        self.image = (ndi.gaussian_filter(bright, .8) + noise).astype(np.float32)
        mask = core | tube(self.branch, 2.2) | tube(self.behind, 2.2)
        self.edt = ndi.distance_transform_edt(np.pad(mask, 1, mode='edge'))[1:-1, 1:-1, 1:-1].astype(np.float32)
        #   the graph that thinning leaves: a second line in the shell, and links through the blur to the vessel behind
        N = {0: (60, 0, 60), 1: (60, 30, 60), 2: (60, 50, 60), 3: (60, 85, 60), 4: (60, 100, 60), 5: (60, 159, 60),
             6: (60, 50, 119), 7: (92, 100, 0), 8: (92, 100, 60), 9: (92, 100, 119)}
        E = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (2, 6), (7, 8), (8, 9), (4, 8)]
        self.E = [(a, b, line(N[a], N[b])) for a, b in E] + [(1, 3, line(N[1], (76, 40, 60), (76, 75, 60), N[3]))]
        self.N = N

    def draw(self, vessels, log=lambda *a: None):
        G = trunks.draw(ng.Net(self.N, self.E), vessels, self.edt, self.image, log)
        ends = set(G.drawn)
        return ng.prune(ng.simplify(G, self.edt, log, keep=ends), self.edt, log, axis=G.axis, drawn=ends)[0], G

    def test_one_line_with_its_real_branch_is_left(self):
        G, raw = self.draw([dict(name='V1', type='V', P=np.array([(60., 2, 58), (63, 80, 62), (60, 157, 60)]))])
        self.assertEqual(sorted(G.deg(n) for n in G.N), [1, 1, 1, 1, 1, 3])   # vessel with one branch, and the vessel behind it
        whole = [P for a, b, P in G.E.values() if np.ptp(P[:, 2]) > 110]
        self.assertEqual(len(whole), 1)                                       # not cut where the link went
        self.assertGreater(whole[0][:, 0].min(), 88)
        hub = next(G.N[n] for n in G.N if G.deg(n) == 3)
        self.assertLess(np.abs(hub - (60, 50, 60)).max(), 6)
        own = np.vstack([P for a, b, P in G.E.values() if np.ptp(P[:, 1]) > 30])
        self.assertLess(np.abs(own[:, 2] - 60).max(), 3.1)                    # moved to the middle of the lumen
        self.assertEqual((round(own[:, 1].min()), round(own[:, 1].max())), (0, 159))    # led on to the border
        self.assertEqual(len(raw.drawn), 2)
        self.assertLess(np.abs(raw.axis[:, 2] - 60).max(), 3.1)
        self.assertTrue((raw.axis[:, 3] > 8).all())

    def test_an_artery_is_not_joined_to_a_vein(self):
        self.N.update({10: (60, 120, 119), 11: (60, 120, 60)})
        self.E = self.E[:4] + [(4, 11, line(self.N[4], self.N[11])), (11, 5, line(self.N[11], self.N[5]))] + self.E[5:]
        self.E.append((11, 10, line(self.N[11], self.N[10])))
        self.edt = np.maximum(self.edt, 3 - ndi.distance_transform_edt(~tube(line((60, 120, 60), (60, 120, 119)), .5)).astype(np.float32))
        log = []
        artery = dict(name='A1', type='A', P=np.array([(60., 120, 119), (60, 120, 72)]))
        G = trunks.draw(ng.Net(self.N, self.E), [dict(name='V1', type='V', P=self.trunk[2:-2]), artery], self.edt, self.image, lambda *a: log.append(a))
        end = min(G.N, key=lambda n: np.linalg.norm(np.asarray(G.N[n]) - (60, 120, 72)))
        self.assertEqual(G.deg(end), 1)
        self.assertIn(('A1', 'V1'), [tuple(sorted(x[:2])) for x in log[0][1]])
        free = next(a[1] for a in log if 'stop in the tissue' in a[0])        # the reviewer hears of it
        self.assertEqual([x[0] for x in free], ['A1'])
        self.assertLess(np.abs(np.subtract(free[0][1], (60, 120, 72))).max(), 4)

    def test_two_vessels_are_kept_apart(self):
        self.N.update({10: (60, 120, 119), 11: (60, 120, 60)})
        self.E = self.E[:4] + [(4, 11, line(self.N[4], self.N[11])), (11, 5, line(self.N[11], self.N[5]))] + self.E[5:]
        self.E.append((11, 10, line(self.N[11], self.N[10])))
        self.edt = np.maximum(self.edt, 3 - ndi.distance_transform_edt(~tube(line((60, 120, 60), (60, 120, 119)), .5)).astype(np.float32))
        P = np.array([(60., 120, 119), (60, 120, 72)])
        for apart, degree in ((), 2), (['V1'], 1):
            G = trunks.draw(ng.Net(self.N, self.E), [dict(name='V1', type='V', P=self.trunk[2:-2]), dict(name='c', apart=apart, P=P)],
                            self.edt, self.image, lambda *a: None)
            end = min((n for n in G.N if G.deg(n)), key=lambda n: np.linalg.norm(np.asarray(G.N[n]) - (60, 120, 72)))
            self.assertEqual(G.deg(end), degree)

    def test_the_file(self):
        class Shift:
            def to_vol(self, P):
                return P - 1
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'trunks.json'
            f.write_text(json.dumps(dict(frame='model', vessels=[dict(name='A1', type='A', path=[[1, 2, 3], [4, 5, 6]], apart=['V4']), dict(name='x', path=[[1, 1, 1]])])))
            v = trunks.read(f, Shift())
        self.assertEqual([(x['name'], x['apart']) for x in v], [('A1', ['V4'])])
        self.assertEqual(v[0]['P'].tolist(), [[0, 1, 2], [3, 4, 5]])


if __name__ == '__main__':
    unittest.main()
