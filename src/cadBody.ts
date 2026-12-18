import * as cad from 'replicad';
import type { OpenCascadeInstance, TopoDS_Shape } from 'replicad-opencascadejs';
import type { Document } from './model.ts';
import type { EvaluatedCurve } from './curves.ts';
import type { SweepMesh } from './sweep.ts';
import { PlanCache, digest, planCadBody, type CadPlan, type CadTask } from './cadPlan.ts';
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
  const assembler = new CadAssembler(oc);
  const build = (options: PlanOptions) => {
    const plan = planCadBody(doc, evaluated, options);
    if (!plan.tasks.length) return emptyBody(plan.skipped);
    const results = plan.tasks.map((task, index) => {
      const result = runCadTask(oc, task);
      progress(5 + (80 * (index + 1)) / plan.tasks.length);
      return result;
    });
    return assembler.assemble(plan, results, removeCaps, progress);
  };
  let failure: unknown;
  try {
    for (const options of FALLBACKS)
      try {
        return build(options);
      } catch (error) {
        if (!isPlanFailure(error)) throw error;
        failure = error;
      }
  } finally {
    assembler.clear();
  }
  throw failure;
}

// The same build with its tasks handed to a runner, which may use a worker
// pool and a cache. Planning and the final stitching stay on this thread; an
// assembler kept between builds stitches again only the regions that changed.
export async function buildCadBodyAsync(
  oc: OpenCascadeInstance,
  doc: Input,
  evaluated: EvaluatedCurve[],
  removeCaps: boolean,
  run: TaskRunner,
  progress: Progress = () => {},
  planned: (plan: CadPlan) => void = () => {},
  assembler?: CadAssembler,
): Promise<SweepMesh> {
  const stitcher = assembler ?? new CadAssembler(oc);
  const build = async (options: PlanOptions) => {
    const plan = planCadBody(doc, evaluated, options, stitcher.plans);
    if (!plan.tasks.length) return emptyBody(plan.skipped);
    if (options === FALLBACKS[0]) planned(plan);
    const results = await run(plan.tasks, (completed) => progress(5 + (80 * completed) / plan.tasks.length));
    return stitcher.assemble(plan, results, removeCaps, progress);
  };
  let failure: unknown;
  try {
    for (const options of FALLBACKS)
      try {
        return await build(options);
      } catch (error) {
        if (!isPlanFailure(error)) throw error;
        failure = error;
      }
  } finally {
    if (!assembler) stitcher.clear();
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
  const assembler = new CadAssembler(oc);
  try {
    return assembler.assemble(plan, results, removeCaps, progress);
  } finally {
    assembler.clear();
  }
}

// Tasks are stitched in regions, the cells of a grid over their anchors with
// about this many tasks to a cell. A region is sewn once and kept; the body
// is the regions sewn together along their few open rings, which is quick.
const REGION_TASKS = 24;

// Groups of task indices, one for each region. A cell's size is a power of
// two and the grid is fixed at the origin, so an edit seldom moves a task from
// one region to another, or changes the grid.
export function cadRegions(plan: CadPlan, perRegion = REGION_TASKS): number[][] {
  const count = plan.tasks.length;
  if (count <= perRegion || plan.anchors.length !== count) return [plan.tasks.map((_, index) => index)];
  const low = [Infinity, Infinity, Infinity],
    high = [-Infinity, -Infinity, -Infinity];
  for (const anchor of plan.anchors)
    for (let c = 0; c < 3; c++) {
      low[c] = Math.min(low[c], anchor[c]);
      high[c] = Math.max(high[c], anchor[c]);
    }
  const extents = high.map((value, c) => value - low[c]);
  const largest = Math.max(...extents);
  // A flat or straight network fills a plane or a line, not a volume.
  const spans = extents.filter((extent) => extent > largest * 0.01);
  if (!spans.length) return [plan.tasks.map((_, index) => index)];
  const measure = spans.reduce((product, extent) => product * extent, 1);
  const size = 2 ** Math.round(Math.log2(Math.pow((measure * perRegion) / count, 1 / spans.length)));
  const cells = new Map<string, number[]>();
  plan.anchors.forEach((anchor, index) => {
    const key = anchor.map((value) => Math.floor(value / size)).join(',');
    const cell = cells.get(key);
    if (cell) cell.push(index);
    else cells.set(key, [index]);
  });
  return [...cells.values()];
}

type Disposable = { delete(): void };
// A face of a sewn region, and the task face it came from.
type RegionFace = { shape: TopoDS_Shape; task: string; face: number };
// free: edges of the sewn region that only one face uses.
type Region = {
  shape?: TopoDS_Shape;
  faces: RegionFace[];
  owned: Disposable[];
  valid: boolean;
  free: number;
};
// A finished body: its B-Rep, and the task face of each of its faces in order.
type Body = { brep: string; order: { task: string; face: number }[] };
type Stage = 'regions' | 'stitch' | 'solids' | 'check' | 'output';
export type AssemblyStats = {
  regions: number;
  // Regions sewn anew, and the tasks in them.
  sewn: number;
  tasks: number;
  sewnTasks: number;
  bodies: number;
  // Bodies made anew, and the faces of theirs that the final stitch changed.
  made: number;
  checked: number;
  // Seconds spent in each stage.
  timings: Record<Stage, number>;
};
const noStats = (): AssemblyStats => ({
  regions: 0,
  sewn: 0,
  tasks: 0,
  sewnTasks: 0,
  bodies: 0,
  made: 0,
  checked: 0,
  timings: { regions: 0, stitch: 0, solids: 0, check: 0, output: 0 },
});

// Stitches task results into bodies. Each region of the body is sewn from its
// task faces once and kept under a key made of its tasks' keys, so after an
// edit only the regions holding a changed task are sewn again. Each finished
// body is kept the same way, under the task faces it is made of.
export class CadAssembler {
  private oc: OpenCascadeInstance;
  private regions = new Map<string, Region>();
  private bodies = new Map<string, Body>();
  // Proximity results of the planner, kept for the next plan.
  readonly plans = new PlanCache();
  private spare: number;
  private spareBytes: number;
  private perRegion: number;
  // What the last assembly did, for benchmarks.
  stats: AssemblyStats = noStats();
  // `spare` regions and `spareBytes` of bodies from earlier builds are kept
  // beside the current ones, so that undoing an edit finds them again.
  constructor(
    oc: OpenCascadeInstance,
    { spare = 64, spareBytes = 256 * 1024 * 1024, perRegion = REGION_TASKS } = {},
  ) {
    this.oc = oc;
    this.spare = spare;
    this.spareBytes = spareBytes;
    this.perRegion = perRegion;
  }
  clear() {
    for (const region of this.regions.values()) this.dispose(region);
    this.regions.clear();
    this.bodies.clear();
    this.plans.clear();
  }
  // Drop what the build that used `regions` and `bodies` does not need,
  // oldest first, beyond the spare allowance.
  private evict(regions: Set<string>, bodies: Set<string>) {
    let extra = this.regions.size - regions.size - this.spare;
    for (const [key, region] of this.regions) {
      if (extra <= 0) break;
      if (regions.has(key)) continue;
      this.dispose(region);
      this.regions.delete(key);
      extra--;
    }
    let bytes = 0;
    for (const [key, body] of this.bodies) if (!bodies.has(key)) bytes += body.brep.length * 2;
    for (const [key, body] of this.bodies) {
      if (bytes <= this.spareBytes) break;
      if (bodies.has(key)) continue;
      bytes -= body.brep.length * 2;
      this.bodies.delete(key);
    }
  }
  private dispose(region: Region) {
    for (const object of region.owned.reverse()) object.delete();
    region.owned = [];
  }
  private hash(shape: TopoDS_Shape) {
    return this.oc.ReplicadShapeHasher.HashCode(shape, cad.HASH_CODE_MAX);
  }
  // Sub-shapes in topological order. A shape shared by two parents is listed
  // once; a hash keeps this linear on large vascular trees.
  private explore(
    shape: TopoDS_Shape,
    kind: 'TopAbs_SHELL' | 'TopAbs_FACE',
    own: <T extends Disposable>(object: T) => T,
    avoid?: 'TopAbs_SHELL',
  ) {
    const oc = this.oc;
    const explorer = own(
      new oc.TopExp_Explorer(shape, oc.TopAbs_ShapeEnum[kind], oc.TopAbs_ShapeEnum[avoid ?? 'TopAbs_SHAPE']),
    );
    const seen = new Map<number, TopoDS_Shape[]>();
    const items: TopoDS_Shape[] = [];
    for (; explorer.More(); explorer.Next()) {
      const item = own(explorer.Current());
      const bucket = seen.get(this.hash(item));
      if (bucket?.some((other) => other.IsSame(item))) continue;
      if (bucket) bucket.push(item);
      else seen.set(this.hash(item), [item]);
      items.push(item);
    }
    return items;
  }
  // Sew the faces of some tasks into open shells, which meet the rest of the
  // body at the cut rings that leave the region.
  private sewRegion(results: TaskResult[], tasks: number[], removeCaps: boolean): Region {
    const oc = this.oc;
    const region: Region = { faces: [], owned: [], valid: true, free: 0 };
    const scratch: Disposable[] = [];
    const temporary = <T extends Disposable>(object: T): T => {
      scratch.push(object);
      return object;
    };
    try {
      const sewing = temporary(new oc.BRepBuilderAPI_Sewing(STITCH_TOLERANCE, true, true, true, false));
      const sources: RegionFace[] = [];
      for (const index of tasks) {
        const result = results[index];
        const faces = this.explore(temporary(readShape(oc, result.brep)), 'TopAbs_FACE', temporary);
        if (faces.length !== result.faces.length)
          throw new CadPlanError('A vessel piece changed while it was transferred.');
        faces.forEach((shape, face) => {
          // Remove takes away only the flat caps of open vessel ends.
          if (removeCaps && result.faces[face].cap) return;
          sewing.Add(shape);
          sources.push({ shape, task: result.key, face });
        });
      }
      if (!sources.length) return region;
      sewing.Perform();
      region.shape = sewing.SewedShape();
      region.owned.push(region.shape);
      for (const source of sources) {
        const shape = sewing.IsModified(source.shape) ? sewing.Modified(source.shape) : source.shape;
        // Kept faces outlive the sewing; the rest goes with it.
        if (shape === source.shape) scratch.splice(scratch.indexOf(shape), 1);
        region.owned.push(shape);
        region.faces.push({ ...source, shape });
      }
      // Checked once here, and never again while the region is kept.
      region.valid = temporary(new oc.BRepCheck_Analyzer(region.shape)).IsValid();
      region.free = sewing.NbFreeEdges();
      return region;
    } catch (error) {
      this.dispose(region);
      throw error;
    } finally {
      for (const object of scratch.reverse()) object.delete();
    }
  }
  assemble(
    plan: CadPlan,
    results: TaskResult[],
    removeCaps: boolean,
    progress: Progress = () => {},
  ): SweepMesh {
    const oc = this.oc;
    cad.setOC(oc);
    checkFillets(plan, results);
    const garbage: Disposable[] = [];
    const own = <T extends Disposable>(object: T): T => {
      garbage.push(object);
      return object;
    };
    const hash = (shape: TopoDS_Shape) => this.hash(shape);
    const explore = (shape: TopoDS_Shape, kind: 'TopAbs_SHELL' | 'TopAbs_FACE', avoid?: 'TopAbs_SHELL') =>
      this.explore(shape, kind, own, avoid);
    const current = new Set<string>(),
      bodyKeys = new Set<string>();
    try {
      const stats: AssemblyStats = { ...noStats(), tasks: results.length };
      let clock = performance.now();
      const lap = (stage: Stage) => {
        const now = performance.now();
        stats.timings[stage] += (now - clock) / 1000;
        clock = now;
      };
      const regions = cadRegions(plan, this.perRegion).map((tasks) => {
        const key = digest(JSON.stringify([removeCaps, tasks.map((index) => results[index].key).sort()]));
        current.add(key);
        let region = this.regions.get(key);
        if (region) this.regions.delete(key);
        else {
          region = this.sewRegion(results, tasks, removeCaps);
          stats.sewn++;
          stats.sewnTasks += tasks.length;
        }
        // Most recently used last.
        this.regions.set(key, region);
        stats.regions++;
        return region;
      });
      this.stats = stats;
      lap('regions');
      progress(88);
      // Sew the regions together. Their own faces are already sewn and
      // checked, so only the rings between regions are left to match.
      const taskIndex = new Map(results.map((result, index) => [result.key, index]));
      type Source = { task: number; face: number };
      const origin = new Map<number, { source: Source; shape: TopoDS_Shape; stitched: boolean }[]>();
      const record = (face: RegionFace, shape: TopoDS_Shape, stitched = false) => {
        const task = taskIndex.get(face.task);
        if (task === undefined) throw new CadPlanError('A stitched face lost its origin.');
        const key = hash(shape);
        const list = origin.get(key);
        const entry = { source: { task, face: face.face }, shape, stitched };
        if (list) list.push(entry);
        else origin.set(key, [entry]);
      };
      const filled = regions.filter((region) => region.shape);
      if (!filled.length) throw new Error('The CAD operation did not produce a solid.');
      let sewn: TopoDS_Shape;
      // Edges of the sewn body that only one face uses.
      let free: number;
      if (filled.length === 1) {
        sewn = filled[0].shape!;
        free = filled[0].free;
        for (const face of filled[0].faces) record(face, face.shape);
      } else {
        const sewing = own(new oc.BRepBuilderAPI_Sewing(STITCH_TOLERANCE, true, false, true, false));
        // Faces are added one by one so the sewing reports what became of
        // each. Within a region they already share their edges.
        for (const region of filled) for (const face of region.faces) sewing.Add(face.shape);
        sewing.Perform();
        sewn = own(sewing.SewedShape());
        free = sewing.NbFreeEdges();
        for (const region of filled)
          for (const face of region.faces)
            if (sewing.IsModified(face.shape)) record(face, own(sewing.Modified(face.shape)), true);
            else record(face, face.shape);
      }
      lap('stitch');
      // An open ring or a flipped piece shows up in a check; the union as one
      // piece is the remedy. Every region was checked when it was sewn, so a
      // new body checks only the faces the stitch between regions changed.
      const invalid = () =>
        new CadPlanError((removeCaps ? 'Removed end caps' : 'Vessel union') + ' produced an invalid B-Rep.');
      if (filled.some((region) => !region.valid)) throw invalid();
      // With its end caps every body is closed, so a free edge is a cut ring
      // that found no partner.
      if (!removeCaps && free > 0) throw invalid();
      const source = (shape: TopoDS_Shape) => {
        const match = origin.get(hash(shape))?.find((candidate) => candidate.shape.IsSame(shape));
        if (!match) throw new CadPlanError('A stitched face lost its origin.');
        return match;
      };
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
      // A body made of the same task faces as a kept one is that body: its
      // solid, check and B-Rep are reused, so an edit redoes only the bodies
      // it reaches.
      const made = (shell: TopoDS_Shape, faces: TopoDS_Shape[]): Body => {
        let body: cad.AnyShape;
        if (removeCaps) body = own(cad.cast(shell));
        else {
          const maker = own(new oc.BRepBuilderAPI_MakeSolid(oc.TopoDS.Shell(shell)));
          if (!maker.IsDone()) throw new CadPlanError('The vessel pieces did not close into a solid.');
          const solid = own(maker.Solid());
          oc.BRepLib.OrientClosedSolid(solid);
          body = own(cad.cast(solid));
        }
        lap('solids');
        const stitched = faces.filter((face) => source(face).stitched);
        if (stitched.length) {
          const compound = own(new oc.TopoDS_Compound());
          const builder = own(new oc.TopoDS_Builder());
          builder.MakeCompound(compound);
          for (const face of stitched) builder.Add(compound, face);
          if (!own(new oc.BRepCheck_Analyzer(compound)).IsValid()) throw invalid();
        }
        stats.checked += stitched.length;
        lap('check');
        const brep = body.serialize();
        const order = explore(body.wrapped, 'TopAbs_FACE').map((face) => {
          const { task, face: index } = source(face).source;
          return { task: results[task].key, face: index };
        });
        stats.made++;
        lap('output');
        return { brep, order };
      };
      const bodies = shells.map((shell) => {
        const faces = explore(shell, 'TopAbs_FACE');
        const key = digest(
          JSON.stringify([
            removeCaps,
            faces
              .map((face) => {
                const { task, face: index } = source(face).source;
                return results[task].key + ':' + index;
              })
              .sort(),
          ]),
        );
        bodyKeys.add(key);
        let body = this.bodies.get(key);
        if (body) this.bodies.delete(key);
        else body = made(shell, faces);
        this.bodies.set(key, body);
        return body;
      });
      stats.bodies = bodies.length;
      lap('solids');
      progress(92);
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
        breps.push(body.brep);
        const start = cursor;
        body.order.forEach(({ task: key, face }, faceIndex) => {
          const task = taskIndex.get(key)!;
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
      lap('output');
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
      // Keep this build's regions and bodies and the most recently used of the others.
      this.evict(current, bodyKeys);
    }
  }
}
