"""Look at every vessel on its own raw slices, and record keep / correct / remove for each.

    python tools/slice_review.py CASE                       pictures of the vessels nobody has decided on yet
    python tools/slice_review.py CASE --only suspect        only the ones the numbers below call doubtful
    python tools/slice_review.py CASE --segments 220,229    these vessels (also when decided)
    python tools/slice_review.py CASE --decide 220 remove "no lumen reaches the face in slices 30 to 34"
    python tools/slice_review.py CASE --decide 221 correct "a crossing: uncut in edits/31_review.json"
    python tools/slice_review.py CASE --decide 156 keep "lumen clear down to the face"
    python tools/slice_review.py CASE --decide 12 keep "clear" --decide 13 keep "clear" ...   several in one go
    python tools/slice_review.py CASE --status              how far the review is

The pictures come from the source slices (reference/stack/, written by step 01), not from the mask, so a vessel
that the mask or the skeleton made up shows as a line over dark tissue. For each vessel of a centerline stage
(default: the latest one that is done) it draws, at the slices' own pixel size:

* top: the image at the vessel's own depth. Every pixel shows the slice where the centerline is nearest to it, so a
  vessel that dives keeps its lumen in view. The vessel in yellow, other vessels thin blue, ends as dots: green a
  junction, blue an opening on a box face, red a free end.
* below and right: side views through a band around the vessel (its diameter + 6 um), the slice axis drawn to scale.

Files: work/slice_review/<stage>/seg_<id>.png, sheet_NN.png (several vessels per picture, to look at many at once;
a vessel longer than 80 um comes in pieces)
and index.json (the numbers per vessel). Look at the sheets, open single pictures where it is not clear, then
decide each vessel with --decide. Decisions go to review/slice_review.json. A decision follows the vessel to later
stages and rebuilds as long as its middle stays within 3 um and its length within 20 %, so a rebuild does not
undo the review. `remove` also writes a whole-vessel delete into edits/NN_slice_review.json (step 03 applies it:
rebuild from 03); `correct` only records: make the edit yourself and name it in the note.

The numbers in index.json, for choosing what to look at first (--only suspect):
* on_lumen: share of the centerline over bright pixels at its own depth. Bright is judged locally: halfway from the
  tissue around the vessel (a ring 3 to 6 um outside its wall) to the vessels of that slice (its 99.5th percentile),
  so dim deep layers are judged against their own brightness.
* contrast: mean brightness on the centerline minus the median of a ring 3 to 6 um outside its wall (0-255).
* face_end_in_image: for an opening, whether the last centerline point inside the image is on a bright pixel.
* doubtful: short branches to a face (under 25 um), other very short vessels (under 8 um or twice their width),
  on_lumen under 0.6, a free end, or an opening with no bright pixel where it leaves the image.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mvcad_case as mc  # noqa: E402

REVIEW = Path('review') / 'slice_review.json'
DECISIONS = ('keep', 'correct', 'remove')
SHORT_FACE_UM = 25.0
MATCH_MID_UM = 3.0
MATCH_LENGTH = 0.2
PIECE_UM = 80.0
MIN_STEP = 8.0   # 0-255: a vessel is at least this much brighter than the tissue around it
COLORS = {'vessel': (255, 214, 10), 'other': (90, 170, 255), 'junction': (80, 220, 120), 'opening': (60, 150, 255),
          'free': (255, 80, 80), 'text': (235, 235, 235), 'muted': (150, 150, 150)}


def now():
    return _dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# ----------------------------------------------------------------------------------------------- inputs
def read_review(case) -> dict:
    d = mc.read_json(Path(case) / REVIEW) or {}
    d.setdefault('decisions', [])
    return d


def write_review(case, data):
    mc.write_json(Path(case) / REVIEW, data)


def pick_stage(case, stage_id=None) -> dict:
    stages = mc.read_stages(case)
    ok = [s for s in stages if s.get('kind') == 'centerlines' and s.get('file') and s.get('status') == 'done']
    if stage_id:
        hit = next((s for s in ok if s['id'] == stage_id), None)
        if hit is None:
            raise SystemExit(f'No finished centerline stage {stage_id} with a file. Have: {", ".join(s["id"] for s in ok) or "none"}')
        return hit
    if not ok:
        raise SystemExit('No finished centerline stage yet: build the network first (python pipeline/run.py CASE).')
    return ok[-1]


def load_stack(case):
    folder = Path(case) / 'reference' / 'stack'
    meta = mc.read_json(folder / 'stack.json')
    if not meta:
        raise SystemExit('No reference/stack/stack.json: run step 01 (it writes the source slices for the viewer).')
    from PIL import Image
    S = np.stack([np.asarray(Image.open(folder / f).convert('L')) for f in meta['files']])
    # how bright the vessels are at each depth: deep slices are often much dimmer, so one threshold does not fit all
    step = max(1, int(math.sqrt(S.shape[1] * S.shape[2] / 40000)))
    meta['_vessel_level'] = np.percentile(S[:, ::step, ::step].reshape(len(S), -1), 99.5, axis=1).astype(float)
    return S, meta


class Geometry:
    """The vessels of one stage, in image coordinates (col, row, slice) and in the model frame."""

    def __init__(self, case, stage, meta):
        self.stage = stage
        data = mc.read_json(Path(case) / 'stages' / stage['file'])
        P = np.asarray(data['points'], float).reshape(-1, 3)
        A = np.asarray(meta['image_to_model'], float)
        self.A = A
        self.px = float(np.abs(A[:, 0]).sum())       # um per column
        self.dz = float(np.abs(A[:, 2]).sum())       # um per slice
        self.img = (P - A[:, 3]) @ np.linalg.inv(A[:, :3]).T   # model -> (col, row, slice)
        self.model = P
        self.segments = [s for s in data['segments'] if len(s.get('p') or []) >= 2]
        uses = {}
        for s in self.segments:
            for i in {s['p'][0], s['p'][-1]}:
                uses[i] = uses.get(i, 0) + 1
            for i in set(s['p'][1:-1]):
                uses[i] = uses.get(i, 0) + 2   # a point inside another vessel is a junction too
        opening = {o['p'] for o in data.get('openings') or []}
        dom = (mc.read_case(case) or {}).get('domain')
        lo, hi = (np.array(dom['min'], float), np.array(dom['max'], float)) if dom else (None, None)

        def kind(i):
            if i in opening or (lo is not None and (np.abs(P[i] - lo).min() < 1e-3 or np.abs(P[i] - hi).min() < 1e-3)):
                return 'opening'
            return 'junction' if uses.get(i, 0) > 1 else 'free'
        self.end_kind = kind

    def info(self, s):
        p = s['p']
        Q = self.model[p]
        step = np.linalg.norm(np.diff(Q, axis=0), axis=1)
        L = float(step.sum())
        cum = np.r_[0, np.cumsum(step)]
        k = int(np.searchsorted(cum, L / 2))
        k = min(max(k, 1), len(p) - 1)
        t = (L / 2 - cum[k - 1]) / max(step[k - 1], 1e-9)
        mid = Q[k - 1] + t * (Q[k] - Q[k - 1])
        d = s.get('d')
        if d is None and s.get('dp'):
            d = float(np.median([x for x in s['dp'] if x is not None] or [0]))
        return {'segment': s['id'], 'length_um': round(L, 2), 'd_um': None if d is None else round(float(d), 2),
                'label': s.get('label'), 'mid': [round(float(v), 3) for v in mid],
                'ends': [self.end_kind(p[0]), self.end_kind(p[-1])]}


def matches(dec, info):
    if dec.get('length_um') is None or dec.get('mid') is None:
        return False
    far = math.dist(dec['mid'], info['mid'])
    return far <= MATCH_MID_UM and abs(dec['length_um'] - info['length_um']) <= max(3.0, MATCH_LENGTH * info['length_um'])


def decision_for(decisions, stage_id, info):
    """The newest decision on this vessel: the same stage and id, or a vessel at the same place with the same length."""
    for dec in reversed(decisions):
        same = dec.get('stage') == stage_id and dec.get('segment') == info['segment']
        if (same and (dec.get('mid') is None or matches(dec, info))) or matches(dec, info):
            return dec
    return None


# ----------------------------------------------------------------------------------------------- pictures
def _dense(C, step=0.5):
    """Polyline (n,3) resampled every `step` pixels in (col,row)."""
    out = [C[0]]
    for a, b in zip(C[:-1], C[1:]):
        n = max(1, int(math.ceil(np.linalg.norm((b - a)[:2]) / step)))
        out.extend(a + (b - a) * (k / n) for k in range(1, n + 1))
    return np.array(out)


def measure_and_draw(G, S, meta, s, draw=True):
    """Numbers for one vessel and, with draw, its picture (PIL image)."""
    from scipy.spatial import cKDTree
    nz, H, W = S.shape
    C = G.img[s['p']]
    info = G.info(s)
    d_um = info['d_um'] or 4.0
    pad_um = max(10.0, 1.5 * d_um)
    pad = pad_um / G.px
    c0, r0 = (np.floor(C[:, :2].min(0) - pad)).astype(int)
    c1, r1 = (np.ceil(C[:, :2].max(0) + pad)).astype(int) + 1
    c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, W), min(r1, H)
    z_lo = int(max(0, math.floor(C[:, 2].min() - pad_um / G.dz)))
    z_hi = int(min(nz, math.ceil(C[:, 2].max() + pad_um / G.dz) + 1))
    level = meta.get('_vessel_level')
    if c1 - c0 < 2 or r1 - r0 < 2 or z_hi - z_lo < 1:
        info.update(on_lumen=None, contrast=None, outside_image=True)
        return info, None
    D = _dense(C)
    tree = cKDTree(D[:, :2])
    cols, rows = np.meshgrid(np.arange(c0, c1), np.arange(r0, r1))
    dist, near = tree.query(np.c_[cols.ravel(), rows.ravel()])
    zz = np.clip(np.round(D[near, 2]), 0, nz - 1).astype(int)
    top = S[zz, rows.ravel(), cols.ravel()].reshape(rows.shape)
    dist = dist.reshape(rows.shape) * G.px          # um from the centerline, in the slice plane
    # numbers: brightness on the centerline at its own slice, and a ring outside the wall
    inside = (D[:, 0] >= 0) & (D[:, 0] <= W - 1) & (D[:, 1] >= 0) & (D[:, 1] <= H - 1) & (D[:, 2] > -0.5) & (D[:, 2] < nz - 0.5)
    on = None
    contrast = None
    bg = 0.0
    if inside.any():
        Di = np.round(D[inside]).astype(int)
        zi = np.clip(Di[:, 2], 0, nz - 1)
        v = S[zi, np.clip(Di[:, 1], 0, H - 1), np.clip(Di[:, 0], 0, W - 1)].astype(float)
        ring = top[(dist >= d_um / 2 + 3) & (dist <= d_um / 2 + 6)]
        bg = float(np.median(ring)) if ring.size else 0.0
        contrast = float(v.mean() - bg)
        # "bright" is judged locally: halfway from the tissue around this vessel to the vessels of the same slice
        peak = np.maximum(level[zi] if level is not None else 255.0, bg + 2 * MIN_STEP)
        t = bg + 0.5 * (peak - bg)
        on = float((v >= t).mean())
    info.update(on_lumen=None if on is None else round(on, 3), contrast=None if contrast is None else round(contrast, 1),
                outside_image=not inside.any())
    # an opening: is the vessel still bright where it leaves the image?
    face = []
    for end, idx in (('start', 0), ('end', -1)):
        if info['ends'][0 if idx == 0 else 1] != 'opening':
            continue
        order = range(len(D)) if idx == 0 else range(len(D) - 1, -1, -1)
        last = next((D[k] for k in order if inside[k]), None)
        if last is not None:
            q = np.round(last).astype(int)
            z = int(np.clip(q[2], 0, nz - 1))
            win = S[z, max(q[1] - 1, 0):q[1] + 2, max(q[0] - 1, 0):q[0] + 2]
            peak = max(level[z] if level is not None else 255.0, bg + 2 * MIN_STEP)
            face.append(bool(win.size and win.max() >= bg + 0.5 * (peak - bg)))
    info['face_end_in_image'] = face or None
    reasons = []
    if 'opening' in info['ends'] and info['ends'] != ['opening', 'opening'] and info['length_um'] < SHORT_FACE_UM:
        reasons.append(f'short branch to a face ({info["length_um"]:.1f} um)')
    elif info['length_um'] < max(8.0, 2 * d_um):
        reasons.append(f'very short ({info["length_um"]:.1f} um for {d_um:.1f} um wide)')
    if on is not None and on < 0.6:
        reasons.append(f'only {on:.0%} of it on bright pixels')
    if 'free' in info['ends']:
        reasons.append('free end inside the box')
    if face and not all(face):
        reasons.append('opening with no bright pixel where it leaves the image')
    info['doubtful'] = reasons
    if not draw:
        return info, None

    # ---- the picture: long vessels in pieces of at most PIECE_UM, so that a capillary stays a few pixels wide
    step = np.linalg.norm(np.diff(G.model[s['p']], axis=0), axis=1)
    cum = np.r_[0, np.cumsum(step)]
    pieces, a = [], 0
    while True:
        b = int(np.searchsorted(cum, cum[a] + PIECE_UM, side='right')) - 1
        b = max(b, a + 1)
        if len(cum) - 1 - b < 3:   # no tiny last piece
            b = len(cum) - 1
        pieces.append((a, b))
        if b >= len(cum) - 1:
            break
        a = max(b - 2, a + 1)      # a little overlap
    pics = [draw_piece(G, S, meta, s, C[i:j + 1], info, first=(n == 0), part=(n + 1, len(pieces)), ends=(i == 0, j == len(C) - 1))
            for n, (i, j) in enumerate(pieces)]
    return info, [p for p in pics if p is not None] or None


def stacked(pics):
    """The pieces of one vessel, one under the other."""
    from PIL import Image
    canvas = Image.new('RGB', (max(p.width for p in pics), sum(p.height for p in pics) + 4 * (len(pics) - 1)), (8, 10, 11))
    y = 0
    for p in pics:
        canvas.paste(p, (0, y))
        y += p.height + 4
    return canvas


def draw_piece(G, S, meta, s, C, info, first=True, part=(1, 1), ends=(True, True), target=340):
    """Top view at the vessel's own depth and two side views of one piece of a vessel."""
    from PIL import Image, ImageDraw
    from scipy.spatial import cKDTree
    nz, H, W = S.shape
    d_um = info['d_um'] or 4.0
    pad_um = max(10.0, 1.5 * d_um)
    pad = pad_um / G.px
    c0, r0 = (np.floor(C[:, :2].min(0) - pad)).astype(int)
    c1, r1 = (np.ceil(C[:, :2].max(0) + pad)).astype(int) + 1
    c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, W), min(r1, H)
    z_lo = int(max(0, math.floor(C[:, 2].min() - pad_um / G.dz)))
    z_hi = int(min(nz, math.ceil(C[:, 2].max() + pad_um / G.dz) + 1))
    if c1 - c0 < 2 or r1 - r0 < 2 or z_hi - z_lo < 1:
        return None
    D = _dense(C)
    cols, rows = np.meshgrid(np.arange(c0, c1), np.arange(r0, r1))
    dist, near = cKDTree(D[:, :2]).query(np.c_[cols.ravel(), rows.ravel()])
    zz = np.clip(np.round(D[near, 2]), 0, nz - 1).astype(int)
    top = S[zz, rows.ravel(), cols.ravel()].reshape(rows.shape)
    band = dist.reshape(rows.shape) * G.px <= d_um / 2 + 3
    sub = np.where(band[None], S[z_lo:z_hi, r0:r1, c0:c1], 0)
    xz = sub.max(axis=1)              # (slices, cols)
    yz = sub.max(axis=2).T            # (rows, slices)
    k = min(target / max(c1 - c0, r1 - r0), 8 * G.px)          # display pixels per image pixel, at most 8 per um
    kz = k * G.dz / G.px                                       # display pixels per slice
    wt, ht = max(int(round((c1 - c0) * k)), 8), max(int(round((r1 - r0) * k)), 8)
    hz = max(int(round((z_hi - z_lo) * kz)), 8)
    head, gap = (34 if first else 16), 6
    big = lambda a, w, h: Image.fromarray(a.astype(np.uint8)).resize((w, h), Image.BILINEAR).convert('RGB')
    panels = {'top': big(top, wt, ht), 'xz': big(xz, wt, hz), 'yz': big(yz, hz, ht)}
    # each panel's own coordinates: (col,row) / (col,slice) / (slice,row)
    to = {'top': lambda P: [((p[0] - c0 + 0.5) * k, (p[1] - r0 + 0.5) * k) for p in P],
          'xz': lambda P: [((p[0] - c0 + 0.5) * k, (p[2] - z_lo + 0.5) * kz) for p in P],
          'yz': lambda P: [((p[2] - z_lo + 0.5) * kz, (p[1] - r0 + 0.5) * k) for p in P]}
    lw = max(2, int(round(k / G.px * 0.5)))
    g = ImageDraw.Draw(panels['top'])
    for o in G.segments:          # other vessels close by, thin, in the top view only
        if o is s:
            continue
        P = G.img[o['p']]
        if ((P[:, 0] >= c0 - 2) & (P[:, 0] <= c1 + 2) & (P[:, 1] >= r0 - 2) & (P[:, 1] <= r1 + 2)).any():
            g.line(to['top'](P), fill=COLORS['other'], width=1)
    for name, im in panels.items():
        g = ImageDraw.Draw(im)
        g.line(to[name](C), fill=COLORS['vessel'], width=lw)
        for idx, kind, shown in ((0, info['ends'][0], ends[0]), (-1, info['ends'][1], ends[1])):
            x, y = to[name](C[[idx]])[0]
            r = lw + 3
            g.ellipse([x - r, y - r, x + r, y + r], outline=COLORS[kind] if shown else COLORS['muted'], width=2)
    g = ImageDraw.Draw(panels['top'])
    bar = 10 / G.px * k           # 10 um
    g.line([(6, ht - 8), (6 + bar, ht - 8)], fill=COLORS['text'], width=3)
    canvas = Image.new('RGB', (wt + gap + hz, head + ht + gap + hz), (16, 20, 22))
    canvas.paste(panels['top'], (0, head))
    canvas.paste(panels['xz'], (0, head + ht + gap))
    canvas.paste(panels['yz'], (wt + gap, head))
    g = ImageDraw.Draw(canvas)
    font, small = _font(13), _font(11)
    if first:
        title = f'#{info["segment"]}  {info["d_um"] if info["d_um"] is not None else "?"} um wide, {info["length_um"]:.0f} um long  ({info["ends"][0]} - {info["ends"][1]})'
        g.text((6, 3), title, fill=COLORS['text'], font=font)
        line = 'outside the image' if info['on_lumen'] is None else f'on lumen {info["on_lumen"]:.0%}'
        if info['contrast'] is not None:
            line += f', contrast {info["contrast"]:+.0f}'
        line += '  10 um bar' + ('  DOUBT' if info['doubtful'] else '')
        g.text((6, 19), line, fill=COLORS['free'] if info['doubtful'] else COLORS['muted'], font=small)
    piece = f'piece {part[0]} of {part[1]}, ' if part[1] > 1 else ''
    g.text((6, head - 14) if not first else (wt + gap + 2, head + ht + gap + 2), f'{piece}slices {z_lo}-{z_hi - 1}',
           fill=COLORS['muted'], font=small)
    return canvas


