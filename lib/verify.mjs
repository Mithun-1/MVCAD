// `node mvcad.mjs verify <case>`: checks the full build that `build` wrote, against docs/HOW_TO_BUILD_GEOMETRY.md
// ("Checks and limits"). Reads the binary surface (<name>.surf), the .mvcad it came from and, when the pipeline
// made the case, work/. Writes model/full/verify.json.
import { closeSync, existsSync, openSync, readFileSync, readSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { writeJson } from './case.mjs';
import { CLEARANCE, closeVessels } from './clearance.mjs';
import { readFlags } from './flags.mjs';
import { sliceReviewState, sliceReviewText } from './sliceReview.mjs';
import { openProject } from './network.mjs';
import { networkInput, pointReferenceKey, suppressedFeatures } from './networkInput.mjs';

const FACE = [null, [0, 0], [0, 1], [1, 0], [1, 1], [2, 0], [2, 1]]; // Xmin, Xmax, Ymin, ...: axis, side

export function readSurf(path) {
  const fd = openSync(path, 'r');
  let at = 0;
  const take = (array) => {
    const bytes = new Uint8Array(array.buffer);
    for (let k = 0; k < bytes.length; ) {
      const n = readSync(fd, bytes, k, Math.min(bytes.length - k, 2 ** 30), at);
      if (!n) throw new Error(`${path} is cut short`);
      k += n;
      at += n;
    }
    return array;
  };
  try {
    if (Buffer.from(take(new Uint8Array(8))).toString('latin1') !== 'MVSURF1\n') throw new Error(`${path} is not a surface file`);
    const [nodes, triangles, openings, ringNodes] = Array.from(take(new BigInt64Array(4)), Number);
    const X = take(new Float64Array(3 * nodes)),
      centres = take(new Float64Array(4 * openings)),
      heads = take(new Int32Array(4 * openings)),
      T = take(new Int32Array(3 * triangles)),
      R = take(new Int32Array(ringNodes));
    let q = 0;
    const rings = Array.from({ length: openings }, (_, i) => ({
      face: heads[4 * i],
      centre: Array.from(centres.subarray(4 * i, 4 * i + 3)),
      area: centres[4 * i + 3],
      nodes: R.subarray(q, (q += heads[4 * i + 1])),
    }));
    return { X, T, openings: rings };
  } finally {
    closeSync(fd);
  }
}

// Every inner side is used once in each direction; a side used once must be on the rim of one opening.
export function surfaceTopology({ X, T, openings }) {
  const n = X.length / 3,
    rim = new Int32Array(n);
  openings.forEach((o, i) => o.nodes.forEach((v) => (rim[v] = i + 1)));
  const start = new Uint32Array(n + 1);
  const each = (fn) => {
    for (let t = 0; t < T.length; t += 3)
      for (let k = 0; k < 3; k++) {
        const a = T[t + k],
          b = T[t + ((k + 1) % 3)];
        if (a < b) fn(a, b, 0);
        else fn(b, a, 1);
      }
  };
  each((a) => start[a + 1]++);
  for (let v = 0; v < n; v++) start[v + 1] += start[v];
  const other = new Uint32Array(T.length),
    next = start.slice();
  each((a, b, back) => (other[next[a]++] = b * 2 + back));
  let edges = 0,
    wrong = 0,
    turned = 0,
    torn = 0,
    used = 0;
  const seen = new Uint8Array(n);
  for (const v of T) seen[v] = 1;
  for (const s of seen) used += s;
  for (let v = 0; v < n; v++) {
    const side = other.subarray(start[v], start[v + 1]).sort();
    for (let i = 0; i < side.length; ) {
      let j = i + 1;
      while (j < side.length && side[j] >>> 1 === side[i] >>> 1) j++;
      edges++;
      if (j - i === 1) {
        if (!rim[v] || rim[v] !== rim[side[i] >>> 1]) torn++;
      } else if (j - i > 2) wrong++;
      else if (side[i] === side[i + 1]) turned++;
      i = j;
    }
  }
  return { edges, wrong, turned, torn, euler: used - edges + T.length / 3 };
}

// Volume inside the wall and the opening caps; positive when the triangles face outward.
function volume({ X, T, openings }, box) {
  let v = 0;
  for (let t = 0; t < T.length; t += 3) {
    const a = 3 * T[t],
      b = 3 * T[t + 1],
      c = 3 * T[t + 2];
    v +=
      X[a] * (X[b + 1] * X[c + 2] - X[b + 2] * X[c + 1]) +
      X[a + 1] * (X[b + 2] * X[c] - X[b] * X[c + 2]) +
      X[a + 2] * (X[b] * X[c + 1] - X[b + 1] * X[c]);
  }
  v /= 6;
  for (const o of openings) {
    const [axis, side] = FACE[o.face];
    if (side) v += (o.area * box[axis]) / 3;
  }
  return v;
}

// Pairs of triangles that cut through each other: walls that cross. Triangles that share a corner are skipped.
export function crossingWalls({ X, T }) {
  const n = T.length / 3;
  let longest = 0;
  for (let t = 0; t < T.length; t += 3)
    for (let k = 0; k < 3; k++) {
      const a = 3 * T[t + k],
        b = 3 * T[t + ((k + 1) % 3)];
      longest = Math.max(longest, (X[a] - X[b]) ** 2 + (X[a + 1] - X[b + 1]) ** 2 + (X[a + 2] - X[b + 2]) ** 2);
    }
  // two triangles that touch have centres less than 4/3 of the longest side apart: they are in neighbour cells
  const cell = 1.34 * Math.sqrt(longest),
    bits = Math.min(28, Math.ceil(Math.log2(n + 1)) + 1),
    head = new Int32Array(2 ** bits).fill(-1),
    next = new Int32Array(n);
  const slot = (i, j, k) => (Math.imul(i, 73856093) ^ Math.imul(j, 19349663) ^ Math.imul(k, 83492791)) >>> (32 - bits);
  const at = (t, k) => Math.floor((X[3 * T[3 * t] + k] + X[3 * T[3 * t + 1] + k] + X[3 * T[3 * t + 2] + k]) / 3 / cell);
  // does side p-q pass through triangle a, b, c?
  const cuts = (p, q, a, b, c) => {
    const dx = X[q] - X[p], dy = X[q + 1] - X[p + 1], dz = X[q + 2] - X[p + 2];
    const ux = X[b] - X[a], uy = X[b + 1] - X[a + 1], uz = X[b + 2] - X[a + 2];
    const vx = X[c] - X[a], vy = X[c + 1] - X[a + 1], vz = X[c + 2] - X[a + 2];
    const hx = dy * vz - dz * vy, hy = dz * vx - dx * vz, hz = dx * vy - dy * vx;
    const det = ux * hx + uy * hy + uz * hz;
    if (Math.abs(det) < 1e-14) return false;
    const sx = X[p] - X[a], sy = X[p + 1] - X[a + 1], sz = X[p + 2] - X[a + 2];
    const u = (sx * hx + sy * hy + sz * hz) / det;
    if (u < 0 || u > 1) return false;
    const gx = sy * uz - sz * uy, gy = sz * ux - sx * uz, gz = sx * uy - sy * ux;
    const v = (dx * gx + dy * gy + dz * gz) / det;
    if (v < 0 || u + v > 1) return false;
    const w = (vx * gx + vy * gy + vz * gz) / det;
    return w >= 0 && w <= 1;
  };
  let pairs = 0;
  const places = [];
  // each triangle is compared with the ones already in the table, so every pair is seen once
  for (let t = 0; t < n; t++) {
    const a = T[3 * t], b = T[3 * t + 1], c = T[3 * t + 2];
    const A = 3 * a, B = 3 * b, C = 3 * c;
    const x0 = Math.min(X[A], X[B], X[C]), x1 = Math.max(X[A], X[B], X[C]);
    const y0 = Math.min(X[A + 1], X[B + 1], X[C + 1]), y1 = Math.max(X[A + 1], X[B + 1], X[C + 1]);
    const z0 = Math.min(X[A + 2], X[B + 2], X[C + 2]), z1 = Math.max(X[A + 2], X[B + 2], X[C + 2]);
    const ci = at(t, 0), cj = at(t, 1), ck = at(t, 2);
    for (let i = ci - 1; i <= ci + 1; i++)
      for (let j = cj - 1; j <= cj + 1; j++)
        for (let k = ck - 1; k <= ck + 1; k++)
          for (let o = head[slot(i, j, k)]; o >= 0; o = next[o]) {
            const d = T[3 * o], e = T[3 * o + 1], f = T[3 * o + 2];
            const D = 3 * d, E = 3 * e, F = 3 * f;
            if ((X[D] > x1 && X[E] > x1 && X[F] > x1) || (X[D] < x0 && X[E] < x0 && X[F] < x0)) continue;
            if ((X[D + 1] > y1 && X[E + 1] > y1 && X[F + 1] > y1) || (X[D + 1] < y0 && X[E + 1] < y0 && X[F + 1] < y0)) continue;
            if ((X[D + 2] > z1 && X[E + 2] > z1 && X[F + 2] > z1) || (X[D + 2] < z0 && X[E + 2] < z0 && X[F + 2] < z0)) continue;
            if (a === d || a === e || a === f || b === d || b === e || b === f || c === d || c === e || c === f) continue;
            if (at(o, 0) !== i || at(o, 1) !== j || at(o, 2) !== k) continue; // another cell with the same slot
            if (cuts(A, B, D, E, F) || cuts(B, C, D, E, F) || cuts(C, A, D, E, F) || cuts(D, E, A, B, C) || cuts(E, F, A, B, C) || cuts(F, D, A, B, C)) {
              pairs++;
              if (places.length < 20) places.push([X[A], X[A + 1], X[A + 2]].map((v) => Math.round(v * 100) / 100));
            }
          }
    const own = slot(ci, cj, ck);
    next[t] = head[own];
    head[own] = t;
  }
  return { pairs, places };
}

// The vessel graph of a project: V and E between junctions and ends, open ends, dead ends, separate pieces.
export function projectGraph(doc) {
  const suppressed = suppressedFeatures(doc),
    curves = doc.curves.filter((c) => !suppressed.has(c.id)),
    keys = curves.map((c) => c.nodes.map((n) => pointReferenceKey(n.point)));
  const uses = new Map(),
    parent = new Map();
  for (const list of keys) for (const k of new Set(list)) uses.set(k, (uses.get(k) ?? 0) + 1);
  const find = (k) => {
    while (parent.has(k) && parent.get(k) !== k) k = parent.get(k);
    return k;
  };
  const V = new Set();
  let E = 0,
    ends = 0;
  for (const list of keys) {
    const stops = list.filter((k, i) => i === 0 || i === list.length - 1 || uses.get(k) > 1);
    for (const k of stops) if (!V.has(k)) V.add(k), parent.set(k, k);
    E += stops.length - 1;
    for (let i = 1; i < stops.length; i++) parent.set(find(stops[i]), find(stops[0]));
    for (const k of [list[0], list.at(-1)]) if (uses.get(k) === 1) ends++;
  }
  const openings = networkInput(doc).openings.length;
  const pieces = new Set([...V].map(find)).size;
  return { V: V.size, E, openings, dead: ends - openings, pieces, euler: 2 * (V.size - E) - openings };
}

// How much of the centerline lies on the vessel mask of step 01, against copies shifted 10 um sideways.
function onMask(dir, doc) {
  const npy = join(dir, 'work', 'mask.npy'),
    info = join(dir, 'work', 'volume.json');
  if (!existsSync(npy) || !existsSync(info)) return null;
  const data = readFileSync(npy),
    head = data.readUInt16LE(8),
    text = data.toString('latin1', 10, 10 + head);
  const shape = /'shape': \(([^)]*)\)/.exec(text)?.[1].split(',').map(Number).slice(0, 3);
  if (!/'descr': '\|(b1|u1)'/.test(text) || !/'fortran_order': False/.test(text) || shape?.length !== 3) return null;
  const { vol_to_model: M } = JSON.parse(readFileSync(info, 'utf8'));
  // M is a signed axis permutation on 1 um cubes, so its inverse is its transpose
  const inverse = (p) => [0, 1, 2].map((k) => [0, 1, 2].reduce((s, m) => s + M[m][k] * (p[m] - M[m][3]), 0));
  const share = (dr, dc) => {
    let inside = 0,
      hit = 0;
    for (const set of doc.pointSets)
      for (const p of set.points) {
        const v = inverse([p.x, p.y, p.z]);
        const [d, r, c] = [Math.round(v[0]), Math.round(v[1] + dr), Math.round(v[2] + dc)];
        if (d < 0 || r < 0 || c < 0 || d >= shape[0] || r >= shape[1] || c >= shape[2]) continue;
        inside++;
        hit += data[10 + head + (d * shape[1] + r) * shape[2] + c] ? 1 : 0;
      }
    return inside ? hit / inside : 0;
  };
  return { on: share(0, 0), shifted: (share(10, 0) + share(-10, 0) + share(0, 10) + share(0, -10)) / 4 };
}

