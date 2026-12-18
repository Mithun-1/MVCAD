import { createPointResolver, curveSections, pointReferenceKey, type EvaluatedCurve } from './curves.ts';
import type { Document, FilletFeature } from './model.ts';
import { sweepPaths, type RadiusPiece, type SweepPath } from './sweep.ts';

// The CAD body is planned here without the B-Rep kernel. Vessels only interact
// where their tubes come close, so every swept path is cut into pieces: short
// "busy" pieces around each such place and the free runs between them. Busy
// pieces that touch form one task that is united on its own; a free piece is a
// task with nothing to unite. Tasks are independent, so they can be built in
// parallel and cached, and the results are stitched along the cut rings.

export type Vec3 = [number, number, number];
export type NurbsData = {
  degree: number;
  controls: Vec3[];
  weights: number[];
  knots: number[];
  multiplicities: number[];
};
// Elements are consecutive along the spine. A NURBS element runs from parameter
// a to b of the imported curve and is reversed by the builder when a > b.
export type SpineElement =
  | { type: 'nurbs'; nurbs: NurbsData; a: number; b: number }
  | { type: 'line'; a: Vec3; b: Vec3 }
  | { type: 'bezier'; points: [Vec3, Vec3, Vec3, Vec3]; a: number; b: number };
// cut: a ring shared with the next piece of the same path. open: a free vessel
// end, whose flat cap Remove takes away. joined: a path end at a junction.
export type PieceEnd = 'cut' | 'open' | 'joined';
export type PieceSpec = {
  path: number;
  name: string;
  spine: SpineElement[];
  // Elements that begin the next vessel of a trunk. The centerline may turn a
  // little there, and the builder rounds that turn.
  joints: number[];
  // Radius along the piece, over [0, length] of the evaluated centerline.
  length: number;
  law: RadiusPiece[];
  ends: [PieceEnd, PieceEnd];
};
export type TaskFillet = { name: string; radius: number; edges: string[] };
export type CadTask = {
  key: string;
  pieces: PieceSpec[];
  fillets: TaskFillet[];
  deflection: number;
  angular: number;
  // Normal of the plane the whole network lies in, when it lies in one. Every
  // tube's seam is put on that side, clear of the branches that enter it.
  up?: Vec3;
};
export type CadPlan = {
  paths: SweepPath[];
  skipped: number;
  tasks: CadTask[];
  // Tasks that share a cut ring, as index pairs. Connected tasks form one body.
  links: [number, number][];
  // A point on the centerline of every task, which places it in a region of
  // the body that is stitched on its own. Not part of the task's key.
  anchors: Vec3[];
  fillets: TaskFillet[];
  deflection: number;
};

type Input = Pick<Document, 'planes' | 'pointSets' | 'curves'> & { fillets?: FilletFeature[] };
type Station = { s: number; node: number; u: number };

const lerp = (a: Vec3, b: Vec3, t: number): Vec3 => [
  a[0] + (b[0] - a[0]) * t,
  a[1] + (b[1] - a[1]) * t,
  a[2] + (b[2] - a[2]) * t,
];

export function radiusAt(law: RadiusPiece[], s: number): { value: number; slope: number } {
  let piece = law[0];
  for (const candidate of law) {
    piece = candidate;
    if (s <= candidate.s1) break;
  }
  const h = piece.s1 - piece.s0;
  if (h <= 0) return { value: piece.v0, slope: piece.d0 };
  // A constant run stays exactly constant, so no rounding error in the sums
  // below can pass for a change of radius.
  if (piece.v0 === piece.v1 && piece.d0 === 0 && piece.d1 === 0) return { value: piece.v0, slope: 0 };
  const t = Math.min(1, Math.max(0, (s - piece.s0) / h)),
    t2 = t * t,
    t3 = t2 * t;
  return {
    value:
      (2 * t3 - 3 * t2 + 1) * piece.v0 +
      (t3 - 2 * t2 + t) * h * piece.d0 +
      (-2 * t3 + 3 * t2) * piece.v1 +
      (t3 - t2) * h * piece.d1,
    slope:
      ((6 * t2 - 6 * t) * piece.v0 +
        (3 * t2 - 4 * t + 1) * h * piece.d0 +
        (-6 * t2 + 6 * t) * piece.v1 +
        (3 * t2 - 2 * t) * h * piece.d1) /
      h,
  };
}

// A radius that changes by a small fraction from one node to the next is a
// taper drawn as a staircase. Its stairs blend into one smooth law, which
// needs far fewer surface knots than the staircase itself and stays within a
// stair of it. Up to TAPER_STEP a step always counts as a stair; up to
// TAPER_STAIR it does where the treads on both sides are short, as they are
// in a staircase and are not between two sections of a vessel.
const TAPER_STEP = 0.005,
  TAPER_STAIR = 0.02;
export const isTaperStep = (piece: RadiusPiece, before?: RadiusPiece, after?: RadiusPiece) => {
  const least = Math.min(piece.v0, piece.v1),
    step = Math.abs(piece.v1 - piece.v0);
  if (step <= 1e-9 * least || step > TAPER_STAIR * least) return false;
  if (step <= TAPER_STEP * least) return true;
  const short = (tread?: RadiusPiece) => !tread || tread.s1 - tread.s0 <= least;
  return short(before) && short(after);
};

function clipLaw(law: RadiusPiece[], from: number, to: number): RadiusPiece[] {
  const result: RadiusPiece[] = [];
  for (const piece of law) {
    const s0 = Math.max(piece.s0, from),
      s1 = Math.min(piece.s1, to);
    if (s1 - s0 <= 1e-12) continue;
    const a = s0 === piece.s0 ? { value: piece.v0, slope: piece.d0 } : radiusAt([piece], s0);
    const b = s1 === piece.s1 ? { value: piece.v1, slope: piece.d1 } : radiusAt([piece], s1);
    result.push({ s0: s0 - from, s1: s1 - from, v0: a.value, d0: a.slope, v1: b.value, d1: b.slope });
  }
  if (!result.length) {
    const value = radiusAt(law, (from + to) / 2).value;
    result.push({ s0: 0, s1: to - from, v0: value, d0: 0, v1: value, d1: 0 });
  }
  result[0].s0 = 0;
  result[result.length - 1].s1 = to - from;
  return result;
}

// Vessels that continue each other through a shared end point are swept as one
// trunk, so a junction is a branch entering a continuous wall instead of three
// capped tubes meeting at a point. Two ends continue each other when their
// directions differ by no more than this angle.
const MAX_KINK = (30 * Math.PI) / 180;
type Member = { path: number; reversed: boolean };
type PathEnd = { path: number; end: 0 | 1; key: string; direction: Vec3; radius: number; blend: number };

