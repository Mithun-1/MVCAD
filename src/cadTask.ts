import * as cad from 'replicad';
import type {
  BRepBuilderAPI_MakeShape,
  Geom_BSplineCurve,
  OpenCascadeInstance,
  TopoDS_Shape,
} from 'replicad-opencascadejs';
import { faceMeasurement } from './cadMeasure.ts';
import { isTaperStep, parseEdgeKey, radiusAt, type CadTask, type PieceSpec } from './cadPlan.ts';
import type { RadiusPiece } from './sweep.ts';

// One independent piece of CAD work: sweep the pieces of a task, unite them,
// apply the fillets whose edges are here, and triangulate the result.
// Everything returned is plain data, so a task can run in any worker.
export type TaskFace = {
  // An open-end cap, which Remove takes away.
  cap: boolean;
  // Path that swept the face, or -1 for a fillet.
  owner: number;
  area: number;
  surface: string;
  diameter?: number;
  sweepDiameter?: boolean;
};
export type TaskResult = {
  key: string;
  // The faces of the result that belong to the body, as a compound. The flat
  // discs at cut rings are left out; neighbouring tasks are stitched there.
  brep: string;
  faces: TaskFace[];
  positions: Float32Array;
  normals: Float32Array;
  indices: Uint32Array;
  // First index and index count of every face in `indices`.
  faceRanges: Uint32Array;
  edges: { key: string; positions: Float32Array; face: number }[];
  // Fillet edge keys found and rounded here.
  filleted: string[];
  warnings: string[];
  // Seconds spent in each stage, for benchmarks.
  timings: Record<'sweep' | 'union' | 'fillet' | 'measure' | 'mesh' | 'edges', number>;
};

// The plan assumed a cut ring would stay clear of every other vessel and it
// did not. The caller rebuilds the body as one union instead.
export class CadPlanError extends Error {
  planFailure = true;
}

const SWEEP_TOLERANCE = 1e-4;
// A turn of the centerline below this angle (radians) is swept as it is.
const SMOOTH_TURN = 1e-3;
// How far, in stairs, a taper's law may pass from the middle line of its
// staircase. The staircase's own corners are half a stair from it; a little
// more lets the law follow it with fewer points.
const STAIR_SLACK = 0.75;
type Disposable = { delete(): void };
type Tag = { face: cad.Face; cap: boolean; cut: boolean; owner: number; piece: number; diameter?: number };

const isFlat = (piece: RadiusPiece) => piece.d0 === 0 && piece.d1 === 0 && piece.v0 === piece.v1;
const isLinear = (piece: RadiusPiece) =>
  piece.d0 === piece.d1 && Math.abs(piece.v1 - piece.v0 - piece.d0 * (piece.s1 - piece.s0)) < 1e-12;

// Points that pin an interpolating spline onto the radius law. They are dense
// where a constant run meets a transition, which is where a spline through
// evenly spaced points would overshoot. Along a staircase taper they are as
// few as keep the spline within half a stair of the law: a spline through
// every stair is wavy, and the kernel cannot roll a fillet over its surface.
export function lawPoints(law: RadiusPiece[]): [number, number][] {
  // Position, radius, and how far the spline may pass from the point.
  const points: [number, number, number][] = [[law[0].s0, law[0].v0, 0]];
  const total = law[law.length - 1].s1 - law[0].s0;
  const push = (s: number, value: number, slack: number) => {
    const last = points[points.length - 1];
    if (s - last[0] > 1e-9 * Math.max(1, total)) points.push([s, value, slack]);
    else {
      last[1] = value;
      last[2] = Math.min(last[2], slack);
    }
  };
  // A small step blends into its neighbours, except at an end of the law where
  // it arrives with a slope: the spline is given that slope and has to follow it.
  const stairs = law.map(
    (piece, k) =>
      isTaperStep(piece, law[k - 1], law[k + 1]) &&
      !(k === 0 && piece.d0 !== 0) &&
      !(k + 1 === law.length && piece.d1 !== 0),
  );
  const minor = (piece: RadiusPiece | undefined) => !!piece && stairs[law.indexOf(piece)];
  const stair = (piece: RadiusPiece | undefined) =>
    minor(piece) ? Math.abs(piece!.v1 - piece!.v0) * STAIR_SLACK : 0;
  law.forEach((piece, i) => {
    const h = piece.s1 - piece.s0;
    const last = i + 1 === law.length;
    const before = law[i - 1],
      after = law[i + 1];
    // A stair, and the tread on either side of one, is part of a staircase.
    const slack = Math.max(stair(piece), stair(before), stair(after));
    let inner: number[] = [];
    if (isFlat(piece)) {
      const fractions = new Set<number>([0.5]);
      for (const [neighbour, from] of [
        [before, 0],
        [after, 1],
      ] as const) {
        if (!neighbour || isFlat(neighbour) || minor(neighbour)) continue;
        for (const f of [0.02, 0.08, 0.3, 1]) {
          const d = f * (neighbour.s1 - neighbour.s0);
          if (d < h / 2) fractions.add(from ? 1 - d / h : d / h);
        }
      }
      inner = [...fractions].sort((a, b) => a - b);
      for (const f of inner) push(piece.s0 + f * h, piece.v0, slack);
      // The run's end is pinned only where a real transition starts there.
      if (last || !minor(after)) push(piece.s1, piece.v1, slack);
      return;
    }
    if (minor(piece) || (minor(before) && minor(after) && isLinear(piece))) {
      // A stair, or a straight sloping tread between two, is carried by its
      // middle, which the smooth line through the staircase passes.
      push(piece.s0 + h / 2, radiusAt([piece], piece.s0 + h / 2).value, slack);
      if (last) push(piece.s1, piece.v1, 0);
      return;
    }
    if (!isLinear(piece)) inner = [0.02, 0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 0.92, 0.98];
    for (const f of inner) push(piece.s0 + f * h, radiusAt([piece], piece.s0 + f * h).value, slack);
    push(piece.s1, piece.v1, slack);
  });
  // Both ends meet a neighbouring piece or a cap at their exact radius.
  points[points.length - 1][2] = 0;
  const kept = points.map((point) => point[2] === 0);
  if (kept.every(Boolean)) return points.map(([s, value]) => [s, value]);
  for (;;) {
    const chosen = points.filter((_, k) => kept[k]);
    const spline = clampedSpline(chosen, law[0].d0, law[law.length - 1].d1);
    // The point furthest outside its slack in each gap between chosen points.
    let gap = -1,
      worst = 1,
      at = -1,
      added = false;
    const settle = () => {
      if (at >= 0) kept[at] = added = true;
      worst = 1;
      at = -1;
    };
    points.forEach(([s, value, slack], k) => {
      if (kept[k]) {
        settle();
        gap++;
        return;
      }
      const miss = Math.abs(spline(gap, s) - value) / slack;
      if (miss > worst) {
        worst = miss;
        at = k;
      }
    });
    settle();
    if (!added) return chosen.map(([s, value]) => [s, value]);
  }
}

