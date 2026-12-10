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
type Disposable = { delete(): void };
type Tag = { face: cad.Face; cap: boolean; cut: boolean; owner: number; piece: number; diameter?: number };

const isFlat = (piece: RadiusPiece) => piece.d0 === 0 && piece.d1 === 0 && piece.v0 === piece.v1;
const isLinear = (piece: RadiusPiece) =>
  piece.d0 === piece.d1 && Math.abs(piece.v1 - piece.v0 - piece.d0 * (piece.s1 - piece.s0)) < 1e-12;

// Points that pin an interpolating spline onto the radius law. They are dense
// where a constant run meets a transition, which is where a spline through
// evenly spaced points would overshoot.
export function lawPoints(law: RadiusPiece[]): [number, number][] {
  const points: [number, number][] = [[law[0].s0, law[0].v0]];
  const total = law[law.length - 1].s1 - law[0].s0;
  const push = (s: number, value: number) => {
    if (s - points[points.length - 1][0] > 1e-9 * Math.max(1, total)) points.push([s, value]);
    else points[points.length - 1][1] = value;
  };
  const minor = (piece: RadiusPiece | undefined) => !!piece && isTaperStep(piece);
  law.forEach((piece, i) => {
    const h = piece.s1 - piece.s0;
    const last = i + 1 === law.length;
    let inner: number[] = [];
    if (isFlat(piece)) {
      const fractions = new Set<number>([0.5]);
      const before = law[i - 1],
        after = law[i + 1];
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
      for (const f of inner) push(piece.s0 + f * h, piece.v0);
      // The run's end is pinned only where a real transition starts there.
      if (last || !minor(after)) push(piece.s1, piece.v1);
      return;
    }
    if (minor(piece)) {
      // A step between two flats is carried by their midpoints alone.
      if (last || !isFlat(law[i + 1])) push(piece.s1, piece.v1);
      return;
    }
    if (!isLinear(piece)) inner = [0.02, 0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 0.92, 0.98];
    for (const f of inner) push(piece.s0 + f * h, radiusAt([piece], piece.s0 + f * h).value);
    push(piece.s1, piece.v1);
  });
  return points;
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
    const edges: cad.Edge[] = [];
    const curves = new Map<object, { geometry: Geom_BSplineCurve; reversed: boolean }>();
    for (const element of piece.spine) {
      if (element.type === 'line') edges.push(own(cad.makeLine(element.a, element.b)));
      else if (element.type === 'bezier') {
        const whole = own(cad.makeBezierCurve(element.points));
        if (element.a <= 1e-12 && element.b >= 1 - 1e-12) edges.push(whole);
        else {
          const adaptor = own(new oc.BRepAdaptor_Curve(whole.wrapped));
          const bezier = own(adaptor.Bezier());
          const builder = own(new oc.BRepBuilderAPI_MakeEdge(bezier, element.a, element.b));
          if (!builder.IsDone()) throw new Error(`Could not reconstruct the guide of ${piece.name}.`);
          edges.push(own(new cad.Edge(builder.Edge())));
        }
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
        const builder = own(new oc.BRepBuilderAPI_MakeEdge(geometry, a, b));
        if (!builder.IsDone()) throw new Error(`Could not reconstruct the imported guide of ${piece.name}.`);
        edges.push(own(new cad.Edge(builder.Edge())));
      }
    }
    if (!edges.length) throw new Error(`${piece.name} has no centerline to sweep.`);
    const spine = own(cad.assembleWire(edges));
    const tangent = own(edges[0].tangentAt(0));
    const start = own(edges[0].pointAt(0));
    const end = own(edges[edges.length - 1].pointAt(1));
    const radius = piece.law[0].v0;
    const circle = own(cad.makeCircle(radius, start, tangent));
    const profile = own(cad.assembleWire([circle]));
    const length = spine.length;
    const constant = piece.law.every((p) => isFlat(p) && Math.abs(p.v0 - radius) < 1e-12);
    const attempt = (segments?: number) => {
      const pipe = own(new oc.BRepOffsetAPI_MakePipeShell(spine.wrapped));
      // Circular sections do not require a Frenet frame's axial rotation.
      // Discrete transport avoids excessive surface knots near inflections.
      pipe.SetDiscreteMode();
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
    for (const feature of task.fillets) {
      const candidates = edgesOf(shape).map((edge) => ({ edge, key: cadEdgeKey(edge) }));
      const edges: cad.Edge[] = [];
      const take = (key: string, match: (typeof candidates)[number] | undefined) => {
        if (!match) return false;
        candidates.splice(candidates.indexOf(match), 1);
        edges.push(match.edge);
        filleted.push(key);
        return true;
      };
      const loose: string[] = [];
      for (const key of new Set(feature.edges))
        if (
          !take(
            key,
            candidates.find((candidate) => candidate.key === key),
          )
        )
          loose.push(key);
      // The same junction curve computed from other piece lengths, or by an
      // earlier version, differs in its last digits. Accept the edge it is.
      for (const key of loose) take(key, sameEdge(key, candidates));
      if (!edges.length) continue;
      const cuts = tags.filter((tag) => tag.cut);
      const base = shape;
      // One fillet operation over a set of edges of the union. `reach` tells
      // a fillet that ran into a cut ring from one the kernel could not build.
      const round = (subset: cad.Edge[]) => {
        const builder = own(new oc.BRepFilletAPI_MakeFillet(base.wrapped));
        for (const edge of subset) builder.Add(feature.radius, edge.wrapped);
        try {
          builder.Build();
          if (!builder.IsDone()) return undefined;
          const result = own(cad.cast(builder.Shape()));
          const checker = own(new oc.BRepCheck_Analyzer(result.wrapped));
          const sound = checker.IsValid();
          release(checker);
          if (!sound) return undefined;
          const history = historyTags(builder, tags);
          const reach = cuts.find((cut) => !history.some((tag) => tag.face === cut.face));
          return { result, history, reach };
        } catch {
          return undefined;
        }
      };
      let built = round(edges);
      if (built?.reach)
        throw new CadPlanError(
          `${feature.name} reaches a cut ring of ${task.pieces[built.reach.piece].name}.`,
        );
      if (!built && edges.length > 1) {
        // The kernel builds a fillet over all its edges or not at all. Keep
        // every edge that can be rounded together, longest first, so one
        // difficult corner does not cost the whole junction its rounding.
        const order = [...edges].sort((a, b) => b.length - a.length);
        let accepted: cad.Edge[] = [];
        for (const edge of order) {
          const candidate = round([...accepted, edge]);
          if (candidate && !candidate.reach) {
            accepted = [...accepted, edge];
            built = candidate;
          }
        }
        if (built)
          warnings.push(
            `${feature.name}: ${edges.length - accepted.length} of ${edges.length} selected edges at ${label} could not be rounded with radius ${feature.radius}. Reduce the radius or reselect those edges.`,
          );
      }
      if (!built) {
        warnings.push(
          `${feature.name}: radius ${feature.radius} cannot be built on the selected ${edges.length > 1 ? 'edges' : 'edge'} at ${label}. Reduce the radius or reselect the edges.`,
        );
        continue;
      }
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

// The edge a stored key describes, when no key matches it digit for digit:
// same curve type and length, same end points, and the stored middle point on
// the edge. Tolerances are far below the size of any edge worth selecting.
function sameEdge<T extends { edge: cad.Edge; key: string }>(key: string, candidates: T[]): T | undefined {
  const wanted = parseEdgeKey(key);
  if (!wanted) return undefined;
  const tolerance = Math.max(2e-3, Math.min(0.05, 0.05 * wanted.length));
  const distance = (a: number[], b: number[]) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
  let best: T | undefined,
    least = Infinity;
  for (const candidate of candidates) {
    const found = parseEdgeKey(candidate.key);
    if (!found || found.type !== wanted.type) continue;
    if (Math.abs(found.length - wanted.length) > Math.max(2e-3, 0.02 * wanted.length)) continue;
    const ends = Math.min(
      Math.max(distance(found.points[0], wanted.points[0]), distance(found.points[4], wanted.points[4])),
      Math.max(distance(found.points[0], wanted.points[4]), distance(found.points[4], wanted.points[0])),
    );
    if (ends > tolerance) continue;
    let middle = Infinity;
    for (let i = 0; i <= 64; i++) {
      const point = candidate.edge.pointAt(i / 64);
      middle = Math.min(middle, distance(point.toTuple(), wanted.points[2]));
      point.delete();
    }
    // Samples are up to 1/128 of the edge apart from the stored point.
    if (middle > 2 * tolerance + wanted.length / 100) continue;
    if (ends + middle < least) {
      least = ends + middle;
      best = candidate;
    }
  }
  return best;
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