export async function verifyCase(folder) {
  const dir = resolve(folder);
  const checks = [];
  const add = (name, ok, value, limit) => checks.push({ name, result: ok === null ? 'look' : ok ? 'pass' : 'fail', value, limit });
  const read = (path) => (existsSync(join(dir, path)) ? JSON.parse(readFileSync(join(dir, path), 'utf8')) : null);
  const c = read('case.json'),
    status = read('model/full/build_status.json');
  if (!c) throw new Error(`${dir} is not a case folder`);
  if (status?.state !== 'done')
    throw new Error(`There is no finished full build (state ${status?.state ?? 'idle'}). Run: node mvcad.mjs build <case> --background`);
  const file = (key) => resolve(dir, status.outputs[key]);
  const model = resolve(dir, status.input.model);
  const same = status.input.model === c.model && JSON.stringify(status.input.domain) === JSON.stringify(c.domain);
  const fresh = existsSync(model) && statSync(model).mtimeMs <= Date.parse(status.started) + 1000;
  add('Build is of the current model and domain', same && fresh, same ? (fresh ? 'yes' : 'the model changed after the build') : 'case.json changed after the build', 'must be');
  const doc = await openProject(model),
    graph = projectGraph(doc),
    s = status.summary,
    surf = readSurf(file('surf')),
    topology = surfaceTopology(surf),
    box = networkInput(doc).box;

  add('Closed wall: sides shared by 3 or more triangles', topology.wrong === 0, topology.wrong, 0);
  add('Triangles all face one way', topology.turned === 0, topology.turned, 0);
  add('Open sides that are not on an opening', topology.torn === 0, topology.torn, 0);
  const crossing = crossingWalls(surf);
  add('Pairs of triangles that cut through each other', crossing.pairs === 0, crossing.pairs + (crossing.pairs ? `, near ${crossing.places.slice(0, 3).map((p) => `[${p.join(', ')}]`).join(' ')}` : ''), 0);
  const inside = volume(surf, box);
  add('Triangles face outward (enclosed volume, µm³)', inside > 0, Math.round(inside), 'above 0');
  add('Mean triangle side, µm', s.meanSide <= 0.4056, s.meanSide, 'at most 0.4056');
  add('Triangle angles, degrees', s.angles[0] > 20, `${s.angles[0]} to ${s.angles[1]}`, 'smallest above 20');
  add('Openings', surf.openings.length === graph.openings, surf.openings.length, `${graph.openings} in the model`);
  let off = 0,
    oval = 1;
  for (const o of surf.openings) {
    const [axis, side] = FACE[o.face];
    let lo = Infinity,
      hi = 0;
    for (const v of o.nodes) {
      off = Math.max(off, Math.abs(surf.X[3 * v + axis] - side * box[axis]));
      const r = Math.hypot(...[0, 1, 2].map((k) => surf.X[3 * v + k] - o.centre[k]));
      lo = Math.min(lo, r);
      hi = Math.max(hi, r);
    }
    oval = Math.max(oval, hi / lo);
  }
  add('Openings flush with the box faces, µm off', off < 1e-6, off, 0);
  add('Openings round (largest / smallest rim radius)', oval <= 1.1 || null, Number(oval.toFixed(3)), 'at most 1.10');
  add('Vessels that end inside the box', graph.dead === 0, graph.dead, 0);
  const near = closeVessels(doc, CLEARANCE - 0.05); // the project keeps fewer points than the pipeline moved apart
  add(
    `Places where two vessels are closer than ${CLEARANCE} µm`,
    near.length === 0,
    near.length + (near.length ? `, closest ${near[0].gap} µm; all of them are in verify.json` : ''),
    0,
  );
  add('Separate pieces', s.pieces === graph.pieces, s.pieces, `${graph.pieces} in the model`);
  const loops = (topology.euler - graph.euler) / 2;
  add(
    'Euler number',
    loops === 0 ? true : loops > 0 ? null : false,
    `${topology.euler}${loops > 0 ? `: ${loops} small loop(s) filled in, see "The Euler number"` : loops < 0 ? ': extra holes or bridges between walls' : ''}`,
    `${graph.euler} for the vessel graph`,
  );
  const zone = /ZONE N=(\d+),E=(\d+)/.exec(readFirst(file('tecplot')));
  add('Tecplot file has the same nodes and triangles', Number(zone?.[1]) === surf.X.length / 3 && Number(zone?.[2]) === surf.T.length / 3, zone ? `${zone[1]} and ${zone[2]}` : 'no ZONE line', `${surf.X.length / 3} and ${surf.T.length / 3}`);

  const steps = read('work/checks.json');
  if (steps) {
    const tight = Math.min(...steps.bends.map((b) => b.ratio));
    add('Tightest bend radius / vessel radius', tight > 1.3, steps.bends.length ? tight : 'no bends', 'above 1.3');
    // step 11 moves the pairs step 10 found, and counts what is left
    const spread = read('stages/stages.json')?.stages.find((s) => s.id === '11_spread' && s.status === 'done');
    const close = spread?.stats?.still_close ?? steps.margins.length;
    add('Opening pairs closer than rim + 2 µm', close === 0, close, 0);
    if (steps.doubled) add('Places where one lumen may be drawn twice (step 10)', steps.doubled.length === 0 || null, steps.doubled.length, '0, or each one checked on the slices');
  } else add('Bends and room between openings', null, 'no work/checks.json', 'run step 10, or check by hand');
  const audit = read('work/audit.json');
  if (audit) add('Crossings the audit still wants to fix', audit.counts.proposed_edits === 0 && !audit.counts.stuck ? true : null, `${audit.counts.proposed_edits} proposed, ${audit.counts.stuck} stuck`, '0, or each one explained');
  else add('Crossing audit', null, 'not run', 'run step 07, or look at every junction by eye');
  const edits = read('work/edits_report.json');
  if (edits) {
    const refused = edits.failed.filter((e) => e.refused).length,
      unused = edits.failed.length - refused;
    add('Delete edits refused (two vessels about as near)', refused === 0, refused + (refused ? ': see work/edits_report.json' : ''), '0: move the point or add "force": true');
    add('Edits that found nothing to act on', unused === 0 || null, unused, '0, or each one explained (old edit files)');
  }
  const drops = read('stages/stages.json')?.stages.find((s) => s.id === '09_centerlines')?.stats?.drop_links_unused;
  if (drops) add('drop_links entries that matched no link', null, drops, '0, or each one explained');
  const image = onMask(dir, doc);
  if (image) add('Centerline on the vessel mask', image.on >= 0.95 || null, `${(100 * image.on).toFixed(1)}%, against ${(100 * image.shifted).toFixed(1)}% shifted 10 µm`, 'above 95%, far above the shifted copy');
  else add('Centerline on the vessel mask', null, 'no work/mask.npy', 'compare with the image by eye');
  const flags = readFlags(dir).flags,
    open = flags.filter((f) => f.status === 'open').length,
    waiting = flags.filter((f) => f.status === 'addressed').length;
  add('Flags', open ? false : waiting ? null : true, `${open} open, ${waiting} waiting for the human`, 'none left');
  const slices = sliceReviewState(dir);
  if (slices) add('Vessels checked on their raw slices', slices.complete || null, sliceReviewText(slices), 'every vessel decided (tools/slice_review.py)');

  const result = {
    state: checks.some((k) => k.result === 'fail') ? 'failed' : checks.some((k) => k.result === 'look') ? 'look' : 'passed',
    checked: new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
    build_started: status.started,
    checks,
    ...(near.length ? { close_vessels: near } : {}),
    not_checked: ['Whether every connection is real. The audit finds the shapes of false ones; the human decides in the viewer.'],
  };
  await writeJson(join(dir, 'model', 'full', 'verify.json'), result);
  return result;
}

function readFirst(path, bytes = 1000) {
  const fd = openSync(path, 'r');
  try {
    const b = Buffer.alloc(bytes);
    return b.toString('utf8', 0, readSync(fd, b, 0, bytes, 0));
  } finally {
    closeSync(fd);
  }
}