// The cubic spline with continuous curvature through the points that leaves
// and arrives with the given slopes: the curve the kernel's interpolated law
// draws. Returns its value in the span after point `span`.
function clampedSpline(points: number[][], from: number, to: number) {
  const n = points.length - 1;
  const h = Array.from({ length: n }, (_, i) => points[i + 1][0] - points[i][0]);
  const rise = h.map((width, i) => (points[i + 1][1] - points[i][1]) / width);
  const diagonal = points.map((_, i) => 2 * ((h[i - 1] ?? 0) + (h[i] ?? 0)));
  const right = points.map((_, i) => 6 * ((i < n ? rise[i] : to) - (i ? rise[i - 1] : from)));
  // Second derivatives at the points, from the tridiagonal system.
  const upper: number[] = [],
    bend: number[] = [];
  for (let i = 0; i <= n; i++) {
    const lower = i ? h[i - 1] : 0;
    const pivot = diagonal[i] - (i ? lower * upper[i - 1] : 0);
    upper[i] = i < n ? h[i] / pivot : 0;
    bend[i] = (right[i] - (i ? lower * bend[i - 1] : 0)) / pivot;
  }
  for (let i = n - 1; i >= 0; i--) bend[i] -= upper[i] * bend[i + 1];
  return (span: number, s: number) => {
    const i = Math.min(n - 1, Math.max(0, span));
    const a = points[i + 1][0] - s,
      b = s - points[i][0];
    return (
      (bend[i] * a ** 3 + bend[i + 1] * b ** 3) / (6 * h[i]) +
      (points[i][1] / h[i] - (bend[i] * h[i]) / 6) * a +
      (points[i + 1][1] / h[i] - (bend[i + 1] * h[i]) / 6) * b
    );
  };
}

// Exact volume of a tube with circular sections normal to its centerline.
function lawVolume(law: RadiusPiece[]): number {
  let volume = 0;
  for (const piece of law) {
    const steps = isFlat(piece) ? 1 : 8,
      h = (piece.s1 - piece.s0) / steps;
    for (let i = 0; i < steps; i++) {
      const a = radiusAt([piece], piece.s0 + i * h).value,
        m = radiusAt([piece], piece.s0 + (i + 0.5) * h).value,
        b = radiusAt([piece], piece.s0 + (i + 1) * h).value;
      volume += (Math.PI * h * (a * a + 4 * m * m + b * b)) / 6;
    }
  }
  return volume;
}

