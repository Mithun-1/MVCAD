"""Compare a finished synthetic case with its ground truth.

    python examples/synthetic/evaluate.py CASE TRUTH.json

Prints and writes CASE/work/evaluation.json: centerline distance to the truth, coverage, junctions, openings,
diameters per vessel class, whether each planted crossing and the blob was flagged by the audit (accepted edits)
and is free of junctions in the final model, and that the near miss was left alone.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pipeline.common import Case, load  # noqa: E402
from pipeline.edits import load_file  # noqa: E402


def dense(P, h=0.5):
    P = np.asarray(P, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    u = np.arange(0, s[-1] + 1e-9, h)
    return np.c_[tuple(np.interp(u, s, P[:, k]) for k in range(3))]


def main(case_dir, truth_path):
    case = Case(case_dir)
    fr = case.frame()
    T = json.loads(Path(truth_path).read_text(encoding='utf-8'))
    mf = case.w('model_spread.npz') if case.w('model_spread.npz').exists() else case.w('model.npz')
    M = load(mf)
    P, off, runs, D, J = M['P'], M['off'], M['runs'], M['D'], M['J']
    lo, hi = np.array(M['box_min']), np.array(M['box_max'])
    # truth points inside the image region only (the model extrapolates to the faces)
    tv = [(v, dense(v['points'])) for v in T['vessels']]
    TP = np.vstack([p for _, p in tv])
    TD = np.concatenate([np.full(len(p), v['d']) for v, p in tv])
    TL = np.concatenate([np.full(len(p), v['label']) for v, p in tv])
    mp, md = [], []
    for c, a, b, q in runs.tolist():
        p = dense(P[off[c] + a:off[c] + b + 1])
        mp.append(p)
        md.append(np.full(len(p), D[q]))
    MP = np.vstack(mp)
    MD = np.concatenate(md)
    box = fr.to_model(np.array([[0, 0, 0], np.array(json.loads(case.w('volume.json').read_text())['shape']) - 1.0]))
    blo, bhi = box.min(0), box.max(0)
    inside = ((MP >= blo + 3) & (MP <= bhi - 3)).all(1)
    d_m2t, i_m2t = cKDTree(TP).query(MP)
    d_t2m, i_t2m = cKDTree(MP).query(TP)
    t_in = ((TP >= blo + 3) & (TP <= bhi - 3)).all(1)
    cover = float((d_t2m[t_in] < np.maximum(TD[t_in] / 2, 2.0)).mean())
    out = dict(model=mf.name,
               centerline_to_truth_um=dict(median=round(float(np.median(d_m2t[inside])), 3), p95=round(float(np.percentile(d_m2t[inside], 95)), 3),
                                           max=round(float(d_m2t[inside].max()), 3)),
               truth_covered_fraction=round(cover, 4),
               model_length_mm=round(float(sum(np.linalg.norm(np.diff(p, axis=0), axis=1).sum() for p in mp)) / 1000, 3),
               truth_length_mm=round(float(sum(np.linalg.norm(np.diff(p, axis=0), axis=1).sum() for _, p in tv)) / 1000, 3))
    # diameters: model D vs truth D at matched places, per class
    dd = {}
    for lab in 'AVC':
        k = inside & (TL[i_m2t] == lab) & (d_m2t < 2)
        if k.any():
            r = MD[k] / TD[i_m2t[k]]
            dd[lab] = dict(model_over_truth_median=round(float(np.median(r)), 3), p5=round(float(np.percentile(r, 5)), 3), p95=round(float(np.percentile(r, 95)), 3))
    out['diameter_ratio'] = dd
    # junctions and openings
    jx = {}
    for j, c, s, k in J.tolist():
        jx[j] = P[off[c] + s]
    JX = np.array(list(jx.values())).reshape(-1, 3)
    TJ = np.array(T['junctions'])
    dj = cKDTree(JX).query(TJ)[0] if len(JX) else np.full(len(TJ), np.inf)
    extra = cKDTree(TJ).query(JX)[0] if len(JX) else np.zeros(0)
    out['junctions'] = dict(model=len(JX), truth=len(TJ), truth_found_within_6um=int((dj < 6).sum()), model_extra_over_6um=int((extra >= 6).sum()),
                            truth_offset_median_um=round(float(np.median(dj)), 2))
    out['openings'] = dict(model=int(len(M['open'])))
    # planted problems: flagged by an accepted audit edit, and no junction there in the final model
    acc = [e for f in case.edit_files() for e in load_file(f, fr)]
    marks = []
    for e in acc:
        if 'at' in e:
            marks.append(fr.to_model(np.array(e['at'])))
        if 'ends' in e:
            marks.append(fr.to_model(np.mean(np.array(e['ends']), 0)))
    marks = np.array(marks).reshape(-1, 3)
    pl = []
    for p in T['planted']:
        at = np.array(p['at'])
        fl = bool(len(marks)) and float(np.linalg.norm(marks - at, axis=1).min()) < 12
        nj = int((np.linalg.norm(JX - at, axis=1) < 8).sum()) if len(JX) else 0
        ok = (fl and nj == 0) if p['kind'] in ('crossing', 'blob') else (not fl and nj == 0) if p['kind'] == 'near-miss' else None
        if p['kind'] == 'artifact':
            near = float(cKDTree(MP).query(at)[0])
            ok = near > 6
            pl.append(dict(name=p['name'], kind=p['kind'], model_distance_um=round(near, 1), ok=ok))
            continue
        pl.append(dict(name=p['name'], kind=p['kind'], flagged=fl, junctions_within_8um=nj, ok=ok))
    out['planted'] = pl
    # true openings: every vessel end on the image edge
    ends = sum(1 for v in T['vessels'] for p in (v['points'][0], v['points'][-1])
               if min(np.min(np.abs(np.array(p) - blo)), np.min(np.abs(np.array(p) - bhi))) < 1.5)
    out['openings']['truth'] = ends
    case.w('evaluation.json').write_text(json.dumps(out, indent=1), encoding='utf-8')
    print(json.dumps(out, indent=1))
    return out


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
