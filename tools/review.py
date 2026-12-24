"""Review a finished network (steps 03 to 12) region by region: the doubtful spots, with close-ups of image and model.

    python tools/review.py CASE spots [--split 2]            list the doubtful spots -> work/review/spots.json
    python tools/review.py CASE spots --early                ... during step 09, with the lines as they go into it
    python tools/review.py CASE spots --add                  ... after step 10: adds what an early list could not have
    python tools/review.py CASE show ID [ID ...]             close-ups of spots -> work/review/pictures/ID.png
    python tools/review.py CASE show --region 3              ... of all spots of one region
    python tools/review.py CASE at X Y Z [--half 30]         a close-up anywhere (model um)
    python tools/review.py CASE sweep REGION                 the whole region in slabs, to look for what no check finds
    python tools/review.py CASE status                       spots per region, and how many have a verdict

The box is split into split^3 regions (R1 to R8 for 2). Several people or agents can review at the same time, one region
each: every spot belongs to one region, and everybody writes two files of their own:

    edits/3K_review_rK.json          corrections, as in pipeline/edits.py, frame "model" (K = region)
    work/review/verdicts_rK.json     {"spot id": {"verdict": "ok" | "fixed" | "ask", "note": "..."}}

All corrections go into the one graph with the next `pipeline/run.py CASE --from 03`, so nothing has to be joined
afterwards. Pictures: top row the image alone, bottom row with the model on it (vessel width as built, segment numbers);
left to right seen along x, y and z. The numbers on the edges are model um, so a place can be read off and used in an edit.

Kinds of spots:
    bend        bend radius under 1.3 x the vessel radius           loop      a small loop without a hole
    close       two vessels under 3 um apart, not at a junction     opening   two openings without room
    stuck       a proposed crossing edit that did not apply         past      two small vessels in line past a wide one
    split       two lines side by side in one wide lumen            flat      a tube much thinner than the vessel's cross-section
    along       a vessel that runs inside or against a wider one    junction   five or more vessels in one point
    off         a vessel that runs outside the image vessel
    lost        a vessel of the image that was dropped, because one of its ends stops in the tissue
    missed      a piece of the mask without any centerline
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import Case, load, plen, resample  # noqa: E402
from pipeline.geometry_core import flat_r, tang  # noqa: E402
from pipeline.wide import sees  # noqa: E402

LOST = 40.           # um, a shorter dropped piece is not worth a look
OFF = 6              # um in a row outside the mask
CONTRAST = 1.5
SPLIT = 24.          # um side by side in one lumen
REACH = 35.
ORDER = ('split', 'flat', 'stuck', 'past', 'bend', 'loop', 'close', 'along', 'opening', 'off', 'junction', 'missed', 'lost')


class Review:
    def __init__(self, case):
        self.case = Case(case)
        self.fr = self.case.frame()
        self.dir = Path(self.case.dir) / 'work' / 'review'
        self.lo, self.hi = (np.array(self.case.domain[k], float) for k in ('min', 'max')) if hasattr(self.case, 'domain') else self._box()
        self._image = self._model = None
        a, m = self.case.w('model_a.npz'), self.case.w('model.npz')
        self.early = a.exists() and not (m.exists() and m.stat().st_mtime >= a.stat().st_mtime)    # step 09 is not through yet

    def _box(self):
        d = json.loads((Path(self.case.dir) / 'case.json').read_text(encoding='utf-8'))['domain']
        return np.array(d['min'], float), np.array(d['max'], float)

    @property
    def image(self):
        if self._image is None:
            self._image = np.load(self.case.w('image.npy'), mmap_mode='r')
        return self._image

    @property
    def model(self):
        """{segment: (points in model um, diameter)} of the last model"""
        if self._model is None:
            f = self.case.w('model_spread.npz')
            M = load(self.case.w('model_a.npz') if self.early else f if f.exists() else self.case.w('model.npz'))
            P, off, D = M['P'], M['off'], M['D']
            self._model = {int(q): (P[off[c] + a:off[c] + b + 1], float(D[q])) for c, a, b, q in M['runs'].tolist()}
        return self._model

    # ------------------------------------------------------------------------------------------------ spots
    def region(self, p, split):
        k = np.clip(((np.asarray(p) - self.lo) / (self.hi - self.lo) * split).astype(int), 0, split - 1)
        return int(k[0] + split * k[1] + split * split * k[2]) + 1

    def spots(self, split=2, only_checks=False):
        """only_checks: leave the list as it is and add the spots of step 10 to it"""
        a = json.loads(self.case.w('audit.json').read_text(encoding='utf-8'))
        S = []

        def add(kind, at, segs=(), weight=0., **more):
            S.append(dict(kind=kind, at=np.round(np.asarray(at, float), 1).tolist(), segs=[int(q) for q in segs], weight=round(float(weight), 2), **more))
        if not self.early:
            self._checks(add)
        if only_checks:
            old = self.load_spots()
            return self._keep(S, old['split'], old['spots'])
        for e in a.get('stuck', []):
            p = e.get('at') or np.mean(e['ends'], 0)
            add('stuck', self.fr.to_model(np.array(p, float)), [], 1, op=e['op'], why=e.get('why', ''))
        # segment numbers of the audit belong to the graph before step 08; the places are what counts
        for x in a['crossings'] + a['stretched'] + a['plus']:
            if x.get('wide') == 'past':
                add('past', x['at_model'], [], 1)
        for x in a['x4']:
            if x['deg'] >= 5:
                add('junction', x['at_model'], [], x['deg'], vessels=x['deg'])
        for x in a['missed']:
            add('missed', x['at_model'], [], x['vol_um3'] / 1000, vol_um3=x['vol_um3'], widest_um=round(2 * x['max_edt'], 1))
        self._wide(add)
        self._along(add)
        self._off(add)
        self._lost(add)
        return self._keep(S, split, [])

    def _checks(self, add):
        c = json.loads(self.case.w('checks.json').read_text(encoding='utf-8'))
        for x in c['bends']:
            if x['ratio'] < 1.3:
                add('bend', x['at'], [x['seg']], 1.3 - x['ratio'], ratio=x['ratio'], D=x['D'])
        for x in c['loops']:
            if x['hole_um'] < 3.5:
                add('loop', x['at'], x['segs'], 1, around_um=x['around_um'], hole_um=x['hole_um'])
        for x in c['close']:
            add('close', x['at'], x['segs'], 3 - x['gap_um'], gap_um=x['gap_um'])
        spread = self.case.w('model_spread.npz').exists()
        for x in c['margins'] if not spread else []:
            add('opening', x['at'], [], 1, gap_um=x['gap'])

    def _keep(self, S, split, kept):
        S.sort(key=lambda s: (ORDER.index(s['kind']), -s['weight']))
        count = Counter((s['region'], s['kind']) for s in kept)
        for s in S:                       # one spot per place: the first kind in ORDER stands for it
            p = np.array(s['at'])
            twin = next((k for k in kept if np.linalg.norm(p - k['at']) < 10 and s['kind'] not in ('lost', 'missed')), None)
            if twin:
                twin.setdefault('also', []).append(s['kind'])
                continue
            s['region'] = self.region(p, split)
            count[s['region'], s['kind']] += 1
            s['id'] = 'r%d_%s_%03d' % (s['region'], s['kind'], count[s['region'], s['kind']])
            kept.append(s)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / 'spots.json').write_text(json.dumps(dict(split=split, spots=kept), indent=1), encoding='utf-8')
        return kept

    def _wide(self, add):
        """wide vessels: two lines that see each other through open lumen for SPLIT um, and tubes with far less than the area
        of the vessel's cross-section"""
        edt = np.load(self.case.w('edt.npy'), mmap_mode='r')
        top = np.array(edt.shape) - 1
        P, S, t = [], [], []
        for q, (p, D) in self.model.items():
            Q = self.fr.to_vol(resample(p, 2.))
            i = np.round(Q).astype(int)
            inside = ((i >= 0) & (i <= top)).all(1)
            d = np.asarray(edt[tuple(np.clip(i, 0, top).T)]) * inside
            if (d >= 2).sum() * 2 >= SPLIT / 2:
                P.append(Q[d >= 2])
                S.append(np.full(len(P[-1]), q))
                t.append(tang(Q, 2)[d >= 2])
            if inside.sum() > 5 and np.percentile(d[inside], 60) > 3:
                r = flat_r(edt, resample(Q[inside], 1.), np.ones(1, bool), D / 2)
                if r and r > 1.4 * D / 2:
                    add('flat', p[len(p) // 2], [q], r * 2 - D, D=round(D, 1), D_area=round(2 * r, 1))
        if not P:
            return
        P, S, t = np.vstack(P), np.concatenate(S), np.vstack(t)
        near = {}                                            # nearest point of every other segment within REACH
        for a, js in enumerate(cKDTree(P).query_ball_point(P, REACH)):
            js = np.array(js)
            js = js[S[js] > S[a]]
            d = np.linalg.norm(P[js] - P[a], axis=1)
            for j in js[np.argsort(d)]:
                near.setdefault((int(S[a]), int(S[j])), {}).setdefault(a, int(j))
        for (a, b), hit in near.items():
            if 2 * len(hit) < SPLIT:
                continue
            i, j = np.array(list(hit)), np.array(list(hit.values()))
            v = P[i] - P[j]
            d = np.linalg.norm(v, axis=1)                       # beside each other: across both lines, not one after the other
            far = (d > 5) & (np.abs((v * t[i]).sum(1)) < .6 * d) & (np.abs((v * t[j]).sum(1)) < .6 * d)
            far[far] &= sees(P[i[far]], P[j[far]], edt, 1.5)
            if 2 * far.sum() >= SPLIT:
                k = i[far][far.sum() // 2]
                add('split', self.fr.to_model(P[k:k + 1])[0], [a, b], 2 * far.sum(), beside_um=int(2 * far.sum()))

    def _along(self, add):
        """vessels whose wall stays within 1 um of a wider vessel, or inside it, for longer than the fork at its start takes:
        the clearance check passes them, because the path between the two along the network is short"""
        step, P, R, S = 2., [], [], []
        for q, (p, D) in self.model.items():
            P.append(resample(p, step))
            R.append(np.full(len(P[-1]), D / 2))
            S.append(np.full(len(P[-1]), q))
        P, R, S = np.vstack(P), np.concatenate(R), np.concatenate(S)
        T, on = cKDTree(P), {}
        edges = [0, 3, 5, 8, 12, 20, np.inf]
        for lo, hi in zip(edges[:-1], edges[1:]):        # by radius of the wider vessel, so the search stays short
            for part in np.array_split(np.nonzero((R > lo) & (R <= hi))[0], 1 + len(P) // 100000):
                if not len(part):
                    continue
                near = T.query_ball_point(P[part], 2 * R[part] + 1, return_sorted=False)
                J = np.repeat(part, [len(x) for x in near])
                I = np.concatenate([np.asarray(x, int) for x in near]) if len(J) else J
                k = (S[I] != S[J]) & ((R[I] < R[J]) | ((R[I] == R[J]) & (S[I] < S[J])))
                I, J = I[k], J[k]
                k = np.linalg.norm(P[I] - P[J], axis=1) < R[I] + R[J] + 1
                for i, j in np.unique(np.c_[I[k], S[J[k]]], axis=0).tolist():
                    on.setdefault((int(S[i]), j), []).append(i)
        for (a, b), i in on.items():
            long, free = step * len(i), 1.2 * (self.model[a][1] + self.model[b][1]) / 2 + 8
            if long > free:
                add('along', P[i[len(i) // 2]], [a, b], long - free, along_um=int(long))

    def _off(self, add):
        """segments that leave the mask for more than OFF um in a row (outside the margin around the image) where the image
        shows no vessel either: joined gaps follow a dim one, which is CONTRAST x brighter than the places around it"""
        rng = np.random.default_rng(0)
        U = rng.normal(size=(24, 3))
        U *= 7 / np.linalg.norm(U, axis=1)[:, None]
        edt = np.load(self.case.w('edt.npy'), mmap_mode='r')
        top = np.array(edt.shape) - 1
        for q, (P, D) in self.model.items():
            Q = self.fr.to_vol(resample(P, 1.))
            i = np.round(Q).astype(int)
            inside = ((i >= 0) & (i <= top)).all(1)
            out = np.zeros(len(Q) + 2, int)
            out[1:-1][inside] = np.asarray(edt[tuple(i[inside].T)]) <= 0
            a, b = np.nonzero(np.diff(out) == 1)[0], np.nonzero(np.diff(out) == -1)[0]
            if len(a) and (b - a).max() > OFF:
                k = int((b - a).argmax())
                on = np.asarray(self.image[tuple(i[a[k]:b[k]].T)], float)
                near = np.clip(np.round(Q[a[k]:b[k], None] + U).astype(int), 0, top).reshape(-1, 3)
                if np.median(on) > CONTRAST * max(np.median(np.asarray(self.image[tuple(near.T)], float)), 1e-6):
                    continue
                add('off', self.fr.to_model(Q[(a[k] + b[k]) // 2]), [q], (b - a)[k], outside_um=int((b - a)[k]))

    def _lost(self, add):
        """vessels of the joined start graph that are in no final segment, LOST um or longer"""
        f = self.case.w('net_start.npz')
        if not f.exists():
            return
        T = cKDTree(self.fr.to_vol(np.vstack([resample(P, 1.) for P, _ in self.model.values()])))
        for P in load(f)['edge_P']:
            if plen(P) < LOST:
                continue
            Q = resample(P, 1.)
            far = T.query(Q, distance_upper_bound=8.)[0] > 7.9
            if far.sum() >= LOST:
                ends = self.fr.to_model(Q[[0, -1]]).round(1).tolist()
                add('lost', self.fr.to_model(Q[len(Q) // 2]), [], far.sum(), length_um=int(far.sum()), ends=ends)

    def load_spots(self):
        f = self.dir / 'spots.json'
        if not f.exists():
            raise SystemExit('no %s yet: run "spots" first' % f)
        return json.loads(f.read_text(encoding='utf-8'))

    # ------------------------------------------------------------------------------------------------ pictures
    def brightness(self, ax, lo, hi):
        """brightest value along model axis ax in the model box lo..hi, 1 um pixels: [v, u] with u, v the other two axes"""
        g = [np.arange(np.ceil(l), h, 1.) for l, h in zip(lo, hi)]
        o = [k for k in range(3) if k != ax]
        top = np.array(self.image.shape) - 1
        best = np.zeros((len(g[o[1]]), len(g[o[0]])), np.float32)
        U, W = np.meshgrid(g[o[0]], g[o[1]])
        P = np.zeros(U.shape + (3,))
        P[..., o[0]], P[..., o[1]] = U, W
        for t in g[ax]:
            P[..., ax] = t
            i = np.round(self.fr.to_vol(P.reshape(-1, 3))).astype(int)
            ok = ((i >= 0) & (i <= top)).all(1)
            v = np.zeros(len(i), np.float32)
            v[ok] = self.image[tuple(i[ok].T)]
            best = np.maximum(best, v.reshape(best.shape))
        return best

    def panel(self, ax, lo, hi, px, segs=(), marks=(), numbers=True, tick=10):
        """(image, image with the model) seen along model axis ax"""
        o = [k for k in range(3) if k != ax]
        I = self.brightness(ax, lo, hi)
        a, b = np.percentile(I, 5), max(np.percentile(I, 99.7), 1e-6)
        I = np.clip((I - a) / max(b - a, 1e-6), 0, 1) ** .6
        size = (int(I.shape[1] * px), int(I.shape[0] * px))
        raw = Image.fromarray((I * 235).astype(np.uint8)).resize(size, Image.BICUBIC).convert('RGB')
        at = lambda P: [tuple(x) for x in ((np.atleast_2d(P)[:, o] - np.array(lo)[o]) * px).tolist()]
        tubes = Image.new('RGBA', size)
        d = ImageDraw.Draw(tubes)
        text = []
        for q, (P, D) in self.model.items():
            if (P.max(0) < lo).any() or (P.min(0) > hi).any():
                continue
            Q = resample(P, 1.)
            k = ((Q >= lo) & (Q <= hi)).all(1)
            if k.sum() < 2:
                continue
            hot = q in segs
            col = (255, 120, 40) if hot else (40, 200, 255)
            for run in np.split(np.nonzero(k)[0], np.nonzero(np.diff(np.nonzero(k)[0]) > 1)[0] + 1):
                if len(run) > 1:
                    coarse = Q[run][np.unique(np.linspace(0, len(run) - 1, max(2, int(len(run) / max(2., D / 3)))).astype(int))]
                    d.line(at(coarse), fill=col + (70,), width=max(1, int(D * px)), joint='curve')
                    d.line(at(Q[run]), fill=col + (255,), width=2 if px < 4 else 3)
            if numbers:
                text.append((at(Q[np.nonzero(k)[0][k.sum() // 2]])[0], '%d' % q))
        full = Image.alpha_composite(raw.convert('RGBA'), tubes).convert('RGB')
        out = []
        for im, over in ((raw, False), (full, True)):
            d = ImageDraw.Draw(im)
            if over:
                for p, t in text:
                    d.text(p, t, fill=(255, 255, 0))
            for p in marks:
                x, y = at(p)[0]
                d.ellipse([x - 7, y - 7, x + 7, y + 7], outline=(255, 60, 200))
            for n, (axis, horizontal) in enumerate(((o[0], True), (o[1], False))):
                for t in np.arange(np.ceil(lo[axis] / tick) * tick, hi[axis], tick):
                    z = (t - lo[axis]) * px
                    if horizontal:
                        d.line([z, 0, z, 5], fill=(200, 200, 200))
                        d.text((z + 2, 4), '%g' % t, fill=(160, 220, 160))
                    else:
                        d.line([0, z, 5, z], fill=(200, 200, 200))
                        d.text((7, z - 5), '%g' % t, fill=(160, 220, 160))
            d.text((size[0] - 70, size[1] - 14), '%s right, %s down' % ('xyz'[o[0]], 'xyz'[o[1]]), fill=(160, 220, 160))
            out.append(im)
        return out

    def close_up(self, at, title, segs=(), half=30., thick=12., px=6):
        at = np.asarray(at, float)
        cols = []
        for ax in range(3):
            h = np.full(3, half)
            h[ax] = thick
            raw, full = self.panel(ax, at - h, at + h, px, segs, [at])
            c = Image.new('RGB', (raw.width, 2 * raw.height + 4))
            c.paste(raw, (0, 0))
            c.paste(full, (0, raw.height + 4))
            cols.append(c)
        W = sum(c.width for c in cols) + 8
        im = Image.new('RGB', (W, cols[0].height + 18))
        x = 0
        for c in cols:
            im.paste(c, (x, 18))
            x += c.width + 4
        ImageDraw.Draw(im).text((4, 3), title, fill=(255, 255, 255))
        return im

    def show(self, spots):
        out = self.dir / 'pictures'
        out.mkdir(parents=True, exist_ok=True)
        for s in spots:
            half = 30. if s['kind'] not in ('lost', 'missed') else min(60., 15 + .6 * s.get('length_um', 60))
            info = ', '.join('%s %s' % (k, v) for k, v in s.items() if k not in ('id', 'kind', 'at', 'weight', 'region') and v != [])
            im = self.close_up(s['at'], '%s at %s   %s' % (s['id'], s['at'], info), s['segs'], half, 12. if half <= 30 else 20., 180 / half)
            im.save(out / (s['id'] + '.png'))
        return out

    def sweep(self, region, split=2, slab=50., px=2.):
        size = (self.hi - self.lo) / split
        k = region - 1
        a = self.lo + size * [k % split, k // split % split, k // split ** 2]
        out = self.dir / 'pictures'
        out.mkdir(parents=True, exist_ok=True)
        files = []
        for n, t in enumerate(np.arange(a[1], a[1] + size[1] - 1, slab)):
            lo, hi = a.copy(), a + size
            lo[1], hi[1] = t, t + slab
            raw, full = self.panel(1, lo, hi, px, numbers=False, tick=50)
            im = Image.new('RGB', (raw.width * 2 + 6, raw.height))
            im.paste(raw, (0, 0))
            im.paste(full, (raw.width + 6, 0))
            files.append(out / ('r%d_sweep_%02d_y%d.png' % (region, n, round(t))))
            im.save(files[-1])
        return files


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('case')
    ap.add_argument('do', choices=('spots', 'show', 'at', 'sweep', 'status'))
    ap.add_argument('what', nargs='*')
    ap.add_argument('--split', type=int, default=2)
    ap.add_argument('--early', action='store_true', help='step 09 is still running: review the lines that went into it')
    ap.add_argument('--add', action='store_true', help='add the spots of step 10 to an early list')
    ap.add_argument('--region', type=int)
    ap.add_argument('--half', type=float, default=30.)
    args = ap.parse_args(argv)
    R = Review(args.case)
    if args.do == 'spots':
        if R.early != args.early:
            raise SystemExit('step 09 is not through: use --early' if R.early else 'step 09 is through: leave --early out')
        S = R.spots(args.split, args.add)
        n = Counter((s['region'], s['kind']) for s in S)
        print('region ' + ' '.join('%8s' % k for k in ORDER))
        for r in range(1, args.split ** 3 + 1):
            print('%6d ' % r + ' '.join('%8d' % n[r, k] for k in ORDER))
        print(len(S), 'spots ->', R.dir / 'spots.json')
    elif args.do == 'show':
        S = R.load_spots()['spots']
        S = [s for s in S if s['id'] in args.what or s['region'] == args.region]
        print(len(S), 'pictures ->', R.show(S))
    elif args.do == 'at':
        p = [float(v) for v in args.what]
        f = R.dir / 'pictures' / ('at_%d_%d_%d.png' % tuple(np.round(p)))
        f.parent.mkdir(parents=True, exist_ok=True)
        R.close_up(p, 'at %s' % p, (), args.half, 12. if args.half <= 30 else 20., 180 / args.half).save(f)
        print(f)
    elif args.do == 'sweep':
        for f in R.sweep(int(args.what[0]), R.load_spots()['split']):
            print(f)
    else:
        d = R.load_spots()
        for r in range(1, d['split'] ** 3 + 1):
            f = R.dir / ('verdicts_r%d.json' % r)
            v = json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}
            ids = [s['id'] for s in d['spots'] if s['region'] == r]
            done = Counter(v[i]['verdict'] for i in ids if i in v)
            print('region %d: %d of %d spots judged %s' % (r, sum(done.values()), len(ids), dict(done)))


if __name__ == '__main__':
    main()
