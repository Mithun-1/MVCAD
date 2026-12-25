// node --test tests/viewer/server.test.mjs
// The viewer server API: case PUT validation, flags round trip, views, build, events, file serving.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { mkdtemp, mkdir, writeFile, readFile, rm, symlink } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { startServer } from '../../viewer/server.mjs';

let root, caseDir, server, base;

before(async () => {
  root = await mkdtemp(join(tmpdir(), 'mvcad viewer test '));
  caseDir = join(root, 'my case'); // spaces on purpose
  for (const d of ['stages', 'reference/stack', 'views/page one', 'review', 'model/full']) await mkdir(join(caseDir, d), { recursive: true });
  await writeFile(join(caseDir, 'case.json'), JSON.stringify({ schema: 1, name: 'T', units: 'um', domain: { min: [0, 0, 0], max: [10, 20, 30] }, Lstar_um: null, custom_field: { keep: true } }));
  await writeFile(join(caseDir, 'stages', 'stages.json'), JSON.stringify({ stages: [{ id: 's1', kind: 'centerlines', file: 's1.json', status: 'done' }] }));
  await writeFile(join(caseDir, 'stages', 's1.json'), JSON.stringify({ schema: 1, points: [0, 0, 0, 1, 1, 1], segments: [{ id: 1, p: [0, 1], d: 2 }] }));
  await writeFile(join(caseDir, 'reference', 'stack', 'z000.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47]));
  await writeFile(join(caseDir, 'reference', 'surface.stl'), Buffer.alloc(84));
  await writeFile(join(caseDir, 'views', 'spot.json'), JSON.stringify({ title: 'Spot', layout: 'split' }));
  await writeFile(join(caseDir, 'views', 'broken.json'), '{ not json');
  await writeFile(join(caseDir, 'views', 'page one', 'index.html'), '<!doctype html><title>p</title>');
  await writeFile(join(root, 'secret.txt'), 'outside');
  try {
    await symlink(join(root, 'secret.txt'), join(caseDir, 'link.txt'));
  } catch {} // Windows without symlink rights
  // a stand-in for mvcad.mjs: writes a finished build status
  const cli = join(root, 'fake cli.mjs');
  await writeFile(
    cli,
    `import { writeFileSync, mkdirSync } from 'node:fs'; import { join } from 'node:path';
     const [, , cmd, dir, flag] = process.argv;
     mkdirSync(join(dir, 'model', 'full'), { recursive: true });
     writeFileSync(join(dir, 'model', 'full', 'build_status.json'), JSON.stringify({ state: 'done', args: [cmd, flag], outputs: { tecplot: 'model/full/MyGeom.dat' } }));
     writeFileSync(join(dir, 'model', 'full', 'build.log'), 'line 1\\nline 2\\n');`,
  );
  server = await startServer({ caseDir, port: 0, open: false, quiet: true, cli });
  base = server.url.replace(/\/$/, '');
});
after(async () => {
  await server?.close();
  await rm(root, { recursive: true, force: true });
});

function request(path, { method = 'GET', body, headers = {} } = {}) {
  return new Promise((ok, fail) => {
    const req = http.request(`${base}${path}`, { method, headers: { ...(body !== undefined ? { 'content-type': 'application/json' } : {}), ...headers } }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8');
        let json = null;
        try {
          json = JSON.parse(text);
        } catch {}
        ok({ status: res.statusCode, headers: res.headers, text, json });
      });
    });
    req.on('error', fail);
    if (body !== undefined) req.write(typeof body === 'string' ? body : JSON.stringify(body));
    req.end();
  });
}
// raw path, so ".." reaches the server as typed
function rawGet(path) {
  return new Promise((ok, fail) => {
    const url = new URL(base);
    const req = http.request({ host: url.hostname, port: url.port, path, method: 'GET' }, (res) => {
      res.resume();
      res.on('end', () => ok(res.statusCode));
    });
    req.on('error', fail);
    req.end();
  });
}

test('serves the viewer and the case info', async () => {
  const index = await request('/');
  assert.equal(index.status, 200);
  assert.match(index.headers['content-type'], /text\/html/);
  const info = await request('/api/info');
  assert.equal(info.json.case_folder, 'my case');
  const lib = await request('/viewer/lib/case.js');
  assert.match(lib.headers['content-type'], /javascript/);
});

