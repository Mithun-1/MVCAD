// A synthetic block of cortex, 300 µm on a side, with three diving vessels A1, V1 and N1 (not decided) side by side
// along x. Each runs down from the surface at the top in five segments; at every joint a branch leaves it. Around them lie
// capillaries in all directions. For the tests of the diving vessels (diving.test.mjs, browser.test.mjs).
import { mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { rng } from './gen_util.mjs';

const TRUNKS = [
  { name: 'A1', type: 'A', x: 80, d: 14, why: 'made to be an arteriole' },
  { name: 'V1', type: 'V', x: 150, d: 18, why: 'made to be a venule' },
  { name: 'N1', type: null, x: 220, d: 9, why: '' },
];

// The network as a centerline stage, the vessels as edits/diving.json, and which segments belong to each vessel
// (own: name -> ids). step: µm between the points of the network; spacing, noise: of the points in diving.json.
export function divingNetwork({ capillaries = 300, step = 2, spacing = 15, noise = 1, seed = 11 } = {}) {
  const random = rng(seed);
  const points = [],
    segments = [],
    own = {};
  const point = (p) => points.push(...p.map((v) => Math.round(v * 100) / 100)) / 3 - 1;
  // a vessel along the curve at(0) .. at(length); its ends can be points that are there already
  const vessel = (at, length, d, label, from, to) => {
    const n = Math.ceil(length / step);
    const p = Array.from({ length: n + 1 }, (_, k) => (k === 0 && from) || (k === n && to) || point(at((k * length) / n)));
    segments.push({ id: segments.length + 1, p, d, label, flag: null });
    return segments.at(-1);
  };
  const vessels = TRUNKS.map(({ name, type, x, d, why }, t) => {
    const at = (depth) => [x + 6 * Math.sin(depth / 35 + t), 150 + 5 * Math.cos(depth / 50), 290 - depth];
    own[name] = [];
    let joint = null;
    for (let k = 0; k < 5; k++) {
      const part = vessel((s) => at(48 * k + s), 48, d, null, joint);
      own[name].push(part.id);
      joint = part.p.at(-1);
      const [bx, by, bz] = at(48 * (k + 1)),
        side = k % 2 ? 1 : -1;
      vessel((s) => [bx + 0.3 * s, by + side * s, bz - 0.2 * s], 60, 5, 'C', joint);
    }
    const path = [];
    for (let s = 0; s < 240; s += spacing) path.push(at(s));
    path.push(at(240));
    return { name, type, path: path.map((p) => p.map((v) => Math.round((v + noise * random.normal()) * 10) / 10)), why };
  });
  for (let c = 0; c < capillaries; c++) {
    const a = [0, 1, 2].map(() => 20 + 260 * random()),
      u = [0, 1, 2].map(() => random.normal()),
      l = Math.hypot(...u);
    vessel((s) => a.map((v, k) => Math.max(2, Math.min(298, v + (s * u[k]) / l + 3 * Math.sin(s / 9 + k)))), 60, 3 + 2 * random(), 'C');
  }
  return { stage: { schema: 1, points, segments }, diving: { frame: 'model', note: 'synthetic', vessels }, own };
}

// The network as a case folder, without edits/diving.json
export async function makeDivingCase(dir, options) {
  const { stage, diving } = divingNetwork(options);
  await mkdir(join(dir, 'stages'), { recursive: true });
  await writeFile(join(dir, 'case.json'), JSON.stringify({ schema: 1, name: 'Synthetic cortex', units: 'um', domain: { min: [0, 0, 0], max: [300, 300, 300] } }));
  await writeFile(join(dir, 'stages', 'network.json'), JSON.stringify(stage));
  await writeFile(join(dir, 'stages', 'stages.json'), JSON.stringify({ stages: [{ id: 'network', title: 'Network', kind: 'centerlines', file: 'network.json', status: 'done' }] }));
  return { stage, diving };
}
