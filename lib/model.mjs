// The MVCAD project document: what a .mvcad file holds, and the checks every file passes when it is read.
// Plain JavaScript translated from the app's src/model.ts, src/references.ts and src/nurbs.ts (archived on
// branch archive/cad-ui-2026-12); the checks are unchanged.
export const MAX_POINTS = 1_000_000;
export const COORDINATE_LIMIT = 1_000_000;
export const MAX_CURVE_POINTS = 1000;
export const MAX_CURVES = 20_000;
export const BASE_PLANES = [
  { id: 'front', name: 'Front Plane', color: '#328c9b', orientation: 'XY', normal: '+Z' },
  { id: 'top', name: 'Top Plane', color: '#4b80cb', orientation: 'XZ', normal: '+Y' },
  { id: 'right', name: 'Right Plane', color: '#bd8a42', orientation: 'YZ', normal: '+X' },
];
export const MAX_PLANES = 4093;
export const MAX_OFFSET = 1_000_000;
export const STORAGE_KEY = 'mvcad.document.v1';
export function newDocument() {
  return {
    version: 1,
    name: 'Untitled part',
    planes: [],
    pointSets: [],
    curves: [],
    baseVisibility: { front: true, top: true, right: true },
    baseNames: Object.fromEntries(BASE_PLANES.map((p) => [p.id, p.name])),
  };
}
export function validateDocument(value, validatedPrevious) {
  if (!value || typeof value !== 'object') throw new Error('This is not an MVCAD document.');
  const doc = value;
  if (doc.autoSweep !== undefined && typeof doc.autoSweep !== 'boolean')
    throw new Error('Invalid Auto Sweep setting.');
  if (doc.removeCaps !== undefined && typeof doc.removeCaps !== 'boolean')
    throw new Error('Invalid Remove setting.');
  if (
    doc.version !== 1 ||
    typeof doc.name !== 'string' ||
    !doc.name.trim() ||
    doc.name.length > 100 ||
    !Array.isArray(doc.planes) ||
    doc.planes.length > MAX_PLANES ||
    !doc.baseVisibility ||
    BASE_PLANES.some((p) => typeof doc.baseVisibility[p.id] !== 'boolean')
  )
    throw new Error('Invalid or unsupported MVCAD document.');
  const ids = new Set(BASE_PLANES.map((p) => p.id));
  // Older v1 documents have no baseNames; restore their original labels.
  if (
    doc.baseNames !== undefined &&
    (!doc.baseNames || typeof doc.baseNames !== 'object' || Array.isArray(doc.baseNames))
  )
    throw new Error('Invalid default plane names.');
  const baseNames = {};
  const names = new Set(['origin']);
  for (const p of BASE_PLANES) {
    const name = doc.baseNames === undefined ? p.name : doc.baseNames[p.id];
    if (typeof name !== 'string' || !name.trim() || name.length > 60 || names.has(name.trim().toLowerCase()))
      throw new Error('Invalid or duplicate default plane name.');
    baseNames[p.id] = name.trim();
    names.add(name.trim().toLowerCase());
  }
  for (const p of doc.planes) {
    if (
      !p ||
      typeof p.id !== 'string' ||
      !p.id ||
      p.id.length > 100 ||
      ids.has(p.id) ||
      p.id === 'origin' ||
      p.id === '__preview__' ||
      p.id === '__sweep__' ||
      p.id.startsWith('__body__:') ||
      typeof p.name !== 'string' ||
      !p.name.trim() ||
      p.name.length > 60 ||
      p.name.trim().toLowerCase() === 'origin' ||
      names.has(p.name.trim().toLowerCase()) ||
      !ids.has(p.parentId) ||
      typeof p.offset !== 'number' ||
      !Number.isFinite(p.offset) ||
      Math.abs(p.offset) > MAX_OFFSET ||
      typeof p.visible !== 'boolean' ||
      (p.suppressed !== undefined && typeof p.suppressed !== 'boolean')
    )
      throw new Error('Invalid plane or broken plane dependency.');
    ids.add(p.id);
    names.add(p.name.trim().toLowerCase());
  }
  if (
    doc.boundingBox !== undefined &&
    (!doc.boundingBox ||
      !Array.isArray(doc.boundingBox.planeIds) ||
      doc.boundingBox.planeIds.length !== 3 ||
      doc.boundingBox.planeIds.some((id, axis) => {
        const plane = doc.planes.find((p) => p.id === id);
        return !plane || plane.parentId !== ['right', 'top', 'front'][axis] || plane.offset <= 0;
      }))
  )
    throw new Error('Invalid bounding box planes.');
  const pointSets = doc.pointSets === undefined ? [] : doc.pointSets;
  if (!Array.isArray(pointSets)) throw new Error('Invalid point sets.');
  let pointCount = 0;
  const validatedSets = pointSets.map((set) => {
    if (
      !set ||
      typeof set.id !== 'string' ||
      !set.id ||
      set.id.length > 100 ||
      ids.has(set.id) ||
      set.id === 'origin' ||
      set.id === '__preview__' ||
      set.id === '__sweep__' ||
      set.id.startsWith('__body__:') ||
      typeof set.name !== 'string' ||
      !set.name.trim() ||
      set.name.length > 60 ||
      names.has(set.name.trim().toLowerCase()) ||
      typeof set.visible !== 'boolean' ||
      (set.suppressed !== undefined && typeof set.suppressed !== 'boolean') ||
      (set.skipPoints !== undefined &&
        (!Number.isInteger(set.skipPoints) || set.skipPoints < 0 || set.skipPoints > MAX_POINTS)) ||
      !Array.isArray(set.points) ||
      !set.points.length ||
      !Array.isArray(set.sourceFiles) ||
      set.sourceFiles.some((s) => typeof s !== 'string' || s.length > 255)
    )
      throw new Error('Invalid point set.');
    ids.add(set.id);
    names.add(set.name.trim().toLowerCase());
    pointCount += set.points.length;
    if (pointCount > MAX_POINTS)
      throw new Error(`A document supports up to ${MAX_POINTS.toLocaleString()} points.`);
    const pointIds = new Set(),
      pointNames = new Set();
    const points = set.points.map((p) => {
      if (
        !p ||
        typeof p.id !== 'string' ||
        !p.id ||
        p.id.length > 100 ||
        pointIds.has(p.id) ||
        typeof p.name !== 'string' ||
        !p.name.trim() ||
        p.name.length > 60 ||
        pointNames.has(p.name.trim().toLowerCase()) ||
        ![p.x, p.y, p.z].every(
          (n) => typeof n === 'number' && Number.isFinite(n) && Math.abs(n) <= COORDINATE_LIMIT,
        )
      )
        throw new Error('Invalid point name or coordinates.');
      pointIds.add(p.id);
      pointNames.add(p.name.trim().toLowerCase());
      return { id: p.id, name: p.name.trim(), x: p.x, y: p.y, z: p.z };
    });
    return {
      id: set.id,
      name: set.name.trim(),
      visible: set.visible,
      ...(set.suppressed ? { suppressed: true } : {}),
      points,
      sourceFiles: [...set.sourceFiles],
      ...(set.skipPoints ? { skipPoints: set.skipPoints } : {}),
    };
  });
  const curves = doc.curves === undefined ? [] : doc.curves;
  if (!Array.isArray(curves) || curves.length > MAX_CURVES) throw new Error('Invalid curve features.');
  const pointLookup = new Map(validatedSets.map((set) => [set.id, new Set(set.points.map((p) => p.id))]));
  const validatedCurves = curves.map((curve) => {
    if (
      !curve ||
      typeof curve.id !== 'string' ||
      !curve.id ||
      curve.id.length > 100 ||
      ids.has(curve.id) ||
      ['origin', '__preview__', '__sweep__'].includes(curve.id) ||
      curve.id.startsWith('__body__:') ||
      typeof curve.name !== 'string' ||
      !curve.name.trim() ||
      curve.name.length > 60 ||
      names.has(curve.name.trim().toLowerCase()) ||
      typeof curve.visible !== 'boolean' ||
      (curve.suppressed !== undefined && typeof curve.suppressed !== 'boolean') ||
      !Array.isArray(curve.nodes) ||
      curve.nodes.length < 2 ||
      curve.nodes.length > MAX_CURVE_POINTS
    )
      throw new Error('Invalid curve feature.');
    ids.add(curve.id);
    names.add(curve.name.trim().toLowerCase());
    const nodeIds = new Set();
    const nodes = curve.nodes.map((node, i) => {
      const previous = curve.nodes[i - 1]?.point;
      if (
        !node ||
        typeof node.id !== 'string' ||
        !node.id ||
        node.id.length > 100 ||
        nodeIds.has(node.id) ||
        !['spline', 'line'].includes(node.connection) ||
        (node.diameter !== undefined &&
          (typeof node.diameter !== 'number' || !Number.isFinite(node.diameter) || node.diameter <= 0)) ||
        (node.measuredDiameter !== undefined &&
          (typeof node.measuredDiameter !== 'number' ||
            !Number.isFinite(node.measuredDiameter) ||
            node.measuredDiameter <= 0)) ||
        (node.vessel !== undefined &&
          (typeof node.vessel !== 'string' || !node.vessel || node.vessel.length > 20)) ||
        ['startCutoff', 'endCutoff', 'roundingDiameter'].some(
          (key) =>
            node[key] !== undefined &&
            (typeof node[key] !== 'number' ||
              !Number.isFinite(node[key]) ||
              node[key] < 0 ||
              (key !== 'roundingDiameter' && node[key] > 50)),
        ) ||
        !node.point ||
        !pointLookup.get(node.point.setId)?.has(node.point.pointId) ||
        (previous?.setId === node.point.setId && previous?.pointId === node.point.pointId)
      )
        throw new Error('Invalid curve point or broken point reference.');
      nodeIds.add(node.id);
      return {
        id: node.id,
        point: { setId: node.point.setId, pointId: node.point.pointId },
        connection: node.connection,
        ...(node.diameter !== undefined ? { diameter: node.diameter } : {}),
        ...(node.startCutoff !== undefined ? { startCutoff: node.startCutoff } : {}),
        ...(node.endCutoff !== undefined ? { endCutoff: node.endCutoff } : {}),
        ...(node.roundingDiameter !== undefined ? { roundingDiameter: node.roundingDiameter } : {}),
        ...(node.measuredDiameter !== undefined ? { measuredDiameter: node.measuredDiameter } : {}),
        ...(node.vessel !== undefined ? { vessel: node.vessel } : {}),
      };
    });
    return {
      id: curve.id,
      name: curve.name.trim(),
      visible: curve.visible,
      nodes,
      ...(curve.sourceNurbs ? { sourceNurbs: validateSourceNurbs(curve.sourceNurbs) } : {}),
      ...(curve.suppressed ? { suppressed: true } : {}),
    };
  });
  if (doc.fillets !== undefined && !Array.isArray(doc.fillets)) throw new Error('Invalid fillet features.');
  const fillets = (doc.fillets ?? []).map((feature) => {
    if (
      !feature ||
      typeof feature.id !== 'string' ||
      !feature.id ||
      feature.id.length > 100 ||
      ids.has(feature.id) ||
      feature.id.startsWith('__') ||
      feature.id === 'origin' ||
      typeof feature.name !== 'string' ||
      !feature.name.trim() ||
      feature.name.length > 60 ||
      feature.name.trim().toLowerCase() === 'origin' ||
      names.has(feature.name.trim().toLowerCase()) ||
      !Number.isFinite(feature.radius) ||
      feature.radius <= 0 ||
      feature.radius > MAX_OFFSET ||
      !Array.isArray(feature.edges) ||
      !feature.edges.length ||
      feature.edges.length > 10000 ||
      feature.edges.some((edge) => typeof edge !== 'string' || !edge || edge.length > 1000) ||
      new Set(feature.edges).size !== feature.edges.length ||
      (feature.suppressed !== undefined && typeof feature.suppressed !== 'boolean')
    )
      throw new Error('Invalid or duplicate fillet feature.');
    ids.add(feature.id);
    names.add(feature.name.trim().toLowerCase());
    return {
      id: feature.id,
      name: feature.name.trim(),
      radius: feature.radius,
      edges: [...feature.edges],
      ...(feature.suppressed ? { suppressed: true } : {}),
    };
  });
  if (doc.references !== undefined && (!Array.isArray(doc.references) || doc.references.length > 100))
    throw new Error('Import at most 100 references.');
  const referencePlanes = new Set([...BASE_PLANES, ...doc.planes].map((p) => p.id));
  const previousReferences = new Map(validatedPrevious?.references?.map((asset) => [asset.id, asset]));
  const references = (doc.references ?? []).map((asset) => {
    const result = validateReference(asset, referencePlanes, previousReferences.get(asset?.id));
    if (
      ids.has(result.id) ||
      result.id === 'origin' ||
      names.has(result.name.toLowerCase()) ||
      result.name.toLowerCase() === 'origin'
    )
      throw new Error('Duplicate reference name or ID.');
    ids.add(result.id);
    names.add(result.name.toLowerCase());
    return result;
  });
  const groups = doc.groups === undefined ? [] : doc.groups;
  if (!Array.isArray(groups)) throw new Error('Invalid feature groups.');
  const featureIds = new Set(
    [...BASE_PLANES, ...doc.planes, ...validatedSets, ...validatedCurves].map((p) => p.id),
  );
  const grouped = new Set();
  const validatedGroups = groups.map((group) => {
    if (
      !group ||
      typeof group.id !== 'string' ||
      !group.id ||
      group.id.length > 100 ||
      ids.has(group.id) ||
      ['origin', '__preview__', '__sweep__'].includes(group.id) ||
      group.id.startsWith('__body__:') ||
      typeof group.name !== 'string' ||
      !group.name.trim() ||
      group.name.length > 60 ||
      names.has(group.name.trim().toLowerCase()) ||
      typeof group.visible !== 'boolean' ||
      !Array.isArray(group.members) ||
      !group.members.length
    )
      throw new Error('Invalid or duplicate feature group.');
    ids.add(group.id);
    names.add(group.name.trim().toLowerCase());
    for (const id of group.members) {
      if (!featureIds.has(id) || grouped.has(id)) throw new Error('Invalid or duplicate group member.');
      grouped.add(id);
    }
    return { id: group.id, name: group.name.trim(), visible: group.visible, members: [...group.members] };
  });
  return {
    version: 1,
    name: doc.name.trim(),
    planes: doc.planes.map((p) => ({
      id: p.id,
      name: p.name.trim(),
      parentId: p.parentId,
      offset: p.offset,
      visible: p.visible,
      ...(p.suppressed ? { suppressed: true } : {}),
    })),
    baseVisibility: Object.fromEntries(BASE_PLANES.map((p) => [p.id, doc.baseVisibility[p.id]])),
    baseNames,
    pointSets: validatedSets,
    curves: validatedCurves,
    ...(fillets.length ? { fillets } : {}),
    ...(references.length ? { references } : {}),
    ...(validatedGroups.length ? { groups: validatedGroups } : {}),
    ...(doc.autoSweep ? { autoSweep: true } : {}),
    ...(doc.removeCaps ? { removeCaps: true } : {}),
    ...(doc.boundingBox ? { boundingBox: { planeIds: [...doc.boundingBox.planeIds] } } : {}),
  };
}

