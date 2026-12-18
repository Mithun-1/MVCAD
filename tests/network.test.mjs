import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { existsSync, readdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { newDocument, validateDocument } from '../src/model.ts';
import { exportProjectFile, importProjectFile } from '../src/projectFile.ts';
import { networkInput } from '../src/networkInput.ts';
import { buildNetwork, thinnestSpan } from '../scripts/network.mjs';

// A trunk along x that steps from 12 to 10 where a 7 wide branch leaves towards +z, in a 60 x 40 x 60 box.
function bifurcation({ rounding = 6, spacing = 3, spare = 0 } = {}) {
  const doc = newDocument(),
    points = [],
    curves = [];
  const point = (x, y, z, name) =>
    points.push({ id: `p${points.length}`, name: name ?? `P${points.length}`, x, y, z }) && points.length - 1;
  const curve = (name, list, diameters, joint) =>
    curves.push({
      id: name,
      name,
      visible: true,
      nodes: list.map((p, i) => ({
        id: `n${i}`,
        point: { setId: 'line', pointId: `p${p}` },
        connection: 'spline',
        ...(i ? { diameter: diameters(i), vessel: 'A2' } : {}),
        ...(p === joint ? { roundingDiameter: rounding } : {}),
      })),
    });
  const trunk = [];
  for (let x = 0; x <= 60; x += spacing)
    trunk.push(point(x, 20, 30, x === 0 ? 'Opening 3' : x === 60 ? 'Opening 1' : undefined));
  const middle = trunk[30 / spacing],
    branch = [middle];
  for (let z = 30 + spacing; z <= 60; z += spacing)
    branch.push(point(30, 20, z, z === 60 ? 'Opening 2' : undefined));
  curve('Trunk', trunk, (i) => (i * spacing <= 30 ? 12 : 10), middle);
  curve('Branch', branch, () => 7, middle);
  for (let i = 0; i < spare; i++) point(Math.round(1e4 * (1.5 + Math.sin(i))) / 1e3, i / 1000, 5);
  doc.name = 'Bifurcation';
  doc.pointSets = [{ id: 'line', name: 'Line', visible: true, sourceFiles: [], points }];
  doc.curves = curves;
  doc.planes = ['right', 'top', 'front'].map((parentId, k) => ({
    id: `box${k}`,
    name: `Box ${'XYZ'[k]}`,
    parentId,
    offset: [60, 40, 60][k],
    visible: true,
  }));
  doc.boundingBox = { planeIds: ['box0', 'box1', 'box2'] };
  return validateDocument(doc);
}

test('large projects are stored as compact columns and come back unchanged', async () => {
  const doc = bifurcation({ spare: 6000 });
  doc.curves[0].nodes[2].diameter = 1 / 3;
  doc.curves[0].nodes[3].measuredDiameter = 8.25;
  doc.curves[0].nodes[4].connection = 'line';
  doc.curves[0].nodes[4].startCutoff = 0;
  doc.pointSets[0].points[7].name = 'Ünusual 007';
  doc.references = [
    {
      id: 'guide',
      name: 'Guide',
      kind: 'stl',
      visible: true,
      opacity: 0.6,
      positions: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]),
    },
  ];
  const file = await exportProjectFile(doc),
    text = JSON.stringify(doc);
  assert.equal(await file.slice(0, 6).text(), 'MVCAD3');
  assert.ok(file.size < text.length / 10, `${file.size} of ${text.length} bytes`);
  assert.deepEqual(await importProjectFile(file), validateDocument(doc));
  await assert.rejects(importProjectFile(file.slice(0, file.size - 1)), /incomplete/);
  await assert.rejects(importProjectFile(file.slice(0, 200)), /Invalid/);
  await assert.rejects(importProjectFile(new Blob([file, 'x'])), /Unexpected/);
});

