"""A stand-in for Armaan's TIFF folder, drawn from the delivered InVivo1.mvcad, to try the InVivo1 case without
the images: 36 slices Z1407_ch02.tif ... Z1442_ch02.tif, 8-bit 400 x 500 px, 11 grey levels, same frame.

    python examples/armaan_invivo/make_proxy_stack.py OUT_FOLDER

The vessels are round tubes of the delivered diameters (one per segment, no junction rounding), so the stand-in
has none of the fused crossings, blobs and stubs of the real masks: it tests the case set-up, the frame, file
handling and run times, not the review. Replaying edits/20..24 on it is expected to leave most edits unmatched.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from pipeline import mvcadio  # noqa: E402

NS, NR, NC = 36, 500, 400          # slices, rows, columns
DZ = 1.5                           # um per slice
RAMP = 1.6                         # um, soft edge width


def to_image(X):
    """model um -> (slice, row, col) in pixels (inverse of x = col + 10.5, y = slice*1.5 + 9, z = 509.5 - row)."""
    X = np.asarray(X, float)
    return np.c_[(X[:, 1] - 9) / DZ, 509.5 - X[:, 2], X[:, 0] - 10.5]


def main(out):
    data, _ = mvcadio.to_stage(HERE / 'InVivo1.mvcad', labels=False)
    P = np.asarray(data['points'], float).reshape(-1, 3)
    F = np.full((NS, NR, NC), -9.0, np.float32)           # max over tubes of (radius - distance), um
    step = np.array([DZ, 1.0, 1.0])
    for s in data['segments']:
        Q = to_image(P[s['p']]) * step                    # um, (depth, row, col)
        r = 0.5 * float(s.get('d') or 5.0)
        L = np.linalg.norm(np.diff(Q, axis=0), axis=1)
        t = np.r_[0, np.cumsum(L)]
        S = np.c_[[np.interp(np.arange(0, t[-1] + 0.25, 0.25), t, Q[:, k]) for k in range(3)]].T
        m = r + RAMP
        for c in S:
            lo = np.maximum(np.floor((c - m) / step).astype(int), 0)
            hi = np.minimum(np.ceil((c + m) / step).astype(int) + 1, [NS, NR, NC])
            if (hi <= lo).any():
                continue
            g = np.ogrid[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]]
            d = np.sqrt(((g[0] * DZ) - c[0]) ** 2 + (g[1] - c[1]) ** 2 + (g[2] - c[2]) ** 2)
            box = F[lo[0]:hi[0], lo[1]:hi[1], lo[2]:hi[2]]
            np.maximum(box, (r - d).astype(np.float32), out=box)
    v = np.clip(0.5 + F / RAMP, 0, 1)
    img = (np.round(v * 10) * 25.5).round().astype(np.uint8)      # 11 grey levels, 0..255
    import tifffile
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for k in range(NS):
        tifffile.imwrite(out / f'Z{1407 + k}_ch02.tif', img[k])
    print(f'{NS} slices to {out}; vessel share {float((v >= 0.5).mean()):.3f}; levels {len(np.unique(img))}')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
