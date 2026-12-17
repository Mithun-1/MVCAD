# Download the SSp crop of the Kim lab STPT vessel channel (ch2) with HTTP multi-range reads.
# Output: raw/crop.npy  uint16 (slice, row, col), slices S0..S1, rows R0..R1, cols C0..C1 (end exclusive).
import os, sys, re, json, threading, urllib.request, numpy as np
from concurrent.futures import ThreadPoolExecutor, as_completed

URL = ('https://download.brainimagelibrary.org/82/0a/820aec4a2b25b348/'
       '20191212_UC_U504_C57J_FITC-fill_M_p67_optical/ch2/Z{:d}_ch02.tif')
W, OFF, SIZE = 11978, 164, 194642664
S0, S1 = 1404, 1656
R0, R1 = 1780, 3460
C0, C1 = 1580, 3230
NR, NC = R1 - R0, C1 - C0
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
OUT = os.path.join(ROOT, 'raw', 'crop.npy')
DONE = os.path.join(ROOT, 'raw', 'done.json')
BLK = 120

def get(sl, r0, r1):
    rngs = []
    for r in range(r0, r1):
        a = OFF + 2 * (r * W + C0)
        rngs.append(f'{a}-{a + 2 * NC - 1}')
    req = urllib.request.Request(URL.format(sl), headers={'Range': 'bytes=' + ','.join(rngs)})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=120) as f:
                ct = f.headers['Content-Type']; body = f.read()
            break
        except Exception as e:
            if attempt == 5: raise
            import time; time.sleep(2 ** attempt)
    out = np.empty((r1 - r0, NC), np.uint16)
    if 'multipart' not in ct:
        raise RuntimeError('not multipart: ' + ct)
    bnd = ('--' + ct.split('boundary=')[1].strip()).encode()
    parts = body.split(bnd)
    got = 0
    for p in parts:
        m = re.search(rb'Content-Range: bytes (\d+)-(\d+)/(\d+)\r\n\r\n', p)
        if not m: continue
        a, b, tot = map(int, m.groups())
        if tot != SIZE: raise RuntimeError(f'slice {sl} size {tot}')
        data = p[m.end():m.end() + (b - a + 1)]
        r = (a - OFF) // 2 // W
        out[r - r0] = np.frombuffer(data, '>u2')
        got += 1
    if got != r1 - r0: raise RuntimeError(f'slice {sl} rows {r0}: got {got}')
    return out

def main():
    shape = (S1 - S0, NR, NC)
    if os.path.exists(OUT):
        arr = np.load(OUT, mmap_mode='r+')
    else:
        arr = np.lib.format.open_memmap(OUT, 'w+', np.uint16, shape)
    done = set(json.load(open(DONE))) if os.path.exists(DONE) else set()
    jobs = [(s, r) for s in range(S0, S1) for r in range(R0, R1, BLK) if f'{s}_{r}' not in done]
    lock = threading.Lock(); n = 0
    with ThreadPoolExecutor(24) as ex:
        fut = {ex.submit(get, s, r, min(r + BLK, R1)): (s, r) for s, r in jobs}
        for f in as_completed(fut):
            s, r = fut[f]
            blk = f.result()
            arr[s - S0, r - R0:r - R0 + blk.shape[0]] = blk
            with lock:
                done.add(f'{s}_{r}'); n += 1
                if n % 200 == 0:
                    arr.flush(); json.dump(sorted(done), open(DONE, 'w'))
                    print(n, len(jobs), flush=True)
    arr.flush(); json.dump(sorted(done), open(DONE, 'w'))
    print('done', shape)

if __name__ == '__main__':
    main()
