"""Download the raw Kim lab STPT slices for one box, cropped, from the Brain Image Library.

    python examples/kimlab_1mm/fetch_raw.py examples/kimlab_1mm/boxB_frame.json OUT_DIR [--workers 6]

Reads `raw_bbox` (cols, rows, slices) and `source` from the frame file and writes OUT_DIR/Z{slice:04d}.npy
(uint16, rows x cols). Each TIFF's header is read first (byte order, strip offsets), then only the rows of the
box are fetched with HTTP range requests; when the server accepts several ranges in one request only the
columns of the box come over the wire. Slices already in OUT_DIR are skipped, so it can be run again after a
break. Only the standard library and numpy.

    python examples/kimlab_1mm/fetch_raw.py FRAME OUT_DIR --local TIFF_DIR

crops whole slices that are already on disk instead (e.g. a copy of the data from another share, where the
TIFFs may be compressed): TIFF_DIR holds files named like the source (Z1550_ch02.tif). Needs tifffile.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import re
import struct
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

UA = {'User-Agent': 'mvcad-fetch/1.0'}


def get(url, rng, timeout=300):
    req = urllib.request.Request(url, headers={**UA, 'Range': 'bytes=' + rng})
    for k in range(6):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.headers.get('Content-Type', ''), r.read()
        except Exception as e:  # network hiccups: back off and try again
            if k == 5:
                raise
            print(f'  retry {k + 1} {url[-16:]} {rng[:30]}: {e}', flush=True)
            time.sleep(5 * (k + 1))


def tiff_layout(url):
    """(width, height, byte order, bytes per sample, row offset function) for an uncompressed grey TIFF"""
    _, _, h = get(url, '0-65535')
    bo = '>' if h[:2] == b'MM' else '<'
    (ifd,) = struct.unpack(bo + 'I', h[4:8])
    if ifd + 2 > len(h):
        _, _, h2 = get(url, f'{ifd}-{ifd + 65535}')
        h, base = h2, ifd
    else:
        base = 0
    (n,) = struct.unpack(bo + 'H', h[ifd - base:ifd - base + 2])
    tags = {}
    size = {1: 1, 2: 1, 3: 2, 4: 4, 16: 8}
    for i in range(n):
        e = h[ifd - base + 2 + 12 * i: ifd - base + 14 + 12 * i]
        tag, typ, cnt = struct.unpack(bo + 'HHI', e[:8])
        fmt = {3: 'H', 4: 'I', 16: 'Q'}.get(typ)
        nbytes = size.get(typ, 1) * cnt
        if fmt is None:
            continue
        if nbytes <= 4:
            vals = struct.unpack(bo + fmt * cnt, e[8:8 + nbytes])
        else:
            (off,) = struct.unpack(bo + 'I', e[8:12])
            if off - base + nbytes <= len(h) and off >= base:
                raw = h[off - base: off - base + nbytes]
            else:
                _, _, raw = get(url, f'{off}-{off + nbytes - 1}')
            vals = struct.unpack(bo + fmt * cnt, raw)
        tags[tag] = vals
    W, H = tags[256][0], tags[257][0]
    bps = tags.get(258, (16,))[0] // 8
    if tags.get(259, (1,))[0] != 1:
        raise RuntimeError(f'{url}: compressed TIFF, not supported')
    offs = tags[273]
    rps = tags.get(278, (H,))[0]

    def row_offset(r):
        return offs[r // rps] + (r % rps) * W * bps
    return W, H, bo, bps, row_offset


def parse_multipart(ctype, body):
    m = re.search(r'boundary=("?)([^";]+)\1', ctype)
    if not m:
        return None
    sep = b'--' + m.group(2).encode()
    parts = {}
    for chunk in body.split(sep)[1:]:
        if chunk.startswith(b'--'):
            break
        head, _, data = chunk.partition(b'\r\n\r\n')
        cr = re.search(rb'Content-Range:\s*bytes\s+(\d+)-(\d+)', head, re.I)
        if cr:
            a, b = int(cr.group(1)), int(cr.group(2))
            parts[a] = data[:b - a + 1]
    return parts


def fetch_slice(url, c0, c1, r0, r1, multi):
    W, H, bo, bps, roff = tiff_layout(url)
    dt = np.dtype(bo + {1: 'u1', 2: 'u2'}[bps])
    out = np.zeros((r1 - r0, c1 - c0), np.uint16)
    rows = list(range(r0, r1))
    if multi:
        for i in range(0, len(rows), 96):
            blk = rows[i:i + 96]
            rngs = [(roff(r) + c0 * bps, roff(r) + c1 * bps - 1) for r in blk]
            status, ctype, body = get(url, ','.join(f'{a}-{b}' for a, b in rngs))
            parts = parse_multipart(ctype, body) if status == 206 else None
            if not parts or len(parts) != len(blk):
                return None  # the server does not do multi-range: caller falls back
            for j, (r, (a, _)) in enumerate(zip(blk, rngs)):
                out[r - r0] = np.frombuffer(parts[a], dt)
        return out
    # contiguous rows; works when the strip is one block (the usual case for these files)
    a, b = roff(r0), roff(r1 - 1) + W * bps - 1
    if b - a + 1 != (r1 - r0) * W * bps:
        raise RuntimeError('rows are not contiguous in this file; use multi-range')
    _, _, body = get(url, f'{a}-{b}')
    out[:] = np.frombuffer(body, dt).reshape(r1 - r0, W)[:, c0:c1]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('frame')
    ap.add_argument('out')
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--local', help='folder of whole slices already on disk; crop those instead of downloading')
    a = ap.parse_args()
    F = json.load(open(a.frame))
    bb = F['raw_bbox']
    c0, c1 = bb['cols'][0], bb['cols'][1] + 1
    r0, r1 = bb['rows'][0], bb['rows'][1] + 1
    s0, s1 = bb['slices'][0], bb['slices'][1] + 1
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    src = F['source']
    if a.local:
        return crop_local(Path(a.local), src.rsplit('/', 1)[-1], out, c0, c1, r0, r1, s0, s1, a.workers)
    url0 = src.format(n=s0)
    test = fetch_slice(url0, c0, c0 + 8, r0, r0 + 4, True)
    multi = test is not None
    print(f'{s1 - s0} slices, rows {r0}-{r1 - 1}, cols {c0}-{c1 - 1}; multi-range {"yes" if multi else "no (whole rows)"}',
          flush=True)
    t = time.time()

    def job(s):
        f = out / f'Z{s:04d}.npy'
        if f.exists():
            return s, 'had'
        arr = fetch_slice(src.format(n=s), c0, c1, r0, r1, multi)
        if arr is None:
            arr = fetch_slice(src.format(n=s), c0, c1, r0, r1, False)
        tmp = out / f'Z{s:04d}.tmp.npy'
        np.save(tmp, arr)
        os.replace(tmp, f)
        return s, f'p99 {np.percentile(arr, 99):.0f}'
    done = 0
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for s, msg in ex.map(job, range(s0, s1)):
            done += 1
            print(f'Z{s} {msg}  {done}/{s1 - s0}  {time.time() - t:.0f}s', flush=True)
    json.dump(dict(cols=[c0, c1 - 1], rows=[r0, r1 - 1], slices=[s0, s1 - 1], source=src),
              open(out / 'crop.json', 'w'), indent=1)


def crop_local(d, name, out, c0, c1, r0, r1, s0, s1, workers):
    import tifffile
    t = time.time()

    def job(s):
        f = out / f'Z{s:04d}.npy'
        if f.exists():
            return s, 'had'
        p = d / name.format(n=s)
        if not p.exists():
            return s, 'MISSING ' + p.name
        with tifffile.TiffFile(p) as tf:
            page = tf.pages[0]
            if page.shape[0] < r1 or page.shape[1] < c1:
                return s, f'TOO SMALL {page.shape}'
            arr = page.asarray()[r0:r1, c0:c1]
        arr = np.ascontiguousarray(arr, dtype=np.uint16)
        tmp = out / f'Z{s:04d}.tmp.npy'
        np.save(tmp, arr)
        os.replace(tmp, f)
        return s, f'p99 {np.percentile(arr, 99):.0f}'
    bad = 0
    done = 0
    with cf.ThreadPoolExecutor(min(workers, 4)) as ex:
        for s, msg in ex.map(job, range(s0, s1)):
            done += 1
            bad += msg.startswith(('MISSING', 'TOO'))
            print(f'Z{s} {msg}  {done}/{s1 - s0}  {time.time() - t:.0f}s', flush=True)
    json.dump(dict(cols=[c0, c1 - 1], rows=[r0, r1 - 1], slices=[s0, s1 - 1], source=str(d / name)),
              open(out / 'crop.json', 'w'), indent=1)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