test('case GET and PUT validation keeps unknown fields', async () => {
  assert.equal((await request('/api/case')).json.name, 'T');
  for (const bad of [
    { domain: { min: [0, 0, 0], max: [10, -1, 30] } },
    { domain: { min: [0, 0], max: [1, 1, 1] } },
    { Lstar_um: -5 },
    { Lstar_um: 'big' },
    { grid: { dx_um: 0 } },
    { grid: { N: [1.5, 2, 3] } },
    { mesh: { size_um: -1 } },
    { units: 'mm' },
  ]) {
    const r = await request('/api/case', { method: 'PUT', body: bad });
    assert.equal(r.status, 400, JSON.stringify(bad));
    assert.ok(r.json.error);
  }
  assert.equal((await request('/api/case', { method: 'PUT', body: '[1,2' })).status, 400);
  const good = await request('/api/case', { method: 'PUT', body: { domain: { min: [0, 0, 0], max: [420, 70, 520] }, Lstar_um: 5.2, grid: { dx_um: 0.4, N: [1050, 175, 1300] }, mesh: { size_um: 0.385 } } });
  assert.equal(good.status, 200);
  const disk = JSON.parse(await readFile(join(caseDir, 'case.json'), 'utf8'));
  assert.equal(disk.Lstar_um, 5.2);
  assert.deepEqual(disk.custom_field, { keep: true });
  assert.deepEqual(disk.grid.N, [1050, 175, 1300]);
  assert.equal((await request('/api/case', { method: 'PUT', body: { Lstar_um: null } })).status, 200);
});

test('flags round trip, atomic file, unknown fields kept', async () => {
  assert.deepEqual((await request('/api/flags')).json, { flags: [] });
  assert.equal((await request('/api/flags', { method: 'POST', body: { text: '   ' } })).status, 400);
  assert.equal((await request('/api/flags', { method: 'POST', body: { text: 'x', status: 'maybe' } })).status, 400);
  assert.equal((await request('/api/flags', { method: 'POST', body: { text: 'x', position: [1, 2] } })).status, 400);
  const created = await request('/api/flags', {
    method: 'POST',
    body: { text: ' this junction looks like a crossing ', position: [232.6, 28.1, 197.5], panel: 'model', stage: 's1', view: 'overview', segment: 17, camera: { target: [0, 0, 0] }, extra: 'kept' },
  });
  assert.equal(created.status, 201);
  const c = created.json;
  assert.match(c.id, /^f_\d{8}T\d{6}_[0-9a-f]{4}$/);
  assert.equal(c.status, 'open');
  assert.equal(c.n, 1, 'the first flag is #1');
  assert.equal(c.author, 'human');
  assert.equal(c.text, 'this junction looks like a crossing');
  assert.deepEqual(c.replies, []);
  // the agent edits the file by hand: adds a field and a reply
  const file = join(caseDir, 'review', 'flags.json');
  const data = JSON.parse(await readFile(file, 'utf8'));
  data.flags[0].agent_field = 42;
  data.flags[0].seen = data.flags[0].working = '2026-12-20T00:00:00Z';
  data.flags[0].status = 'addressed';
  data.flags[0].replies.push({ author: 'agent', created: '2026-12-20T00:00:00Z', text: 'split it' });
  data.top_level = 'also kept';
  await writeFile(file, JSON.stringify(data));
  const patched = await request(`/api/flags/${c.id}`, { method: 'PATCH', body: { status: 'resolved', reply: 'thanks' } });
  assert.equal(patched.status, 200);
  assert.equal(patched.json.status, 'resolved');
  assert.equal(patched.json.resolved_by, 'human');
  assert.ok(patched.json.resolved);
  assert.equal(patched.json.agent_field, 42);
  assert.ok(!patched.json.working, 'done, so nobody works on it');
  assert.equal(patched.json.extra, 'kept');
  assert.deepEqual(patched.json.replies.map((r) => r.author), ['agent', 'human']);
  const after = JSON.parse(await readFile(file, 'utf8'));
  assert.equal(after.top_level, 'also kept');
  assert.equal(after.flags[0].id, c.id);
  assert.ok(after.flags[0].seen);
  const reopened = (await request(`/api/flags/${c.id}`, { method: 'PATCH', body: { status: 'open', n: 99 } })).json;
  assert.ok(!reopened.seen, 'reopened: the agent has not seen it yet');
  assert.ok(!reopened.resolved && !reopened.resolved_by, 'reopened: not resolved any more');
  assert.equal(reopened.n, 1, 'the number does not change');
  assert.equal((await request(`/api/flags/${c.id}`, { method: 'PATCH', body: { status: 'needs_you' } })).json.status, 'addressed');
  assert.equal((await request('/api/flags/f_nope', { method: 'PATCH', body: { status: 'open' } })).status, 404);
  assert.equal((await request(`/api/flags/${c.id}`, { method: 'PATCH', body: { status: 'bad' } })).status, 400);
  // concurrent posts are all kept
  await Promise.all([1, 2, 3, 4, 5].map((i) => request('/api/flags', { method: 'POST', body: { text: `n${i}` } })));
  const all = (await request('/api/flags')).json.flags;
  assert.equal(all.length, 6);
  assert.deepEqual(all.map((f) => f.n).sort((a, b) => a - b), [1, 2, 3, 4, 5, 6], 'every flag its own number');
});