def _font(size):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:   # Pillow before 10.1
        return ImageFont.load_default()


def contact_sheets(pictures, out, per=12, cols=3, cell=(420, 400)):
    from PIL import Image
    files = []
    for n in range(0, len(pictures), per):
        chunk = pictures[n:n + per]
        rows = math.ceil(len(chunk) / cols)
        sheet = Image.new('RGB', (cols * cell[0], rows * cell[1]), (8, 10, 11))
        for k, im in enumerate(chunk):
            im = im.copy()
            im.thumbnail((cell[0] - 8, cell[1] - 8))
            sheet.paste(im, ((k % cols) * cell[0] + 4, (k // cols) * cell[1] + 4))
        path = out / f'sheet_{n // per + 1:02d}.png'
        sheet.save(path)
        files.append(path)
    return files


# ----------------------------------------------------------------------------------------------- commands
def progress(case, G, S, meta, review):
    """Every vessel of the stage with its numbers and its decision (no pictures)."""
    rows = []
    for s in G.segments:
        info, _ = measure_and_draw(G, S, meta, s, draw=False)
        dec = decision_for(review['decisions'], G.stage['id'], info)
        info['decision'] = dec['decision'] if dec else None
        rows.append(info)
    return rows


def save_progress(case, G, rows, review):
    done = [r for r in rows if r['decision']]
    review['progress'] = {
        'stage': G.stage['id'], 'stage_updated': G.stage.get('updated'), 'checked': now(),
        'vessels': len(rows), 'decided': len(done),
        'keep': sum(r['decision'] == 'keep' for r in done), 'correct': sum(r['decision'] == 'correct' for r in done),
        'remove': sum(r['decision'] == 'remove' for r in done),
        'doubtful_open': sum(bool(r['doubtful']) and not r['decision'] for r in rows),
    }
    write_review(case, review)
    return review['progress']


def render(case, stage_id=None, only='todo', segments=None, limit=None, per=12):
    S, meta = load_stack(case)
    stage = pick_stage(case, stage_id)
    G = Geometry(case, stage, meta)
    review = read_review(case)
    rows = progress(case, G, S, meta, review)
    by_id = {s['id']: s for s in G.segments}
    if segments:
        missing = [i for i in segments if i not in by_id]
        if missing:
            raise SystemExit(f'No vessel {", ".join(map(str, missing))} in stage {stage["id"]}.')
        chosen = [r for r in rows if r['segment'] in segments]
    elif only == 'all':
        chosen = rows
    elif only == 'suspect':
        chosen = [r for r in rows if r['doubtful'] and not r['decision']]
    else:
        chosen = [r for r in rows if not r['decision']]
    # the doubtful ones first, then the least on the lumen
    chosen.sort(key=lambda r: (not r['doubtful'], r['on_lumen'] if r['on_lumen'] is not None else -1, r['length_um']))
    if limit:
        chosen = chosen[:limit]
    out = Path(case) / 'work' / 'slice_review' / stage['id']
    out.mkdir(parents=True, exist_ok=True)
    for old in list(out.glob('seg_*.png')) + list(out.glob('sheet_*.png')):
        old.unlink()
    pics = []
    for r in chosen:
        _, parts = measure_and_draw(G, S, meta, by_id[r['segment']])
        if parts is None:
            r['picture'] = None
            continue
        path = out / f'seg_{r["segment"]}.png'
        stacked(parts).save(path)
        r['picture'] = path.relative_to(case).as_posix()
        pics.extend(parts)   # on the sheets each piece has its own cell
    sheets = contact_sheets(pics, out, per=per)
    mc.write_json(out / 'index.json', {'stage': stage['id'], 'made': now(), 'vessels': rows,
                                       'shown': [r['segment'] for r in chosen],
                                       'sheets': [p.relative_to(case).as_posix() for p in sheets]})
    prog = save_progress(case, G, rows, review)
    print(f'Stage {stage["id"]}: {prog["vessels"]} vessels, {prog["decided"]} decided '
          f'({prog["keep"]} keep, {prog["correct"]} correct, {prog["remove"]} remove); '
          f'{prog["doubtful_open"]} doubtful ones still open.')
    if not chosen:
        print('Nothing to show.' + ('' if segments or only == 'all' else ' Use --only all to see every vessel again.'))
        return
    print(f'Pictures of {len(chosen)} vessel(s), the doubtful ones first, in {out.relative_to(case).as_posix()}/:')
    for p in sheets:
        print('  ', p.relative_to(case).as_posix())
    for r in chosen[:40]:
        why = '; '.join(r['doubtful']) if r['doubtful'] else 'looks fine by the numbers'
        lum = '?' if r['on_lumen'] is None else f'{r["on_lumen"]:.0%}'
        print(f'  #{r["segment"]:<5} {r["length_um"]:6.1f} um  on lumen {lum:>4}  {r["ends"][0]}-{r["ends"][1]}  {why}')
    if len(chosen) > 40:
        print(f'  ... and {len(chosen) - 40} more in index.json')
    print('Look at each one, then: python tools/slice_review.py CASE --decide ID keep|correct|remove "what the slices show"')


def _removal_file(case):
    edits = Path(case) / 'edits'
    edits.mkdir(exist_ok=True)
    files = sorted(p.name for p in edits.glob('*.json') if p.name[:1].isdigit())
    if files and files[-1].endswith('_slice_review.json'):
        return edits / files[-1]
    n = max([int(''.join(c for c in f.split('_')[0] if c.isdigit()) or 0) for f in files] or [0]) + 1
    return edits / f'{n:02d}_slice_review.json'


def decide(case, segment, decision, note, stage_id=None, by='agent'):
    return decide_many(case, [(segment, decision, note)], stage_id, by)


def decide_many(case, items, stage_id=None, by='agent'):
    """items: (vessel id, keep|correct|remove, note). All are checked before any is written."""
    for segment, decision, note in items:
        if decision not in DECISIONS:
            raise SystemExit(f'#{segment}: the decision is one of {", ".join(DECISIONS)}.')
        if not note or not note.strip():
            raise SystemExit(f'#{segment}: say what the slices show: --decide ID keep|correct|remove "note"')
    S, meta = load_stack(case)
    stage = pick_stage(case, stage_id)
    G = Geometry(case, stage, meta)
    by_id = {x['id']: x for x in G.segments}
    missing = [str(seg) for seg, _, _ in items if seg not in by_id]
    if missing:
        raise SystemExit(f'No vessel {", ".join(missing)} in stage {stage["id"]}.')
    review = read_review(case)
    removal, removed = None, []
    for segment, decision, note in items:
        info, _ = measure_and_draw(G, S, meta, by_id[segment], draw=False)
        entry = {'stage': stage['id'], 'segment': segment, 'decision': decision, 'note': note.strip(), 'by': by,
                 'at': now(), 'mid': info['mid'], 'length_um': info['length_um'], 'd_um': info['d_um']}
        if decision == 'remove':
            removal = removal or _removal_file(case)
            data = mc.read_json(removal) or {}
            data.setdefault('edits', [])
            data['edits'].append({'op': 'delete', 'whole': True, 'at': info['mid'],
                                  'why': f'slice review of {stage["id"]} vessel {segment}: {note.strip()}'})
            mc.write_json(removal, data)
            entry['edit'] = removal.relative_to(case).as_posix()
            removed.append(segment)
        review['decisions'].append(entry)
        print(f'#{segment}: {decision}')
    write_review(case, review)
    rows = progress(case, G, S, meta, review)
    prog = save_progress(case, G, rows, review)
    print(f'{prog["decided"]} of {prog["vessels"]} vessels of {stage["id"]} decided.')
    if removed:
        print(f'Wrote {len(removed)} delete(s) into {removal.relative_to(case).as_posix()}. Rebuild from step 03 when you '
              f'have decided the rest: python pipeline/run.py CASE --from 03')
    if any(d == 'correct' for _, d, _ in items):
        print('For each correct: make the edit (edits/NN_review.json, see "Resolving flags" in the guide), name it in the note, and rebuild.')


def status(case, stage_id=None):
    S, meta = load_stack(case)
    stage = pick_stage(case, stage_id)
    G = Geometry(case, stage, meta)
    review = read_review(case)
    rows = progress(case, G, S, meta, review)
    prog = save_progress(case, G, rows, review)
    print(json.dumps(prog, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split('\n', 1)[1])
    ap.add_argument('case')
    ap.add_argument('--stage', help='centerline stage id (default: the latest finished one)')
    ap.add_argument('--only', choices=('todo', 'suspect', 'all'), default='todo',
                    help='todo: not decided yet (default); suspect: doubtful by the numbers and not decided; all')
    ap.add_argument('--segments', help='comma-separated vessel ids to draw')
    ap.add_argument('--limit', type=int, help='at most this many pictures')
    ap.add_argument('--per-sheet', type=int, default=12)
    ap.add_argument('--decide', nargs=3, action='append', metavar=('ID', 'DECISION', 'NOTE'),
                    help='keep | correct | remove, with what the slices show; give it again for more vessels in one go')
    ap.add_argument('--status', action='store_true', help='print how far the review is')
    a = ap.parse_args(argv)
    case = Path(a.case)
    if not (case / 'case.json').exists():
        raise SystemExit(f'{case} is not a case folder')
    if a.decide:
        return decide_many(case, [(int(i), d, n) for i, d, n in a.decide], a.stage)
    if a.status:
        return status(case, a.stage)
    segs = [int(x) for x in a.segments.split(',') if x.strip()] if a.segments else None
    render(case, a.stage, a.only, segs, a.limit, a.per_sheet)


if __name__ == '__main__':
    main()
