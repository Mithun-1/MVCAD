// Writes a demo review case for the viewer from an MVCAD project (e.g. Armaan's InVivo1.mvcad):
//
//   node tests/viewer/make_demo_case.mjs <project.mvcad> <outCaseDir>
//
// Stages: 01 raw centerlines (noisy, unlabelled, with fake false junctions, a blob and a stub, all
// flagged), 02 the project's final centerlines, 03 a tube surface preview (mesh), 04 the full build
// (pending). Reference: a synthetic "mask surface" STL (jittered fat tubes + blobs + stubs that the
// model does not have) and a synthetic 36-slice PNG stack in Armaan's frame. Plus two agent views,
// one custom page and one answered comment.
import { mkdir, writeFile, copyFile, rm } from 'node:fs/promises';
import { join, basename, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { rng, encodePng, encodeStl, tubeTriangles, blobTriangles, round3 } from './gen_util.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const { openProject } = await import(new URL('../../lib/network.mjs', import.meta.url));

export async function makeDemoCase(projectPath, out) {
  const doc = await openProject(projectPath);
  out = resolve(out);
  await rm(out, { recursive: true, force: true });
  for (const d of ['stages', 'reference/stack', 'views/diameters', 'review', 'model/full']) await mkdir(join(out, d), { recursive: true });
  const random = rng(20261220);

  // ---------- project -> centerline graph (points shared at junctions, curves split at junctions)
  const box = doc.boundingBox.planeIds.map((id) => doc.planes.find((p) => p.id === id).offset);
  const pointsByKey = new Map();
  for (const set of doc.pointSets) for (const p of set.points) pointsByKey.set(`${set.id}/${p.id}`, p);
  const index = new Map(),
    points = [];
  const pid = (key) => {
    if (!index.has(key)) {
      const p = pointsByKey.get(key);
      index.set(key, points.length / 3);
      points.push(round3(p.x), round3(p.y), round3(p.z));
    }
    return index.get(key);
  };
  const occurrences = new Map();
  for (const c of doc.curves) for (const n of c.nodes) occurrences.set(`${n.point.setId}/${n.point.pointId}`, (occurrences.get(`${n.point.setId}/${n.point.pointId}`) ?? 0) + 1);
  const segments = [];
  const labelOf = (v) => (v ? v.charAt(0).toUpperCase() : null);
  for (const c of doc.curves) {
    let cur = null;
    c.nodes.forEach((n, i) => {
      const key = `${n.point.setId}/${n.point.pointId}`;
      const p = pid(key);
      const diameter = n.diameter ?? c.nodes[1]?.diameter;
      if (!cur) cur = { p: [p], dp: [c.nodes[1]?.diameter ?? diameter], vessel: c.nodes[1]?.vessel };
      else {
        cur.p.push(p);
        cur.dp.push(diameter);
        cur.vessel ??= n.vessel;
      }
      const last = i === c.nodes.length - 1;
      if ((occurrences.get(key) > 1 && i > 0) || last) {
        if (cur.p.length > 1) segments.push(cur);
        cur = last ? null : { p: [p], dp: [c.nodes[i + 1]?.diameter ?? diameter], vessel: c.nodes[i + 1]?.vessel };
      }
    });
  }
  const P = (i) => [points[3 * i], points[3 * i + 1], points[3 * i + 2]];
  const finalSegments = segments.map((s, k) => {
    const same = s.dp.every((d) => Math.abs(d - s.dp[0]) < 1e-9);
    return { id: k + 1, p: s.p, ...(same ? { d: s.dp[0] } : { dp: s.dp }), label: labelOf(s.vessel), flag: null };
  });
  // the 5-way junction the README says was kept on purpose
  const kept = nearestSegment(finalSegments, points, [362, 34, 324]);
  if (kept) kept.flag = '5-way junction kept (parting it cuts off a 98 µm capillary)';
  const junctionCount = [...occurrences.values()].filter((n) => n > 1).length;

  // ---------- raw stage: jitter, noisy diameters, fake false junctions, a blob, a stub
  const rawPoints = points.map((v) => round3(v + 0.35 * random.normal()));
  const rawSegments = finalSegments.map((s) => ({ id: s.id, p: s.p.slice(), dp: s.p.map((_, k) => round3((s.dp?.[k] ?? s.d) * (1 + 0.12 * random.normal()))), label: null, flag: null }));
  const addPoint = (xyz) => {
    rawPoints.push(...xyz.map(round3));
    return rawPoints.length / 3 - 1;
  };
  let nextId = 1000;
  const fakes = findCrossings(finalSegments, points, 3);
  const bridges = [];
  for (const { i, j } of fakes) {
    const a = P(i),
      b = P(j);
    const mid = addPoint(a.map((v, k) => (v + b[k]) / 2 + 0.3 * random.normal()));
    const bridge = { id: nextId++, p: [i, mid, j], dp: [5, 5.5, 5], label: null, flag: 'crossing? short bridge along depth between two vessels' };
    rawSegments.push(bridge);
    bridges.push({ ...bridge, at: a.map((v, k) => round3((v + b[k]) / 2)) });
  }
  // blob: four short spurs around a junction of capillaries
  const blobAt = [...occurrences.entries()].filter(([, n]) => n >= 3).map(([key]) => index.get(key))[7] ?? 0;
  const blobCenter = P(blobAt);
  for (let k = 0; k < 4; k++) {
    const dir = [random.normal(), random.normal() * 0.5, random.normal()];
    const l = Math.hypot(...dir);
    const tip = addPoint(blobCenter.map((v, q) => v + (4 * dir[q]) / l));
    rawSegments.push({ id: nextId++, p: [blobAt, tip], dp: [7, 6], label: null, flag: 'blob? spur at a fused junction' });
  }
  // dead-end stub
  const stubSeg = finalSegments[Math.floor(finalSegments.length * 0.6)];
  const stubBase = stubSeg.p[Math.floor(stubSeg.p.length / 2)];
  const sb = P(stubBase);
  const stubPts = [stubBase];
  for (let k = 1; k <= 6; k++) stubPts.push(addPoint([sb[0] + 2.2 * k, sb[1] + 0.4 * k, sb[2] - 1.5 * k]));
  rawSegments.push({ id: nextId++, p: stubPts, dp: stubPts.map(() => 4.5), label: null, flag: 'dead end? stops inside the stack' });

  // ---------- stages
  const t = (min) => new Date(Date.UTC(2026, 11, 19, 22, min)).toISOString();
  const raw = { schema: 1, points: rawPoints, segments: rawSegments };
  const final = { schema: 1, points, segments: finalSegments, openings: [] };
  await writeFile(join(out, 'stages', '01_skeleton.json'), JSON.stringify(raw));
  await writeFile(join(out, 'stages', '02_crossfix.json'), JSON.stringify(final));
  const previewPaths = finalSegments.map((s) => ({ pts: s.p.map(P), r: s.p.map((_, k) => (s.dp?.[k] ?? s.d) / 2) }));
  await writeFile(join(out, 'stages', '03_surface_preview.stl'), encodeStl(new Float32Array(tubeTriangles(previewPaths, { sides: 8 }))));
  const stages = {
    stages: [
      { id: '01_skeleton', title: 'Centerline extraction', kind: 'centerlines', file: '01_skeleton.json', status: 'done', updated: t(0), notes: 'Skeleton of the mask, before graph cleanup. Diameters per point from the distance map. Flagged: bridges along depth, a blob, a stub.', stats: { segments: rawSegments.length, points: rawPoints.length / 3, flagged: rawSegments.filter((s) => s.flag).length } },
      { id: '02_crossfix', title: 'Crossings fixed, labelled', kind: 'centerlines', file: '02_crossfix.json', status: 'done', updated: t(25), notes: 'False crossings cut, + junctions re-joined, A/V/C labels. One 5-way junction kept on purpose (flagged).', stats: { segments: finalSegments.length, points: points.length / 3, junctions: junctionCount } },
      { id: '03_surface_preview', title: 'Surface preview', kind: 'mesh', file: '03_surface_preview.stl', status: 'done', updated: t(31), notes: 'Coarse tube surface of 02 for a quick look; not the CFD mesh.' },
      { id: '04_full_build', title: 'Full-fidelity build', kind: 'mesh', file: null, status: 'pending', notes: 'Run from the Build page (node mvcad.mjs build <case> --background). Output in model/full/.' },
    ],
  };
  await writeFile(join(out, 'stages', 'stages.json'), JSON.stringify(stages, null, 2));

  // ---------- reference surface (what an in vivo mask might look like)
  const refPaths = finalSegments.map((s) => {
    const pts = s.p.filter((_, k) => k % 2 === 0 || k === s.p.length - 1).map((i) => P(i).map((v) => v + 0.4 * random.normal()));
    return { pts, r: pts.map(() => ((s.dp?.[0] ?? s.d) / 2) * 1.12) };
  });
  const extraStubs = [];
  for (let k = 0; k < 3; k++) {
    const s = finalSegments[Math.floor(finalSegments.length * (0.2 + 0.25 * k))];
    const b = P(s.p[Math.floor(s.p.length / 3)]);
    const dir = [random.normal(), random.normal() * 0.3, random.normal()];
    const l = Math.hypot(...dir);
    const pts = [0, 1, 2, 3, 4, 5, 6, 7].map((q) => b.map((v, c) => v + (q * 3 * dir[c]) / l));
    extraStubs.push({ pts, r: pts.map((_, q) => 2.6 - q * 0.15) });
  }
  const blobs = [
    { c: blobCenter, r: 9 },
    { c: P(finalSegments[Math.floor(finalSegments.length * 0.35)].p[2]), r: 7 },
  ];
  const tris = [...tubeTriangles([...refPaths, ...extraStubs], { sides: 9, jitter: 0.06, random }), ...blobs.flatMap((b) => blobTriangles(b.c, b.r, { random }))];
  await writeFile(join(out, 'reference', 'mask_surface.stl'), encodeStl(new Float32Array(tris), 'synthetic mask surface (demo)'));

  // ---------- reference stack: 36 slices along y, 400 x 500 px, Armaan's frame
  const W = 400,
    H = 500,
    S = 36;
  const M = [
    [1, 0, 0, 10.5],
    [0, 0, 1.5, 9],
    [0, -1, 0, 509.5],
  ];
  const tubes = [];
  for (const p of [...refPaths, ...extraStubs]) for (let k = 1; k < p.pts.length; k++) tubes.push([p.pts[k - 1], p.pts[k], (p.r[k - 1] + p.r[k]) / 2]);
  for (const b of blobs) tubes.push([b.c, b.c, b.r * 0.95]);
  const files = [];
  const depthScale = 0.65; // the PSF is long along depth: vessels near each other in y fuse
  for (let s = 0; s < S; s++) {
    const y = 1.5 * s + 9;
    const v = new Float32Array(W * H);
    for (const [a, b, r] of tubes) {
      const reach = r + 2.5;
      if (Math.min(a[1], b[1]) - y > reach / depthScale || y - Math.max(a[1], b[1]) > reach / depthScale) continue;
      const c0 = Math.max(0, Math.floor(Math.min(a[0], b[0]) - reach - 10.5)),
        c1 = Math.min(W - 1, Math.ceil(Math.max(a[0], b[0]) + reach - 10.5));
      const r0 = Math.max(0, Math.floor(509.5 - Math.max(a[2], b[2]) - reach)),
        r1 = Math.min(H - 1, Math.ceil(509.5 - Math.min(a[2], b[2]) + reach));
      const ux = b[0] - a[0],
        uy = (b[1] - a[1]) * depthScale,
        uz = b[2] - a[2];
      const L = ux * ux + uy * uy + uz * uz;
      for (let row = r0; row <= r1; row++)
        for (let col = c0; col <= c1; col++) {
          const wx = col + 10.5 - a[0],
            wy = (y - a[1]) * depthScale,
            wz = 509.5 - row - a[2];
          let q = L > 0 ? (wx * ux + wy * uy + wz * uz) / L : 0;
          q = q < 0 ? 0 : q > 1 ? 1 : q;
          const d = Math.hypot(wx - q * ux, wy - q * uy, wz - q * uz);
          const val = 1 / (1 + Math.exp((d - r) / 0.7));
          const o = row * W + col;
          if (val > v[o]) v[o] = val;
        }
    }
    const gray = new Uint8Array(W * H);
    for (let o = 0; o < W * H; o++) gray[o] = Math.max(0, Math.min(255, Math.round(16 + 205 * v[o] + 7 * random.normal())));
    const name = `z${String(s).padStart(3, '0')}.png`;
    files.push(name);
    await writeFile(join(out, 'reference', 'stack', name), encodePng(gray, W, H));
  }
  await writeFile(
    join(out, 'reference', 'stack', 'stack.json'),
    JSON.stringify({ count: S, width: W, height: H, files, slice_axis_model: 'y', image_to_model: M, note: 'pixel (col,row,slice) -> model µm via image_to_model (3x4, applied to [col,row,slice,1]). Synthetic demo stack.' }, null, 2),
  );
  await writeFile(
    join(out, 'reference', 'references.json'),
    JSON.stringify(
      {
        items: [
          { id: 'mask_surface', kind: 'stl', file: 'mask_surface.stl', label: 'Mask surface (synthetic)', color: '#d9a441', opacity: 0.85 },
          { id: 'stack', kind: 'stack', file: 'stack/stack.json', label: 'Image stack (synthetic)' },
        ],
      },
      null,
      2,
    ),
  );

  // ---------- case.json, model
  const modelName = basename(projectPath);
  await copyFile(projectPath, join(out, 'model', modelName));
  await writeFile(
    join(out, 'case.json'),
    JSON.stringify(
      {
        schema: 1,
        name: 'InVivo1 (demo)',
        description: "Demo review case built from Armaan's InVivo1 project with a synthetic reference and stack.",
        units: 'um',
        domain: { min: [0, 0, 0], max: box },
        Lstar_um: null,
        grid: { dx_um: 0.4, N: box.map((l) => Math.round(l / 0.4)) },
        mesh: { size_um: 0.385 },
        frame: { note: 'x = col+10.5, y = slice*1.5+9, z = 509.5-row', image_to_model: M },
        model: `model/${modelName}`,
      },
      null,
      2,
    ),
  );

  // ---------- views
  const b0 = bridges[0];
  if (b0) {
    await writeFile(
      join(out, 'views', 'spot_A.json'),
      JSON.stringify(
        {
          id: 'spot_A',
          title: 'Bridge along depth (false junction?)',
          layout: 'split',
          left: { source: 'reference' },
          right: { source: 'stage:01_skeleton' },
          camera: { target: b0.at, position: [b0.at[0] + 120, b0.at[1] - 45, b0.at[2] + 30], up: [0, 0, 1], height: 90 },
          clip: { axis: 'x', center: b0.at[0], thickness: 30 },
          highlight: { segments: [b0.id], points: [b0.at] },
          notes: `Segment **${b0.id}** joins two vessels at different depths (y ${round3(P(b0.p[0])[1])} and ${round3(P(b0.p[2])[1])}). In the stack they fuse because the slices are 1.5 µm apart and the PSF is long along depth.\n\n- If both vessels continue straight on, it is a crossing: cut the bridge.\n- Seen from the side (+x), with a 30 µm slab along x around the spot.\n- Check the slice view at this depth.`,
        },
        null,
        2,
      ),
    );
    await writeFile(
      join(out, 'views', 'spot_A_slice.json'),
      JSON.stringify(
        { id: 'spot_A_slice', title: 'Bridge on the stack slice', layout: 'slice', right: { source: 'stage:01_skeleton' }, slice: { index: Math.round((b0.at[1] - 9) / 1.5) }, highlight: { segments: [b0.id], points: [b0.at] }, notes: 'The same place on the image slice. Arrow keys step through the slices.' },
        null,
        2,
      ),
    );
  }
  await writeFile(
    join(out, 'views', 'blob_junction.json'),
    JSON.stringify(
      {
        id: 'blob_junction',
        title: 'Blob at a capillary junction',
        layout: 'split',
        left: { source: 'reference:mask_surface' },
        right: { source: 'stage:02_crossfix' },
        camera: { target: blobCenter.map(round3), position: [blobCenter[0] + 60, blobCenter[1] - 90, blobCenter[2] + 50], up: [0, 0, 1], height: 110 },
        highlight: { points: [blobCenter.map(round3)] },
        notes: 'The mask has a large non-round blob here; the model keeps one junction. Mithun\'s rule: a blob where several vessels meet is usually vessels passing over each other.',
      },
      null,
      2,
    ),
  );
  await copyFile(join(here, 'demo_page_diameters.html'), join(out, 'views', 'diameters', 'index.html'));
  await writeFile(join(out, 'views', 'diameters.json'), JSON.stringify({ id: 'diameters', title: 'Diameter histogram', layout: 'page', notes: 'Custom page made by the agent: diameters of the latest centerline stage by label.' }, null, 2));

  // ---------- one answered comment
  if (b0)
    await writeFile(
      join(out, 'review', 'comments.json'),
      JSON.stringify(
        {
          comments: [
            {
              id: 'c_20261219T231500_ab12',
              created: t(12),
              author: 'human',
              status: 'addressed',
              position: b0.at,
              panel: 'model',
              stage: '01_skeleton',
              view: 'overview',
              segment: b0.id,
              camera: null,
              text: 'this junction looks like a crossing',
              replies: [{ author: 'agent', created: t(26), text: `Cut bridge ${b0.id} in 02_crossfix: the two vessels are 8 µm apart in depth and both continue straight on.` }],
            },
          ],
        },
        null,
        2,
      ),
    );
  return { out, segments: finalSegments.length, rawSegments: rawSegments.length, points: points.length / 3, bridges: bridges.map((b) => b.id), slices: S };
}

function nearestSegment(segments, points, q) {
  let best = null,
    bestD = Infinity;
  for (const s of segments)
    for (const i of s.p) {
      const d = (points[3 * i] - q[0]) ** 2 + (points[3 * i + 1] - q[1]) ** 2 + (points[3 * i + 2] - q[2]) ** 2;
      if (d < bestD) (bestD = d), (best = s);
    }
  return best;
}
// Interior points of two different segments, 4-9 µm apart, at different depths: fake crossings.
function findCrossings(segments, points, count) {
  const cell = 10,
    grid = new Map();
  const key = (x, y, z) => `${Math.floor(x / cell)},${Math.floor(y / cell)},${Math.floor(z / cell)}`;
  segments.forEach((s, si) =>
    s.p.forEach((i, k) => {
      if (k < 2 || k > s.p.length - 3) return;
      const kk = key(points[3 * i], points[3 * i + 1], points[3 * i + 2]);
      if (!grid.has(kk)) grid.set(kk, []);
      grid.get(kk).push([i, si]);
    }),
  );
  const found = [];
  for (const [kk, list] of grid) {
    const [cx, cy, cz] = kk.split(',').map(Number);
    for (const [i, si] of list) {
      for (let dx = -1; dx <= 1; dx++)
        for (let dy = -1; dy <= 1; dy++)
          for (let dz = -1; dz <= 1; dz++)
            for (const [j, sj] of grid.get(`${cx + dx},${cy + dy},${cz + dz}`) ?? []) {
              if (sj <= si) continue;
              const d = Math.hypot(points[3 * i] - points[3 * j], points[3 * i + 1] - points[3 * j + 1], points[3 * i + 2] - points[3 * j + 2]);
              const depth = Math.abs(points[3 * i + 1] - points[3 * j + 1]);
              if (d < 4 || d > 9 || depth < 3.5) continue;
              const at = [0, 1, 2].map((k) => (points[3 * i + k] + points[3 * j + k]) / 2);
              if (found.some((f) => Math.hypot(...f.at.map((v, k) => v - at[k])) < 80)) continue;
              found.push({ i, j, at });
              if (found.length >= count) return found;
            }
    }
  }
  return found;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [project, out] = process.argv.slice(2);
  if (!project || !out) {
    console.error('usage: node tests/viewer/make_demo_case.mjs <project.mvcad> <outCaseDir>');
    process.exit(1);
  }
  const t0 = Date.now();
  console.log(JSON.stringify({ ...(await makeDemoCase(project, out)), seconds: (Date.now() - t0) / 1000 }));
}
