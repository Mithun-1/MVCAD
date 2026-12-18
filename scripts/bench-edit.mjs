// Time a full CAD body build of a saved project, then the rebuild after one
// edit, headlessly, with tasks on worker threads as the app runs them.
// usage: node scripts/bench-edit.mjs project.mvcad|document.json [--workers n] [--curve name]
//   [--scale 0.9] [--node i] [--remove-caps] [--json out.json]
// The edit scales the diameter of one curve (or of one node with --node).
import { readFile, writeFile } from 'node:fs/promises';
import { performance } from 'node:perf_hooks';
import { Worker } from 'node:worker_threads';
import init from 'replicad-opencascadejs';
import * as cad from 'replicad';
import * as cadBody from '../src/cadBody.ts';
import { CadPool } from '../src/cadPool.ts';
import { importProjectFile } from '../src/projectFile.ts';

const args = process.argv.slice(2);
const file = args.find((a, i) => !a.startsWith('--') && !args[i - 1]?.startsWith('--'));
if (!file) throw new Error('usage: node scripts/bench-edit.mjs project.mvcad [--workers n] [--curve name]');
const option = (name) => (args.includes(name) ? args[args.indexOf(name) + 1] : undefined);
const removeCaps = args.includes('--remove-caps');
const workers = Number(option('--workers') ?? 8);
const scale = Number(option('--scale') ?? 0.9);
const doc = await importProjectFile(new Blob([await readFile(file)]));
const kernel = (
  await WebAssembly.instantiate(await readFile(new URL('../engine/planes.wasm', import.meta.url)), {})
).instance.exports;
const points = new Map(doc.pointSets.map((s) => [s.id, new Map(s.points.map((p) => [p.id, p]))]));
const evaluate = (curves) =>
  curves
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
        nodeOffsets: curve.nodes.map((n, i) =>
          i === 0 ? 0 : (offset += n.connection === 'spline' ? 24 : 1),
        ),
      };
    });
const oc = await init({ print: () => {}, printErr: () => {} });
cad.setOC(oc);
const pool = new CadPool(
  () => {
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
  },
  workers,
  // Large enough to keep every task of a big network.
  4 * 1024 ** 3,
);
// Kept between builds, as the app keeps it: only changed regions are sewn again.
// (An older checkout without one builds every time from scratch.)
const assembler =
  cadBody.CadAssembler && !args.includes('--no-regions') ? new cadBody.CadAssembler(oc) : undefined;
const seconds = (from) => +((performance.now() - from) / 1000).toFixed(2);
const build = async (input, label) => {
  const evaluated = evaluate(input.curves);
  const stages = { label, tasks: 0, rebuilt: 0, pieces: 0, rebuiltPieces: 0 };
  const start = performance.now();
  let planEnd = start,
    runStart = start,
    runEnd = start;
  const body = await cadBody.buildCadBodyAsync(
    oc,
    input,
    evaluated,
    removeCaps,
    async (tasks, done) => {
      runStart = performance.now();
      const missing = pool.missing(tasks);
      stages.tasks = tasks.length;
      stages.rebuilt = missing.length;
      stages.pieces = tasks.reduce((n, task) => n + task.pieces.length, 0);
      stages.rebuiltPieces = missing.reduce((n, task) => n + task.pieces.length, 0);
      const results = await pool.run(tasks, done);
      // What the pool keeps of the results, as it counts it.
      stages.resultMB = Math.round(
        results.reduce(
          (sum, r) =>
            sum +
            r.brep.length * 2 +
            r.positions.byteLength +
            r.normals.byteLength +
            r.indices.byteLength +
            r.edges.reduce((n, e) => n + e.positions.byteLength, 0),
          0,
        ) / 1048576,
      );
      runEnd = performance.now();
      return results;
    },
    () => {},
    () => (planEnd = performance.now()),
    assembler,
  );
  const end = performance.now();
  return {
    ...stages,
    seconds: seconds(start),
    planSeconds: +((planEnd - start) / 1000).toFixed(2),
    taskSeconds: +((runEnd - runStart) / 1000).toFixed(2),
    assembleSeconds: +((end - runEnd) / 1000).toFixed(2),
    bodies: body.bodies,
    faces: body.cadFaces?.length ?? 0,
    warnings: body.warnings?.length ?? 0,
    regions: assembler && { ...assembler.stats },
    body,
  };
};

const strip = ({ body, ...rest }) => rest;
// Workers load their kernels during the first build; time it all the same.
const full = await build(doc, 'full build');
console.log(JSON.stringify(strip(full)));
// The edit: one curve's diameter, all of it or at one node.
const chosen = option('--curve')
  ? doc.curves.find((curve) => curve.name === option('--curve'))
  : doc.curves[Math.floor(doc.curves.length / 2)];
if (!chosen) throw new Error('No such curve.');
const node = option('--node');
const edited = {
  ...doc,
  curves: doc.curves.map((curve) =>
    curve !== chosen
      ? curve
      : {
          ...curve,
          nodes: curve.nodes.map((n, i) =>
            n.diameter !== undefined && (node === undefined || i === Number(node))
              ? { ...n, diameter: n.diameter * scale }
              : n,
          ),
        },
  ),
};
const edit = await build(edited, `edit ${chosen.name}${node !== undefined ? ' node ' + node : ''} x${scale}`);
console.log(JSON.stringify(strip(edit)));
// Undo: every task is kept, so this is the cost of planning and assembly alone.
const undo = await build(doc, 'undo');
console.log(JSON.stringify(strip(undo)));
pool.dispose();
const summary = { file, workers, removeCaps, runs: [full, edit, undo].map(strip) };
if (option('--json')) await writeFile(option('--json'), JSON.stringify(summary, null, 1));
