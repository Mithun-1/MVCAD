// node --test tests/viewer/diving.test.mjs
// The diving vessels: reading edits/diving.json, finding their segments by position, where their name tags go.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseCenterlines, pickSegments, segmentColorer, LABEL_COLORS } from '../../viewer/lib/centerlines.js';
import { readDiving, matchDiving, fromTheTop } from '../../viewer/lib/diving.js';
import { placeTags } from '../../viewer/lib/tags.js';
import { divingNetwork } from './make_diving_case.mjs';

// a network from polylines: { name: { path: [[x, y, z], ...], d } }
function network(vessels) {
  const points = [],
    segments = [];
  for (const [id, { path, d = 5 }] of Object.entries(vessels)) segments.push({ id, p: path.map((p) => points.push(...p) / 3 - 1), d });
  return parseCenterlines({ points, segments });
}
const line = (a, b, n = 40) => Array.from({ length: n + 1 }, (_, k) => a.map((v, i) => v + ((b[i] - v) * k) / n));
const vessel = (path, more) => ({ name: 'A1', type: 'A', path, why: '', ...more });
// the segments of each vessel, by name
function matched(cl, vessels) {
  const found = Object.fromEntries(vessels.map((v) => [v.name, []]));
  matchDiving(cl, vessels).forEach((v, i) => v >= 0 && found[vessels[v].name].push(cl.segments[i].id));
  return found;
}

test('edits/diving.json: what is usable is read, and every vessel stays in the list', () => {
  const path = [[0, 0, 9], [0, 0, 5]];
  assert.deepEqual(readDiving({ frame: 'model', vessels: [{ name: 'A1', type: 'A', path, why: 'w' }] }), [{ name: 'A1', type: 'A', path, why: 'w' }]);
  assert.deepEqual(
    readDiving({ vessels: [{ path }, { name: 'V7', type: 'vein', path: [[0, 0, 9], [0, 0, 9], [1, 2], [0, 0, 'x'], [0, 0, 5]] }, { name: 'one point', path: [[0, 0, 9]] }, { name: 'none' }, null] }),
    [
      { name: '1', type: null, path, why: '' },
      { name: 'V7', type: null, path, why: '' },
      { name: 'one point', type: null, path: [[0, 0, 9]], why: '' },
      { name: 'none', type: null, path: [], why: '' },
      { name: '5', type: null, path: [], why: '' },
    ],
    'no name: its number; another type: not decided; bad and repeated points go',
  );
  for (const empty of [null, {}, { vessels: [] }, { vessels: [], missing: true }]) assert.deepEqual(readDiving(empty), []);
  assert.throws(() => readDiving({ frame: 'stack', vessels: [] }), /edits\/diving\.json.*"frame": "model"/);
  assert.throws(() => readDiving({ vessels: { A1: {} } }), /list "vessels"/);
});

test('the segments along a path belong to the vessel, its branches do not', () => {
  for (const spacing of [5, 15, 20]) {
    const { stage, diving, own } = divingNetwork({ spacing });
    assert.deepEqual(matched(parseCenterlines(stage), readDiving(diving)), own, `points ${spacing} µm apart`);
  }
});

test('near is 5 µm or 0.6 diameters, for 70 % of the length, and along the path', () => {
  const path = [[0, 0, 200], [0, 0, 100], [0, 0, 0]];
  const beside = (x, d) => ({ path: line([x, 0, 150], [x, 0, 50]), d });
  const found = (vessels) => matched(network(vessels), [vessel(path)]).A1;
  assert.deepEqual(found({ at4: beside(4, 5), at7: beside(7, 5), wideAt7: beside(7, 14), wideAt9: beside(9, 14) }), ['at4', 'wideAt7']);
  // 100 µm in all, of which so much runs on the path before it turns away
  const leaves = (z) => ({ path: [...line([0, 0, 150], [0, 0, 150 - z]), ...line([0, 0, 150 - z], [100 - z, 0, 150 - z]).slice(1)] });
  assert.deepEqual(found({ most: leaves(75), half: leaves(50) }), ['most']);
  // a short vessel across the path is near it all along, but does not follow it
  assert.deepEqual(found({ across: { path: line([-4, 0, 100], [4, 0, 100]) }, down: { path: line([0, 0, 104], [0, 0, 96]) }, up: { path: line([0, 0, 40], [0, 0, 60]) } }), ['down', 'up']);
});

test('a segment goes to the closest vessel only', () => {
  const at = (x) => [[x, 0, 200], [x, 0, 0]];
  const cl = network({ s1: { path: line([1, 0, 150], [1, 0, 50]) }, s2: { path: line([3, 0, 150], [3, 0, 50]) }, far: { path: line([30, 0, 150], [30, 0, 50]) } });
  assert.deepEqual(matched(cl, [vessel(at(0)), vessel(at(4), { name: 'V1' })]), { A1: ['s1'], V1: ['s2'] });
  for (const nothing of [[], [vessel([]), vessel([[1, 0, 100]])]]) assert.deepEqual([...matchDiving(cl, nothing)], [-1, -1, -1]);
});