test('edits: saved for the pipeline and as a flag, replaced, undone', async () => {
  const read = async (f) => JSON.parse(await readFile(join(caseDir, f), 'utf8'));
  const post = (body) => request('/api/edits', { method: 'POST', body: { stage: 's1', segment: 7, position: [1, 2, 3], was: 5.4, ...body } });
  assert.equal((await post({ op: 'grow' })).status, 400);
  assert.equal((await post({ op: 'diameter', d: 0 })).status, 400);
  assert.equal((await post({ op: 'remove', position: [1, 2] })).status, 400);
  const a = (await post({ op: 'diameter', d: 6 })).json;
  const b = (await post({ op: 'diameter', d: 6.5 })).json;
  assert.equal(b.id, a.id, 'a second new diameter replaces the first');
  assert.equal(b.text, 'Set the diameter of segment 7 to 6.5 µm (was 5.4 µm).');
  assert.deepEqual((await read('edits/diameters.json')).segments.map((s) => [s.at, s.d]), [[[1, 2, 3], 6.5]]);
  // removals go after the edits that exist
  await writeFile(join(caseDir, 'edits', '26_audit.json'), '[]');
  const c = (await post({ op: 'remove', label: 'C', ends: [{ at: [0, 0, 0], segments: [4, 5] }, { at: [9, 0, 0], segments: [], opening: true }] })).json;
  assert.equal(c.edit.file, 'edits/27_human.json');
  assert.match(c.text, /Removed segment 7 \(label C, 5.4 µm\)\. At \[0, 0, 0\] it met segments 4, 5\. .*was an opening\. Check whether/);
  await post({ op: 'remove', segment: 8, position: [4, 5, 6] });
  const file = await read('edits/27_human.json');
  assert.equal(file.frame, 'model');
  assert.deepEqual(file.edits.map((e) => [e.op, e.whole, e.at]), [['delete', true, [1, 2, 3]], ['delete', true, [4, 5, 6]]]);
  // undo: gone when nobody has seen it, else the agent is told
  assert.equal((await request(`/api/edits/${a.id}`, { method: 'DELETE' })).status, 200);
  await assert.rejects(read('edits/diameters.json'));
  const flags = await read('review/flags.json');
  assert.ok(!flags.flags.some((f) => f.id === a.id));
  Object.assign(flags.flags.find((f) => f.id === c.id), { seen: '2026-12-20T00:00:00Z', status: 'addressed' });
  await writeFile(join(caseDir, 'review', 'flags.json'), JSON.stringify(flags));
  const undone = (await request(`/api/edits/${c.id}`, { method: 'DELETE' })).json;
  assert.ok(undone.edit.undone && undone.status === 'open' && !undone.seen);
  assert.equal(undone.replies.at(-1).text, 'Undone: the vessel stays.');
  assert.equal((await read('edits/27_human.json')).edits.length, 1);
  assert.equal((await request(`/api/edits/${c.id}`, { method: 'DELETE' })).status, 404);
});

test('case files are read-only, typed, and traversal is blocked', async () => {
  const png = await request('/case/reference/stack/z000.png');
  assert.equal(png.status, 200);
  assert.equal(png.headers['content-type'], 'image/png');
  assert.equal((await request('/case/reference/surface.stl')).headers['content-type'], 'model/stl');
  assert.match((await request('/case/stages/s1.json')).headers['content-type'], /application\/json/);
  assert.equal((await request('/case/views/page%20one/index.html')).status, 200);
  for (const path of ['/case/../secret.txt', '/case/%2e%2e/secret.txt', '/case/..%2fsecret.txt', '/case/..%5csecret.txt', '/case/stages/..%2f..%2fsecret.txt', '/viewer/..%2f..%2fpackage.json', '/case/%00x'])
    assert.ok([400, 403, 404].includes(await rawGet(path)), path);
  assert.notEqual((await request('/case/..%2fsecret.txt')).text, 'outside');
  const link = await request('/case/link.txt');
  assert.ok([403, 404].includes(link.status), 'symlink out of the case is refused');
  assert.equal((await request('/case/stages/s1.json', { method: 'PUT', body: {} })).status, 405);
  assert.equal((await request('/api/info', { headers: { host: 'evil.example:80' } })).status, 403);
  assert.equal((await request('/api/flags', { method: 'POST', body: { text: 'x' }, headers: { origin: 'https://evil.example' } })).status, 403);
});

