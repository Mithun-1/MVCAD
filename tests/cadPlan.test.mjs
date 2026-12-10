import { before, test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { Worker } from 'node:worker_threads';
import init from 'replicad-opencascadejs';
import * as cad from 'replicad';
import { assembleCadBody, buildCadBody, buildCadBodyAsync } from '../src/cadBody.ts';
import { planCadBody, radiusAt } from '../src/cadPlan.ts';
import { CadPool } from '../src/cadPool.ts';
import { previewBody } from '../src/cadPreview.ts';
import { runCadTask } from '../src/cadTask.ts';
import { newDocument } from '../src/model.ts';

let oc, kernel;
before(async () => {
  oc = await init({ print: () => {}, printErr: () => {} });
  cad.setOC(oc);
  kernel = (await WebAssembly.instantiate(await readFile('engine/planes.wasm'), {})).instance.exports;
});
function document(points, curves) {
  const doc = newDocument();
  doc.pointSets = [
    {
      id: 'points',
      name: 'Points',
      visible: true,
      sourceFiles: [],
      points: points.map(([x, y, z], i) => ({ id: String(i), name: `P${i}`, x, y, z })),
    },
  ];
  doc.curves = curves.map((nodes, c) => ({
    id: `curve${c}`,
    name: `Vessel ${c + 1}`,
    visible: true,
    nodes: nodes.map(([point, diameter, connection = 'line'], i) => ({
      id: `n${i}`,
      point: { setId: 'points', pointId: String(point) },
      connection,
      ...(diameter ? { diameter } : {}),
    })),
  }));
  return doc;
}
function evaluate(doc) {
  return doc.curves.map((curve) => {
    const values = curve.nodes.flatMap((n) => {
      const p = doc.pointSets[0].points.find((p) => p.id === n.point.pointId);
      return [p.x, p.y, p.z];
    });
    new Float64Array(kernel.memory.buffer, kernel.point_buffer(), values.length).set(values);
    new Int32Array(kernel.memory.buffer, kernel.curve_modes(), curve.nodes.length).set(
      curve.nodes.map((n) => (n.connection === 'spline' ? 1 : 0)),
    );
    const count = kernel.evaluate_curve(curve.nodes.length);
    let offset = 0;
    return {
      id: curve.id,
      positions: new Float64Array(kernel.memory.buffer, kernel.curve_data(), count * 3).slice(),
      nodeOffsets: curve.nodes.map((n, i) => (i === 0 ? 0 : (offset += n.connection === 'spline' ? 24 : 1))),
    };
  });
}
// A long trunk with one side branch: free runs on both sides of a junction.
const tee = () =>
  document(
    [
      [0, 0, 0],
      [0, 200, 0],
      [0, 400, 0],
      [200, 200, 0],
    ],
    [
      [[0], [1, 8], [2, 8]],
      [[1], [3, 6]],
    ],
  );
function meshVolume(mesh) {
  const p = mesh.positions,
    t = mesh.indices;
  let volume = 0;
  for (let i = 0; i < t.length; i += 3) {
    const [a, b, c] = [t[i] * 3, t[i + 1] * 3, t[i + 2] * 3];
    volume +=
      (p[a] * (p[b + 1] * p[c + 2] - p[b + 2] * p[c + 1]) -
        p[a + 1] * (p[b] * p[c + 2] - p[b + 2] * p[c]) +
        p[a + 2] * (p[b] * p[c + 1] - p[b + 1] * p[c])) /
      6;
  }
  return volume;
}
const solidVolume = (mesh) => {
  const shapes = mesh.cadBreps.map((brep) => cad.deserializeShape(brep));
  const volume = shapes.reduce((sum, shape) => sum + cad.measureVolume(shape), 0);
  const solids = shapes.reduce((sum, shape) => sum + shape.solids.length, 0);
  shapes.forEach((shape) => shape.delete());
  return { volume, solids };
};
const createWorker = (sent) => () => {
  const worker = new Worker(new URL('./cadTask.worker.mjs', import.meta.url));
  const adapter = {
    postMessage: (message) => {
      sent.count++;
      worker.postMessage(message);
    },
    terminate: () => void worker.terminate(),
    onmessage: null,
    onerror: null,
  };
  worker.on('message', (data) => adapter.onmessage?.({ data }));
  worker.on('error', (error) => adapter.onerror?.({ message: error.message }));
  return adapter;
};

test('a body is planned as independent tasks that stitch into the solid of one whole union', () => {
  const doc = tee(),
    curves = evaluate(doc);
  const plan = planCadBody(doc, curves);
  assert.ok(plan.tasks.length >= 4, 'free runs and the junction are separate tasks');
  assert.equal(plan.tasks.filter((task) => task.pieces.length > 1).length, 1, 'one junction to unite');
  assert.equal(new Set(plan.tasks.map((task) => task.key)).size, plan.tasks.length);
  assert.deepEqual(
    planCadBody(doc, curves).tasks.map((task) => task.key),
    plan.tasks.map((task) => task.key),
    'a task is identified by its inputs alone',
  );
  const pieces = buildCadBody(oc, doc, curves, false);
  const whole = planCadBody(doc, curves, { whole: true });
  assert.equal(whole.tasks.length, 1);
  const single = assembleCadBody(
    oc,
    whole,
    whole.tasks.map((task) => runCadTask(oc, task)),
    false,
  );
  const a = solidVolume(pieces),
    b = solidVolume(single);
  assert.equal(pieces.bodies, 1);
  assert.deepEqual([a.solids, b.solids], [1, 1]);
  assert.ok(Math.abs(a.volume - b.volume) < 1e-4 * b.volume, `${a.volume} vs ${b.volume}`);
  assert.ok(Math.abs(meshVolume(pieces) - a.volume) < 0.01 * a.volume, 'display mesh is closed and outward');
  // Changing one vessel leaves the tasks of untouched runs as they were.
  const edited = tee();
  edited.curves[1].nodes[1].diameter = 5;
  const keys = new Set(planCadBody(edited, evaluate(edited)).tasks.map((task) => task.key));
  const kept = plan.tasks.filter((task) => keys.has(task.key)).length;
  assert.ok(kept >= 2 && kept < plan.tasks.length, `${kept} of ${plan.tasks.length} tasks kept`);
});

test('Remove leaves an open shell of a multi-task junction body with every wall in place', () => {
  const doc = tee(),
    curves = evaluate(doc);
  const closed = buildCadBody(oc, doc, curves, false);
  const open = buildCadBody(oc, doc, curves, true);
  assert.equal(open.bodies, 1);
  assert.equal(open.surfaceShell, true);
  const shape = cad.deserializeShape(open.cadBreps[0]),
    solid = cad.deserializeShape(closed.cadBreps[0]);
  assert.equal(shape.solids.length, 0);
  assert.ok(shape.faces.every((face) => face.geomType !== 'PLANE'));
  assert.equal(solid.faces.filter((face) => face.geomType === 'PLANE').length, 3);
  assert.equal(shape.faces.length, solid.faces.length - 3);
  // Wall area is unchanged: only the three flat ends are gone.
  const caps = Math.PI * (16 + 16 + 9);
  assert.ok(Math.abs(cad.measureArea(solid) - cad.measureArea(shape) - caps) < 1e-3);
  shape.delete();
  solid.delete();
});

test('worker pool builds the same body, keeps finished tasks and drops superseded ones', async () => {
  const doc = tee(),
    curves = evaluate(doc);
  const sent = { count: 0 };
  const pool = new CadPool(createWorker(sent), 2);
  try {
    const plan = planCadBody(doc, curves);
    assert.equal(pool.missing(plan.tasks).length, plan.tasks.length);
    const progress = [];
    const parallel = await buildCadBodyAsync(
      oc,
      doc,
      curves,
      false,
      (tasks, done) => pool.run(tasks, done),
      (value) => progress.push(value),
    );
    const serial = buildCadBody(oc, doc, curves, false);
    assert.equal(parallel.bodies, 1);
    assert.ok(Math.abs(solidVolume(parallel).volume - solidVolume(serial).volume) < 1e-6);
    assert.equal(parallel.indices.length, serial.indices.length);
    assert.deepEqual(
      parallel.cadEdges.map((edge) => edge.key).sort(),
      serial.cadEdges.map((edge) => edge.key).sort(),
    );
    assert.equal(sent.count, plan.tasks.length);
    assert.equal(pool.missing(plan.tasks).length, 0);
    assert.ok(progress.length > plan.tasks.length && progress.at(-1) === 100);
    // The same body without its end caps needs no task to run again.
    const open = await buildCadBodyAsync(oc, doc, curves, true, (tasks, done) => pool.run(tasks, done));
    assert.equal(open.surfaceShell, true);
    assert.equal(sent.count, plan.tasks.length);
    // A newer build cancels what no worker has started; started work is kept.
    const edited = tee();
    edited.pointSets[0].points[3].x = 220;
    edited.curves[0].nodes[1].diameter = 7;
    edited.curves[0].nodes[2].diameter = 7;
    const next = planCadBody(edited, evaluate(edited));
    const fresh = pool.missing(next.tasks).length;
    assert.ok(fresh > 2);
    const superseded = pool.run(next.tasks);
    pool.cancel();
    await assert.rejects(superseded, (error) => error.cancelled === true);
    assert.equal(pool.missing(next.tasks).length, fresh - 2, 'the two started tasks finished and were kept');
    const again = await pool.run(next.tasks);
    assert.equal(again.length, next.tasks.length);
    assert.equal(pool.missing(next.tasks).length, 0);
  } finally {
    pool.dispose();
  }
});

test('a task that fails rejects its build, and the pool replaces the worker and keeps working', async () => {
  const doc = tee(),
    curves = evaluate(doc);
  const plan = planCadBody(doc, curves);
  const junction = plan.tasks.find((task) => task.pieces.length > 1);
  let started = 0,
    stopped = 0;
  // A worker that fails the junction task once, as a kernel error would.
  let fail = true;
  const real = createWorker({ count: 0 });
  const pool = new CadPool(() => {
    started++;
    const worker = real();
    return {
      postMessage(message) {
        if (fail && message.task.key === junction.key) {
          fail = false;
          queueMicrotask(() =>
            this.onmessage?.({
              data: { id: message.id, error: 'Could not join Vessel 1, Vessel 2.', planFailure: true },
            }),
          );
        } else worker.postMessage(message);
      },
      terminate: () => {
        stopped++;
        worker.terminate();
      },
      set onmessage(handler) {
        worker.onmessage = handler;
        this.handler = handler;
      },
      get onmessage() {
        return this.handler;
      },
      set onerror(handler) {
        worker.onerror = handler;
      },
    };
  }, 1);
  try {
    await assert.rejects(pool.run(plan.tasks), (error) => {
      assert.match(error.message, /Could not join Vessel 1, Vessel 2/);
      assert.equal(error.planFailure, true);
      return true;
    });
    assert.equal(stopped, 1, 'the worker of a failed task is replaced');
    assert.equal(pool.missing(plan.tasks).length, 1, 'every other task finished and was kept');
    const results = await pool.run(plan.tasks);
    assert.equal(results.length, plan.tasks.length);
    assert.equal(started, 2);
  } finally {
    pool.dispose();
  }
  const coincident = document(
    [
      [0, 0, 0],
      [0, 10, 0],
      [0, 10, 0],
    ],
    [[[0], [1, 4], [2, 4]]],
  );
  assert.throws(
    () => buildCadBody(oc, coincident, evaluate(coincident), false),
    /Vessel 1 contains coincident/,
  );
});

test('a staircase taper and a sharp diameter step sweep to the designed volume', () => {
  // A curved vessel whose diameter falls by 0.02 per node, then steps from 6 to 4.
  const points = [],
    nodes = [];
  for (let i = 0; i <= 40; i++) {
    points.push([i * 2, 12 * Math.sin(i / 8), 6 * Math.cos(i / 11)]);
    nodes.push([i, i === 0 ? undefined : i <= 30 ? 6.6 - i * 0.02 : 4, 'spline']);
  }
  const doc = document(points, [nodes]);
  const curves = evaluate(doc);
  const plan = planCadBody(doc, curves);
  const expected = plan.tasks
    .flatMap((task) => task.pieces)
    .reduce((sum, piece) => {
      const steps = 4000;
      let volume = 0;
      for (let i = 0; i < steps; i++)
        volume +=
          (Math.PI * radiusAt(piece.law, ((i + 0.5) * piece.length) / steps).value ** 2 * piece.length) /
          steps;
      return sum + volume;
    }, 0);
  const body = buildCadBody(oc, doc, curves, false);
  assert.equal(body.bodies, 1);
  assert.deepEqual(body.warnings ?? [], []);
  const shape = cad.deserializeShape(body.cadBreps[0]);
  assert.equal(shape.solids.length, 1);
  assert.ok(new oc.BRepCheck_Analyzer(shape.wrapped, true, false).IsValid());
  // The display mesh is an independent measure of the swept surface.
  const volume = meshVolume(body);
  assert.ok(Math.abs(volume / expected - 1) < 0.01, `${volume} vs ${expected}`);
  // A surface that had to follow every stair would need far more triangles.
  assert.ok(body.indices.length / 3 < 60000, `${body.indices.length / 3} triangles`);
  shape.delete();
});

test('a fillet belongs to its junction, survives digit noise in its edges, and warns when it cannot be built', () => {
  const doc = tee(),
    curves = evaluate(doc);
  const base = planCadBody(doc, curves);
  const sharp = buildCadBody(oc, doc, curves, false);
  const edges = sharp.cadEdges
    .filter((edge) => edge.key.startsWith('BSPLINE_CURVE:'))
    .map((edge) => edge.key);
  assert.equal(edges.length, 2);
  doc.fillets = [{ id: 'fillet', name: 'Fillet 1', radius: 1, edges }];
  const plan = planCadBody(doc, curves);
  const withFillet = plan.tasks.filter((task) => task.fillets.length);
  assert.equal(withFillet.length, 1);
  assert.ok(withFillet[0].pieces.length > 1, 'only the junction task carries the fillet');
  assert.deepEqual(withFillet[0].fillets[0].edges, edges);
  // A second junction further along keeps its task: it is not rebuilt.
  const two = document(
    [
      [0, 0, 0],
      [0, 200, 0],
      [0, 400, 0],
      [200, 200, 0],
      [0, 700, 0],
      [200, 400, 0],
    ],
    [
      [[0], [1, 8], [2, 8], [4, 8]],
      [[1], [3, 6]],
      [[2], [5, 6]],
    ],
  );
  const twoCurves = evaluate(two);
  const junctions = (list) => list.tasks.filter((task) => task.pieces.length > 1).map((task) => task.key);
  const before = junctions(planCadBody(two, twoCurves));
  two.fillets = doc.fillets;
  const after = junctions(planCadBody(two, twoCurves));
  assert.equal(before.length, 2);
  assert.equal(after.filter((key) => before.includes(key)).length, 1);
  assert.ok(base.tasks.length === plan.tasks.length);
  const rounded = buildCadBody(oc, doc, curves, false);
  assert.deepEqual(rounded.warnings ?? [], []);
  assert.ok(rounded.cadFaces.length > sharp.cadFaces.length);
  const volume = solidVolume(rounded).volume;
  assert.ok(volume > solidVolume(sharp).volume, 'a junction fillet adds material');
  // The same edges as another build would write them: last digits differ.
  doc.fillets[0].edges = edges.map((key) =>
    key.replace(
      /(-?\d+),(-?\d+),(-?\d+);/,
      (_, x, y, z) => `${Number(x) + 7},${Number(y) - 5},${Number(z) + 3};`,
    ),
  );
  assert.notDeepEqual(doc.fillets[0].edges, edges);
  const noisy = buildCadBody(oc, doc, curves, false);
  assert.ok(Math.abs(solidVolume(noisy).volume - volume) < 1e-6 * volume);
  // An edge that is nowhere on the body is still reported.
  doc.fillets[0].edges = [edges[0].replace(/(-?\d+),/, (_, x) => `${Number(x) + 500000},`)];
  assert.throws(() => buildCadBody(oc, doc, curves, false), /selected edge changed/);
  // A radius larger than the branch cannot roll along the junction curve.
  doc.fillets[0].edges = edges;
  doc.fillets[0].radius = 30;
  const failed = buildCadBody(oc, doc, curves, false);
  assert.equal(failed.bodies, 1);
  assert.equal(failed.warnings.length, 1);
  assert.match(failed.warnings[0], /^Fillet 1: radius 30 cannot be built .* Vessel 1, Vessel 2/);
  assert.ok(Math.abs(solidVolume(failed).volume - solidVolume(sharp).volume) < 1e-6 * volume);
});

test('preview mesh is closed, outward and follows the centerline diameters', () => {
  const doc = tee(),
    curves = evaluate(doc);
  const plan = planCadBody(doc, curves);
  const mesh = previewBody(plan.paths, plan.skipped);
  assert.equal(mesh.preview, true);
  assert.equal(mesh.bodies, 1);
  assert.equal(mesh.bodyRanges[0].count, mesh.indices.length);
  assert.equal(mesh.surfaceIds.length, mesh.indices.length / 3);
  const edges = new Map();
  for (let i = 0; i < mesh.indices.length; i += 3)
    for (let j = 0; j < 3; j++) {
      const a = mesh.indices[i + j],
        b = mesh.indices[i + ((j + 1) % 3)];
      edges.set(`${a}:${b}`, (edges.get(`${a}:${b}`) ?? 0) + 1);
    }
  for (const [key, count] of edges) {
    assert.equal(count, 1, `edge ${key} is used once in each direction`);
    assert.equal(edges.get(key.split(':').reverse().join(':')), 1);
  }
  // Overlapping tubes: the trunk and the branch each as an inscribed prism.
  const prism = (10 * Math.sin((2 * Math.PI) / 20)) / 1;
  const expected = prism * (16 * 400 + 9 * 200);
  assert.ok(Math.abs(meshVolume(mesh) / expected - 1) < 1e-3, `${meshVolume(mesh)} vs ${expected}`);
  assert.equal(previewBody([], 0).bodies, 0);
});
