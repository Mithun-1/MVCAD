import * as cad from 'replicad';
import type { OpenCascadeInstance, TopoDS_Shape } from 'replicad-opencascadejs';
import type { Document } from './model.ts';
import type { EvaluatedCurve } from './curves.ts';
import type { SweepMesh } from './sweep.ts';
import { planCadBody, type CadPlan, type CadTask } from './cadPlan.ts';
import { CadPlanError, cadEdgeKey, readShape, runCadTask, type TaskResult } from './cadTask.ts';

export { cadEdgeKey };
type Input = Pick<Document, 'planes' | 'pointSets' | 'curves' | 'fillets'>;
type Progress = (value: number) => void;
// Runs the tasks of a plan, in any order and on any thread, and reports each
// one as it completes. Results must be in task order.
export type TaskRunner = (tasks: CadTask[], done: (completed: number) => void) => Promise<TaskResult[]>;

// Cut rings of neighbouring tasks are the same curve swept twice, so they
// agree to the sweep tolerance. Nothing else in a body has free edges.
const STITCH_TOLERANCE = 1e-3;

// A plan whose cut rings turned out to meet another vessel or a fillet is
// tried again with more tube around the junctions, then as one union.
type PlanOptions = { whole?: boolean; spacious?: boolean };
const FALLBACKS: PlanOptions[] = [{}, { spacious: true }, { whole: true }];
const isPlanFailure = (error: unknown) =>
  error instanceof CadPlanError || !!(error as { planFailure?: boolean } | undefined)?.planFailure;

const emptyBody = (skipped: number): SweepMesh => ({
  positions: new Float32Array(),
  normals: new Float32Array(),
  indices: new Uint32Array(),
  renderPositions: new Float32Array(),
  renderNormals: new Float32Array(),
  renderIndices: new Uint32Array(),
  surfaceIds: new Uint32Array(),
  endCapTriangles: new Uint8Array(),
  creases: new Float32Array(),
  origin: [0, 0, 0],
  cellSize: 0,
  bodies: 0,
  bodyRanges: [],
  skipped,
  cadBreps: [],
});

function checkFillets(plan: CadPlan, results: TaskResult[]) {
  const found = new Set(results.flatMap((result) => result.filleted));
  for (const feature of plan.fillets)
    if (feature.edges.some((key) => !found.has(key)))
      throw new Error(feature.name + ': a selected edge changed. Edit the feature and reselect its edges.');
}

// CAD shapes are authoritative. Triangulation below is only a display/measurement
// derivative; STEP export deserializes the unchanged B-Rep stored in cadBreps.
export function buildCadBody(
  oc: OpenCascadeInstance,
  doc: Input,
  evaluated: EvaluatedCurve[],
  removeCaps: boolean,
  progress: Progress = () => {},
): SweepMesh {
  const build = (options: PlanOptions) => {
    const plan = planCadBody(doc, evaluated, options);
    if (!plan.tasks.length) return emptyBody(plan.skipped);
    const results = plan.tasks.map((task, index) => {
      const result = runCadTask(oc, task);
      progress(5 + (80 * (index + 1)) / plan.tasks.length);
      return result;
    });
    return assembleCadBody(oc, plan, results, removeCaps, progress);
  };
  let failure: unknown;
  for (const options of FALLBACKS)
    try {
      return build(options);
    } catch (error) {
      if (!isPlanFailure(error)) throw error;
      failure = error;
    }
  throw failure;
}

// The same build with its tasks handed to a runner, which may use a worker
// pool and a cache. Planning and the final stitching stay on this thread.
export async function buildCadBodyAsync(
  oc: OpenCascadeInstance,
  doc: Input,
  evaluated: EvaluatedCurve[],
  removeCaps: boolean,
  run: TaskRunner,
  progress: Progress = () => {},
  planned: (plan: CadPlan) => void = () => {},
): Promise<SweepMesh> {
  const build = async (options: PlanOptions) => {
    const plan = planCadBody(doc, evaluated, options);
    if (!plan.tasks.length) return emptyBody(plan.skipped);
    if (options === FALLBACKS[0]) planned(plan);
    const results = await run(plan.tasks, (completed) => progress(5 + (80 * completed) / plan.tasks.length));
    return assembleCadBody(oc, plan, results, removeCaps, progress);
  };
  let failure: unknown;
  for (const options of FALLBACKS)
    try {
      return await build(options);
    } catch (error) {
      if (!isPlanFailure(error)) throw error;
      failure = error;
    }
  throw failure;
}