test('the Python reader and writer agree with the app', async (t) => {
  if (spawnSync('python', ['-c', 'import numpy']).status !== 0) return t.skip('needs Python with numpy');
  const folder = await mkdtemp(join(tmpdir(), 'mvcad-test-'));
  try {
    const doc = bifurcation({ spare: 6000 });
    const [a, b] = ['a.mvcad', 'b.mvcad'].map((name) => join(folder, name));
    await writeFile(a, Buffer.from(await (await exportProjectFile(doc)).arrayBuffer()));
    const run = spawnSync(
      'python',
      [
        '-c',
        `import sys; sys.path.insert(0, 'scripts'); import mvcad_file as m; m.write(sys.argv[2], m.read(sys.argv[1]))`,
        a,
        b,
      ],
      { encoding: 'utf8' },
    );
    assert.equal(run.status, 0, run.stderr);
    assert.deepEqual(await importProjectFile(new Blob([await readFile(b)])), doc);
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
});

test('shared points become joints and named ends keep their opening number', () => {
  const input = networkInput(bifurcation());
  assert.equal(input.joints, 1);
  assert.deepEqual(input.box, [60, 40, 60]);
  assert.deepEqual(
    input.openings.map((o) => [o.number, o.curve, o.end]),
    [
      [1, 'Trunk', 1],
      [2, 'Branch', 1],
      [3, 'Trunk', 0],
    ],
  );
  const open = bifurcation();
  delete open.boundingBox;
  assert.throws(() => networkInput(open), /bounding box/);
});

test('the thinnest span is found in networks with more spans than the call stack allows', () => {
  // About 160,000 spans, like the 1 mm³ SSp1 cortex block; Math.min(...spans) overflows the stack.
  const curves = Array.from({ length: 160 }, (_, c) => ({
    nodes: Array.from({ length: 1001 }, (_, k) => ({
      diameter: k ? 3.6 + ((c * 1000 + k) % 50) / 10 : undefined,
    })),
  }));
  curves[97].nodes[400].diameter = 3.2;
  assert.equal(thinnestSpan({ curves }), 3.2);
  assert.equal(thinnestSpan({ curves: [{ nodes: [{}, {}] }] }), Infinity);
});

const zig =
  process.env.ZIG || (existsSync('.tools') && readdirSync('.tools').some((x) => x.startsWith('zig-')));
test(
  'the network kernel builds a closed, rounded bifurcation with flush openings',
  { skip: !zig && 'needs Zig' },
  async () => {
    const folder = await mkdtemp(join(tmpdir(), 'mvcad-test-'));
    try {
      const volume = async (rounding) => {
        const out = join(folder, `r${rounding}`);
        const report = await buildNetwork(bifurcation({ rounding }), out, {
          size: 0.5,
          inp: true,
          surf: true,
          quiet: true,
        });
        assert.deepEqual([report.openings, report.pieces, report.euler], [3, 1, -1]);
        assert.ok(report.offWall < 1e-3, `off the wall by ${report.offWall}`);
        assert.ok(report.angles[0] > 20 && report.angles[1] < 125, `angles ${report.angles}`);
        const rows = (await readFile(`${out}_openings.csv`, 'utf8'))
          .trim()
          .split('\n')
          .slice(1)
          .map((r) => r.split(','));
        assert.deepEqual(
          rows.map((r) => r[1]),
          ['Xmax', 'Zmax', 'Xmin'],
        );
        rows.forEach((r, i) => assert.ok(Math.abs(Number(r[5]) - [10, 7, 12][i]) < 0.02, `diameter ${r[5]}`));
        const buffer = await readFile(`${out}.surf`),
          bytes = buffer.buffer.slice(buffer.byteOffset, buffer.byteOffset + buffer.byteLength),
          [nv, nt, no] = new BigInt64Array(bytes, 8, 3),
          x = new Float64Array(bytes, 40, Number(nv) * 3),
          t = new Int32Array(bytes, 40 + Number(nv) * 24 + Number(no) * 48, Number(nt) * 3);
        let sum = 0;
        for (let i = 0; i < t.length; i += 3) {
          const [a, b, c] = [0, 1, 2].map((k) => [0, 1, 2].map((d) => x[t[i + k] * 3 + d] - [30, 20, 30][d]));
          sum +=
            (a[0] * (b[1] * c[2] - b[2] * c[1]) +
              a[1] * (b[2] * c[0] - b[0] * c[2]) +
              a[2] * (b[0] * c[1] - b[1] * c[0])) /
            6;
        }
        // the flat openings complete the closed volume
        return sum + ((Math.PI / 4) * (30 * 100 + 30 * 49 + 30 * 144)) / 3;
      };
      const sharp = await volume(0),
        rounded = await volume(6),
        tubes = (Math.PI / 4) * (30 * 144 + 30 * 100 + 24.5 * 49);
      assert.ok(Math.abs(sharp / tubes - 1) < 0.03, `${sharp} against ${tubes}`);
      assert.ok(rounded - sharp > 10 && rounded - sharp < 120, `rounding adds ${rounded - sharp}`);
    } finally {
      await rm(folder, { recursive: true, force: true });
    }
  },
);
