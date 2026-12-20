// A large synthetic case for viewer performance tests (SSp1 size: ~15k segments, ~1M points).
//
//   node tests/viewer/make_large_case.mjs <outCaseDir> [--segments 15000] [--points 1000000]
//
// A jittered 3D lattice of junctions joined by wavy vessels sampled about every 0.75 µm.
import { mkdir, writeFile, rm } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { rng } from './gen_util.mjs';

export async function makeLargeCase(out, { segments: wanted = 15000, points: wantedPoints = 1_000_000, seed = 5 } = {}) {
  out = resolve(out);
  await rm(out, { recursive: true, force: true });
  for (const d of ['stages', 'reference', 'views', 'review']) await mkdir(join(out, d), { recursive: true });
  const random = rng(seed);
  const spacing = 50;
  const [nx, ny, nz] = [24, 12, 24];
  const size = [nx * spacing, ny * spacing, nz * spacing];
  const node = (i, j, k) => (i * ny + j) * nz + k;
  const nodePos = [];
  for (let i = 0; i < nx; i++)
    for (let j = 0; j < ny; j++)
      for (let k = 0; k < nz; k++) nodePos.push([(i + 0.5) * spacing + 14 * random.normal(), (j + 0.5) * spacing + 14 * random.normal(), (k + 0.5) * spacing + 14 * random.normal()]);
  let edges = [];
  for (let i = 0; i < nx; i++)
    for (let j = 0; j < ny; j++)
      for (let k = 0; k < nz; k++) {
        if (i + 1 < nx) edges.push([node(i, j, k), node(i + 1, j, k), 'x', i, j, k]);
        if (j + 1 < ny) edges.push([node(i, j, k), node(i, j + 1, k), 'y', i, j, k]);
        if (k + 1 < nz) edges.push([node(i, j, k), node(i, j, k + 1), 'z', i, j, k]);
      }
  // keep a random subset
  for (let e = edges.length - 1; e > 0; e--) {
    const r = Math.floor(random() * (e + 1));
    [edges[e], edges[r]] = [edges[r], edges[e]];
  }
  edges = edges.slice(0, wanted);
  const totalLength = edges.reduce((sum, [a, b]) => sum + Math.hypot(...nodePos[a].map((v, q) => v - nodePos[b][q])), 0);
  const step = (totalLength * 0.99) / wantedPoints;
  const points = [];
  const used = new Map();
  const pointOf = (n) => {
    if (!used.has(n)) {
      used.set(n, points.length / 3);
      points.push(...nodePos[n].map((v) => Math.round(v * 100) / 100));
    }
    return used.get(n);
  };
  const segs = [];
  edges.forEach(([a, b, axis, i, j], id) => {
    const A = nodePos[a],
      B = nodePos[b];
    const d = B.map((v, q) => v - A[q]);
    const len = Math.hypot(...d);
    const n = Math.max(2, Math.round(len / step));
    const w = Math.abs(d[0]) < 0.6 * len ? [1, 0, 0] : [0, 1, 0];
    const p1 = [d[1] * w[2] - d[2] * w[1], d[2] * w[0] - d[0] * w[2], d[0] * w[1] - d[1] * w[0]];
    const l1 = Math.hypot(...p1);
    const amp = 4 + 6 * random(),
      waves = 1 + Math.floor(random() * 2),
      phase = random() * Math.PI;
    const p = [pointOf(a)];
    for (let s = 1; s < n; s++) {
      const t = s / n;
      const bulge = amp * Math.sin(Math.PI * t * waves + phase) * Math.sin(Math.PI * t);
      for (let q = 0; q < 3; q++) points.push(Math.round((A[q] + t * d[q] + (bulge * p1[q]) / l1 + 0.15 * random.normal()) * 100) / 100);
      p.push(points.length / 3 - 1);
    }
    p.push(pointOf(b));
    const trunk = axis === 'z' && (i % 6 === 1 || i % 6 === 4) && j % 4 === 1;
    const label = trunk ? (i % 6 === 1 ? 'A' : 'V') : 'C';
    const dia = trunk ? 9 + 5 * random() : 3.5 + 3 * random();
    segs.push({ id: id + 1, p, d: Math.round(dia * 100) / 100, label, flag: random() < 0.01 ? 'synthetic flag' : null });
  });
  const stage = { schema: 1, points, segments: segs };
  const text = JSON.stringify(stage);
  await writeFile(join(out, 'stages', 'large.json'), text);
  await writeFile(
    join(out, 'stages', 'stages.json'),
    JSON.stringify({ stages: [{ id: 'large', title: 'Large synthetic network', kind: 'centerlines', file: 'large.json', status: 'done', stats: { segments: segs.length, points: points.length / 3 } }] }, null, 2),
  );
  await writeFile(join(out, 'reference', 'references.json'), JSON.stringify({ items: [] }));
  await writeFile(join(out, 'case.json'), JSON.stringify({ schema: 1, name: 'Large synthetic', units: 'um', domain: { min: [0, 0, 0], max: size }, Lstar_um: null, grid: null, mesh: { size_um: 0.4 }, model: null }, null, 2));
  return { out, segments: segs.length, points: points.length / 3, bytes: text.length };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const out = args.find((a) => !a.startsWith('--') && !/^\d+$/.test(a));
  const opt = (name, def) => (args.includes(name) ? Number(args[args.indexOf(name) + 1]) : def);
  if (!out) {
    console.error('usage: node tests/viewer/make_large_case.mjs <outCaseDir> [--segments 15000] [--points 1000000]');
    process.exit(1);
  }
  console.log(JSON.stringify(await makeLargeCase(out, { segments: opt('--segments', 15000), points: opt('--points', 1_000_000) })));
}
