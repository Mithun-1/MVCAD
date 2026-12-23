"""Resample the raw crops of a box into a 1 um TIFF stack in the box frame, for tools/stack_setup.py and step 01.

    python examples/kimlab_1mm/make_stack.py examples/kimlab_1mm/boxB_frame.json RAW_DIR SourceFiles/KimLab_U504_BoxB

RAW_DIR holds Z{slice}.npy and crop.json from fetch_raw.py. Writes N single-slice TIFFs (uint16, N x N, ImageJ
metadata: 1 um pixels, 1 um spacing), stack[s, r, c] as `stack_map` in the frame file says: c along ex, r down
into the tissue (row 0 = pia side, the image's top, so z = up points out of the brain), s along ez (rostral).
Trilinear between the 5 um raw slices. The rotation is proper (no mirror). Also writes stack_frame.json beside
the slices with the frame, so every model point can be traced back to a raw pixel.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi


def main():
    frame, raw, out = map(Path, sys.argv[1:4])
    F = json.load(open(frame))
    C = json.load(open(raw / 'crop.json'))
    c0, r0, s0 = C['cols'][0], C['rows'][0], C['slices'][0]
    s1 = C['slices'][1]
    vol = np.stack([np.load(raw / f'Z{s:04d}.npy') for s in range(s0, s1 + 1)])  # (slice, row, col) uint16
    print('raw crop', vol.shape, flush=True)
    N = int(F['image_um'])
    O = np.array(F['origin_image_top_centre_col_row_zum'])
    ex, ey, ez = (np.array(F[k]) for k in ('ex', 'ey_depth', 'ez'))
    out.mkdir(parents=True, exist_ok=True)
    import tifffile
    cs = np.arange(N) + 0.5 - N / 2
    rs = np.arange(N) + 0.5
    CC, RR = np.meshgrid(cs, rs)  # (row, col)
    t = time.time()
    for s in range(N):
        zz = s + 0.5 - N / 2
        P = O[:, None, None] + ex[:, None, None] * CC + ey[:, None, None] * RR + ez[:, None, None] * zz
        col = P[0] - c0
        row = P[1] - r0
        sl = 1550 + P[2] / 5 - s0
        img = ndi.map_coordinates(vol, [sl, row, col], order=1, mode='constant', cval=0)
        tifffile.imwrite(out / f'BoxB_{s:04d}.tif', np.clip(img, 0, 65535).astype(np.uint16), imagej=True,
                         resolution=(1.0, 1.0), metadata={'unit': 'um', 'spacing': 1.0})
        if s % 50 == 0:
            print(f'slice {s}/{N}  {time.time() - t:.0f}s', flush=True)
    json.dump({**F, 'stack_files': f'BoxB_0000.tif .. BoxB_{N - 1:04d}.tif', 'raw_crop': C},
              open(out / 'stack_frame.json', 'w'), indent=1)
    print('done', flush=True)


if __name__ == '__main__':
    main()