// Chains of paths, each traversed from its first sample or (reversed) its last.
function chainPaths(
  count: number,
  ends: PathEnd[],
  keys: Set<string>[],
  blendOf: (a: PathEnd, b: PathEnd) => [number, number],
): Member[][] {
  const groups = new Map<string, PathEnd[]>();
  for (const end of ends) {
    const group = groups.get(end.key);
    if (group) group.push(end);
    else groups.set(end.key, [end]);
  }
  const candidates: { a: PathEnd; b: PathEnd; kink: number }[] = [];
  for (const group of groups.values())
    for (let i = 0; i < group.length; i++)
      for (let j = i + 1; j < group.length; j++) {
        const a = group[i],
          b = group[j];
        if (a.path === b.path) continue;
        const dot = -(
          a.direction[0] * b.direction[0] +
          a.direction[1] * b.direction[1] +
          a.direction[2] * b.direction[2]
        );
        const kink = Math.acos(Math.min(1, Math.max(-1, dot)));
        if (kink > MAX_KINK) continue;
        // A diameter step with no length to blend over stays a sharp, capped step.
        const lengths = blendOf(a, b);
        if (
          Math.abs(a.radius - b.radius) > 1e-9 * Math.max(a.radius, b.radius) &&
          lengths[0] + lengths[1] <= 1e-9
        )
          continue;
        candidates.push({ a, b, kink });
      }
  candidates.sort((x, y) => x.kink - y.kink || x.a.path - y.a.path || x.b.path - y.b.path);
  const chain = Array.from({ length: count }, (_, i) => i);
  const find = (i: number): number => (chain[i] === i ? i : (chain[i] = find(chain[i])));
  const visited = keys.map((set) => new Set(set));
  const links: (PathEnd | undefined)[][] = Array.from({ length: count }, () => [undefined, undefined]);
  for (const { a, b } of candidates) {
    if (links[a.path][a.end] || links[b.path][b.end]) continue;
    const x = find(a.path),
      y = find(b.path);
    // A trunk never closes on itself or passes one point twice: it would have
    // to be united with its own wall.
    if (x === y) continue;
    const [small, large] =
      visited[x].size < visited[y].size ? [visited[x], visited[y]] : [visited[y], visited[x]];
    let shared = 0;
    for (const key of small) if (large.has(key)) shared++;
    if (shared !== 1) continue;
    links[a.path][a.end] = b;
    links[b.path][b.end] = a;
    for (const key of small) large.add(key);
    chain[x] = y;
    visited[y] = large;
  }
  const strands: Member[][] = [];
  const done = new Uint8Array(count);
  for (let path = 0; path < count; path++) {
    if (done[path]) continue;
    // Walk back from the path's start to the free end of its chain.
    let at = path,
      from: 0 | 1 = 0;
    for (let link = links[at][from]; link; link = links[at][from]) {
      at = link.path;
      from = (1 - link.end) as 0 | 1;
    }
    const members: Member[] = [];
    for (;;) {
      members.push({ path: at, reversed: from === 1 });
      done[at] = 1;
      const link = links[at][1 - from];
      if (!link) break;
      at = link.path;
      from = link.end;
    }
    strands.push(members);
  }
  return strands;
}

// Add a smooth step to a radius law over [from, to], which lies around the
// joint `at` of two vessels whose radii differ by `step` there. The sum of the
// law and the smoothstep stays cubic, so the result is exact.
function blendStep(law: RadiusPiece[], from: number, at: number, to: number, step: number): RadiusPiece[] {
  const span = to - from,
    tiny = 1e-9 * Math.max(1, span);
  const result: RadiusPiece[] = [];
  for (const piece of law) {
    if (piece.s1 <= from + tiny || piece.s0 >= to - tiny) {
      result.push(piece);
      continue;
    }
    const cuts = [
      piece.s0,
      ...[from, to].filter((v) => v > piece.s0 + tiny && v < piece.s1 - tiny),
      piece.s1,
    ];
    for (let i = 1; i < cuts.length; i++) {
      const s0 = cuts[i - 1],
        s1 = cuts[i],
        middle = (s0 + s1) / 2;
      const a = s0 === piece.s0 ? { value: piece.v0, slope: piece.d0 } : radiusAt([piece], s0);
      const b = s1 === piece.s1 ? { value: piece.v1, slope: piece.d1 } : radiusAt([piece], s1);
      const inside = middle > from && middle < to;
      const correction = (s: number) => {
        if (!inside) return { value: 0, slope: 0 };
        const t = Math.min(1, Math.max(0, (s - from) / span));
        const weight = t * t * (3 - 2 * t) - (middle < at ? 0 : 1);
        return { value: step * weight, slope: (step * 6 * t * (1 - t)) / span };
      };
      const c0 = correction(s0),
        c1 = correction(s1);
      result.push({
        s0,
        s1,
        v0: a.value + c0.value,
        d0: a.slope + c0.slope,
        v1: b.value + c1.value,
        d1: b.slope + c1.slope,
      });
    }
  }
  return result;
}

// The normal of the plane that holds every centerline, if there is one.
function planeNormal(paths: SweepPath[]): Vec3 | undefined {
  const at = (path: SweepPath, i: number): Vec3 => [
    path.positions[i * 3],
    path.positions[i * 3 + 1],
    path.positions[i * 3 + 2],
  ];
  const each = (visit: (point: Vec3) => void) =>
    paths.forEach((path) => {
      for (let i = 0; i < path.radii.length; i++) visit(at(path, i));
    });
  const origin = at(paths[0], 0);
  const from = (point: Vec3): Vec3 => [point[0] - origin[0], point[1] - origin[1], point[2] - origin[2]];
  let far: Vec3 = [0, 0, 0],
    extent = 0;
  each((point) => {
    const d = from(point),
      length = Math.hypot(...d);
    if (length > extent) {
      extent = length;
      far = d;
    }
  });
  let normal: Vec3 = [0, 0, 0],
    area = 0;
  each((point) => {
    const d = from(point);
    const cross: Vec3 = [
      far[1] * d[2] - far[2] * d[1],
      far[2] * d[0] - far[0] * d[2],
      far[0] * d[1] - far[1] * d[0],
    ];
    const size = Math.hypot(...cross);
    if (size > area) {
      area = size;
      normal = cross;
    }
  });
  // A straight line lies in every plane through it.
  if (!(area > 1e-9 * extent * extent)) return undefined;
  // Rounded, so that an edit inside the plane leaves every task's key alone.
  let unit = normal.map((v) => Math.round((v / area) * 1e9) / 1e9) as Vec3;
  const length = Math.hypot(...unit);
  unit = unit.map((v) => v / length || 0) as Vec3;
  const lead = unit.reduce((most, v) => (Math.abs(v) > Math.abs(most) ? v : most), 0);
  if (lead < 0) unit = unit.map((v) => -v || 0) as Vec3;
  let flat = true;
  each((point) => {
    const d = from(point);
    if (Math.abs(d[0] * unit[0] + d[1] * unit[1] + d[2] * unit[2]) > 1e-6 * Math.max(1, extent)) flat = false;
  });
  return flat ? unit : undefined;
}

