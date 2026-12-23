// Lab rule 12: two vessels stay CLEARANCE um apart, wall to wall, except where they join.
import { pointReferenceKey, suppressedFeatures } from './networkInput.mjs';

export const CLEARANCE = 3;

// Places where two stretches of vessel run closer than `limit`, closest first: {gap, at, vessels}, one per spot and
// pair of vessels. Vessels that join are close by nature near the junction, so stretches joined by a path along the
// network shorter than 3 (r1 + r2 + limit) do not count.
export function closeVessels(doc, limit = CLEARANCE) {
  const suppressed = suppressedFeatures(doc);
  const points = new Map(doc.pointSets.flatMap((set) => set.points.map((p) => [pointReferenceKey({ setId: set.id, pointId: p.id }), p])));
  const index = new Map(),
    X = [],
    links = [],
    spans = [];
  const node = (reference) => {
    const key = pointReferenceKey(reference);
    if (!index.has(key)) {
      const p = points.get(key);
      index.set(key, X.length);
      X.push([p.x, p.y, p.z]);
      links.push([]);
    }
    return index.get(key);
  };
  for (const curve of doc.curves) {
    if (suppressed.has(curve.id)) continue;
    const at = curve.nodes.map((n) => node(n.point)),
      line = courses(at.map((v) => X[v]), curve.nodes);
    for (let i = 1; i < at.length; i++) {
      // the points between two nodes are new ones
      const chain = [at[i - 1], ...line[i].map((p) => (X.push(p), links.push([]), X.length - 1)), at[i]];
      for (let k = 1; k < chain.length; k++) {
        const [a, b] = [chain[k - 1], chain[k]],
          length = distance(X[a], X[b]);
        spans.push({ a, b, r: curve.nodes[i].diameter / 2, length, name: curve.name, middle: X[a].map((v, q) => (v + X[b][q]) / 2) });
        links[a].push([b, length]);
        links[b].push([a, length]);
      }
    }
  }
  // distances along the network from a node, up to `reach`
  const walk = (from, reach) => {
    const far = new Map([[from, 0]]),
      todo = [from];
    for (let q = 0; q < todo.length; q++)
      for (const [to, length] of links[todo[q]]) {
        const d = far.get(todo[q]) + length;
        if (d < reach && d < (far.get(to) ?? Infinity)) far.set(to, d), todo.push(to);
      }
    return far;
  };
  const n = spans.length,
    widest = spans.reduce((m, s) => Math.max(m, s.r), 0),
    cell = spans.reduce((m, s) => Math.max(m, s.length), 0) + 2 * widest + limit;
  const M = Float64Array.from(spans.flatMap((s) => s.middle)),
    size = Float64Array.from(spans, (s) => s.r + s.length / 2);
  const cells = new Map(),
    key = (i, j, k) => ((i + 1) * 2 ** 17 + j + 1) * 2 ** 17 + k + 1;
  const found = [];
  // each span is compared with the ones already in the table, so every pair is seen once
  for (let i = 0; i < n; i++) {
    const s = spans[i],
      [mx, my, mz] = s.middle,
      [ci, cj, ck] = s.middle.map((v) => Math.floor(v / cell));
    let ends;
    for (let x = ci - 1; x <= ci + 1; x++)
      for (let y = cj - 1; y <= cj + 1; y++)
        for (let z = ck - 1; z <= ck + 1; z++)
          for (const o of cells.get(key(x, y, z)) ?? []) {
            const far = size[i] + size[o] + limit;
            if ((mx - M[3 * o]) ** 2 + (my - M[3 * o + 1]) ** 2 + (mz - M[3 * o + 2]) ** 2 > far * far) continue;
            const t = spans[o],
              near = closest(X[s.a], X[s.b], X[t.a], X[t.b]),
              gap = near.distance - s.r - t.r;
            if (gap >= limit) continue;
            ends ??= [s.a, s.b].map((v) => walk(v, 3 * (s.r + widest + limit)));
            const along = Math.min(
              ...[near.u * s.length, (1 - near.u) * s.length].flatMap((u, e) =>
                [[t.a, near.v * t.length], [t.b, (1 - near.v) * t.length]].map(([v, w]) => u + (ends[e].get(v) ?? Infinity) + w),
              ),
            );
            if (along >= 3 * (s.r + t.r + limit)) found.push({ gap, at: near.at, vessels: [t.name, s.name] });
          }
    const own = key(ci, cj, ck);
    if (!cells.has(own)) cells.set(own, []);
    cells.get(own).push(i);
  }
  found.sort((p, q) => p.gap - q.gap);
  const places = [];
  for (const f of found) {
    const same = (p) => p.vessels.every((v) => f.vessels.includes(v)) && distance(p.at, f.at) < 15;
    if (!places.some(same)) places.push(f);
  }
  return places.map((p) => ({ gap: Math.round(p.gap * 100) / 100, at: p.at.map((v) => Math.round(v * 10) / 10), vessels: p.vessels }));
}

const distance = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);

// The points about 0.75 um apart between node i - 1 and node i, on the curve the kernel sweeps (engine/network.cpp,
// load()): cubic, with the tangents of the parabola through three neighbours.
function courses(p, nodes) {
  const n = p.length,
    h = p.map((q, i) => (i ? distance(q, p[i - 1]) : 0)),
    unit = (v) => v.map((x) => x / Math.hypot(...v)),
    chord = (i) => p[i].map((x, k) => x - p[i - 1][k]);
  const t = p.map((_, i) => {
    if (i === 0) return unit(chord(1));
    if (i === n - 1) return unit(chord(i));
    const [u, v] = [chord(i), chord(i + 1)];
    return unit(u.map((x, k) => x * (h[i + 1] / h[i]) + v[k] * (h[i] / h[i + 1])));
  });
  return p.map((q, i) => {
    const parts = i ? Math.ceil(h[i] / 0.75) : 0;
    return Array.from({ length: Math.max(0, parts - 1) }, (_, c) => {
      const w = (c + 1) / parts,
        w2 = w * w,
        w3 = w2 * w;
      if (nodes[i].connection === 'line') return q.map((x, k) => p[i - 1][k] + (x - p[i - 1][k]) * w);
      return q.map((x, k) => p[i - 1][k] * (2 * w3 - 3 * w2 + 1) + t[i - 1][k] * h[i] * (w3 - 2 * w2 + w) + x * (3 * w2 - 2 * w3) + t[i][k] * h[i] * (w3 - w2));
    });
  });
}

// closest points of the segments a-b and c-d, at fractions u and v; `at` is midway
function closest(a, b, c, d) {
  const dot = (p, q) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2],
    minus = (p, q) => [p[0] - q[0], p[1] - q[1], p[2] - q[2]],
    clamp = (x) => Math.min(1, Math.max(0, x));
  const p = minus(b, a),
    q = minus(d, c),
    w = minus(a, c),
    pp = dot(p, p),
    qq = dot(q, q),
    pq = dot(p, q),
    pw = dot(p, w),
    qw = dot(q, w),
    det = pp * qq - pq * pq;
  let u = det > 1e-12 * pp * qq ? clamp((pq * qw - qq * pw) / det) : 0;
  const v = qq ? clamp((pq * u + qw) / qq) : 0;
  u = pp ? clamp((pq * v - pw) / pp) : 0;
  const A = a.map((x, k) => x + u * p[k]),
    B = c.map((x, k) => x + v * q[k]);
  return { u, v, distance: distance(A, B), at: A.map((x, k) => (x + B[k]) / 2) };
}