test('stages, references and views', async () => {
  assert.equal((await request('/api/stages')).json.stages[0].id, 's1');
  assert.equal((await request('/api/references')).json.missing, true);
  const views = (await request('/api/views')).json;
  assert.deepEqual(views.views.map((v) => v.id).sort(), ['page one', 'spot']);
  assert.equal(views.views.find((v) => v.id === 'page one').page, 'views/page one/index.html');
  assert.equal(views.errors.length, 1);
  assert.equal(views.errors[0].file, 'views/broken.json');
});

test('events: a file written in the case is announced', async () => {
  const got = new Promise((ok, fail) => {
    const timer = setTimeout(() => fail(new Error('no change event within 5 s')), 5000);
    const req = http.get(`${base}/api/events`, (res) => {
      let buffer = '';
      res.on('data', (chunk) => {
        buffer += chunk;
        if (buffer.includes('event: hello') && !req.wrote) {
          req.wrote = true;
          writeFile(join(caseDir, 'stages', 's2.json'), '{}');
        }
        const m = /event: change\ndata: (.*)\n/.exec(buffer);
        if (m) {
          clearTimeout(timer);
          req.destroy();
          ok(JSON.parse(m[1]));
        }
      });
    });
  });
  const event = await got;
  assert.ok(event.paths.includes('stages/s2.json'), JSON.stringify(event));
});

test('folders: lists subfolder names for the save-folder picker', async () => {
  const here = await request('/api/folders');
  assert.equal(here.status, 200);
  assert.equal(here.json.path, caseDir);
  assert.equal(here.json.relative, '.');
  for (const name of ['model', 'review', 'stages', 'views']) assert.ok(here.json.folders.includes(name), name);
  const sub = await request(`/api/folders?path=${encodeURIComponent('model/full')}`);
  assert.equal(sub.json.relative, 'model/full');
  assert.equal(sub.json.parent, join(caseDir, 'model'));
  // a folder that does not exist yet opens its nearest existing parent
  const missing = await request(`/api/folders?path=${encodeURIComponent('model/not yet/deeper')}`);
  assert.equal(missing.json.path, join(caseDir, 'model'));
  assert.equal(missing.json.exists, false);
  // outside the case: listed, no relative path
  const up = await request(`/api/folders?path=${encodeURIComponent(root)}`);
  assert.equal(up.json.relative, null);
  assert.ok(up.json.folders.includes('my case'));
  assert.equal((await request('/api/case', { method: 'PUT', body: { output_dir: '' } })).status, 400);
  assert.equal((await request('/api/case', { method: 'PUT', body: { output_dir: 'export' } })).json.output_dir, 'export');
  await request('/api/case', { method: 'PUT', body: { output_dir: null } });
});

test('build: start runs the kit CLI detached, status and log are reported', async () => {
  const idle = (await request('/api/build')).json;
  assert.equal(idle.status.state, 'idle');
  assert.equal(idle.cli_available, true);
  const started = await request('/api/build', { method: 'POST', body: {} });
  assert.equal(started.status, 202);
  let state;
  for (let i = 0; i < 50 && state?.status?.state !== 'done'; i++) {
    await new Promise((r) => setTimeout(r, 100));
    state = (await request('/api/build')).json;
  }
  assert.equal(state.status.state, 'done');
  assert.deepEqual(state.status.args, ['build', '--background']);
  assert.match(state.log_tail, /line 2/);
});

test('build: a missing CLI is reported cleanly', async () => {
  const other = await startServer({ caseDir, port: 0, open: false, quiet: true, cli: join(root, 'missing.mjs') });
  try {
    const r = await new Promise((ok) => {
      const req = http.request(`${other.url}api/build`, { method: 'POST' }, (res) => {
        let t = '';
        res.on('data', (c) => (t += c));
        res.on('end', () => ok({ status: res.statusCode, json: JSON.parse(t) }));
      });
      req.end();
    });
    assert.equal(r.status, 501);
    assert.match(r.json.error, /missing/);
  } finally {
    await other.close();
  }
});

test('diving vessels: the file as it is, or an empty list while there is none', async () => {
  const none = await request('/api/diving');
  assert.equal(none.status, 200);
  assert.deepEqual(none.json, { vessels: [], missing: true });
  const file = join(caseDir, 'edits', 'diving.json');
  const diving = { frame: 'model', vessels: [{ name: 'A1', type: 'A', path: [[0, 0, 9], [0, 0, 1]], why: 'w', custom_field: 1 }] };
  await mkdir(join(caseDir, 'edits'), { recursive: true });
  await writeFile(file, JSON.stringify(diving));
  assert.deepEqual((await request('/api/diving')).json, diving);
  await writeFile(file, '{ not json');
  const broken = await request('/api/diving');
  assert.equal(broken.status, 500);
  assert.match(broken.json.error, /diving\.json is not valid JSON/);
  assert.equal((await request('/api/diving', { method: 'POST', body: diving })).status, 405);
});
