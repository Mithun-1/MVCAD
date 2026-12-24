// How far the slice review is (tools/slice_review.py): every vessel of the latest centerline stage looked at on its raw
// slices and decided keep / correct / remove. The Python tool writes the count into review/slice_review.json.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

export const SLICE_REVIEW_FILE = 'review/slice_review.json';

const readJson = (path) => {
  try {
    return JSON.parse(readFileSync(path, 'utf8'));
  } catch {
    return null;
  }
};

// { stage, vessels, decided, doubtful_open, fresh, complete } or null when there is no centerline stage or no stack
export function sliceReviewState(dir, stages = readJson(join(dir, 'stages', 'stages.json'))?.stages ?? []) {
  const latest = stages.filter((s) => s.kind === 'centerlines' && s.file && s.status === 'done').at(-1);
  if (!latest || !existsSync(join(dir, 'reference', 'stack', 'stack.json'))) return null;
  const p = readJson(join(dir, SLICE_REVIEW_FILE))?.progress;
  const fresh = !!p && p.stage === latest.id && (p.stage_updated ?? null) === (latest.updated ?? null);
  return {
    stage: latest.id,
    vessels: fresh ? p.vessels : null,
    decided: fresh ? p.decided : null,
    doubtful_open: fresh ? p.doubtful_open : null,
    remove: fresh ? p.remove : null,
    correct: fresh ? p.correct : null,
    fresh,
    complete: fresh && p.vessels > 0 && p.decided >= p.vessels,
  };
}

export function sliceReviewText(r) {
  if (!r) return 'no centerline stage on a TIFF stack yet';
  if (!r.fresh) return `not done on ${r.stage}`;
  return `${r.decided} of ${r.vessels} vessels of ${r.stage} decided${r.doubtful_open ? `, ${r.doubtful_open} doubtful ones open` : ''}`;
}
