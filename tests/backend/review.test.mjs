// What an agent uses to pick up a case, answer the human's flags and check the final mesh: status, flags, verify.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { mkdtemp, rm, writeFile, mkdir } from 'node:fs/promises';
import { spawn, spawnSync } from 'node:child_process';
import { once } from 'node:events';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { closeVessels } from '../../lib/clearance.mjs';
import { saveProject } from '../../lib/network.mjs';
import { crossingWalls, readSurf, surfaceTopology } from '../../lib/verify.mjs';
import { bifurcation } from './fixtures.mjs';

const cli = resolve(fileURLToPath(import.meta.url), '../../../mvcad.mjs');
const run = (...args) => spawnSync(process.execPath, [cli, ...args], { encoding: 'utf8' });
const json = (path) => JSON.parse(readFileSync(path, 'utf8'));
const save = (path, data) => writeFile(path, JSON.stringify(data));

async function withFolder(fn) {
  const folder = await mkdtemp(join(tmpdir(), 'mvcad review '));
  try {
    await fn(folder, join(folder, 'my case'));
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
}
const flag = (id, more = {}) => ({ id, created: '2026-12-23T05:00:00Z', author: 'human', status: 'open', text: '', replies: [], ...more });
const next = (dir) => JSON.parse(run('status', dir, '--json').stdout).next.join('\n');

test('flags: the agent sees what is at each open flag and answers it', () =>
  withFolder(async (_, dir) => {
    assert.equal(run('init', dir).status, 0);
    assert.match(run('flags', dir).stdout, /No open flags/);
    await save(join(dir, 'stages', 'stages.json'), { stages: [{ id: '03_graph', title: 'Graph', kind: 'centerlines', file: '03_graph.json', status: 'done' }] });
    await save(join(dir, 'stages', '03_graph.json'), {
      schema: 1,
      points: [0, 0, 0, 10, 0, 0, 20, 0, 0, 10, 0, 10],
      segments: [
        { id: 4, p: [0, 1], d: 5, label: 'A' },
        { id: 5, p: [1, 2], d: 4 },
        { id: 6, p: [1, 3], d: 3.2 },
      ],
    });
    const file = join(dir, 'review', 'flags.json');
    await save(file, {
      extra: 'kept',
      flags: [
        flag('f_1', { position: [8, 0, 0], panel: 'model', stage: '03_graph', segment: 4, slice: { axis: 'y', index: 3 }, text: 'crossing?' }),
        flag('f_2', { position: [18, 0, 0], stage: '03_graph', segment: 5 }),
        flag('f_3', { status: 'resolved' }),
      ],
    });
    const out = run('flags', dir).stdout;
    for (const part of [/2 open flag/, /segment 4, label A, 5 µm wide/, /2 µm from the junction of segments 4, 5, 6 at \[10, 0, 0\]/, /slice 3/, /note: crossing\?/, /no note/]) assert.match(out, part);
    assert.doesNotMatch(out, /f_3/);
    assert.match(next(dir), /2 open flag/);
    // listing marks the open ones as seen, --working shows which one the agent is on
    assert.deepEqual(json(file).flags.map((f) => !!f.seen), [true, true, false]);
    assert.equal(run('flags', dir, '--working', 'f_1').status, 0);
    assert.ok(json(file).flags[0].working);
    assert.match(run('flags', dir).stdout, /an agent started on it/);
    assert.equal(run('flags', dir, '--working', 'f_3').status, 1, 'already resolved');

    assert.equal(run('flags', dir, '--reply', 'f_1', 'cut it in edits/25_review.json').status, 0);
    assert.equal(run('flags', dir, '--reply', 'f_2', 'both lumens join', '--status', 'wontfix').status, 0);
    const data = json(file);
    assert.equal(data.extra, 'kept');
    assert.deepEqual(data.flags.map((f) => f.status), ['addressed', 'wontfix', 'resolved']);
    assert.equal(data.flags[0].replies[0].author, 'agent');
    assert.ok(data.flags[0].seen && !data.flags[0].working);
    assert.equal(run('flags', dir, '--reply', 'f_1', 'done', '--status', 'maybe').status, 1);
    assert.equal(run('flags', dir, '--reply', 'f_9', 'done').status, 1);
    assert.equal(run('flags', dir, '--reply', 'f_1').status, 1);
    assert.equal(run('check', dir).status, 0);
  }));

test('status asks for the slice review until every vessel of the latest stage is decided', () =>
  withFolder(async (_, dir) => {
    assert.equal(run('init', dir).status, 0);
    assert.doesNotMatch(next(dir), /raw slices/, 'nothing to review yet');
    await mkdir(join(dir, 'reference', 'stack'), { recursive: true });
    await save(join(dir, 'reference', 'stack', 'stack.json'), { count: 1, files: [] });
    const stage = { id: '09_centerlines', title: 'C', kind: 'centerlines', file: '09_centerlines.json', status: 'done', updated: '2026-12-24T06:00:00Z' };
    await save(join(dir, 'stages', 'stages.json'), { stages: [stage] });
    assert.match(next(dir), /Check every vessel on its raw slices \(not done on 09_centerlines\)/);
    const progress = { stage: '09_centerlines', stage_updated: stage.updated, vessels: 5, decided: 3, doubtful_open: 1 };
    await save(join(dir, 'review', 'slice_review.json'), { decisions: [], progress });
    assert.match(next(dir), /3 of 5 vessels of 09_centerlines decided, 1 doubtful ones open/);
    assert.match(run('status', dir).stdout, /slice review 3 of 5 vessels/);
    await save(join(dir, 'review', 'slice_review.json'), { decisions: [], progress: { ...progress, decided: 5, doubtful_open: 0 } });
    assert.doesNotMatch(next(dir), /raw slices/);
    // a rebuild of the stage makes the count old
    await save(join(dir, 'stages', 'stages.json'), { stages: [{ ...stage, updated: '2026-12-24T07:00:00Z' }] });
    assert.match(next(dir), /not done on 09_centerlines/);
  }));

test('flags: numbers, references, the agent resolves simple fixes and asks the human for the rest', () =>
  withFolder(async (_, dir) => {
    assert.equal(run('init', dir).status, 0);
    const file = join(dir, 'review', 'flags.json');
    // a file from before numbers: they come in file order, after a number already in use
    await save(file, {
      flags: [
        flag('f_a', { text: 'tiny sprout' }),
        flag('f_b', { text: 'same as #8, not #1' }),
        flag('f_c', { status: 'addressed', text: 'crossing?', replies: [{ author: 'agent', created: '2026-12-23T06:00:00Z', text: 'kept it' }] }),
        flag('f_d', { n: 7, status: 'resolved', text: 'too wide' }),
      ],
    });
    const out = run('flags', dir).stdout;
    assert.match(out, /^#8 {2}f_a {2}open/m);
    assert.match(out, /^#9 {2}f_b/m);
    assert.match(out, /refers to #8 \(open\): tiny sprout/);
    assert.doesNotMatch(out, /refers to #1\b/, 'there is no #1: the numbers are 8, 9, 10, 7');
    assert.match(out, /referred to by #9/);
    assert.deepEqual(json(file).flags.map((f) => f.n), [8, 9, 10, 7], 'the numbers are written with the first change');
    assert.equal(json(file).flags[3].n, 7);

    // by number: resolve a simple one, ask about another
    assert.equal(run('flags', dir, '--working', '#8').status, 0);
    let r = run('flags', dir, '--resolve', '8', 'removed the stub in edits/30_review.json');
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stdout, /#8 is resolved/);
    r = run('flags', dir, '--reply', '9', 'Same cause as #8? The slice is unclear.');
    assert.match(r.stdout, /#9 needs the human/);
    assert.equal(run('flags', dir, '--reply', 'f_c', 'cut it', '--status', 'needs_you').status, 0);
    assert.equal(run('flags', dir, '--resolve', '8').status, 1, 'a resolve needs a text');
    assert.equal(run('flags', dir, '--working', '7').status, 1, 'resolved');
    assert.equal(run('flags', dir, '--resolve', '42', 'x').status, 1);
    let data = json(file).flags;
    assert.deepEqual(data.map((f) => f.status), ['resolved', 'addressed', 'addressed', 'resolved']);
    assert.equal(data[0].resolved_by, 'agent');
    assert.ok(data[0].resolved && !data[0].working);
    assert.equal(data[1].resolved_by, undefined);
    assert.match(next(dir), /2 flag\(s\) need the human/);
    assert.match(run('status', dir).stdout, /0 open, 2 need the human, 2 resolved/);
    assert.match(run('flags', dir, '--all').stdout, /resolved by an agent; the human can reopen it/);
    // an agent can put a flag back to open; that drops the resolution
    assert.equal(run('flags', dir, '--reply', '8', 'reopening: the stub came back', '--status', 'open').status, 0);
    data = json(file).flags;
    assert.equal(data[0].status, 'open');
    assert.equal(data[0].resolved_by, undefined);
    assert.equal(run('check', dir).status, 0);
  }));

test('flags: an edit of the human names its file and the step to rebuild from', () =>
  withFolder(async (_, dir) => {
    run('init', dir);
    const edit = (op, file, more) => ({ position: [0, 0, 0], segment: 7, text: `${op} 7`, edit: { op, file, ...more } });
    await save(join(dir, 'review', 'flags.json'), {
      flags: [flag('f_1', edit('remove', 'edits/27_human.json')), flag('f_2', edit('diameter', 'edits/diameters.json')), flag('f_3', edit('remove', 'edits/27_human.json', { undone: '2026-12-20T00:00:00Z' }))],
    });
    const out = run('flags', dir).stdout;
    for (const part of [/27_human\.json: keep it, and rebuild from step 03/, /diameters\.json: keep it, and rebuild from step 08/, /took this edit back/, /edit: remove 7/]) assert.match(out, part);
  }));

test('say: one short text on the board, replaced and cleared', () =>
  withFolder(async (_, dir) => {
    const board = join(dir, 'review', 'board.json');
    assert.notEqual(run('say', dir, 'too early').status, 0);
    run('init', dir);
    assert.equal(run('say', dir, ' Rebuilding from\n step 03. ').status, 0);
    assert.equal(json(board).text, 'Rebuilding from step 03.');
    assert.ok(Date.parse(json(board).updated));
    const long = run('say', dir, 'x'.repeat(201));
    assert.notEqual(long.status, 0);
    assert.match(long.stderr, /200 characters, this has 201/);
    assert.equal(run('say', dir, '').status, 0);
    assert.equal(json(board).text, '');
  }));

test('flags --wait returns when the human plants one', () =>
  withFolder(async (_, dir) => {
    run('init', dir);
    const waiting = spawn(process.execPath, [cli, 'flags', dir, '--wait', '--timeout', '30']);
    let out = '';
    waiting.stdout.on('data', (d) => (out += d));
    await new Promise((done) => setTimeout(done, 700));
    assert.equal(waiting.exitCode, null);
    await save(join(dir, 'review', 'flags.json'), { flags: [flag('f_new')] });
    await once(waiting, 'close');
    assert.match(out, /f_new/);
  }));

test('a case from before flags.json keeps its comments as flags', () =>
  withFolder(async (_, dir) => {
    await mkdir(join(dir, 'review'), { recursive: true });
    await save(join(dir, 'review', 'comments.json'), { comments: [flag('c_old', { text: 'old one' })] });
    run('init', dir);
    assert.match(run('flags', dir).stdout, /c_old[\s\S]*old one/);
    assert.equal(json(join(dir, 'review', 'flags.json')).flags[0].id, 'c_old');
  }));

test('status names the next step, and verify checks the finished mesh', () =>
  withFolder(async (folder, dir) => {
    run('init', dir, '--name', 'Tiny');
    assert.match(next(dir), /stack_setup\.py/);
    const model = join(folder, 'tiny.mvcad');
    await saveProject(bifurcation(), model);
    run('init', dir, '--model', model);
    assert.match(next(dir), /mvcad\.mjs build/);
    assert.match(run('verify', dir).stderr, /no finished full build/);

    assert.equal(run('build', dir).status, 0);
    assert.match(next(dir), /mvcad\.mjs verify/);
    const verify = run('verify', dir);
    assert.equal(verify.status, 0, verify.stdout + verify.stderr);
    const result = json(join(dir, 'model', 'full', 'verify.json'));
    const of = (name) => result.checks.find((c) => c.name.startsWith(name)).result;
    for (const name of ['Build is', 'Closed wall', 'Open sides', 'Pairs of triangles', 'Openings', 'Euler', 'Tecplot', 'Vessels that end', 'Places where']) assert.equal(of(name), 'pass', name);
    assert.equal(of('Crossing audit'), 'look'); // no pipeline files in this case
    assert.equal(result.state, 'look');

    // the same mesh, broken on purpose
    const surf = readSurf(join(dir, 'model', 'full', 'Tiny.surf'));
    assert.deepEqual([surfaceTopology(surf).torn, crossingWalls(surf).pairs], [0, 0]);
    assert.ok(surfaceTopology({ ...surf, T: surf.T.slice(30) }).torn > 0, 'a hole');
    const turned = surf.T.slice();
    [turned[0], turned[1]] = [turned[1], turned[0]];
    assert.ok(surfaceTopology({ ...surf, T: turned }).turned > 0, 'a flipped triangle');
    const n = surf.X.length;
    const X = new Float64Array(2 * n),
      T = new Int32Array(2 * surf.T.length);
    X.set(surf.X);
    X.set(surf.X.map((v, i) => v + (i % 3 === 1 ? 1.3 : 0.05)), n);
    T.set(surf.T);
    T.set(surf.T.map((v) => v + n / 3), surf.T.length);
    assert.ok(crossingWalls({ X, T }).pairs > 0, 'two walls through each other');

    // an open flag, or a box changed after the build, fails the check
    await save(join(dir, 'review', 'flags.json'), { flags: [flag('f_1')] });
    assert.equal(run('verify', dir).status, 1);
    await save(join(dir, 'review', 'flags.json'), { flags: [] });
    const c = json(join(dir, 'case.json'));
    await save(join(dir, 'case.json'), { ...c, domain: { min: [0, 0, 0], max: [60, 42, 60] } });
    assert.match(run('verify', dir).stdout, /FAIL\s+Build is/);
    assert.match(next(dir), /older than the model/);
    assert.ok(existsSync(join(dir, 'model', 'full', 'verify.json')));
  }));

test('vessels closer than 3 um are listed, except where they join', () => {
  // the fixture's trunk (d 12, along x) and a vessel (d 4) that passes over it at x = 12, or along it
  const over = (gap, along) => {
    const doc = bifurcation(),
      steps = [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40];
    steps.forEach((s, i) => doc.pointSets[0].points.push({ id: `o${i}`, name: `O${i}`, ...(along ? { x: s / 2, y: 20 } : { x: 12, y: s }), z: 30 - 6 - 2 - gap }));
    doc.curves.push({ id: 'Over', name: 'Over', visible: true, nodes: steps.map((_, i) => ({ id: `n${i}`, point: { setId: 'line', pointId: `o${i}` }, connection: 'spline', ...(i ? { diameter: 4 } : {}) })) });
    return closeVessels(doc);
  };
  assert.deepEqual(closeVessels(bifurcation()), []);
  const [place, ...rest] = over(2.5);
  assert.deepEqual([place.gap, place.vessels, rest.length], [2.5, ['Trunk', 'Over'], 0]);
  assert.deepEqual(place.at.map(Math.round), [12, 20, 25]); // midway between the centerlines
  assert.deepEqual(over(3.01), []);
  assert.equal(over(1, true)[0].gap, 1);
});
