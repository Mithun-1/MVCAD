// Translated from the app's src/networkInput.ts and the helpers it used from src/curves.ts; unchanged.
export const pointReferenceKey = (point) => JSON.stringify([point.setId, point.pointId]);
export function junctionRoundingDiameter(doc, point) {
  const key = pointReferenceKey(point);
  const values = doc.curves.flatMap((curve) =>
    curve.nodes.flatMap((node) =>
      node.point && pointReferenceKey(node.point) === key && node.roundingDiameter !== undefined
        ? [node.roundingDiameter]
        : [],
    ),
  );
  return values.length ? values.reduce((maximum, value) => Math.max(maximum, value), 0) : 3;
}
// Curves that are suppressed, or use a suppressed point set or plane, are left out of the network.
export function suppressedFeatures(doc) {
  const result = new Set();
  for (const p of doc.planes) if (p.suppressed || result.has(p.parentId)) result.add(p.id);
  for (const set of doc.pointSets) if (set.suppressed) result.add(set.id);
  for (const curve of doc.curves ?? [])
    if (curve.suppressed || curve.nodes.some((n) => n.point && result.has(n.point.setId)))
      result.add(curve.id);
  return result;
}
// Input of the native network kernel (engine/network.cpp) from a document: curves are vessels, datum
// points shared by curves are joints, and curve ends on the bounding box are open.
// Openings named "Opening 12" keep that number; the others follow in curve order.
export function networkInput(doc) {
  const planes = doc.boundingBox?.planeIds.map((id) => doc.planes.find((p) => p.id === id));
  if (!planes) throw new Error('Set a bounding box first. The network is cut and opened at its faces.');
  const box = planes.map((p) => p.offset);
  const suppressed = suppressedFeatures(doc);
  const curves = doc.curves.filter((c) => !suppressed.has(c.id));
  if (!curves.length) throw new Error('The document has no curves to sweep.');
  const points = new Map(
    doc.pointSets.flatMap((set) =>
      set.points.map((p) => [pointReferenceKey({ setId: set.id, pointId: p.id }), p]),
    ),
  );
  const uses = new Map();
  for (const curve of curves)
    for (const key of new Set(curve.nodes.map((n) => pointReferenceKey(n.point))))
      uses.set(key, (uses.get(key) ?? 0) + 1);
  const roundings = new Map();
  for (const curve of curves)
    for (const node of curve.nodes)
      if (node.roundingDiameter !== undefined) {
        const key = pointReferenceKey(node.point);
        roundings.set(key, Math.max(roundings.get(key) ?? 0, node.roundingDiameter));
      }
  const fallback = junctionRoundingDiameter({ curves: [] }, { setId: '', pointId: '' });
  const joint = new Map(),
    rounding = [];
  const offsets = [0],
    joints = [],
    flags = [],
    values = [];
  const openings = [];
  const onFace = (p) => [p.x, p.y, p.z].some((v, k) => Math.abs(v) < 1e-6 || Math.abs(v - box[k]) < 1e-6);
  curves.forEach((curve, vessel) => {
    const last = curve.nodes.length - 1;
    curve.nodes.forEach((node, i) => {
      const key = pointReferenceKey(node.point),
        p = points.get(key);
      const diameter = node.diameter ?? curve.nodes[1].diameter;
      if (diameter === undefined || (i && node.diameter === undefined))
        throw new Error(`${curve.name} has a section without a diameter.`);
      let id = -1;
      if (uses.get(key) > 1) {
        if (!joint.has(key)) {
          joint.set(key, rounding.length);
          rounding.push((roundings.get(key) ?? fallback) / 2);
        }
        id = joint.get(key);
      } else if ((i === 0 || i === last) && onFace(p)) {
        const number = Number(/^Opening (\d+)$/.exec(p.name)?.[1] ?? Infinity);
        openings.push({ number, curve: curve.name, point: p.name, end: i ? 1 : 0, vessel });
      }
      joints.push(id);
      flags.push(node.connection === 'line' ? 1 : 0);
      values.push(p.x, p.y, p.z, diameter / 2);
    });
    offsets.push(joints.length);
  });
  openings.sort((a, b) => (a.number === b.number ? 0 : a.number - b.number));
  openings.forEach((o, i) => (o.number = i + 1));
  const ints = [...offsets, ...joints, ...flags, ...openings.flatMap((o) => [o.vessel, o.end])];
  if (ints.length % 2) ints.push(0);
  const data = new ArrayBuffer(8 + 16 + 24 + ints.length * 4 + (values.length + rounding.length) * 8);
  new Uint8Array(data).set(new TextEncoder().encode('MVNET2\r\n'));
  new Int32Array(data, 8, 4).set([curves.length, joints.length, rounding.length, openings.length]);
  new Float64Array(data, 24, 3).set(box);
  new Int32Array(data, 48, ints.length).set(ints);
  new Float64Array(data, 48 + ints.length * 4).set([...values, ...rounding]);
  return {
    data,
    box,
    vessels: curves.map((c) => c.name),
    joints: rounding.length,
    openings: openings.map(({ vessel: _, ...o }) => o),
  };
}
