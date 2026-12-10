// Time the exact CAD body build of a saved project, headlessly.
// usage: node scripts/bench-cad.mjs project.mvcad [--remove-caps] [--workers n] [--step out.step] [--json out.json]
import { readFile, writeFile } from 'node:fs/promises';
import { performance } from 'node:perf_hooks';
import init from 'replicad-opencascadejs';
import * as cad from 'replicad';
import { Worker } from 'node:worker_threads';
import { assembleCadBody, buildCadBody, buildCadBodyAsync } from '../src/cadBody.ts';
import { CadPool } from '../src/cadPool.ts';
import { planCadBody } from '../src/cadPlan.ts';
import { runCadTask } from '../src/cadTask.ts';
import { importProjectFile } from '../src/projectFile.ts';
import { exportCadStep } from '../src/stepExport.ts';

const args = process.argv.slice(2);
const file = args.find((a) => !a.startsWith('--'));
if (!file)
  throw new Error('usage: node scripts/bench-cad.mjs project.mvcad [--remove-caps] [--step out.step]');
const option = (name) => (args.includes(name) ? args[args.indexOf(name) + 1] : undefined);
const removeCaps = args.includes('--remove-caps');
const doc = await importProjectFile(new Blob([await readFile(file)]));
const kernel = (
  await WebAssembly.instantiate(await readFile(new URL('../engine/planes.wasm', import.meta.url)), {})
).instance.exports;
const points = new Map(doc.pointSets.map((s) => [s.id, new Map(s.points.map((p) => [p.id, p]))]));
const evaluated = doc.curves
  .filter((curve) => !curve.suppressed)
  .map((curve) => {
    new Float64Array(kernel.memory.buffer, kernel.point_buffer(), curve.nodes.length * 3).set(
      curve.nodes.flatMap((n) => {
        const p = points.get(n.point.setId).get(n.point.pointId);
        return [p.x, p.y, p.z];
      }),
    );
    new Int32Array(kernel.memory.buffer, kernel.curve_modes(), curve.nodes.length).set(
      curve.nodes.map((n) => (n.connection === 'spline' ? 1 : 0)),
    );
    const count = kernel.evaluate_curve(curve.nodes.length);
    if (count < 0) throw new Error('Curve evaluation failed: ' + curve.name);
    let offset = 0;
    return {
      id: curve.id,
      positions: new Float64Array(kernel.memory.buffer, kernel.curve_data(), count * 3).slice(),
      nodeOffsets: curve.nodes.map((n, i) => (i === 0 ? 0 : (offset += n.connection === 'spline' ? 24 : 1))),
    };
  });
const started = performance.now();
const oc = await init({ print: () => {}, printErr: () => {} });
cad.setOC(oc);
const kernelSeconds = (performance.now() - started) / 1000;
const t0 = performance.now();
const body = buildCadBody(oc, doc, evaluated, removeCaps);
const seconds = (performance.now() - t0) / 1000;
// The same build stage by stage: where one thread spends its time.
const phases = { plan: 0, sweep: 0, union: 0, fillet: 0, measure: 0, mesh: 0, edges: 0, stitch: 0 };
let tasks = 0,
  pieces = 0,
  slowest = 0;
if (!args.includes('--no-stages')) {
  let t = performance.now();
  const plan = planCadBody(doc, evaluated);
  phases.plan = (performance.now() - t) / 1000;
  tasks = plan.tasks.length;
  pieces = plan.tasks.reduce((n, task) => n + task.pieces.length, 0);
  const results = plan.tasks.map((task) => {
    const start = performance.now();
    const result = runCadTask(oc, task);
    slowest = Math.max(slowest, (performance.now() - start) / 1000);
    for (const [stage, value] of Object.entries(result.timings)) phases[stage] += value;
    return result;
  });
  t = performance.now();
  assembleCadBody(oc, plan, results, removeCaps);
  phases.stitch = (performance.now() - t) / 1000;
}
// The build as the app runs it: tasks on worker threads, results kept.
const workers = Number(option('--workers') ?? 0);
let parallel;
if (workers > 0) {
  const pool = new CadPool(() => {
    const worker = new Worker(new URL('../tests/cadTask.worker.mjs', import.meta.url));
    const adapter = {
      postMessage: (message) => worker.postMessage(message),
      terminate: () => void worker.terminate(),
      onmessage: null,
      onerror: null,
    };
    worker.on('message', (data) => adapter.onmessage?.({ data }));
    worker.on('error', (error) => adapter.onerror?.({ message: error.message }));
    return adapter;
  }, workers);
  const timed = async () => {
    const start = performance.now();
    await buildCadBodyAsync(oc, doc, evaluated, removeCaps, (list, done) => pool.run(list, done));
    return +((performance.now() - start) / 1000).toFixed(2);
  };
  // First with workers that still have to load their kernel, then with
  // loaded workers and no kept results, then with every result kept.
  const cold = await timed();
  pool.clear();
  const warm = await timed();
  const kept = await timed();
  parallel = { workers, coldSeconds: cold, seconds: warm, keptSeconds: kept };
  pool.dispose();
}
const summary = {
  file,
  removeCaps,
  kernelSeconds: +kernelSeconds.toFixed(2),
  seconds: +seconds.toFixed(2),
  parallel,
  tasks,
  pieces,
  slowestTask: +slowest.toFixed(2),
  phases: Object.fromEntries(Object.entries(phases).map(([k, v]) => [k, +v.toFixed(2)])),
  bodies: body.bodies,
  skipped: body.skipped,
  faces: body.cadFaces?.length ?? 0,
  triangles: body.indices.length / 3,
  brepBytes: (body.cadBreps ?? []).reduce((n, b) => n + b.length, 0),
  warnings: body.warnings ?? [],
};
if (body.cadBreps?.length) {
  const shapes = body.cadBreps.map((b) => cad.deserializeShape(b));
  summary.solids = shapes.reduce((n, s) => n + s.solids.length, 0);
  summary.volume = +shapes.reduce((n, s) => n + cad.measureVolume(s), 0).toFixed(3);
  summary.area = +shapes.reduce((n, s) => n + cad.measureArea(s), 0).toFixed(3);
  shapes.forEach((s) => s.delete());
}
console.log(JSON.stringify(summary, null, 1));
if (option('--json')) await writeFile(option('--json'), JSON.stringify(summary, null, 1));
if (option('--step') && body.cadBreps?.length)
  await writeFile(
    option('--step'),
    Buffer.from(await exportCadStep(body.cadBreps, 'MVCAD bench', 'mm').arrayBuffer()),
  );
