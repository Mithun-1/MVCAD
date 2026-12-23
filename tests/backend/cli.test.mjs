// The command line: init, check, build (foreground and background) on a tiny network, in a folder with spaces.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { mkdir, mkdtemp, rm, writeFile, readFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { saveProject } from '../../lib/network.mjs';
import { bifurcation } from './fixtures.mjs';

const cli = resolve(fileURLToPath(import.meta.url), '../../../mvcad.mjs');
const run = (...args) => spawnSync(process.execPath, [cli, ...args], { encoding: 'utf8' });
const json = (path) => JSON.parse(readFileSync(path, 'utf8'));

async function withCase(fn) {
  const folder = await mkdtemp(join(tmpdir(), 'mvcad cli '));
  try {
    const model = join(folder, 'tiny net.mvcad');
    await saveProject(bifurcation(), model);
    const dir = join(folder, 'my case');
    const init = run('init', dir, '--name', 'Tiny', '--model', model);
    assert.equal(init.status, 0, init.stderr);
    await fn(dir);
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
}

test('help lists the commands', () => {
  const help = run('help');
  assert.equal(help.status, 0);
  for (const word of ['init', 'serve', 'status', 'flags', 'check', 'build', 'verify', 'info', 'network'])
    assert.match(help.stdout, new RegExp(`\\b${word}\\b`));
  assert.equal(run('frobnicate').status, 1);
});

test('init makes the case skeleton and takes the domain from the model box', () =>
  withCase(async (dir) => {
    for (const f of [
      'stages/stages.json',
      'reference/references.json',
      'review/flags.json',
      'model/full/build_status.json',
      'model/tiny net.mvcad',
    ])
      assert.ok(existsSync(join(dir, f)), f);
    const c = json(join(dir, 'case.json'));
    assert.deepEqual([c.schema, c.name, c.units, c.model], [1, 'Tiny', 'um', 'model/tiny net.mvcad']);
    assert.deepEqual(c.domain, { min: [0, 0, 0], max: [60, 40, 60] });
    const info = run('info', join(dir, c.model));
    assert.equal(info.status, 0, info.stderr);
    assert.deepEqual(JSON.parse(info.stdout).box, [60, 40, 60]);
  }));

test('check accepts a good case and names what is wrong in a bad one', () =>
  withCase(async (dir) => {
    let check = run('check', dir);
    assert.equal(check.status, 0, check.stdout);
    await writeFile(
      join(dir, 'stages', 'stages.json'),
      JSON.stringify({
        stages: [
          { id: '01_skel', title: 'Skeleton', kind: 'centerlines', file: '01_skel.json', status: 'done' },
        ],
      }),
    );
    await writeFile(
      join(dir, 'stages', '01_skel.json'),
      JSON.stringify({
        schema: 1,
        points: [0, 0, 0, 1, 0, 0, 2, 0, 0],
        segments: [{ id: 1, p: [0, 1, 2], d: 5, label: 'C' }],
      }),
    );
    await writeFile(
      join(dir, 'views', 'spot.json'),
      JSON.stringify({ id: 'spot', title: 'Spot', layout: 'split', right: { source: 'stage:01_skel' } }),
    );
    check = run('check', dir);
    assert.equal(check.status, 0, check.stdout);
    await writeFile(
      join(dir, 'stages', '01_skel.json'),
      JSON.stringify({ schema: 1, points: [0, 0, 0, 1, 0, 0], segments: [{ id: 1, p: [0, 7], label: 'X' }] }),
    );
    await writeFile(
      join(dir, 'views', 'spot.json'),
      JSON.stringify({ id: 'spot', right: { source: 'stage:nope' } }),
    );
    const c = json(join(dir, 'case.json'));
    c.domain.max = [61, 40, 60];
    c.grid = { dx_um: 0.4 };
    await writeFile(join(dir, 'case.json'), JSON.stringify(c));
    check = run('check', dir, '--json');
    assert.equal(check.status, 1);
    const messages = JSON.parse(check.stdout)
      .items.map((i) => `${i.file}: ${i.message}`)
      .join('\n');
    assert.match(messages, /01_skel\.json: segments\[0\].*point indices/);
    assert.match(messages, /label must be/);
    assert.match(messages, /views\/spot\.json: right\.source "stage:nope"/);
    assert.match(messages, /domain in case.json wins/);
    assert.match(messages, /not a whole number/);
    assert.equal(run('check', join(dir, 'nothing here')).status, 1);
  }));

test('build writes the solver mesh, Tecplot in µm and divided by L*, and the status', () =>
  withCase(async (dir) => {
    const c = json(join(dir, 'case.json'));
    c.Lstar_um = 5;
    c.mesh.size_um = 1;
    await writeFile(join(dir, 'case.json'), JSON.stringify(c));
    const build = run('build', dir);
    assert.equal(build.status, 0, build.stderr);
    const status = json(join(dir, 'model/full/build_status.json'));
    assert.equal(status.state, 'done');
    assert.deepEqual([status.summary.openings, status.summary.pieces, status.summary.euler], [3, 1, -1]);
    for (const key of ['tecplot', 'tecplot_nondim', 'mesh', 'surf', 'openings'])
      assert.ok(existsSync(join(dir, status.outputs[key])), key);
    assert.equal(status.outputs.mesh, 'model/full/Tiny_Mesh');
    const dat = (await readFile(join(dir, status.outputs.tecplot), 'utf8')).split('\n');
    const nondim = (await readFile(join(dir, status.outputs.tecplot_nondim), 'utf8')).split('\n');
    assert.equal(nondim.length, dat.length);
    const n = Number(/N=(\d+)/.exec(dat[2])[1]);
    for (const i of [4, 5, 3 + n]) {
      const a = dat[i].split(' ').map(Number),
        b = nondim[i].split(' ').map(Number);
      for (let k = 0; k < 3; k++)
        assert.ok(Math.abs(b[k] - a[k] / 5) < 1e-9 * Math.max(1, a[k]), `${dat[i]} / ${nondim[i]}`);
      assert.match(nondim[i], /^-?\d\.\d{12}e[+-]\d\d /);
    }
    assert.equal(nondim[4 + n], dat[4 + n]);
    assert.match(readFileSync(join(dir, 'model/full/build.log'), 'utf8'), /done/);

    // a domain the model was not made for is refused, and nothing is built
    c.domain.max = [70, 40, 60];
    await writeFile(join(dir, 'case.json'), JSON.stringify(c));
    const refused = run('build', dir);
    assert.equal(refused.status, 1);
    assert.match(refused.stderr, /domain in case.json wins/);
    assert.equal(json(join(dir, 'model/full/build_status.json')).state, 'failed');
    assert.ok(!existsSync(join(dir, status.outputs.tecplot)));
  }));

test('a background build returns at once and finishes on its own', () =>
  withCase(async (dir) => {
    const started = Date.now();
    const build = run('build', dir, '--background', '--size', '1.5');
    assert.equal(build.status, 0, build.stderr);
    assert.equal(JSON.parse(build.stdout).state, 'running');
    assert.ok(Date.now() - started < 5000);
    let status;
    for (let i = 0; i < 300; i++) {
      status = json(join(dir, 'model/full/build_status.json'));
      if (status.state === 'done' || status.state === 'failed') break;
      await new Promise((done) => setTimeout(done, 100));
    }
    assert.equal(status.state, 'done', status.error);
    assert.equal(status.input.size_um, 1.5);
    assert.equal(status.outputs.tecplot_nondim, undefined); // no L* set
    assert.ok(!existsSync(join(dir, 'model/full/MyGeom_nondim.dat')));
    assert.match(readFileSync(join(dir, 'model/full/build.log'), 'utf8'), /"triangles":\d+/);
  }));

test('build saves the model in case.json output_dir, and --out overrides it', () =>
  withCase(async (dir) => {
    const c = json(join(dir, 'case.json'));
    c.output_dir = 'export/run 1';
    await writeFile(join(dir, 'case.json'), JSON.stringify(c));
    const build = run('build', dir, '--size', '1.5');
    assert.equal(build.status, 0, build.stderr);
    const status = json(join(dir, 'model/full/build_status.json'));
    assert.equal(status.outputs.mesh, 'export/run 1/Tiny_Mesh');
    assert.equal(status.input.output_dir, 'export/run 1');
    for (const key of ['tecplot', 'mesh', 'surf', 'openings']) assert.ok(existsSync(join(dir, status.outputs[key])), key);
    assert.ok(existsSync(join(dir, 'model/full/build.log')));

    // a folder outside the case is recorded as a full path
    const outside = join(dir, '..', 'elsewhere');
    const again = run('build', dir, '--size', '1.5', '--out', outside);
    assert.equal(again.status, 0, again.stderr);
    const second = json(join(dir, 'model/full/build_status.json'));
    assert.equal(second.outputs.mesh, join(resolve(outside), 'Tiny_Mesh'));
    assert.ok(existsSync(second.outputs.mesh));

    c.output_dir = '';
    await writeFile(join(dir, 'case.json'), JSON.stringify(c));
    assert.match(run('check', dir).stdout, /output_dir must be a folder path/);
  }));

test("package: the kit's zip leaves out people's images and cases", async () => {
  const { kitFiles } = await import('../../scripts/package.mjs');
  const base = await mkdtemp(join(tmpdir(), 'mvcad kit '));
  try {
    for (const f of ['SourceFiles/README.md', 'SourceFiles/loose.tif', 'SourceFiles/Mouse 3/a.tif', 'SourceFiles/Mouse 3/README.md', 'cases/A/case.json', 'mvcad.mjs']) {
      await mkdir(dirname(join(base, f)), { recursive: true });
      await writeFile(join(base, f), 'x');
    }
    assert.deepEqual(kitFiles(base), ['SourceFiles/README.md', 'mvcad.mjs']);
  } finally {
    await rm(base, { recursive: true, force: true });
  }
});