export function runCadTask(oc: OpenCascadeInstance, task: CadTask): TaskResult {
  cad.setOC(oc);
  const garbage = new Set<Disposable>();
  const own = <T extends Disposable>(object: T): T => {
    garbage.add(object);
    return object;
  };
  const release = (object: Disposable) => {
    if (garbage.delete(object)) object.delete();
  };
  const facesOf = (shape: cad.AnyShape) => shape.faces.map(own);
  const edgesOf = (shape: cad.AnyShape) => shape.edges.map(own);
  const names = [...new Set(task.pieces.map((piece) => piece.name))];
  const label =
    names.length > 3 ? `${names.slice(0, 3).join(', ')} and ${names.length - 3} more` : names.join(', ');
  const valid = (shape: cad.AnyShape, stage: string) => {
    const checker = own(new oc.BRepCheck_Analyzer(shape.wrapped));
    const isValid = checker.IsValid();
    release(checker);
    if (!isValid)
      throw new Error(
        `${stage} produced an invalid B-Rep. Check the centerline, diameters, and junction rounding.`,
      );
  };
  const historyTags = (builder: BRepBuilderAPI_MakeShape, tags: Tag[]) =>
    tags.flatMap((tag) => {
      const modifications = own(new oc.NCollection_List_TopoDS_Shape(builder.Modified(tag.face.wrapped)));
      const result: Tag[] = [];
      while (!modifications.IsEmpty()) {
        const face = own(cad.cast(modifications.First()));
        if (face instanceof cad.Face) result.push({ ...tag, face });
        modifications.RemoveFirst();
      }
      release(modifications);
      if (!result.length && !builder.IsDeleted(tag.face.wrapped)) result.push(tag);
      return result;
    });

  const sweep = (piece: PieceSpec, index: number): { shape: cad.Shape3D; tags: Tag[] } => {
    let edges: cad.Edge[] = [];
    // Rebuilds the part of an edge between two fractions of its parameter range.
    const trims: ((from: number, to: number) => cad.Edge)[] = [];
    const curves = new Map<object, { geometry: Geom_BSplineCurve; reversed: boolean }>();
    for (const element of piece.spine) {
      if (element.type === 'line') {
        edges.push(own(cad.makeLine(element.a, element.b)));
        const at = (t: number) =>
          element.a.map((v, c) => v + (element.b[c] - v) * t) as [number, number, number];
        trims.push((from, to) => own(cad.makeLine(at(from), at(to))));
      } else if (element.type === 'bezier') {
        const whole = own(cad.makeBezierCurve(element.points));
        const part = (a: number, b: number) => {
          const adaptor = own(new oc.BRepAdaptor_Curve(whole.wrapped));
          const bezier = own(adaptor.Bezier());
          const builder = own(new oc.BRepBuilderAPI_MakeEdge(bezier, a, b));
          if (!builder.IsDone()) throw new Error(`Could not reconstruct the guide of ${piece.name}.`);
          return own(new cad.Edge(builder.Edge()));
        };
        edges.push(element.a <= 1e-12 && element.b >= 1 - 1e-12 ? whole : part(element.a, element.b));
        trims.push((from, to) =>
          part(element.a + (element.b - element.a) * from, element.a + (element.b - element.a) * to),
        );
      } else {
        let entry = curves.get(element.nurbs);
        if (!entry) {
          const source = element.nurbs;
          const poles = own(new oc.NCollection_Array1_gp_Pnt(1, source.controls.length));
          const weights = own(new oc.NCollection_Array1_double(1, source.weights.length));
          const knots = own(new oc.NCollection_Array1_double(1, source.knots.length));
          const mults = own(new oc.NCollection_Array1_int(1, source.multiplicities.length));
          source.controls.forEach((p, i) => poles.SetValue(i + 1, own(new oc.gp_Pnt(...p))));
          source.weights.forEach((v, i) => weights.SetValue(i + 1, v));
          source.knots.forEach((v, i) => knots.SetValue(i + 1, v));
          source.multiplicities.forEach((v, i) => mults.SetValue(i + 1, v));
          const geometry = own(
            new oc.Geom_BSplineCurve(poles, weights, knots, mults, source.degree, false, true),
          );
          const reversed = element.a > element.b;
          if (reversed) geometry.Reverse();
          entry = { geometry, reversed };
          curves.set(element.nurbs, entry);
        }
        const { geometry, reversed } = entry;
        // Reverse() maps parameter u to first + last - u.
        const span = element.nurbs.knots[0] + element.nurbs.knots[element.nurbs.knots.length - 1];
        const a = reversed ? span - element.a : element.a,
          b = reversed ? span - element.b : element.b;
        const part = (from: number, to: number) => {
          const builder = own(new oc.BRepBuilderAPI_MakeEdge(geometry, from, to));
          if (!builder.IsDone())
            throw new Error(`Could not reconstruct the imported guide of ${piece.name}.`);
          return own(new cad.Edge(builder.Edge()));
        };
        edges.push(part(a, b));
        trims.push((from, to) => part(a + (b - a) * from, a + (b - a) * to));
      }
    }
    if (!edges.length) throw new Error(`${piece.name} has no centerline to sweep.`);
    // Where the next vessel of a trunk turns away from this one, round the
    // turn. The kernel cannot mitre a pipe reliably at a small angle, and a
    // vessel has no corner there anyway.
    if (piece.joints.length) {
      const kept = edges.map(() => [0, 1]);
      const blends = new Map<number, cad.Edge>();
      const along = edges.map((edge) => edge.length);
      const scale = piece.length / along.reduce((sum, value) => sum + value, 0);
      const point = (edge: cad.Edge, t: number) => own(edge.pointAt(t)).toTuple();
      const distance = (a: number[], b: number[]) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
      const tangent = (edge: cad.Edge, t: number) => {
        const v = own(edge.tangentAt(t)).toTuple();
        const length = Math.hypot(...v) || 1;
        return v.map((value) => value / length);
      };
      for (const joint of piece.joints) {
        const before = edges[joint - 1],
          after = edges[joint];
        const incoming = tangent(before, 1),
          outgoing = tangent(after, 0);
        const turn = Math.acos(
          Math.min(
            1,
            Math.max(-1, incoming[0] * outgoing[0] + incoming[1] * outgoing[1] + incoming[2] * outgoing[2]),
          ),
        );
        if (turn < SMOOTH_TURN) continue;
        const corner = point(after, 0);
        const radius = radiusAt(
          piece.law,
          along.slice(0, joint).reduce((sum, value) => sum + value, 0) * scale,
        ).value;
        // The rounding takes one radius of each vessel, or less of a short one.
        const reach = Math.min(
          radius,
          0.4 * distance(point(before, 0), corner),
          0.4 * distance(point(after, 1), corner),
        );
        // Fraction of an edge at which it is `reach` away from the corner.
        const fraction = (edge: cad.Edge, fromEnd: boolean) => {
          let near = fromEnd ? 1 : 0,
            far = fromEnd ? 0 : 1;
          for (let i = 0; i < 40; i++) {
            const middle = (near + far) / 2;
            if (distance(point(edge, middle), corner) < reach) near = middle;
            else far = middle;
          }
          return (near + far) / 2;
        };
        const leave = fraction(before, true),
          enter = fraction(after, false);
        const start = point(before, leave),
          end = point(after, enter);
        const startTangent = tangent(before, leave),
          endTangent = tangent(after, enter);
        const handle = distance(start, end) / 3;
        blends.set(
          joint,
          own(
            cad.makeBezierCurve([
              start,
              start.map((v, c) => v + startTangent[c] * handle) as [number, number, number],
              end.map((v, c) => v - endTangent[c] * handle) as [number, number, number],
              end,
            ]),
          ),
        );
        kept[joint - 1][1] = leave;
        kept[joint][0] = enter;
      }
      if (blends.size)
        edges = edges.flatMap((edge, i) => {
          const trimmed = kept[i][0] === 0 && kept[i][1] === 1 ? edge : trims[i](kept[i][0], kept[i][1]);
          const blend = blends.get(i);
          return blend ? [blend, trimmed] : [trimmed];
        });
    }
    const spine = own(cad.assembleWire(edges));
    const tangent = own(edges[0].tangentAt(0));
    const start = own(edges[0].pointAt(0));
    const end = own(edges[edges.length - 1].pointAt(1));
    const radius = piece.law[0].v0;
    // The seam of the tube starts where the circle does. Out of the plane of
    // the network it meets no branch, so a junction curve stays in few edges.
    const circle = (() => {
      const along = tangent.toTuple();
      const size = Math.hypot(...along) || 1;
      const t = along.map((v) => v / size);
      const lift = task.up ? task.up[0] * t[0] + task.up[1] * t[1] + task.up[2] * t[2] : 1;
      const seam = task.up?.map((v, c) => v - lift * t[c]);
      if (!seam || Math.hypot(...seam) < 0.2) return own(cad.makeCircle(radius, start, tangent));
      const axis = own(
        new oc.gp_Ax2(
          own(new oc.gp_Pnt(...start.toTuple())),
          own(new oc.gp_Dir(t[0], t[1], t[2])),
          own(new oc.gp_Dir(seam[0], seam[1], seam[2])),
        ),
      );
      const builder = own(new oc.BRepBuilderAPI_MakeEdge(own(new oc.gp_Circ(axis, radius))));
      return own(new cad.Edge(builder.Edge()));
    })();
    const profile = own(cad.assembleWire([circle]));
    const length = spine.length;
    const constant = piece.law.every((p) => isFlat(p) && Math.abs(p.v0 - radius) < 1e-12);
    const attempt = (segments?: number) => {
      const pipe = own(new oc.BRepOffsetAPI_MakePipeShell(spine.wrapped));
      // Circular sections do not require a Frenet frame's axial rotation.
      // Discrete transport avoids excessive surface knots near inflections.
      // In a flat network the frame is fixed to its normal, which gives the
      // smoothest surface and the same seam on every piece.
      if (task.up) pipe.SetMode(own(new oc.gp_Dir(task.up[0], task.up[1], task.up[2])));
      else pipe.SetDiscreteMode();
      pipe.SetTolerance(SWEEP_TOLERANCE, SWEEP_TOLERANCE, 1e-3);
      if (segments) pipe.SetMaxSegments(segments);
      pipe.SetTransitionMode(oc.BRepBuilderAPI_TransitionMode.BRepBuilderAPI_RightCorner);
      if (constant) pipe.Add(profile.wrapped, false, false);
      else {
        // The law is a scale of the start section along the true spine length.
        const k = length / piece.length;
        if (piece.law.length === 1) {
          const [only] = piece.law;
          const law = own(new oc.Law_S());
          law.Set(0, 1, only.d0 / radius / k, length, only.v1 / radius, only.d1 / radius / k);
          pipe.SetLaw(profile.wrapped, law, false, false);
        } else {
          const points = lawPoints(piece.law);
          const samples = own(new oc.NCollection_Array1_gp_Pnt2d(1, points.length));
          points.forEach(([s, value], i) => {
            const at = i + 1 === points.length ? length : s * k;
            samples.SetValue(i + 1, own(new oc.gp_Pnt2d(at, value / radius)));
          });
          const first = piece.law[0],
            last = piece.law[piece.law.length - 1];
          const law = own(new oc.Law_Interpol());
          law.Set(samples, first.d0 / radius / k, last.d1 / radius / k, false);
          pipe.SetLaw(profile.wrapped, law, false, false);
        }
      }
      pipe.Build();
      if (!pipe.IsDone() || !pipe.MakeSolid()) return undefined;
      return { shape: own(cad.cast(pipe.Shape()).asShape3D()), error: pipe.ErrorOnSurface() };
    };
    const failure = () =>
      new Error(
        `Could not sweep ${piece.name}. Check for tight bends, a diameter larger than the bend radius, or an abrupt diameter change.`,
      );
    const expected = lawVolume(piece.law) * (length / piece.length);
    // Volume of the swept wall from its own cross-sections: each ring of the
    // surface gives a center and a radius, and neighbouring rings a frustum.
    // The kernel's Gauss integration is off by several percent on a surface
    // with many knots, so it cannot tell a good sweep from a folded one.
    const sectionVolume = (shape: cad.Shape3D) => {
      const AROUND = 8;
      let volume = 0;
      for (const face of facesOf(shape)) {
        if (face.geomType === 'PLANE') continue;
        const surface = own(new oc.BRepAdaptor_Surface(face.wrapped, true));
        const u0 = surface.FirstUParameter(),
          u1 = surface.LastUParameter(),
          v0 = surface.FirstVParameter(),
          v1 = surface.LastVParameter();
        const ring = (v: number) => {
          const points: number[][] = [];
          for (let k = 0; k < AROUND; k++) {
            const point = surface.Value(u0 + ((u1 - u0) * k) / AROUND, v);
            points.push([point.X(), point.Y(), point.Z()]);
            point.delete();
          }
          const center = [0, 1, 2].map((c) => points.reduce((sum, q) => sum + q[c], 0) / AROUND);
          const radius =
            points.reduce(
              (sum, q) => sum + Math.hypot(q[0] - center[0], q[1] - center[1], q[2] - center[2]),
              0,
            ) / AROUND;
          return { center, radius };
        };
        const measure = (steps: number) => {
          let total = 0,
            run = 0,
            thinnest = Infinity,
            previous = ring(v0);
          for (let i = 1; i <= steps; i++) {
            const next = ring(v0 + ((v1 - v0) * i) / steps);
            const h = Math.hypot(...next.center.map((value, c) => value - previous.center[c]));
            total +=
              (Math.PI * h * (previous.radius ** 2 + previous.radius * next.radius + next.radius ** 2)) / 3;
            run += h;
            thinnest = Math.min(thinnest, previous.radius, next.radius);
            previous = next;
          }
          return { total, run, thinnest };
        };
        const coarse = measure(16);
        const steps = Math.min(256, Math.ceil(coarse.run / (0.25 * Math.max(coarse.thinnest, 1e-9))));
        volume += steps > 16 ? measure(steps).total : coarse.total;
        release(surface);
      }
      return volume;
    };
    const accepted = (candidate: ReturnType<typeof attempt>) => {
      if (!candidate || !(candidate.error <= SWEEP_TOLERANCE * 20)) return false;
      const checker = own(new oc.BRepCheck_Analyzer(candidate.shape.wrapped));
      const ok = checker.IsValid();
      release(checker);
      if (!ok) return false;
      // A sweep the kernel calls valid can still be folded or collapsed.
      // Its volume then no longer matches the centerline and diameters.
      return Math.abs(sectionVolume(candidate.shape) / expected - 1) < 0.02;
    };
    let built = attempt();
    // More surface segments follow a rapidly changing radius more closely.
    if (!accepted(built) && !constant) built = attempt(400);
    if (!built || !accepted(built)) throw failure();
    const shape = built.shape;
    const startPoint = start.toTuple(),
      endPoint = end.toTuple();
    const diameter = constant ? radius * 2 : undefined;
    const tags: Tag[] = facesOf(shape).map((face) => {
      const tag: Tag = { face, cap: false, cut: false, owner: piece.path, piece: index, diameter };
      if (face.geomType !== 'PLANE') return tag;
      const center = own(face.center).toTuple();
      const distance = (p: number[]) => Math.hypot(...p.map((v, c) => v - center[c]));
      const kind = piece.ends[distance(startPoint) <= distance(endPoint) ? 0 : 1];
      return { ...tag, cap: kind === 'open', cut: kind === 'cut', diameter: undefined };
    });
    return { shape, tags };
  };

  const timings = { sweep: 0, union: 0, fillet: 0, measure: 0, mesh: 0, edges: 0 };
  let clock = performance.now();
  const lap = (stage: keyof typeof timings) => {
    const now = performance.now();
    timings[stage] += (now - clock) / 1000;
    clock = now;
  };
  try {
    const warnings: string[] = [];
    const swept = task.pieces.map(sweep);
    lap('sweep');
    let tags = swept.flatMap((s) => s.tags);
    let shape: cad.AnyShape = swept[0].shape;
    if (swept.length > 1) {
      // One General Fuse intersects every pair once; a chain of pairwise
      // unions would intersect the growing result again and again.
      const builder = own(new oc.BRepAlgoAPI_Fuse());
      const objects = own(new oc.NCollection_List_TopoDS_Shape()),
        tools = own(new oc.NCollection_List_TopoDS_Shape());
      objects.Append(swept[0].shape.wrapped);
      for (const item of swept.slice(1)) tools.Append(item.shape.wrapped);
      builder.SetArguments(objects);
      builder.SetTools(tools);
      builder.Build();
      if (!builder.IsDone() || builder.HasErrors())
        throw new Error(`Could not join ${label}. Check for tangent-only or self-intersecting connections.`);
      const cuts = tags.filter((tag) => tag.cut);
      const before = tags;
      tags = historyTags(builder, tags);
      for (const cut of cuts)
        if (!tags.some((tag) => tag.face === cut.face))
          throw new CadPlanError(`A cut ring of ${task.pieces[cut.piece].name} meets another vessel.`);
      shape = own(cad.cast(builder.Shape()));
      release(builder);
      valid(shape, `Vessel union of ${label}`);
      // A piece with no wall left was swallowed or lost by the union.
      task.pieces.forEach((piece, index) => {
        if (
          before.some((tag) => tag.piece === index && !tag.cut && !tag.cap) &&
          !tags.some((tag) => tag.piece === index && tag.face.geomType !== 'PLANE')
        )
          warnings.push(
            `${piece.name} is not part of the body: it lies inside another vessel or could not be joined.`,
          );
      });
    }
    lap('union');
    const filleted: string[] = [];
    const united = shape;
    for (const feature of task.fillets) {
      const candidates: EdgeCandidate[] = edgesOf(shape).map((edge) => ({ edge, key: cadEdgeKey(edge) }));
      const chosen = new Set<EdgeCandidate>();
      for (const key of new Set(feature.edges)) {
        const exact = candidates.find((candidate) => candidate.key === key);
        // The same junction curve computed from other piece lengths, or by an
        // earlier version, differs in its last digits or is divided at other
        // points. Accept the edges it is.
        const matches = exact ? [exact] : sameEdges(key, candidates);
        if (!matches.length) continue;
        for (const match of matches) chosen.add(match);
        filleted.push(key);
      }
      if (!chosen.size) continue;
      // Edges that share an end point are one junction curve. Each curve is
      // rounded on its own, so a junction the kernel cannot round costs no
      // other junction its rounding.
      const groups: EdgeCandidate[][] = [];
      const groupAt = new Map<string, EdgeCandidate[]>();
      const endsOf = (candidate: EdgeCandidate) =>
        [0, 1].map((t) => {
          const point = candidate.edge.pointAt(t);
          const key = point
            .toTuple()
            .map((value) => Math.round(value * 1e4))
            .join(',');
          point.delete();
          return key;
        });
      for (const candidate of chosen) {
        const ends = endsOf(candidate);
        const joined = [...new Set(ends.flatMap((end) => (groupAt.has(end) ? [groupAt.get(end)!] : [])))];
        const group = joined[0] ?? [];
        if (!joined.length) groups.push(group);
        for (const other of joined.slice(1)) {
          group.push(...other);
          groups.splice(groups.indexOf(other), 1);
          for (const [end, owner] of groupAt) if (owner === other) groupAt.set(end, group);
        }
        group.push(candidate);
        for (const end of ends) groupAt.set(end, group);
      }
      let lost = 0,
        rounded = 0;
      for (const group of groups) {
        // An earlier rounding rebuilt the faces around it: find this curve's
        // edges again. It may also have taken one of them with it.
        let edges = group.map((candidate) => candidate.edge);
        if (shape !== united) {
          const current: EdgeCandidate[] = edgesOf(shape).map((edge) => ({ edge, key: cadEdgeKey(edge) }));
          const found = new Set<EdgeCandidate>();
          for (const { key } of group) {
            const exact = current.find((candidate) => candidate.key === key);
            const matches = exact ? [exact] : sameEdges(key, current);
            if (!matches.length) lost++;
            for (const match of matches) found.add(match);
          }
          edges = [...found].map((candidate) => candidate.edge);
        }
        if (!edges.length) continue;
        const cuts = tags.filter((tag) => tag.cut);
        const base = shape,
          before = tags;
        // One fillet operation over a set of edges of the union. `reach` tells
        // a fillet that ran into a cut ring from one the kernel could not build.
        // The kernel has several ways to write the arc of a fillet surface, and
        // one of them often builds where another does not.
        const arcs = [oc.ChFi3d_FilletShape.ChFi3d_Rational, oc.ChFi3d_FilletShape.ChFi3d_QuasiAngular];
        const round = (subset: cad.Edge[], kinds = arcs) => {
          for (const arc of kinds) {
            const builder = own(new oc.BRepFilletAPI_MakeFillet(base.wrapped, arc));
            for (const edge of subset) builder.Add(feature.radius, edge.wrapped);
            try {
              builder.Build();
              if (!builder.IsDone()) continue;
              const result = own(cad.cast(builder.Shape()));
              const checker = own(new oc.BRepCheck_Analyzer(result.wrapped));
              const sound = checker.IsValid();
              release(checker);
              if (!sound) continue;
              const history = historyTags(builder, before);
              const reach = cuts.find((cut) => !history.some((tag) => tag.face === cut.face));
              return { result, history, reach };
            } catch {
              continue;
            }
          }
          return undefined;
        };
        let built = round(edges);
        if (built?.reach)
          throw new CadPlanError(
            `${feature.name} reaches a cut ring of ${task.pieces[built.reach.piece].name}.`,
          );
        let kept = edges.length;
        // A closed junction curve is rounded whole or not at all: a fillet
        // that stops part of the way round is no rounding of the junction.
        const meets = new Map<string, number>();
        for (const candidate of group)
          for (const end of endsOf(candidate)) meets.set(end, (meets.get(end) ?? 0) + 1);
        const closed = [...meets.values()].every((count) => count === 2);
        if (!built && edges.length > 1 && !closed) {
          // The kernel builds a fillet over all its edges or not at all. Keep
          // every edge that can be rounded together, longest first, so one
          // difficult corner does not cost the whole junction its rounding.
          const order = [...edges].sort((a, b) => b.length - a.length);
          let accepted: cad.Edge[] = [];
          for (const edge of order) {
            const candidate = round([...accepted, edge], arcs.slice(0, 1));
            if (candidate && !candidate.reach) {
              accepted = [...accepted, edge];
              built = candidate;
            }
          }
          kept = accepted.length;
        }
        if (!built) {
          lost += edges.length;
          continue;
        }
        lost += edges.length - kept;
        rounded += kept;
        const next = built.history;
        shape = built.result;
        // Faces the fillet created have no history from a swept face.
        const known = new Map<number, Tag[]>();
        for (const tag of next) known.set(tag.face.hashCode, [...(known.get(tag.face.hashCode) ?? []), tag]);
        for (const face of facesOf(shape))
          if (!(known.get(face.hashCode) ?? []).some((tag) => tag.face.isSame(face)))
            next.push({ face, cap: false, cut: false, owner: -1, piece: -1 });
        tags = next;
      }
      if (lost && rounded)
        warnings.push(
          `${feature.name}: ${lost} of ${chosen.size} selected edges at ${label} could not be rounded with radius ${feature.radius}. Reduce the radius or reselect those edges.`,
        );
      else if (lost)
        warnings.push(
          `${feature.name}: radius ${feature.radius} cannot be built on the selected ${chosen.size > 1 ? 'edges' : 'edge'} at ${label}. Reduce the radius or reselect the edges.`,
        );
    }

    lap('fillet');
    // Faces of the result, in topological order, with their tags.
    const lookup = new Map<number, Tag[]>();
    for (const tag of tags) lookup.set(tag.face.hashCode, [...(lookup.get(tag.face.hashCode) ?? []), tag]);
    const kept: { face: cad.Face; tags: Tag[] }[] = [];
    const ringEdges = new Set<number>();
    for (const face of facesOf(shape)) {
      const matches = (lookup.get(face.hashCode) ?? []).filter((tag) => tag.face.isSame(face));
      if (matches.some((tag) => tag.cut)) {
        for (const edge of edgesOf(face)) ringEdges.add(edge.hashCode);
        continue;
      }
      kept.push({ face, tags: matches });
    }
    const compound = own(new oc.TopoDS_Compound());
    const builder = own(new oc.TopoDS_Builder());
    builder.MakeCompound(compound);
    for (const { face } of kept) builder.Add(compound, face.wrapped);
    // Keep display triangulations out of the authoritative B-Rep. They can
    // dwarf the CAD data on long spline vessels and are regenerated anyway.
    const brep = oc.BRepToolsWrapper.Write(compound);
    const faces: TaskFace[] = kept.map(({ face, tags: matches }, index) => {
      const measurement = faceMeasurement(oc, face, 0, index);
      const result: TaskFace = {
        cap: matches.some((tag) => tag.cap),
        owner: matches[0]?.owner ?? -1,
        area: measurement.area,
        surface: measurement.surface,
        diameter: measurement.diameter,
      };
      // Curved tube faces may be NURBS rather than analytic cylinders. Preserve
      // their known constant circular cross-section, separately from face geometry.
      const diameters = new Set(matches.filter((tag) => !tag.cap).map((tag) => tag.diameter));
      const [diameter] = diameters;
      if (result.diameter === undefined && diameters.size === 1 && diameter !== undefined) {
        result.diameter = diameter;
        result.sweepDiameter = true;
      }
      return result;
    });
    lap('measure');
    const raw = oc.ReplicadMeshExtractor.extract(compound, task.deflection, task.angular, false);
    let positions: Float32Array, normals: Float32Array, triangles: Uint32Array, groups: Int32Array;
    try {
      const buffer = oc.wasmMemory.buffer;
      positions = new Float32Array(buffer, raw.getVerticesPtr(), raw.getVerticesSize()).slice();
      normals = new Float32Array(buffer, raw.getNormalsPtr(), raw.getNormalsSize()).slice();
      triangles = new Uint32Array(buffer, raw.getTrianglesPtr(), raw.getTrianglesSize()).slice();
      groups = new Int32Array(buffer, raw.getFaceGroupsPtr(), raw.getFaceGroupsSize()).slice();
    } finally {
      raw.delete();
    }
    const faceIndex = new Map<number, number[]>();
    kept.forEach(({ face }, index) =>
      faceIndex.set(face.hashCode, [...(faceIndex.get(face.hashCode) ?? []), index]),
    );
    const faceRanges = new Uint32Array(kept.length * 2);
    const used = new Set<number>();
    for (let i = 0; i < groups.length; i += 3) {
      // Faces sharing a hash are told apart by the order they were meshed in.
      const index = (faceIndex.get(groups[i + 2]) ?? []).find((candidate) => !used.has(candidate));
      if (index === undefined) continue;
      used.add(index);
      faceRanges[index * 2] = groups[i];
      faceRanges[index * 2 + 1] = groups[i + 1];
    }
    lap('mesh');
    const edgeFace = new Map<number, number>();
    kept.forEach(({ face }, index) => {
      for (const edge of edgesOf(face)) if (!edgeFace.has(edge.hashCode)) edgeFace.set(edge.hashCode, index);
    });
    const edges: TaskResult['edges'] = [];
    const listed = new Set<number>();
    for (const edge of edgesOf(own(cad.cast(compound)))) {
      const hash = edge.hashCode;
      if (ringEdges.has(hash) || listed.has(hash)) continue;
      listed.add(hash);
      const samples: number[] = [];
      const steps = Math.max(8, Math.min(256, Math.ceil(edge.length / Math.max(task.deflection * 5, 0.1))));
      for (let i = 0; i <= steps; i++) {
        const p = edge.pointAt(i / steps);
        samples.push(...p.toTuple());
        p.delete();
      }
      edges.push({
        key: cadEdgeKey(edge),
        positions: new Float32Array(samples),
        face: edgeFace.get(hash) ?? 0,
      });
    }
    lap('edges');
    return {
      key: task.key,
      timings,
      brep,
      faces,
      positions,
      normals,
      indices: triangles,
      faceRanges,
      edges,
      filleted,
      warnings,
    };
  } catch (error) {
    if (error instanceof Error) throw error;
    throw new Error(
      `The B-Rep kernel rejected the geometry of ${label}. Check tight bends, overlapping paths, or the fillet radius.`,
    );
  } finally {
    for (const object of [...garbage].reverse()) object.delete();
  }
}

