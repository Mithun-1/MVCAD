// Small networks for the backend tests.
import { newDocument, validateDocument } from '../../lib/model.mjs';

// A trunk along x that steps from 12 to 10 where a 7 wide branch leaves towards +z, in a 60 x 40 x 60 box.
export function bifurcation({ rounding = 6, spacing = 3, spare = 0, box = [60, 40, 60] } = {}) {
  const doc = newDocument(),
    points = [],
    curves = [];
  const point = (x, y, z, name) =>
    points.push({ id: `p${points.length}`, name: name ?? `P${points.length}`, x, y, z }) && points.length - 1;
  const curve = (name, list, diameters, joint) =>
    curves.push({
      id: name,
      name,
      visible: true,
      nodes: list.map((p, i) => ({
        id: `n${i}`,
        point: { setId: 'line', pointId: `p${p}` },
        connection: 'spline',
        ...(i ? { diameter: diameters(i), vessel: 'A2' } : {}),
        ...(p === joint ? { roundingDiameter: rounding } : {}),
      })),
    });
  const trunk = [];
  for (let x = 0; x <= 60; x += spacing)
    trunk.push(point(x, 20, 30, x === 0 ? 'Opening 3' : x === 60 ? 'Opening 1' : undefined));
  const middle = trunk[30 / spacing],
    branch = [middle];
  for (let z = 30 + spacing; z <= 60; z += spacing)
    branch.push(point(30, 20, z, z === 60 ? 'Opening 2' : undefined));
  curve('Trunk', trunk, (i) => (i * spacing <= 30 ? 12 : 10), middle);
  curve('Branch', branch, () => 7, middle);
  for (let i = 0; i < spare; i++) point(Math.round(1e4 * (1.5 + Math.sin(i))) / 1e3, i / 1000, 5);
  doc.name = 'Bifurcation';
  doc.pointSets = [{ id: 'line', name: 'Line', visible: true, sourceFiles: [], points }];
  doc.curves = curves;
  doc.planes = ['right', 'top', 'front'].map((parentId, k) => ({
    id: `box${k}`,
    name: `Box ${'XYZ'[k]}`,
    parentId,
    offset: box[k],
    visible: true,
  }));
  doc.boundingBox = { planeIds: ['box0', 'box1', 'box2'] };
  return validateDocument(doc);
}