// File size and embedded-data validation must agree, including on document reload.
export const MAX_REFERENCE_BYTES = 1024 * 1024 * 1024;
const MAX_REFERENCE_COORDINATES = Math.floor((MAX_REFERENCE_BYTES - 84) / 50) * 9;
const MAX_REFERENCE_DATA_URL_LENGTH = 4 * Math.ceil(MAX_REFERENCE_BYTES / 3) + 64;
export function validReferenceTransform(t) {
  return (
    !!t &&
    Array.isArray(t.axes) &&
    t.axes.length === 3 &&
    new Set(t.axes).size === 3 &&
    t.axes.every((v) => Number.isInteger(v) && v >= 0 && v <= 2) &&
    [t.rotation, t.translation].every(
      (values) =>
        Array.isArray(values) &&
        values.length === 3 &&
        values.every((v) => typeof v === 'number' && Number.isFinite(v) && Math.abs(v) <= 1000000),
    )
  );
}
// Internal edits may reuse a previously validated, immutable payload. Imports
// never pass this argument, so new/external data always receives a full scan.
export function validateReference(asset, planeIds, validatedSource) {
  if (
    !asset ||
    typeof asset.id !== 'string' ||
    !asset.id ||
    asset.id.length > 100 ||
    asset.id.startsWith('__') ||
    typeof asset.name !== 'string' ||
    !asset.name.trim() ||
    asset.name.length > 60 ||
    typeof asset.visible !== 'boolean' ||
    !Number.isFinite(asset.opacity) ||
    asset.opacity < 0 ||
    asset.opacity > 1
  )
    throw new Error('Invalid reference.');
  const common = { id: asset.id, name: asset.name.trim(), visible: asset.visible, opacity: asset.opacity };
  if (
    asset.kind === 'stl' &&
    (Array.isArray(asset.positions) ||
      asset.positions instanceof Float32Array ||
      asset.positions instanceof Float64Array) &&
    asset.positions.length >= 9 &&
    asset.positions.length <= MAX_REFERENCE_COORDINATES &&
    asset.positions.length % 9 === 0 &&
    ((validatedSource?.kind === 'stl' && validatedSource.positions === asset.positions) ||
      asset.positions.every((v) => Number.isFinite(v) && Math.abs(v) <= 1000000))
  ) {
    if (asset.transform !== undefined && !validReferenceTransform(asset.transform))
      throw new Error(
        'Invalid reference transform. Enter finite rotations and translations within ±1,000,000.',
      );
    return {
      ...common,
      kind: 'stl',
      positions: asset.positions,
      ...(asset.transform
        ? {
            transform: {
              axes: [...asset.transform.axes],
              rotation: [...asset.transform.rotation],
              translation: [...asset.transform.translation],
            },
          }
        : {}),
    };
  }
  if (
    asset.kind === 'image' &&
    typeof asset.dataUrl === 'string' &&
    asset.dataUrl.length <= MAX_REFERENCE_DATA_URL_LENGTH &&
    ((validatedSource?.kind === 'image' && validatedSource.dataUrl === asset.dataUrl) ||
      /^data:image\/(png|jpeg|webp|gif|bmp);base64,[A-Za-z0-9+/]+=*$/.test(asset.dataUrl)) &&
    planeIds.has(asset.planeId) &&
    [asset.width, asset.height].every((v) => Number.isFinite(v) && v > 0 && v <= 1000000) &&
    [asset.centerU, asset.centerV].every((v) => Number.isFinite(v) && Math.abs(v) <= 1000000)
  )
    return {
      ...common,
      kind: 'image',
      dataUrl: asset.dataUrl,
      planeId: asset.planeId,
      width: asset.width,
      height: asset.height,
      centerU: asset.centerU,
      centerV: asset.centerV,
    };
  throw new Error('Invalid reference geometry, image, or attachment plane.');
}