// Fast non-cryptographic digest of a task, used only as a cache key.
export function digest(text: string): string {
  let a = 0xdeadbeef ^ text.length,
    b = 0x41c6ce57 ^ text.length,
    c = 0x9e3779b9,
    d = 0x85ebca6b;
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    a = Math.imul(a ^ code, 2654435761);
    b = Math.imul(b ^ code, 1597334677);
    c = Math.imul(c ^ code, 2246822507);
    d = Math.imul(d ^ code, 3266489909);
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(c ^ (c >>> 13), 3266489909);
  c = Math.imul(c ^ (c >>> 16), 2246822507) ^ Math.imul(d ^ (d >>> 13), 3266489909);
  d = Math.imul(d ^ (d >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return [a, b, c, d].map((v) => (v >>> 0).toString(16).padStart(8, '0')).join('') + text.length.toString(16);
}

// Fast digest of lists of numbers, by their exact bits.
const bits = new Float64Array(1),
  words = new Uint32Array(bits.buffer);
function hashNumbers(...lists: ArrayLike<number>[]): string {
  let a = 0x9e3779b9,
    b = 0x85ebca6b,
    c = 0xc2b2ae35,
    d = 0x27d4eb2f;
  for (const list of lists) {
    a ^= list.length;
    for (let i = 0; i < list.length; i++) {
      bits[0] = list[i];
      a = Math.imul(a ^ words[0], 2654435761);
      b = Math.imul(b ^ words[1], 1597334677);
      c = Math.imul(c ^ words[0] ^ (b >>> 7), 2246822507);
      d = Math.imul(d ^ words[1] ^ (a >>> 11), 3266489909);
    }
  }
  return [a, b, c, d].map((v) => (v >>> 0).toString(16).padStart(8, '0')).join('');
}

// What the proximity pass of a plan found along one path: the samples with
// another vessel near, and each such find as [sample, other, other's sample]
// with `other` an index into `others`, the keys of the paths found.
type Proximity = { busy: Uint8Array; hits: number[]; others: string[] };
// Proximity results kept from one plan to the next. A path that an edit did
// not reach, and whose neighbours it did not reach, is not tested again.
export class PlanCache {
  private entries = new Map<string, { value: Proximity; plan: number }>();
  private plan = 0;
  get(key: string) {
    const entry = this.entries.get(key);
    if (entry) entry.plan = this.plan;
    return entry?.value;
  }
  set(key: string, value: Proximity) {
    this.entries.set(key, { value, plan: this.plan });
  }
  // Keep what this plan and the one before it used, so undo finds it too.
  sweep() {
    for (const [key, entry] of this.entries) if (entry.plan < this.plan - 1) this.entries.delete(key);
    this.plan++;
  }
  clear() {
    this.entries.clear();
  }
}

// A fillet edge is stored as its curve type, length and five points along it,
// all in units of 1e-5. See cadEdgeKey.
export function parseEdgeKey(key: string) {
  const [type, length, samples, ...rest] = key.split(':');
  if (!type || rest.length || !samples) return undefined;
  const points = samples.split(';').map((sample) => sample.split(',').map((value) => Number(value) / 1e5));
  if (points.length !== 5 || points.some((p) => p.length !== 3 || p.some((v) => !Number.isFinite(v))))
    return undefined;
  if (!Number.isFinite(Number(length))) return undefined;
  return { type, length: Number(length) / 1e5, points: points as Vec3[] };
}

// `spacious` leaves more tube around every junction, for a fillet that ran
// into a cut ring. `whole` unites every vessel of the body in one task. A
// cache kept between plans spares an edit the proximity tests of every path
// it did not reach.
export function planCadBody(
  doc: Input,
  evaluated: EvaluatedCurve[],
  options: { whole?: boolean; spacious?: boolean } = {},
  cache?: PlanCache,
): CadPlan {
  const { paths: sources, skipped } = sweepPaths(doc, evaluated);
  const fillets: TaskFillet[] = (doc.fillets ?? [])
    .filter((feature) => !feature.suppressed)
    .map((feature) => ({ name: feature.name, radius: feature.radius, edges: [...feature.edges] }));
  const minRadius = sources.reduce((m, p) => p.radii.reduce((n, r) => Math.min(n, r), m), Infinity);
  // Chordal deflection controls only the preview, not the B-Rep or STEP precision.
  const deflection = sources.length > 128 ? 0.05 : Math.max(1e-5, Math.min(0.05, minRadius / 20));
  const plan: CadPlan = { paths: sources, skipped, tasks: [], links: [], anchors: [], fillets, deflection };
  if (!sources.length) return plan;
  const resolve = createPointResolver(doc);
  const curves = new Map(doc.curves.map((curve) => [curve.id, curve]));
  const geometry = new Map(evaluated.map((curve) => [curve.id, curve]));

  // Arc length of every path sample, and of the evaluated vertices that carry
  // an exact spine parameter.
  const single = sources.map((path) => {
    const curve = curves.get(path.curveId)!;
    const count = path.radii.length;
    const s = new Float64Array(count);
    for (let i = 1; i < count; i++)
      s[i] =
        s[i - 1] +
        Math.hypot(
          path.positions[i * 3] - path.positions[i * 3 - 3],
          path.positions[i * 3 + 1] - path.positions[i * 3 - 2],
          path.positions[i * 3 + 2] - path.positions[i * 3 - 1],
        );
    const { positions: p, nodeOffsets } = geometry.get(path.curveId)!;
    const stations: Station[] = [{ s: 0, node: path.nodeStart + 1, u: 0 }];
    let distance = 0;
    for (let node = path.nodeStart + 1; node <= path.nodeEnd; node++) {
      const first = nodeOffsets[node - 1],
        steps = nodeOffsets[node] - first;
      for (let j = 1; j <= steps; j++) {
        const i = first + j;
        distance += Math.hypot(
          p[i * 3] - p[i * 3 - 3],
          p[i * 3 + 1] - p[i * 3 - 2],
          p[i * 3 + 2] - p[i * 3 - 1],
        );
        stations.push({ s: distance, node, u: j / steps });
      }
    }
    // The samples and the stations trace the same polyline. Use one length.
    const total = s[count - 1];
    const scale = distance > 0 ? total / distance : 1;
    for (const station of stations) station.s *= scale;
    stations[stations.length - 1].s = total;
    const points = curve.nodes.map((node) => {
      const point = node.point && resolve(node.point);
      if (!point) throw new Error(`Missing point in ${curve.name}.`);
      return [point.x, point.y, point.z] as Vec3;
    });
    const source = curve.sourceNurbs;
    // Preserve the exact imported NURBS while its sampled point references are
    // unchanged. Editing points/order/modes intentionally returns to their guide.
    const useSource =
      !!source &&
      source.samples.length === curve.nodes.length &&
      source.samples.every(
        (sample, i) =>
          sample.nodeId === curve.nodes[i].id &&
          curve.nodes[i].connection === 'line' &&
          sample.position.every((v, c) => Math.abs(v - points[i][c]) < 1e-10),
      );
    if (!useSource)
      for (let i = path.nodeStart + 1; i <= path.nodeEnd; i++)
        if (Math.hypot(...points[i].map((v, c) => v - points[i - 1][c])) < 1e-7)
          throw new Error(
            `${curve.name} contains coincident consecutive points. Separate or remove them before sweeping.`,
          );
    const law: RadiusPiece[] =
      path.law?.length && Math.abs(path.law[path.law.length - 1].s1 - total) < 1e-6 * Math.max(1, total)
        ? path.law
        : Array.from({ length: count - 1 }, (_, i) => {
            const slope = (path.radii[i + 1] - path.radii[i]) / Math.max(1e-12, s[i + 1] - s[i]);
            return { s0: s[i], s1: s[i + 1], v0: path.radii[i], d0: slope, v1: path.radii[i + 1], d1: slope };
          });
    // Arc length at every node of the path.
    const nodeS = [0];
    for (const station of stations) if (station.u === 1) nodeS[station.node - path.nodeStart] = station.s;
    return { curve, s, total, stations, points, useSource, source, law, nodeS };
  });

  // Join the paths that continue each other into strands. From here on a
  // "path" is a strand: one vessel wall, swept without a break.
  const up = planeNormal(sources);
  const sections = curveSections(doc);
  const ends: PathEnd[] = [];
  sources.forEach((path, index) => {
    const { curve, nodeS, law } = single[index];
    const count = path.radii.length;
    for (const end of [0, 1] as const) {
      const node = end ? path.nodeEnd : path.nodeStart;
      const point = curve.nodes[node].point;
      if (!point) continue;
      const i = end ? count - 1 : 0,
        j = end ? count - 2 : 1;
      const d = [0, 1, 2].map((c) => path.positions[j * 3 + c] - path.positions[i * 3 + c]);
      const length = Math.hypot(...d);
      if (!length) continue;
      // A diameter step at the joint blends over the cutoff share of the
      // subcurve on each side, like a step inside one curve.
      const section = sections.find(
        (item) => item.curveId === curve.id && (end ? item.end === node : item.start === node),
      );
      const cutoff = section
        ? ((end ? curve.nodes[node].endCutoff : curve.nodes[node].startCutoff) ?? 10)
        : 10;
      const far = end
        ? Math.max(path.nodeStart, section?.start ?? node - 1)
        : Math.min(path.nodeEnd, section?.end ?? node + 1);
      const reach = Math.abs(nodeS[node - path.nodeStart] - nodeS[far - path.nodeStart]);
      ends.push({
        path: index,
        end,
        key: pointReferenceKey(point),
        direction: d.map((v) => v / length) as Vec3,
        radius: end ? law[law.length - 1].v1 : law[0].v0,
        blend: (reach * cutoff) / 100,
      });
    }
  });
  // A diameter step between two vessels of a trunk blends over both of them.
  // Where a third vessel wider than the narrower of the two joins them, the
  // wider one keeps its diameter up to the joint and the narrower one widens
  // to meet it, so that the third vessel ends inside the trunk.
  const joining = new Map<string, number[]>();
  for (const end of ends) joining.set(end.key, [...(joining.get(end.key) ?? []), end.radius]);
  sources.forEach((path, index) => {
    // A vessel that runs on through the joint is taken to be the widest.
    for (const node of single[index].curve.nodes.slice(path.nodeStart + 1, path.nodeEnd))
      if (node.point) {
        const key = pointReferenceKey(node.point);
        joining.set(key, [...(joining.get(key) ?? []), Infinity]);
      }
  });
  const blendOf = (a: PathEnd, b: PathEnd): [number, number] => {
    const others = [...(joining.get(a.key) ?? [])];
    for (const radius of [a.radius, b.radius]) others.splice(others.indexOf(radius), 1);
    const narrow = Math.min(a.radius, b.radius);
    if (!others.some((radius) => radius > narrow * (1 + 1e-9))) return [a.blend, b.blend];
    return a.radius > b.radius ? [0, b.blend] : [a.blend, 0];
  };
  const strands = chainPaths(
    sources.length,
    ends,
    sources.map(
      (path, index) =>
        new Set(
          single[index].curve.nodes
            .slice(path.nodeStart, path.nodeEnd + 1)
            .flatMap((node) => (node.point ? [pointReferenceKey(node.point)] : [])),
        ),
    ),
    blendOf,
  );
  const info = strands.map((members) => {
    const positions: number[] = [],
      radii: number[] = [],
      arc: number[] = [];
    let law: RadiusPiece[] = [];
    const parts: (Member & { from: number; total: number })[] = [];
    const joints: { at: number; before: number; after: number; step: number }[] = [];
    let offset = 0;
    members.forEach((member, m) => {
      const path = sources[member.path],
        one = single[member.path];
      const count = path.radii.length;
      for (let k = m ? 1 : 0; k < count; k++) {
        const i = member.reversed ? count - 1 - k : k;
        positions.push(path.positions[i * 3], path.positions[i * 3 + 1], path.positions[i * 3 + 2]);
        radii.push(path.radii[i]);
        arc.push(offset + (member.reversed ? one.total - one.s[i] : one.s[i]));
      }
      const pieces = member.reversed
        ? [...one.law].reverse().map((piece) => ({
            s0: offset + one.total - piece.s1,
            s1: offset + one.total - piece.s0,
            v0: piece.v1,
            d0: -piece.d1,
            v1: piece.v0,
            d1: -piece.d0,
          }))
        : one.law.map((piece) => ({ ...piece, s0: offset + piece.s0, s1: offset + piece.s1 }));
      if (m) {
        const previous = members[m - 1];
        const end = (which: Member, leaving: boolean) =>
          ends.find((end) => end.path === which.path && end.end === (leaving !== which.reversed ? 1 : 0))!;
        const step = pieces[0].v0 - law[law.length - 1].v1;
        if (Math.abs(step) > 1e-9 * pieces[0].v0) {
          const [before, after] = blendOf(end(previous, true), end(member, false));
          joints.push({ at: offset, before, after, step });
        }
      }
      law.push(...pieces);
      parts.push({ ...member, from: offset, total: one.total });
      offset += one.total;
    });
    for (const joint of joints) {
      const from = joint.at - joint.before,
        to = joint.at + joint.after;
      law = blendStep(law, from, joint.at, to, joint.step);
      for (let i = 0; i < radii.length; i++)
        if (arc[i] >= from && arc[i] <= to) radii[i] = radiusAt(law, arc[i]).value;
    }
    const first = sources[members[0].path];
    const path: SweepPath = { ...first, positions, radii, law };
    return { path, s: Float64Array.from(arc), total: offset, law, parts };
  });
  const paths = info.map((strand) => strand.path);
  plan.paths = paths;
  // The curves a stretch of a strand runs along, for messages.
  const nameOf = (index: number, from: number, to: number) => {
    const names = [
      ...new Set(
        info[index].parts
          .filter((part) => part.from < to - 1e-9 && part.from + part.total > from + 1e-9)
          .map((part) => single[part.path].curve.name),
      ),
    ];
    return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0];
  };

  // Where each selected fillet edge lies along the paths whose wall it is on.
  const filletSites: { feature: number; key: string; radius: number; path: number; s: number }[] = [];
  fillets.forEach((feature, featureIndex) => {
    for (const key of new Set(feature.edges)) {
      const parsed = parseEdgeKey(key);
      if (!parsed) continue;
      paths.forEach((path, index) => {
        let best = Infinity,
          at = 0;
        for (const point of [parsed.points[0], parsed.points[2], parsed.points[4]])
          for (let i = 0; i < path.radii.length; i++) {
            const distance =
              Math.hypot(
                point[0] - path.positions[i * 3],
                point[1] - path.positions[i * 3 + 1],
                point[2] - path.positions[i * 3 + 2],
              ) / path.radii[i];
            if (distance < best) {
              best = distance;
              at = info[index].s[i];
            }
          }
        // An edge on this wall is one radius from the centerline.
        if (best < 1.6)
          filletSites.push({ feature: featureIndex, key, radius: feature.radius, path: index, s: at });
      });
    }
  });

  const locate = (index: number, at: number) => {
    const { stations } = single[index];
    let low = 0,
      high = stations.length - 1;
    while (high - low > 1) {
      const middle = (low + high) >> 1;
      if (stations[middle].s <= at) low = middle;
      else high = middle;
    }
    const a = stations[low],
      b = stations[high];
    const t = b.s > a.s ? Math.min(1, Math.max(0, (at - a.s) / (b.s - a.s))) : 0;
    // Both stations lie in the span of node b.node; a may be its start (u = 0).
    const ua = a.node === b.node ? a.u : 0;
    return { node: b.node, u: ua + (b.u - ua) * t };
  };
  const pathSpine = (index: number, from: number, to: number, splits: number[]): SpineElement[] => {
    const { curve, points, useSource, source } = single[index];
    const marks = [from, ...splits.filter((v) => v > from + 1e-9 && v < to - 1e-9), to];
    const elements: SpineElement[] = [];
    for (let m = 1; m < marks.length; m++) {
      const a = locate(index, marks[m - 1]),
        b = locate(index, marks[m]);
      if (useSource && source) {
        const parameter = ({ node, u }: { node: number; u: number }) =>
          source.samples[node - 1].parameter +
          (source.samples[node].parameter - source.samples[node - 1].parameter) * u;
        elements.push({
          type: 'nurbs',
          nurbs: {
            degree: source.degree,
            controls: source.controls as Vec3[],
            weights: source.weights,
            knots: source.knots,
            multiplicities: source.multiplicities,
          },
          a: parameter(a),
          b: parameter(b),
        });
        continue;
      }
      for (let node = a.node; node <= b.node; node++) {
        const u0 = node === a.node ? a.u : 0,
          u1 = node === b.node ? b.u : 1;
        if (u1 - u0 < 1e-9) continue;
        const start = points[node - 1],
          end = points[node];
        if (curve.nodes[node].connection === 'line') {
          elements.push({ type: 'line', a: lerp(start, end, u0), b: lerp(start, end, u1) });
          continue;
        }
        // Exact cubic Hermite -> Bezier conversion matches planes.cpp, including
        // tangents at spline/straight boundaries and across subcurve junctions.
        const c1 = start.map(
          (v, c) =>
            v +
            (node > 1 && curve.nodes[node - 1].connection === 'spline'
              ? (end[c] - points[node - 2][c]) / 2
              : end[c] - v) /
              3,
        ) as Vec3;
        const c2 = end.map(
          (v, c) =>
            v -
            (node + 1 < points.length && curve.nodes[node + 1].connection === 'spline'
              ? (points[node + 1][c] - start[c]) / 2
              : v - start[c]) /
              3,
        ) as Vec3;
        elements.push({ type: 'bezier', points: [start, c1, c2, end], a: u0, b: u1 });
      }
    }
    return elements;
  };
  const flip = (element: SpineElement): SpineElement =>
    element.type === 'line'
      ? { type: 'line', a: element.b, b: element.a }
      : element.type === 'nurbs'
        ? { ...element, a: element.b, b: element.a }
        : {
            type: 'bezier',
            points: [element.points[3], element.points[2], element.points[1], element.points[0]],
            a: 1 - element.b,
            b: 1 - element.a,
          };
  const spine = (index: number, from: number, to: number, splits: number[]) => {
    const elements: SpineElement[] = [],
      joints: number[] = [];
    for (const part of info[index].parts) {
      const a = Math.max(from, part.from),
        b = Math.min(to, part.from + part.total);
      // A sliver of a neighbouring vessel is not worth an edge of its own.
      if (b - a <= 1e-7 * Math.max(1, part.total)) continue;
      const local = (v: number) => (part.reversed ? part.from + part.total - v : v - part.from);
      const marks = splits.map(local).sort((x, y) => x - y);
      const piece = pathSpine(part.path, Math.min(local(a), local(b)), Math.max(local(a), local(b)), marks);
      if (elements.length && piece.length) joints.push(elements.length);
      elements.push(...(part.reversed ? piece.reverse().map(flip) : piece));
    }
    return { elements, joints };
  };
  // The paths that pass through or end at each point, so that finding what
  // meets a strand end does not scan every node of a large network.
  const pathsAt = new Map<string, number[]>();
  sources.forEach((path, index) => {
    for (const node of single[index].curve.nodes.slice(path.nodeStart, path.nodeEnd + 1))
      if (node.point) {
        const key = pointReferenceKey(node.point);
        const list = pathsAt.get(key);
        if (!list) pathsAt.set(key, [index]);
        else if (list[list.length - 1] !== index) list.push(index);
      }
  });
  const endKind = (index: number, end: 0 | 1): PieceEnd => {
    const strand = paths[index];
    const last = strand.radii.length - 1;
    // A closed path has no free end.
    if ([0, 1, 2].every((c) => strand.positions[c] === strand.positions[last * 3 + c])) return 'joined';
    const { parts } = info[index];
    const part = end === 0 ? parts[0] : parts[parts.length - 1];
    const path = sources[part.path],
      curve = single[part.path].curve;
    const atStart = (end === 0) !== part.reversed;
    const endpoint = curve.nodes[atStart ? path.nodeStart : path.nodeEnd].point;
    const key = endpoint && pointReferenceKey(endpoint);
    for (let other = 0; other < sources.length; other++) {
      if (other === part.path) continue;
      const p = sources[other];
      if (
        p.curveId === path.curveId &&
        (atStart ? p.nodeEnd === path.nodeStart : p.nodeStart === path.nodeEnd)
      )
        return 'joined';
    }
    if (key && (pathsAt.get(key) ?? []).some((other) => sources[other].curveId !== path.curveId))
      return 'joined';
    return 'open';
  };

  // Which samples of each path have another vessel within reach.
  type Range = { from: number; to: number; busy: boolean; cluster: number };
  const ranges: Range[][] = paths.map(() => []);
  const near: [number, number, number, number][] = [];
  if (!options.whole) {
    const radii = paths.flatMap((path) => path.radii).sort((a, b) => a - b);
    // A power of two, so that an edit that moves the median radius a little
    // keeps the grid, and with it what was kept of the tests below.
    const cell = 2 ** Math.round(Math.log2(Math.max(1e-9, radii[radii.length >> 1] * 4)));
    const reach = 1.5;
    // Cells are found by a hash of their indices. Two cells that share a hash
    // only add candidates, which the exact test below turns away.
    const cellKey = (i: number, j: number, k: number) =>
      Math.imul(i, 73856093) ^ Math.imul(j, 19349663) ^ Math.imul(k, 83492791);
    const grid = new Map<number, number[]>();
    const large: number[] = [];
    const entries: [number, number][] = [];
    // The first entry of every path, and the cells its samples reach.
    const offsets: number[] = [];
    const cellsOf = paths.map(() => new Set<number>());
    const box = (path: number, sample: number) => {
      const r = paths[path].radii[sample] * reach;
      const p = paths[path].positions;
      return [0, 1, 2].map((c) => [
        Math.floor((p[sample * 3 + c] - r) / cell),
        Math.floor((p[sample * 3 + c] + r) / cell),
      ]);
    };
    paths.forEach((path, index) => {
      offsets.push(entries.length);
      for (let sample = 0; sample < path.radii.length; sample++) {
        const id = entries.push([index, sample]) - 1;
        const [x, y, z] = box(index, sample);
        if ((x[1] - x[0] + 1) * (y[1] - y[0] + 1) * (z[1] - z[0] + 1) > 512) {
          large.push(id);
          continue;
        }
        for (let i = x[0]; i <= x[1]; i++)
          for (let j = y[0]; j <= y[1]; j++)
            for (let k = z[0]; k <= z[1]; k++) {
              const key = cellKey(i, j, k);
              cellsOf[index].add(key);
              const list = grid.get(key);
              if (list) list.push(id);
              else grid.set(key, [id]);
            }
      }
    });
    const busy: Uint8Array[] = paths.map((path) => new Uint8Array(path.radii.length));
    // Where each path's discs found another vessel: sample, other path, its sample.
    const hits: number[][] = paths.map(() => []);
    // A path's findings depend only on its own samples and those of the
    // paths in the cells it reaches. Paths whose findings were kept by an
    // earlier plan with the same neighbours are not tested again.
    const strandKey = paths.map((path) => hashNumbers(path.positions, path.radii));
    const sharedKey = new Map<string, number>();
    for (const key of strandKey) sharedKey.set(key, (sharedKey.get(key) ?? 0) + 1);
    const pathOf = new Map(strandKey.map((key, index) => [key, index]));
    const largePaths = new Set(large.map((id) => entries[id][0]));
    const proximityKey = paths.map((_, index) => {
      if (!cache) return undefined;
      const neighbours = new Set<number>(largePaths);
      if (largePaths.has(index)) paths.forEach((_, other) => neighbours.add(other));
      for (const key of cellsOf[index]) {
        // A cell lists its entries in path order, so each path is a run.
        let previous = -1;
        for (const id of grid.get(key)!) {
          const other = entries[id][0];
          if (other === previous) continue;
          neighbours.add(other);
          previous = other;
        }
      }
      neighbours.delete(index);
      const keys = [strandKey[index], ...[...neighbours].map((other) => strandKey[other]).sort()];
      // Two identical vessels could not be told apart in what was kept.
      if (keys.some((key) => sharedKey.get(key)! > 1)) return undefined;
      return digest(JSON.stringify([cell, keys]));
    });
    const kept = new Set<number>();
    paths.forEach((_, index) => {
      const found = proximityKey[index] && cache?.get(proximityKey[index]);
      if (!found) return;
      busy[index] = found.busy;
      for (let h = 0; h < found.hits.length; h += 3)
        hits[index].push(found.hits[h], pathOf.get(found.others[found.hits[h + 1]])!, found.hits[h + 2]);
      kept.add(index);
    });
    // Unit tangent of every sample, for the cross-section disc it carries.
    const tangents = paths.map((path) => {
      const count = path.radii.length,
        p = path.positions,
        result = new Float64Array(count * 3);
      for (let i = 0; i < count; i++) {
        const a = Math.max(0, i - 1),
          b = Math.min(count - 1, i + 1);
        const d = [0, 1, 2].map((c) => p[b * 3 + c] - p[a * 3 + c]);
        const length = Math.hypot(...d) || 1;
        for (let c = 0; c < 3; c++) result[i * 3 + c] = d[c] / length;
      }
      return result;
    });
    // A vessel's wall at a sample is the rim of its cross-section disc, so
    // another tube can only cut that wall where its centerline comes within
    // its own radius of the disc. This is much tighter than comparing the
    // centerlines: at a T-junction the branch only occupies its own width.
    const test = (index: number, sample: number, id: number) => {
      const [other, otherSample] = entries[id];
      if (other === index) return;
      const a = paths[index],
        b = paths[other];
      const px = a.positions[sample * 3],
        py = a.positions[sample * 3 + 1],
        pz = a.positions[sample * 3 + 2];
      const tx = tangents[index][sample * 3],
        ty = tangents[index][sample * 3 + 1],
        tz = tangents[index][sample * 3 + 2];
      const radius = a.radii[sample];
      const discDistance = (x: number, y: number, z: number) => {
        const vx = x - px,
          vy = y - py,
          vz = z - pz;
        const h = vx * tx + vy * ty + vz * tz;
        const rho = Math.sqrt(Math.max(0, vx * vx + vy * vy + vz * vz - h * h));
        return rho <= radius ? Math.abs(h) : Math.hypot(h, rho - radius);
      };
      const q = b.positions;
      const last = b.radii.length - 1;
      let distance = discDistance(q[otherSample * 3], q[otherSample * 3 + 1], q[otherSample * 3 + 2]);
      for (const neighbour of [otherSample - 1, otherSample + 1]) {
        if (neighbour < 0 || neighbour > last) continue;
        const dx = q[neighbour * 3] - q[otherSample * 3],
          dy = q[neighbour * 3 + 1] - q[otherSample * 3 + 1],
          dz = q[neighbour * 3 + 2] - q[otherSample * 3 + 2];
        const length = dx * dx + dy * dy + dz * dz;
        if (!length) continue;
        const vx = px - q[otherSample * 3],
          vy = py - q[otherSample * 3 + 1],
          vz = pz - q[otherSample * 3 + 2];
        // Where the segment is nearest the disc centre, and where it crosses the disc's plane.
        const slope = dx * tx + dy * ty + dz * tz;
        for (const t of [
          (vx * dx + vy * dy + vz * dz) / length,
          slope ? (vx * tx + vy * ty + vz * tz) / slope : 0.5,
          0.5,
        ]) {
          if (!(t > 0 && t < 1)) continue;
          distance = Math.min(
            distance,
            discDistance(
              q[otherSample * 3] + t * dx,
              q[otherSample * 3 + 1] + t * dy,
              q[otherSample * 3 + 2] + t * dz,
            ),
          );
        }
      }
      const reachOther = Math.max(
        b.radii[Math.max(0, otherSample - 1)],
        b.radii[otherSample],
        b.radii[Math.min(last, otherSample + 1)],
      );
      // Half a radius covers the gap between this disc and the next sample's.
      if (distance >= reachOther * 1.15 + radius * 0.5) return;
      busy[index][sample] = 1;
      hits[index].push(sample, other, otherSample);
    };
    // The sample last tested against each entry, so a candidate in several
    // cells is tested once.
    const visited = new Int32Array(entries.length).fill(-1);
    paths.forEach((path, index) => {
      if (kept.has(index)) return;
      for (let sample = 0; sample < path.radii.length; sample++) {
        const self = offsets[index] + sample;
        const [x, y, z] = box(index, sample);
        for (let i = x[0]; i <= x[1]; i++)
          for (let j = y[0]; j <= y[1]; j++)
            for (let k = z[0]; k <= z[1]; k++)
              for (const id of grid.get(cellKey(i, j, k)) ?? [])
                if (visited[id] !== self) {
                  visited[id] = self;
                  test(index, sample, id);
                }
        for (const id of large) test(index, sample, id);
      }
      const key = proximityKey[index];
      if (!cache || !key) return;
      const others: string[] = [],
        slot = new Map<number, number>(),
        found: number[] = [];
      for (let h = 0; h < hits[index].length; h += 3) {
        const other = hits[index][h + 1];
        if (!slot.has(other)) slot.set(other, others.push(strandKey[other]) - 1);
        found.push(hits[index][h], slot.get(other)!, hits[index][h + 2]);
      }
      cache.set(key, { busy: busy[index], hits: found, others });
    });
    cache?.sweep();
    // Two walls can only cut each other where each centerline is near the
    // other's disc, so only such mutual pairs join pieces into one task.
    const found = new Set<number>();
    hits.forEach((list, index) => {
      for (let h = 0; h < list.length; h += 3)
        found.add((offsets[index] + list[h]) * entries.length + offsets[list[h + 1]] + list[h + 2]);
    });
    hits.forEach((list, index) => {
      for (let h = 0; h < list.length; h += 3) {
        const self = offsets[index] + list[h],
          id = offsets[list[h + 1]] + list[h + 2];
        if (self < id && found.has(id * entries.length + self))
          near.push([index, list[h], list[h + 1], list[h + 2]]);
      }
    });
    paths.forEach((path, index) => {
      const { s, total } = info[index];
      const sites = filletSites.filter((site) => site.path === index);
      const marks = busy[index];
      // Busy intervals in arc length, padded so every junction curve and its
      // fillet stay clear of the cut rings.
      const intervals: [number, number][] = [];
      for (let i = 0; i < marks.length; ) {
        if (!marks[i]) {
          i++;
          continue;
        }
        let j = i;
        while (j + 1 < marks.length && marks[j + 1]) j++;
        // Only a junction with a fillet on it needs the extra tube, so the
        // edges of every other junction are computed exactly as before.
        const reach = Math.max(path.radii[i], path.radii[j]);
        const filletPad = sites.reduce(
          (most, site) =>
            site.s >= s[i] - 3 * reach && site.s <= s[j] + 3 * reach ? Math.max(most, site.radius) : most,
          0,
        );
        const pad = reach * (options.spacious ? 1.5 : 0.5) + filletPad * (options.spacious ? 12 : 4);
        intervals.push([s[i] - pad, s[j] + pad]);
        i = j + 1;
      }
      const merged: [number, number][] = [];
      const radius = (at: number) => radiusAt(info[index].law, Math.min(total, Math.max(0, at))).value;
      for (const interval of intervals) {
        const last = merged[merged.length - 1];
        // A free run shorter than its own diameter is not worth two rings.
        if (last && interval[0] - last[1] < 2 * radius((interval[0] + last[1]) / 2))
          last[1] = Math.max(last[1], interval[1]);
        else merged.push(interval);
      }
      let cursor = 0;
      const add = (from: number, to: number, isBusy: boolean) => {
        if (to - from > 1e-9) ranges[index].push({ from, to, busy: isBusy, cluster: -1 });
      };
      for (const [a, b] of merged) {
        let from = Math.max(0, a),
          to = Math.min(total, b);
        // Do not leave a sliver of free tube at a path end.
        if (from - cursor < 2 * radius(from)) from = cursor;
        if (total - to < 2 * radius(to)) to = total;
        add(cursor, from, false);
        add(from, to, true);
        cursor = to;
      }
      add(cursor, total, false);
      if (!ranges[index].length) ranges[index].push({ from: 0, to: total, busy: false, cluster: -1 });
    });
  } else
    paths.forEach((_, index) =>
      ranges[index].push({ from: 0, to: info[index].total, busy: true, cluster: -1 }),
    );

  // Split long free runs so no single task dominates, and no swept face has
  // to follow more diameter changes than one surface can hold accurately.
  const FACE_STEPS = 8,
    TASK_STEPS = 48,
    STEEP_SLOPE = 0.5;
  paths.forEach((_, index) => {
    const { law } = info[index];
    const result: Range[] = [];
    for (const range of ranges[index]) {
      const steps = law.filter((piece) => piece.s1 > range.from && piece.s0 < range.to).length;
      const meanRadius = (radiusAt(law, range.from).value + radiusAt(law, range.to).value) / 2;
      const parts = range.busy
        ? 1
        : Math.max(
            1,
            Math.ceil(steps / TASK_STEPS),
            Math.ceil((range.to - range.from) / Math.max(1e-9, meanRadius * 60)),
          );
      for (let part = 0; part < parts; part++)
        result.push({
          ...range,
          from: range.from + ((range.to - range.from) * part) / parts,
          to: part + 1 === parts ? range.to : range.from + ((range.to - range.from) * (part + 1)) / parts,
        });
    }
    ranges[index] = result;
  });

  // Group busy pieces that touch each other.
  const parent: number[] = [];
  const find = (i: number): number => (parent[i] === i ? i : (parent[i] = find(parent[i])));
  const ids = ranges.map((list) => list.map(() => parent.push(parent.length) - 1));
  const pieceAt = (index: number, sample: number) => {
    const at = info[index].s[sample];
    const list = ranges[index];
    for (let i = 0; i < list.length; i++) if (at <= list[i].to || i === list.length - 1) return i;
    return 0;
  };
  for (const [a, sampleA, b, sampleB] of near) {
    const x = find(ids[a][pieceAt(a, sampleA)]),
      y = find(ids[b][pieceAt(b, sampleB)]);
    if (x !== y) parent[x] = y;
  }
  if (options.whole) for (let i = 1; i < parent.length; i++) parent[find(i)] = find(0);
  // Neighbouring pieces of one path that ended up in the same task would
  // share a coincident disc inside the union. Keep them as one piece instead.
  paths.forEach((_, index) => {
    const list: Range[] = [],
      roots: number[] = [];
    ranges[index].forEach((range, i) => {
      const root = find(ids[index][i]);
      if (list.length && roots[roots.length - 1] === root) list[list.length - 1].to = range.to;
      else {
        list.push({ ...range });
        roots.push(root);
      }
    });
    ranges[index] = list;
    ids[index] = roots;
  });
  const taskOf = new Map<number, number>();
  const pieceTasks: number[][] = ranges.map((list) => list.map(() => -1));
  const specs: PieceSpec[][] = [];
  const anchors: Vec3[] = [];
  paths.forEach((path, index) => {
    const { law, s } = info[index];
    ranges[index].forEach((range, i) => {
      const root = ids[index][i];
      if (!taskOf.has(root)) {
        taskOf.set(root, specs.length);
        specs.push([]);
        // The centerline sample nearest the middle of the task's first piece.
        const middle = (range.from + range.to) / 2;
        let low = 0,
          high = s.length - 1;
        while (high - low > 1) {
          const half = (low + high) >> 1;
          if (s[half] <= middle) low = half;
          else high = half;
        }
        const at = middle - s[low] < s[high] - middle ? low : high;
        anchors.push([path.positions[at * 3], path.positions[at * 3 + 1], path.positions[at * 3 + 2]]);
      }
      const task = taskOf.get(root)!;
      pieceTasks[index][i] = task;
      const clipped = clipLaw(law, range.from, range.to);
      // Keep each swept face to a few diameter changes.
      const splits: number[] = [];
      let changes = 0;
      const stair = clipped.map((piece, k) => isTaperStep(piece, clipped[k - 1], clipped[k + 1]));
      for (const [k, piece] of clipped.entries()) {
        if (piece.v0 === piece.v1 || stair[k]) continue;
        if (++changes % FACE_STEPS === 0 && piece.s1 < range.to - range.from - 1e-6)
          splits.push(range.from + piece.s1);
      }
      // A sharp diameter step gets a face of its own. One surface across the
      // step needs so many knots that the kernel can no longer measure it.
      // A stair of a taper is no such step: it blends into its neighbours.
      for (const [k, piece] of clipped.entries()) {
        const span = piece.s1 - piece.s0;
        if (stair[k]) continue;
        if (span > 0 && (1.5 * Math.abs(piece.v1 - piece.v0)) / span > STEEP_SLOPE)
          splits.push(range.from + piece.s0, range.from + piece.s1);
      }
      splits.sort((a, b) => a - b);
      const marks = splits.filter((v, k) => k === 0 || v - splits[k - 1] > 1e-6);
      specs[task].push({
        path: index,
        name: nameOf(index, range.from, range.to),
        ...(({ elements, joints }) => ({ spine: elements, joints }))(
          spine(index, range.from, range.to, marks),
        ),
        length: range.to - range.from,
        law: clipped,
        ends: [
          i === 0 ? endKind(index, 0) : 'cut',
          i + 1 === ranges[index].length ? endKind(index, 1) : 'cut',
        ],
      });
    });
  });
  const links = new Set<string>();
  pieceTasks.forEach((list) => {
    for (let i = 1; i < list.length; i++)
      if (list[i] !== list[i - 1])
        links.add(Math.min(list[i], list[i - 1]) + ':' + Math.max(list[i], list[i - 1]));
  });
  plan.links = [...links].map((link) => link.split(':').map(Number) as [number, number]);
  plan.anchors = anchors;
  // A task gets only the fillet edges that lie on its own pieces, so editing a
  // fillet rebuilds the junction it is on and no other.
  const claimed: Set<string>[][] = specs.map(() => fillets.map(() => new Set<string>()));
  pieceTasks.forEach((list, index) =>
    list.forEach((task, i) => {
      const range = ranges[index][i];
      const slack = radiusAt(info[index].law, (range.from + range.to) / 2).value;
      for (const site of filletSites)
        if (site.path === index && site.s >= range.from - slack && site.s <= range.to + slack)
          claimed[task][site.feature].add(site.key);
    }),
  );
  // A task's key holds only what shapes the task, so an edit leaves every task
  // it does not reach with the key it had. Paths are numbered within the task,
  // because adding a vessel or splitting a trunk renumbers the strands of the
  // whole network. A small network meshes each task finely enough for its own
  // narrowest vessel, not for the narrowest vessel anywhere.
  plan.tasks = specs.map((global, task) => {
    const local = new Map<number, number>();
    const pieces = global.map((piece) => {
      if (!local.has(piece.path)) local.set(piece.path, local.size);
      return { ...piece, path: local.get(piece.path)! };
    });
    const taskFillets = fillets
      .map((feature, index) => ({
        ...feature,
        edges: feature.edges.filter((key) => claimed[task][index].has(key)),
      }))
      .filter((feature) => feature.edges.length);
    const narrowest = pieces.reduce(
      (m, piece) => piece.law.reduce((n, p) => Math.min(n, p.v0, p.v1), m),
      Infinity,
    );
    const body = {
      pieces,
      fillets: taskFillets,
      deflection: sources.length > 128 ? deflection : Math.max(1e-5, Math.min(0.05, narrowest / 20)),
      angular: 0.3,
      ...(up ? { up } : {}),
    };
    return { key: digest(JSON.stringify(body)), ...body };
  });
  return plan;
}
