// Diving vessels: the penetrating arterioles and ascending venules that run down from the brain surface. The agent
// lists them in edits/diving.json by their path, because segment ids change at every rebuild (docs/CASE_FORMAT.md).
//
//   const vessels = readDiving(await getDiving());
//   const vesselOf = matchDiving(cl, vessels);   // per segment of cl: index into vessels, or -1
//   const points = fromTheTop(cl, segments, vessel);   // those of one vessel, from its top end down
//
// No three.js and no DOM in here: tests/viewer/diving.test.mjs runs it in Node.

const REACH = 5; // um from the path, or
const REACH_D = 0.6; // times the diameter of the segment, whichever is more
const SHARE = 0.7; // of a segment's length has to be that near,
const ALONG = 0.5; // and that part has to get on along the path: 1 straight along it, 0 across it
const LOOSE = 2; // times the reach: near enough to close a gap
const STEP = 2.5; // um, the pieces in which a segment is measured

const isPoint = (p) => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite);

// The vessels of the file: { name, type: 'A' | 'V' | null, path, why }. One without a usable path stays in the list: it is
// found nowhere, and the viewer says which ones are not.
export function readDiving(json) {
  if ((json?.frame ?? 'model') !== 'model') throw new Error('edits/diving.json must have "frame": "model".');
  const list = json?.vessels ?? [];
  if (!Array.isArray(list)) throw new Error('edits/diving.json must have a list "vessels".');
  return list.map((v, i) => ({
    name: String(v?.name || i + 1),
    type: v?.type === 'A' || v?.type === 'V' ? v.type : null,
    path: (Array.isArray(v?.path) ? v.path : []).filter(isPoint).filter((p, k, all) => !k || p.some((c, a) => c !== all[k - 1][a])),
    why: typeof v?.why === 'string' ? v.why : '',
  }));
}

// Which vessel each segment of cl ({ points, segments: [{ p, d, dp }] }, see parseCenterlines) belongs to: at least
// SHARE of its length lies within reach of the vessel's path and runs along it, so a branch that only starts at the
// vessel stays out. Of several vessels the closest. Boxes first, so only the segments beside a path are measured.
export function matchDiving(cl, vessels) {
  const P = cl.points;
  const paths = vessels.map(pathSpans);
  const vesselOf = new Int32Array(cl.segments.length).fill(-1);
  const box = new Float64Array(6);
  cl.segments.forEach((seg, index) => {
    box.fill(Infinity, 0, 3).fill(-Infinity, 3);
    for (const p of seg.p)
      for (let i = 0; i < 3; i++) {
        const v = P[3 * p + i];
        if (v < box[i]) box[i] = v;
        if (v > box[i + 3]) box[i + 3] = v;
      }
    const reach = Math.max(REACH, REACH_D * (seg.dp ? Math.max(...seg.dp) : (seg.d ?? 0)));
    let closest = Infinity;
    paths.forEach((path, v) => {
      if (apart(box, path.box, LOOSE * reach)) return;
      const spans = path.spans.filter((s) => !apart(box, s.box, LOOSE * reach));
      if (!spans.length) return;
      const m = measure(P, seg.p, spans, reach);
      if (m.near >= SHARE * m.length && Math.abs(m.along) >= ALONG * m.near) {
        if (m.distance < closest) (closest = m.distance), (vesselOf[index] = v);
      } else if (m.loose >= SHARE * m.length) path.loose.push({ index, distance: m.distance });
    });
  });
  paths.forEach(({ loose }, v) => loose.length && closeGaps(cl.segments, vesselOf, v, loose));
  return vesselOf;
}

// Where the points of a path are far apart it cuts the bends short, and a piece in the middle of the vessel can fail the
// test. Segments loosely beside the path close such a gap, nearest first, when they join two pieces of the vessel.
// What hangs on one piece only is a branch and stays out.
function closeGaps(segments, vesselOf, v, loose) {
  const ends = (i) => [segments[i].p[0], segments[i].p[segments[i].p.length - 1]];
  const link = new Map(); // point -> a point of the same piece; the last one of a piece links to itself
  const last = (n) => {
    while (link.get(n) !== n) n = link.get(n);
    return n;
  };
  const join = (i) => {
    const [a, b] = ends(i).map((n) => last(link.has(n) ? n : (link.set(n, n), n)));
    link.set(a, b);
    return a !== b;
  };
  vesselOf.forEach((w, i) => w === v && join(i));
  const own = new Set(link.keys());
  loose.sort((a, b) => a.distance - b.distance);
  let added = loose.map((s) => s.index).filter((i) => vesselOf[i] < 0 && join(i));
  for (let before = -1; before !== added.length; ) {
    before = added.length;
    const uses = new Map();
    for (const n of added.flatMap(ends)) uses.set(n, (uses.get(n) ?? 0) + 1);
    added = added.filter((i) => ends(i).every((n) => own.has(n) || uses.get(n) > 1));
  }
  for (const i of added) vesselOf[i] = v;
}