export function validateSourceNurbs(source) {
  const vector = (p) =>
    Array.isArray(p) && p.length === 3 && p.every((v) => Number.isFinite(v) && Math.abs(v) <= 1000000);
  if (
    !source ||
    !Number.isInteger(source.degree) ||
    source.degree < 1 ||
    source.degree > 16 ||
    !Array.isArray(source.controls) ||
    source.controls.length <= source.degree ||
    source.controls.length > 10000 ||
    !source.controls.every(vector) ||
    !Array.isArray(source.weights) ||
    source.weights.length !== source.controls.length ||
    source.weights.some((w) => !Number.isFinite(w) || w <= 0) ||
    !Array.isArray(source.knots) ||
    source.knots.length < 2 ||
    source.knots.length > 10000 ||
    source.knots.some((k, i) => !Number.isFinite(k) || (i > 0 && k <= source.knots[i - 1])) ||
    !Array.isArray(source.multiplicities) ||
    source.multiplicities.length !== source.knots.length ||
    source.multiplicities.some((m) => !Number.isInteger(m) || m < 1 || m > source.degree + 1) ||
    source.multiplicities.reduce((a, b) => a + b, 0) !== source.controls.length + source.degree + 1 ||
    !Array.isArray(source.samples) ||
    source.samples.length < 2 ||
    source.samples.length > 10000 ||
    source.samples.some(
      (s) =>
        !s ||
        typeof s.nodeId !== 'string' ||
        s.nodeId.length > 100 ||
        !Number.isFinite(s.parameter) ||
        s.parameter < source.knots[0] ||
        s.parameter > source.knots.at(-1) ||
        !vector(s.position),
    )
  )
    throw new Error('Invalid imported NURBS guide.');
  return structuredClone(source);
}