test('a bend that a coarse path cuts short stays part of the vessel, a branch there does not', () => {
  // the vessel swings 8 µm to the side between two points of its path
  const points = [[0, 0, 100], [0, 0, 70], [8, 0, 60], [8, 0, 50], [0, 0, 40], [0, 0, 0], [8, 0, 90]].flat();
  const segments = [[0, 1], [1, 2, 3, 4], [4, 5], [2, 6]].map((p, i) => ({ id: ['top', 'bend', 'bottom', 'branch'][i], p, d: 5 }));
  assert.deepEqual(matched(parseCenterlines({ points, segments }), [vessel([[0, 0, 100], [0, 0, 0]])]).A1, ['top', 'bend', 'bottom']);
  // without the lower part it leads nowhere
  assert.deepEqual(matched(parseCenterlines({ points, segments: segments.filter((s) => s.id !== 'bottom') }), [vessel([[0, 0, 100], [0, 0, 0]])]).A1, ['top']);
});

test('the points of a vessel in order from its top end', () => {
  const { stage, diving, own } = divingNetwork({ capillaries: 0 });
  const cl = parseCenterlines(stage),
    [a1] = readDiving(diving);
  const points = fromTheTop(cl, cl.segments.filter((s) => own.A1.includes(s.id)).reverse(), a1);
  const z = points.filter((_, i) => i % 3 === 2);
  assert.equal(z[0], 290);
  assert.equal(z.at(-1), 50);
  assert.ok(z.every((v, i) => !i || v <= z[i - 1] + 1), 'downwards');
});

test('17,000 segments and 60 vessels take well under half a second', () => {
  const { stage, diving, own } = divingNetwork({ capillaries: 17000, step: 1.2 });
  const cl = parseCenterlines(stage);
  const vessels = Array.from({ length: 60 }, (_, k) => readDiving(diving).map((v) => ({ ...v, name: `${v.name}.${k}`, path: v.path.map(([x, y, z]) => [x, y + (k % 20 ? 5 * k - 150 : 0), z]) }))).flat().slice(0, 60);
  let of,
    ms = Infinity; // the best of three: other tests keep the computer busy meanwhile
  for (let run = 0; run < 3; run++) {
    const t0 = performance.now();
    of = matchDiving(cl, vessels);
    ms = Math.min(ms, performance.now() - t0);
  }
  assert.ok(ms < 500, `${ms.toFixed(0)} ms`);
  assert.deepEqual(own.A1.map((id) => vessels[of[cl.byId.get(id).index]].name), own.A1.map(() => 'A1.0'));
});

test('colours and the network of the diving vessels alone', () => {
  const { stage, own } = divingNetwork();
  const cl = parseCenterlines(stage);
  const diving = new Map([['A1', { type: 'A' }], ['V1', { type: 'V' }], ['N1', { type: null }]].flatMap(([name, v]) => own[name].map((id) => [id, v])));
  const hex = (id, options) => `#${segmentColorer(cl, options)(cl.byId.get(id)).getHexString()}`;
  assert.deepEqual([own.A1[0], own.V1[0], own.N1[0], stage.segments.length].map((id) => hex(id, { mode: 'diving', diving })), [LABEL_COLORS.A, LABEL_COLORS.V, LABEL_COLORS.undecided, LABEL_COLORS.C]);
  assert.equal(hex(own.A1[0], { mode: 'diving' }), LABEL_COLORS.null, 'none labelled: as by label');
  const front = pickSegments(cl, cl.segments.filter((s) => diving.has(s.id)));
  assert.deepEqual(front.segments.map((s) => s.id), [...diving.keys()].sort((a, b) => a - b));
  for (const s of front.segments) assert.deepEqual(Array.from(s.p, (p) => [...front.points.subarray(3 * p, 3 * p + 3)]), Array.from(cl.byId.get(s.id).p, (p) => [...cl.points.subarray(3 * p, 3 * p + 3)]));
  assert.equal(front.stats.junctions, 15, 'a joint with a branch stays a junction without it');
});

test('name tags keep clear of each other, inside the view, and stay where they were', () => {
  const area = { left: 0, top: 0, right: 400, bottom: 300 };
  const tag = (x, y, more) => ({ x, y, dx: 0, dy: -1, w: 24, h: 15, ...more });
  const overlap = (a, b) => Math.abs(a.x - b.x) < 24 && Math.abs(a.y - b.y) < 15;
  assert.deepEqual([tag(200, 150)].map((t) => placeTags([t], area)[0]).map(({ x, y }) => [x, y]), [[200, 136.5]], 'just above its point');
  // a row of vessels closer together than their tags are wide
  const row = Array.from({ length: 20 }, (_, i) => tag(100 + 10 * i, 150));
  const places = placeTags(row, area);
  places.forEach((p, i) => {
    assert.ok(p, 'none is left out');
    assert.ok(p.x >= 12 && p.x <= 388 && p.y >= 7.5 && p.y <= 292.5, 'inside');
    assert.ok(Math.hypot(p.x - row[i].x, p.y - row[i].y) < 100, 'near its point');
    for (let j = 0; j < i; j++) assert.ok(!overlap(p, places[j]), `${i} on ${j}`);
  });
  // a little further on, almost all keep their places
  const moved = placeTags(row.map((t, i) => ({ ...t, x: t.x + 0.05 * i, spot: places[i].spot })), area);
  assert.ok(moved.filter((p, i) => p.spot === places[i].spot).length >= 18);
  // at the edge it moves in; where there is no room at all, tags are left out rather than piled up
  assert.ok(placeTags([tag(2, 2)], area)[0].x >= 12);
  const crowd = placeTags(Array.from({ length: 200 }, () => tag(200, 150)), area);
  assert.ok(crowd.includes(null) && crowd.filter(Boolean).length > 10);
});