// The points of a vessel's segments in cl, in the order of its path: x, y, z, x, y, z, ...
export function fromTheTop(cl, segments, { path }) {
  const { spans } = pathSpans({ path });
  const points = segments.flatMap((s) => Array.from(s.p, (p) => Array.from(cl.points.subarray(3 * p, 3 * p + 3))));
  const at = new Map(points.map((p) => [p, nearest(spans, ...p).at]));
  return points.sort((a, b) => at.get(a) - at.get(b)).flat();
}

// The spans of a path, each with its start (how far along the path), its direction u and its box; box: around all of them.
function pathSpans({ path }) {
  const spans = [];
  const box = [Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity];
  let start = 0;
  for (let k = 1; k < path.length; k++) {
    const a = path[k - 1],
      b = path[k];
    const length = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
    const span = { a, u: a.map((c, i) => (b[i] - c) / length), start, length, box: [...a.map((c, i) => Math.min(c, b[i])), ...a.map((c, i) => Math.max(c, b[i]))] };
    span.box.forEach((c, i) => (box[i] = i < 3 ? Math.min(box[i], c) : Math.max(box[i], c)));
    spans.push(span);
    start += length;
  }
  return { spans, box, loose: [] };
}
// The nearest of the spans to a point: hit.d2 is the distance squared, hit.u its direction and hit.at how far along the
// path the point is (less than 0 before its start). One object for all calls: there are more than 100,000 of them.
const hit = { d2: 0, u: null, at: 0 };
function nearest(spans, x, y, z) {
  hit.d2 = Infinity;
  for (const s of spans) {
    const wx = x - s.a[0],
      wy = y - s.a[1],
      wz = z - s.a[2];
    const along = wx * s.u[0] + wy * s.u[1] + wz * s.u[2],
      at = Math.max(0, Math.min(s.length, along));
    const d2 = (wx - at * s.u[0]) ** 2 + (wy - at * s.u[1]) ** 2 + (wz - at * s.u[2]) ** 2;
    if (d2 < hit.d2) (hit.d2 = d2), (hit.u = s.u), (hit.at = s.start + along);
  }
  return hit;
}
const apart = (a, b, reach) => [0, 1, 2].some((i) => a[i] > b[i + 3] + reach || b[i] > a[i + 3] + reach);

// How a polyline lies beside the spans of a path: its length, the lengths within the reach (near) and within LOOSE times
// the reach (loose), how far the near part gets on along the path (back and forth cancel), and the mean distance.
function measure(P, p, spans, reach) {
  let length = 0,
    near = 0,
    loose = 0,
    along = 0,
    sum = 0;
  for (let k = 1; k < p.length; k++) {
    const i = 3 * p[k - 1],
      j = 3 * p[k];
    const dx = P[j] - P[i],
      dy = P[j + 1] - P[i + 1],
      dz = P[j + 2] - P[i + 2];
    const span = Math.hypot(dx, dy, dz),
      pieces = Math.ceil(span / STEP),
      piece = span / pieces;
    length += span;
    for (let m = 0; m < pieces; m++) {
      const t = (m + 0.5) / pieces;
      const { d2, u } = nearest(spans, P[i] + t * dx, P[i + 1] + t * dy, P[i + 2] + t * dz);
      const d = Math.sqrt(d2);
      if (d > LOOSE * reach) continue;
      loose += piece;
      sum += piece * d;
      if (d > reach) continue;
      near += piece;
      along += (dx * u[0] + dy * u[1] + dz * u[2]) / pieces;
    }
  }
  return { length, near, loose, along, distance: loose ? sum / loose : Infinity };
}
