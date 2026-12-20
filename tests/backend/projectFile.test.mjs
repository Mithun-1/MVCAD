import { test } from 'node:test';
import assert from 'node:assert/strict';
import { newDocument } from '../../lib/model.mjs';
import { exportProjectFile, importProjectFile, packProject, unpackProject } from '../../lib/projectFile.mjs';

function project(positions = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0])) {
  return {
    ...newDocument(),
    references: [{ id: 'guide', name: 'Guide', kind: 'stl', visible: true, opacity: 0.6, positions }],
  };
}

test('binary assets are reused for metadata edits and preserve legacy coordinate precision', async () => {
  const doc = project([0, 0, 0, 1 / 3, 0, 0, 0, 1, 0]);
  const first = await packProject(doc);
  const second = await packProject({ ...doc, references: [{ ...doc.references[0], opacity: 0.2 }] });
  assert.equal(first.assets[0], second.assets[0]);
  assert.equal(first.assets[0].encoding, 'f64');
  assert.equal(second.project.references[0].positions, undefined);
  const restored = await unpackProject(second.project, new Map(second.assets.map((a) => [a.id, a])));
  assert.deepEqual(Array.from(restored.references[0].positions), doc.references[0].positions);
  assert.equal(restored.references[0].opacity, 0.2);
  assert.equal((await packProject(restored)).assets[0], first.assets[0]);
  await assert.rejects(unpackProject(first.project, new Map()), /missing/);
});

test('compact MVCAD roundtrips references larger than the former 50 MB project limit', async () => {
  const positions = new Float32Array(1_500_000 * 9);
  positions[0] = 12.5;
  positions[positions.length - 1] = -42.25;
  const doc = project(positions);
  const file = await exportProjectFile(doc);
  assert.ok(file.size > 50_000_000);
  assert.ok(file.size < positions.byteLength + 5000);
  const restored = await importProjectFile(file);
  assert.equal(restored.references[0].positions.length, positions.length);
  assert.equal(restored.references[0].positions[0], 12.5);
  assert.equal(restored.references[0].positions.at(-1), -42.25);
});

test('project files accept legacy JSON and reject incomplete or invalid binary data', async () => {
  const legacy = project([0, 0, 0, 1, 0, 0, 0, 1, 0]);
  assert.deepEqual(await importProjectFile(new Blob([JSON.stringify(legacy)])), legacy);
  const plain = newDocument();
  assert.deepEqual(JSON.parse(await (await exportProjectFile(plain)).text()), plain);
  const binary = await exportProjectFile(project());
  await assert.rejects(importProjectFile(binary.slice(0, binary.size - 1)), /incomplete/);
  await assert.rejects(importProjectFile(new Blob([binary, 'unexpected'])), /Unexpected/);
  await assert.rejects(importProjectFile(new Blob(['MVCAD2\r\n'])), /Incomplete/);
  const bad = project(new Float32Array([NaN, 0, 0, 1, 0, 0, 0, 1, 0]));
  await assert.rejects(importProjectFile(await exportProjectFile(bad)), /Invalid reference/);
});

test('a 1 mm³ capillary network (thousands of vessels, 150k points) saves and opens', async () => {
  // Sized like the SSp1 cortex block: 5,655 vessels and about 150,000 centerline points.
  const vessels = 6000,
    perVessel = 26;
  const points = [];
  for (let i = 0; i < vessels * perVessel; i++)
    points.push({
      id: `p${i}`,
      name: `P${i}`,
      x: (i % 1000) + 0.5,
      y: Math.floor(i / 1000) * 0.25,
      z: i % 7,
    });
  const curves = Array.from({ length: vessels }, (_, c) => ({
    id: `c${c}`,
    name: `Vessel ${c}`,
    visible: true,
    nodes: Array.from({ length: perVessel }, (_, k) => ({
      id: `c${c}n${k}`,
      point: { setId: 'net', pointId: `p${c * perVessel + k}` },
      connection: 'spline',
      ...(k ? { diameter: 3.6 } : {}),
    })),
  }));
  const doc = {
    ...newDocument(),
    pointSets: [{ id: 'net', name: 'Network', visible: true, points, sourceFiles: [] }],
    curves,
  };
  const restored = await importProjectFile(await exportProjectFile(doc));
  assert.equal(restored.curves.length, vessels);
  assert.equal(restored.pointSets[0].points.length, vessels * perVessel);
  assert.equal(restored.curves.at(-1).nodes.at(-1).diameter, 3.6);
});

test('image references come back as the same data URL', async () => {
  const png =
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg==';
  const doc = {
    ...newDocument(),
    references: [
      {
        id: 'pic',
        name: 'Picture',
        kind: 'image',
        visible: true,
        opacity: 1,
        dataUrl: png,
        planeId: 'front',
        width: 100,
        height: 100,
        centerU: 0,
        centerV: 0,
      },
    ],
  };
  const restored = await importProjectFile(await exportProjectFile(doc));
  assert.equal(restored.references[0].dataUrl, png);
  assert.deepEqual(restored, doc);
});