export function assembleCadBody(
  oc: OpenCascadeInstance,
  plan: CadPlan,
  results: TaskResult[],
  removeCaps: boolean,
  progress: Progress = () => {},
): SweepMesh {
  cad.setOC(oc);
  checkFillets(plan, results);
  const garbage: { delete(): void }[] = [];
  const own = <T extends { delete(): void }>(object: T): T => {
    garbage.push(object);
    return object;
  };
  const hash = (shape: TopoDS_Shape) => oc.ReplicadShapeHasher.HashCode(shape, cad.HASH_CODE_MAX);
  // Sub-shapes in topological order. A shape shared by two parents is
  // listed once; a hash keeps this linear on large vascular trees.
  const explore = (shape: TopoDS_Shape, kind: 'TopAbs_SHELL' | 'TopAbs_FACE', avoid?: 'TopAbs_SHELL') => {
    const explorer = own(
      new oc.TopExp_Explorer(shape, oc.TopAbs_ShapeEnum[kind], oc.TopAbs_ShapeEnum[avoid ?? 'TopAbs_SHAPE']),
    );
    const seen = new Map<number, TopoDS_Shape[]>();
    const items: TopoDS_Shape[] = [];
    for (; explorer.More(); explorer.Next()) {
      const item = own(explorer.Current());
      const bucket = seen.get(hash(item));
      if (bucket?.some((other) => other.IsSame(item))) continue;
      if (bucket) bucket.push(item);
      else seen.set(hash(item), [item]);
      items.push(item);
    }
    return items;
  };
  try {
    type Source = { task: number; face: number; shape: TopoDS_Shape };
    const sources: Source[] = [];
    const sewing = own(new oc.BRepBuilderAPI_Sewing(STITCH_TOLERANCE, true, true, true, false));
    results.forEach((result, task) => {
      const faces = explore(own(readShape(oc, result.brep)), 'TopAbs_FACE');
      if (faces.length !== result.faces.length)
        throw new CadPlanError('A vessel piece changed while it was transferred.');
      faces.forEach((shape, face) => {
        // Remove takes away only the flat caps of open vessel ends.
        if (removeCaps && result.faces[face].cap) return;
        sewing.Add(shape);
        sources.push({ task, face, shape });
      });
    });
    progress(88);
    sewing.Perform();
    const sewn = own(sewing.SewedShape());
    const origin = new Map<number, { source: Source; shape: TopoDS_Shape }[]>();
    for (const source of sources) {
      const shape = sewing.IsModified(source.shape) ? own(sewing.Modified(source.shape)) : source.shape;
      const key = hash(shape);
      origin.set(key, [...(origin.get(key) ?? []), { source, shape }]);
    }
    // A body is one connected shell. A lone face (an open straight tube) is
    // returned bare by the sewing and gets a shell of its own.
    const shells = explore(sewn, 'TopAbs_SHELL');
    for (const face of explore(sewn, 'TopAbs_FACE', 'TopAbs_SHELL')) {
      const shell = own(new oc.TopoDS_Shell());
      const builder = own(new oc.TopoDS_Builder());
      builder.MakeShell(shell);
      builder.Add(shell, face);
      shells.push(shell);
    }
    if (!shells.length) throw new Error('The CAD operation did not produce a solid.');
    const bodies: cad.AnyShape[] = shells.map((shell) => {
      if (removeCaps) return own(cad.cast(shell));
      const maker = own(new oc.BRepBuilderAPI_MakeSolid(oc.TopoDS.Shell(shell)));
      if (!maker.IsDone()) throw new CadPlanError('The vessel pieces did not close into a solid.');
      const solid = own(maker.Solid());
      oc.BRepLib.OrientClosedSolid(solid);
      return own(cad.cast(solid));
    });
    progress(92);
    for (const body of bodies) {
      const checker = own(new oc.BRepCheck_Analyzer(body.wrapped));
      // An open ring or a flipped piece shows up here; the union as one piece is the remedy.
      if (!checker.IsValid())
        throw new CadPlanError(
          (removeCaps ? 'Removed end caps' : 'Vessel union') + ' produced an invalid B-Rep.',
        );
    }
    const counts = { vertices: 0, indices: 0 };
    const offsets = results.map((result) => {
      const offset = counts.vertices;
      counts.vertices += result.positions.length / 3;
      counts.indices += result.indices.length;
      return offset;
    });
    const positions = new Float32Array(counts.vertices * 3),
      normals = new Float32Array(counts.vertices * 3);
    results.forEach((result, task) => {
      positions.set(result.positions, offsets[task] * 3);
      normals.set(result.normals, offsets[task] * 3);
    });
    const indices = new Uint32Array(counts.indices),
      surfaceIds = new Uint32Array(counts.indices / 3),
      endCapTriangles = new Uint8Array(counts.indices / 3);
    let cursor = 0;
    const cadFaces: NonNullable<SweepMesh['cadFaces']> = [];
    const cadEdges: NonNullable<SweepMesh['cadEdges']> = [];
    const bodyRanges: SweepMesh['bodyRanges'] = [];
    const breps: string[] = [];
    const bodyOfFace = new Map<string, number>();
    bodies.forEach((body, index) => {
      breps.push(body.serialize());
      const start = cursor;
      explore(body.wrapped, 'TopAbs_FACE').forEach((shape, faceIndex) => {
        const match = origin.get(hash(shape))?.find((candidate) => candidate.shape.IsSame(shape));
        if (!match) throw new CadPlanError('A stitched face lost its origin.');
        const { task, face } = match.source;
        const result = results[task];
        const data = result.faces[face];
        const id = faceIndex + 1;
        bodyOfFace.set(task + ':' + face, index);
        cadFaces.push({
          body: index,
          id,
          index: faceIndex,
          area: data.area,
          surface: data.surface,
          ...(data.diameter !== undefined ? { diameter: data.diameter } : {}),
          ...(data.sweepDiameter ? { sweepDiameter: true } : {}),
        });
        const first = result.faceRanges[face * 2],
          count = result.faceRanges[face * 2 + 1];
        for (let i = 0; i < count; i++) indices[cursor + i] = result.indices[first + i] + offsets[task];
        surfaceIds.fill(id, cursor / 3, (cursor + count) / 3);
        if (data.cap) endCapTriangles.fill(1, cursor / 3, (cursor + count) / 3);
        cursor += count;
      });
      bodyRanges.push({ start, count: cursor - start, creaseStart: 0, creaseCount: 0 });
      progress(92 + (8 * (index + 1)) / bodies.length);
    });
    results.forEach((result, task) => {
      for (const edge of result.edges) {
        const body = bodyOfFace.get(task + ':' + edge.face);
        if (body !== undefined) cadEdges.push({ key: edge.key, positions: edge.positions, body });
      }
    });
    const used = indices.subarray(0, cursor);
    const warnings = [...new Set(results.flatMap((result) => result.warnings))];
    return {
      positions,
      normals,
      indices: used,
      renderPositions: positions,
      renderNormals: normals,
      renderIndices: used,
      surfaceIds: surfaceIds.subarray(0, cursor / 3),
      endCapTriangles: endCapTriangles.subarray(0, cursor / 3),
      creases: new Float32Array(),
      bodyRanges,
      bodies: bodies.length,
      origin: [0, 0, 0],
      cellSize: plan.deflection,
      skipped: plan.skipped,
      surfaceShell: removeCaps,
      cadBreps: breps,
      cadEdges,
      cadFaces,
      ...(warnings.length ? { warnings } : {}),
    };
  } catch (error) {
    if (error instanceof Error) throw error;
    throw new Error(
      'The B-Rep kernel rejected the vessel geometry. Check tight bends, overlapping paths, or the fillet radius.',
    );
  } finally {
    for (const object of garbage.reverse()) object.delete();
  }
}