type EdgeCandidate = { edge: cad.Edge; key: string; line?: number[][] };

// The edges a stored key describes, when no key matches it digit for digit.
// First the one edge of the same curve type and length with the same end
// points and the stored middle point on it. Failing that, the curve is
// divided at other points than when it was selected: then every edge that
// one of the stored inner points lies on. Tolerances are far below the size
// of any edge worth selecting.
function sameEdges(key: string, candidates: EdgeCandidate[]): EdgeCandidate[] {
  const wanted = parseEdgeKey(key);
  if (!wanted) return [];
  const tolerance = Math.max(2e-3, Math.min(0.05, 0.05 * wanted.length));
  // Two builds of one junction curve can lie this far apart where the tubes
  // meet at a shallow angle, which is also where its shortest edges are.
  const loose = 0.05;
  const distance = (a: number[], b: number[]) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  const line = (candidate: EdgeCandidate) =>
    (candidate.line ??= Array.from({ length: 65 }, (_, i) => {
      const point = candidate.edge.pointAt(i / 64);
      const values = point.toTuple();
      point.delete();
      return values;
    }));
  let best: EdgeCandidate | undefined,
    least = Infinity;
  const typed = candidates.filter((candidate) => parseEdgeKey(candidate.key)?.type === wanted.type);
  for (const candidate of typed) {
    const found = parseEdgeKey(candidate.key)!;
    if (Math.abs(found.length - wanted.length) > Math.max(2e-3, 0.02 * wanted.length)) continue;
    const ends = Math.min(
      Math.max(distance(found.points[0], wanted.points[0]), distance(found.points[4], wanted.points[4])),
      Math.max(distance(found.points[0], wanted.points[4]), distance(found.points[4], wanted.points[0])),
    );
    if (ends > tolerance) continue;
    const middle = line(candidate).reduce(
      (least, point) => Math.min(least, distance(point, wanted.points[2])),
      Infinity,
    );
    // Samples are up to 1/128 of the edge apart from the stored point.
    if (middle > 2 * tolerance + wanted.length / 100) continue;
    if (ends + middle < least) {
      least = ends + middle;
      best = candidate;
    }
  }
  if (best) return [best];
  // Whether the candidate runs through the point, in the stored edge's
  // direction there: an edge that only crosses the stored one does not count.
  const heading = [1, 2, 3].map((i) => wanted.points[i + 1].map((v, c) => v - wanted.points[i - 1][c]));
  const covers = (candidate: EdgeCandidate, index: number) => {
    const point = wanted.points[index],
      samples = line(candidate);
    let nearest = 0,
      least = Infinity;
    samples.forEach((sample, i) => {
      const d = distance(point, sample);
      if (d < least) {
        least = d;
        nearest = i;
      }
    });
    const at = (t: number) => {
      const position = candidate.edge.pointAt(t);
      const values = position.toTuple();
      position.delete();
      return values;
    };
    // The curve between samples, to well below the tolerance.
    let low = Math.max(0, nearest - 1) / 64,
      high = Math.min(64, nearest + 1) / 64;
    for (let i = 0; i < 40; i++) {
      const a = low + (high - low) / 3,
        b = high - (high - low) / 3;
      if (distance(point, at(a)) < distance(point, at(b))) high = b;
      else low = a;
    }
    const t = (low + high) / 2;
    if (distance(point, at(t)) > loose) return false;
    const from = at(Math.max(0, t - 1 / 256)),
      to = at(Math.min(1, t + 1 / 256));
    const along = to.map((v, c) => v - from[c]),
      want = heading[index - 1];
    const cosine =
      (along[0] * want[0] + along[1] * want[1] + along[2] * want[2]) /
      (Math.hypot(...along) * Math.hypot(...want) || 1);
    return Math.abs(cosine) > 0.9;
  };
  // End points are shared with neighbouring edges, so only inner points count.
  return candidates.filter((candidate) => [1, 2, 3].some((index) => covers(candidate, index)));
}

// Geometric references survive regeneration/save/load. If the underlying edge
// changes, fail explicitly rather than filleting an unrelated topological index.
export function cadEdgeKey(edge: cad.Edge): string {
  const samples = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const point = edge.pointAt(t);
    const values = point.toTuple();
    point.delete();
    return values.map((value) => Math.round(value * 1e5)).join(',');
  });
  return (
    edge.geomType +
    ':' +
    Math.round(edge.length * 1e5) +
    ':' +
    [samples.join(';'), samples.reverse().join(';')].sort()[0]
  );
}

// Shapes cross between workers as text.
export function readShape(oc: OpenCascadeInstance, brep: string): TopoDS_Shape {
  return oc.BRepToolsWrapper.Read(brep);
}
