import type { SweepMesh, SweepPath } from './sweep.ts';

const AROUND = 20;

// A display mesh straight from the centerlines and diameters: one capped tube
// per swept path, overlapping at junctions. It takes milliseconds, so the
// viewport can show the vessels while the exact CAD body is still being built.
export function previewBody(paths: SweepPath[], skipped: number): SweepMesh {
  const usable = paths.filter((path) => path.radii.length >= 2);
  const vertexCount = usable.reduce((sum, path) => sum + path.radii.length * AROUND + 2, 0);
  const triangleCount = usable.reduce(
    (sum, path) => sum + (path.radii.length - 1) * AROUND * 2 + AROUND * 2,
    0,
  );
  const positions = new Float32Array(vertexCount * 3);
  const normals = new Float32Array(vertexCount * 3);
  const indices = new Uint32Array(triangleCount * 3);
  let vertex = 0,
    index = 0;
  const put = (p: number[], n: number[]) => {
    positions.set(p, vertex * 3);
    normals.set(n, vertex * 3);
    return vertex++;
  };
  for (const path of usable) {
    const count = path.radii.length;
    const point = (i: number) => path.positions.slice(i * 3, i * 3 + 3);
    let tangent = [0, 0, 1],
      u: number[] | undefined;
    const first = vertex;
    for (let i = 0; i < count; i++) {
      const a = point(Math.max(0, i - 1)),
        b = point(Math.min(count - 1, i + 1));
      const d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
      const length = Math.hypot(...d);
      // Coincident samples keep the previous direction.
      if (length > 1e-12) tangent = d.map((value) => value / length);
      if (!u) {
        const axis = Math.abs(tangent[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0];
        u = axis;
      }
      // Carry the frame along without twisting it around the centerline.
      const along = u[0] * tangent[0] + u[1] * tangent[1] + u[2] * tangent[2];
      u = u.map((value, c) => value - along * tangent[c]);
      const size = Math.hypot(...u) || 1;
      u = u.map((value) => value / size);
      const v = [
        tangent[1] * u[2] - tangent[2] * u[1],
        tangent[2] * u[0] - tangent[0] * u[2],
        tangent[0] * u[1] - tangent[1] * u[0],
      ];
      const p = point(i),
        radius = path.radii[i];
      for (let k = 0; k < AROUND; k++) {
        const angle = (2 * Math.PI * k) / AROUND,
          c = Math.cos(angle),
          s = Math.sin(angle);
        const normal = [c * u[0] + s * v[0], c * u[1] + s * v[1], c * u[2] + s * v[2]];
        put(
          normal.map((value, axis) => p[axis] + radius * value),
          normal,
        );
      }
      if (i === 0)
        put(
          p,
          tangent.map((value) => -value),
        );
      if (i === count - 1) put(p, tangent);
    }
    // The start center follows the first ring and the end center the last.
    const ring = (i: number) => first + i * AROUND + (i > 0 ? 1 : 0);
    for (let i = 0; i + 1 < count; i++)
      for (let k = 0; k < AROUND; k++) {
        const next = (k + 1) % AROUND;
        const a = ring(i) + k,
          b = ring(i) + next,
          c = ring(i + 1) + k,
          d = ring(i + 1) + next;
        indices.set([a, b, c, b, d, c], index);
        index += 6;
      }
    const startCenter = first + AROUND,
      endCenter = ring(count - 1) + AROUND;
    for (let k = 0; k < AROUND; k++) {
      const next = (k + 1) % AROUND;
      indices.set([startCenter, ring(0) + next, ring(0) + k], index);
      indices.set([endCenter, ring(count - 1) + k, ring(count - 1) + next], index + 3);
      index += 6;
    }
  }
  return {
    positions,
    normals,
    indices,
    renderPositions: positions,
    renderNormals: normals,
    renderIndices: indices,
    surfaceIds: new Uint32Array(triangleCount),
    endCapTriangles: new Uint8Array(triangleCount),
    creases: new Float32Array(),
    origin: [0, 0, 0],
    cellSize: 0,
    bodies: usable.length ? 1 : 0,
    bodyRanges: usable.length ? [{ start: 0, count: indices.length, creaseStart: 0, creaseCount: 0 }] : [],
    skipped,
    preview: true,
  };
}
