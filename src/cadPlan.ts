import { createPointResolver, pointReferenceKey, type EvaluatedCurve } from './curves.ts';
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
};
export type CadPlan = {
  paths: SweepPath[];
  skipped: number;
  tasks: CadTask[];
  // Tasks that share a cut ring, as index pairs. Connected tasks form one body.
  links: [number, number][];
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

// A radius that changes by no more than this fraction from one node to the
// next is a taper drawn as a staircase. Its steps blend into one smooth law,
// which needs far fewer surface knots than the staircase itself. The blended
// radius stays within half a step of the staircase.
const TAPER_STEP = 0.005;
export const isTaperStep = (piece: RadiusPiece) =>
  piece.v0 !== piece.v1 && Math.abs(piece.v1 - piece.v0) <= TAPER_STEP * Math.min(piece.v0, piece.v1);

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

// Fast non-cryptographic digest of a task, used only as a cache key.
function digest(text: string): string {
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
// into a cut ring. `whole` unites every vessel of the body in one task.
export function planCadBody(
  doc: Input,
  evaluated: EvaluatedCurve[],
  options: { whole?: boolean; spacious?: boolean } = {},
): CadPlan {
  const { paths, skipped } = sweepPaths(doc, evaluated);
  const fillets: TaskFillet[] = (doc.fillets ?? [])
    .filter((feature) => !feature.suppressed)
    .map((feature) => ({ name: feature.name, radius: feature.radius, edges: [...feature.edges] }));
  const minRadius = paths.reduce((m, p) => p.radii.reduce((n, r) => Math.min(n, r), m), Infinity);
  // Chordal deflection controls only the preview, not the B-Rep or STEP precision.
  const deflection = paths.length > 128 ? 0.05 : Math.max(1e-5, Math.min(0.05, minRadius / 20));
  const plan: CadPlan = { paths, skipped, tasks: [], links: [], fillets, deflection };
  if (!paths.length) return plan;
  const resolve = createPointResolver(doc);
  const curves = new Map(doc.curves.map((curve) => [curve.id, curve]));
  const geometry = new Map(evaluated.map((curve) => [curve.id, curve]));

  // Arc length of every path sample, and of the evaluated vertices that carry
  // an exact spine parameter.
  const info = paths.map((path) => {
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
    return { curve, s, total, stations, points, useSource, source, law };
  });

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
    const { stations } = info[index];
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
  const spine = (index: number, from: number, to: number, splits: number[]): SpineElement[] => {
    const { curve, points, useSource, source } = info[index];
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
  const endKind = (index: number, end: 0 | 1): PieceEnd => {
    const path = paths[index],
      curve = info[index].curve;
    const last = path.radii.length - 1;
    // A closed path has no free end.
    if ([0, 1, 2].every((c) => path.positions[c] === path.positions[last * 3 + c])) return 'joined';
    const endpoint = curve.nodes[end === 0 ? path.nodeStart : path.nodeEnd].point;
    const key = endpoint && pointReferenceKey(endpoint);
    for (let other = 0; other < paths.length; other++) {
      if (other === index) continue;
      const p = paths[other];
      if (p.curveId === path.curveId) {
        if (end === 0 ? p.nodeEnd === path.nodeStart : p.nodeStart === path.nodeEnd) return 'joined';
      } else if (
        key &&
        info[other].curve.nodes
          .slice(p.nodeStart, p.nodeEnd + 1)
          .some((node) => node.point && pointReferenceKey(node.point) === key)
      )
        return 'joined';
    }
    return 'open';
  };

  // Which samples of each path have another vessel within reach.
  type Range = { from: number; to: number; busy: boolean; cluster: number };
  const ranges: Range[][] = paths.map(() => []);
  const near: [number, number, number, number][] = [];
  if (!options.whole) {
    const radii = paths.flatMap((path) => path.radii).sort((a, b) => a - b);
    const cell = Math.max(1e-9, radii[radii.length >> 1] * 4);
    const reach = 1.5;
    const grid = new Map<string, number[]>();
    const large: number[] = [];
    const entries: [number, number][] = [];
    const box = (path: number, sample: number) => {
      const r = paths[path].radii[sample] * reach;
      const p = paths[path].positions;
      return [0, 1, 2].map((c) => [
        Math.floor((p[sample * 3 + c] - r) / cell),
        Math.floor((p[sample * 3 + c] + r) / cell),
      ]);
    };
    paths.forEach((path, index) => {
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
              const key = i + ',' + j + ',' + k;
              const list = grid.get(key);
              if (list) list.push(id);
              else grid.set(key, [id]);
            }
      }
    });
    const busy = paths.map((path) => new Uint8Array(path.radii.length));
    const seen = new Set<string>();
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
      // Two walls can only cut each other where each centerline is near the
      // other's disc, so only such mutual pairs join pieces into one task.
      const reverse = other + ':' + otherSample + ':' + index + ':' + sample;
      if (seen.has(reverse)) near.push([index, sample, other, otherSample]);
      else seen.add(index + ':' + sample + ':' + other + ':' + otherSample);
    };
    paths.forEach((path, index) => {
      for (let sample = 0; sample < path.radii.length; sample++) {
        const [x, y, z] = box(index, sample);
        const visited = new Set<number>();
        for (let i = x[0]; i <= x[1]; i++)
          for (let j = y[0]; j <= y[1]; j++)
            for (let k = z[0]; k <= z[1]; k++)
              for (const id of grid.get(i + ',' + j + ',' + k) ?? [])
                if (!visited.has(id)) {
                  visited.add(id);
                  test(index, sample, id);
                }
        for (const id of large) test(index, sample, id);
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
  paths.forEach((_, index) => {
    const { law, curve } = info[index];
    ranges[index].forEach((range, i) => {
      const root = ids[index][i];
      if (!taskOf.has(root)) {
        taskOf.set(root, specs.length);
        specs.push([]);
      }
      const task = taskOf.get(root)!;
      pieceTasks[index][i] = task;
      const clipped = clipLaw(law, range.from, range.to);
      // Keep each swept face to a few diameter changes.
      const splits: number[] = [];
      let changes = 0;
      for (const piece of clipped) {
        if (piece.v0 === piece.v1 || isTaperStep(piece)) continue;
        if (++changes % FACE_STEPS === 0 && piece.s1 < range.to - range.from - 1e-6)
          splits.push(range.from + piece.s1);
      }
      // A sharp diameter step gets a face of its own. One surface across the
      // step needs so many knots that the kernel can no longer measure it.
      for (const piece of clipped) {
        const span = piece.s1 - piece.s0;
        if (span > 0 && (1.5 * Math.abs(piece.v1 - piece.v0)) / span > STEEP_SLOPE)
          splits.push(range.from + piece.s0, range.from + piece.s1);
      }
      splits.sort((a, b) => a - b);
      const marks = splits.filter((v, k) => k === 0 || v - splits[k - 1] > 1e-6);
      specs[task].push({
        path: index,
        name: curve.name,
        spine: spine(index, range.from, range.to, marks),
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
  plan.tasks = specs.map((pieces, task) => {
    const taskFillets = fillets
      .map((feature, index) => ({
        ...feature,
        edges: feature.edges.filter((key) => claimed[task][index].has(key)),
      }))
      .filter((feature) => feature.edges.length);
    const body = { pieces, fillets: taskFillets, deflection, angular: 0.3 };
    return { key: digest(JSON.stringify(body)), ...body };
  });
  return plan;
}
