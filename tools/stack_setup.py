"""Set up the TIFF reference of a case: read what the image files say, then write the frame and a first box.

    python tools/stack_setup.py PATH_TO_TIFFS                                  only look: shape, channels, sizes, mode
    python tools/stack_setup.py PATH_TO_TIFFS --case cases/MyNet --pixel 1 --spacing 1.5 [--channel 2] [--margin 10]

PATH_TO_TIFFS: a folder of single-slice TIFFs, one multi-page TIFF, or a .npy (slice,row,col).
--pixel and --spacing are um. Leave them out only when the files carry them (this tool says so); a guess is never
written. With --case it writes case.json `frame` (x = column, y = slice, z = up the image, so not a mirror image)
and, when the case has no domain yet, a box about --margin um past the image. A domain that is there is kept.
It then prints the step 01 command, which makes the slices and the surface of the left panel. The images are only read.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.common import Frame  # noqa: E402
from pipeline.steps.s01_volume import read_stack, stack_files  # noqa: E402
from tools import mvcad_case as mc  # noqa: E402

MICRON = ('um', 'µm', 'μm', '\\u00b5m', 'micron', 'microns', 'micrometer', 'micrometre')


def sizes_in_file(path):
    """(pixel um or None, slice spacing um or None) from ImageJ or OME metadata; None when the unit is not um."""
    import tifffile
    pixel = spacing = None
    with tifffile.TiffFile(path) as t:
        ij = t.imagej_metadata or {}
        if str(ij.get('unit', '')).lower() in MICRON:
            spacing = ij.get('spacing')
            res = t.pages[0].tags.get('XResolution')
            if res is not None and res.value[0]:
                pixel = res.value[1] / res.value[0]
        ome = t.ome_metadata or ''
        for name in ('X', 'Z'):
            v = re.search(r'PhysicalSize%s="([^"]+)"' % name, ome)
            u = re.search(r'PhysicalSize%sUnit="([^"]+)"' % name, ome)
            if v and (u is None or u.group(1).lower() in MICRON):
                if name == 'X':
                    pixel = float(v.group(1))
                else:
                    spacing = float(v.group(1))
    ok = [float(v) if v and float(v) > 0 else None for v in (pixel, spacing)]
    return ok[0], ok[1]


def frame_and_box(shape, pixel, spacing, margin=10.):
    """(3x4 image_to_model, box sides) for a (slice,row,col) stack; sides are even um, so 0.4 um cells fit."""
    n = np.array([shape[2] * pixel, shape[0] * spacing, shape[1] * pixel])      # the image along x, y, z
    side = 2 * np.ceil((n + 2 * margin) / 2 - 1e-9)
    gap = (side - n) / 2
    x0, y0, z1 = gap[0] + pixel / 2, gap[1] + spacing / 2, side[2] - gap[2] - pixel / 2
    A = [[pixel, 0, 0, x0], [0, 0, spacing, y0], [0, -pixel, 0, z1]]
    return [[round(float(v), 6) for v in r] for r in A], [float(s) for s in side]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('stack')
    ap.add_argument('--case', help='case folder to write the frame (and first box) into')
    ap.add_argument('--pixel', type=float, help='pixel size, um')
    ap.add_argument('--spacing', type=float, help='distance between slices, um')
    ap.add_argument('--channel', type=int, help='channel with the vessels, from 1')
    ap.add_argument('--pages', help='pages to keep, e.g. 1::2 when channels take turns')
    ap.add_argument('--glob', default='*.tif*')
    ap.add_argument('--margin', type=float, default=10., help='room between the image and the box, um')
    a = ap.parse_args(argv)

    files = stack_files(a.stack, a.glob)
    S, _ = read_stack(a.stack, a.glob, a.pages, a.channel)
    pixel, spacing = sizes_in_file(files[0]) if files[0].suffix.lower() != '.npy' else (None, None)
    every = S[::max(1, len(S) // 6)]
    levels = len(np.unique(every))
    top = float(np.iinfo(S.dtype).max) if np.issubdtype(S.dtype, np.integer) else float(every.max())
    ends = float(((every < .1 * top) | (every > .9 * top)).mean())
    full = float((every > .9 * top).mean())
    mode = 'mask' if levels <= 32 or (ends > .9 and full > .002) else 'raw'
    print(f'{len(files)} file(s), first {files[0].name}, last {files[-1].name}')
    print(f'{S.shape[0]} slices of {S.shape[1]} rows x {S.shape[2]} columns, {S.dtype}, values {S.min():g} to {S.max():g}, {levels} grey levels')
    print(f'looks like {"a vessel mask: --mode mask" if mode == "mask" else "raw brightness: --mode raw"} (look at a slice to be sure)')
    print(f'the file says: pixel {f"{pixel:g} um" if pixel else "nothing in um"}, slice spacing {f"{spacing:g} um" if spacing else "nothing in um"}')
    a.pixel, a.spacing = a.pixel or pixel, a.spacing or spacing
    if not a.pixel or not a.spacing:
        print('Still needed: ' + ' and '.join(n for n, v in (('--pixel', a.pixel), ('--spacing', a.spacing)) if not v)
              + '. Ask the human or find the paper; if you must assume a value, say so in the frame note and in your report.')
        return 1 if a.case else 0
    A, side = frame_and_box(S.shape, a.pixel, a.spacing, a.margin)
    Frame(A)   # refuses a mirror image
    nx, ny, nz = round(side[0] / .4), round(side[1] / .4) + 1, round(side[2] / .4)
    print(f'frame: x = {A[0][0]:g} col + {A[0][3]:g}, y = {A[1][2]:g} slice + {A[1][3]:g}, z = {A[2][3]:g} - {a.pixel:g} row')
    print(f'box about {a.margin:g} um past the image: {side[0]:g} x {side[1]:g} x {side[2]:g} um. In the Domain panel, with 0.4 um cells: Lx {side[0]:g}, Nx {nx}, Ny {ny}, Nz {nz}')
    if side[1] > min(side[0], side[2]):
        print('NOTE: the slices are not the shortest side. y should be (lab rule 7): write frame.image_to_model by hand, with a positive determinant.')
    if not a.case:
        return 0
    case = Path(a.case)
    data = mc.read_case(case)
    note = f'x = {A[0][0]:g}*col + {A[0][3]:g}, y = {A[1][2]:g}*slice + {A[1][3]:g}, z = {A[2][3]:g} - {a.pixel:g}*row; pixel {a.pixel:g} um, spacing {a.spacing:g} um'
    new = dict(frame={**(data.get('frame') or {}), 'note': note, 'image_to_model': A})
    if data.get('domain'):
        print('kept the domain that is in case.json; step 01 says whether the image fits in it')
    else:
        new['domain'] = {'min': [0, 0, 0], 'max': side}
    mc.update_case(case, **new)
    q = lambda s: f'"{s}"' if ' ' in str(s) else str(s)   # noqa: E731
    extra = ''.join(f' --{k} {q(v)}' for k, v in (('channel', a.channel), ('pages', a.pages), ('glob', a.glob if a.glob != '*.tif*' else None)) if v)
    print(f'wrote frame{" and domain" if "domain" in new else ""} to {case / "case.json"}. Next:')
    print(f'  python pipeline/run.py {q(a.case)} --step 01 --stack {q(a.stack)} --mode {mode}{extra}')
    print('Then look at the left panel with the human: the raw slice, its Binary version and the 3D surface must show the same vessels.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError) as e:
        sys.exit(f'{type(e).__name__}: {e}')
