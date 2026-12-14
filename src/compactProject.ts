import type { CurveNode } from './curves.ts';
import type { Document } from './model.ts';
import type { DatumPoint } from './points.ts';
import type { StoredProject } from './projectAssets.ts';

// Compact project container for large networks. Points and curve nodes are stored as typed columns and
// compressed once, so a file opens without parsing one JSON object per point, and a script in any
// language can read single columns. Reference assets follow unchanged.
//
//   "MVCAD3\r\n"  uint32 metadata bytes  uint32 body bytes   (little endian)
//   metadata: zlib JSON { document, columns, assets }, where `document` has no points and no nodes
//   body:     zlib, the columns one after another
//
// scripts/mvcad_file.py reads the same layout with numpy.
export const COMPACT_MAGIC = 'MVCAD3\r\n';
const MISSING = -2147483648;
const SCALES = [1, 1e2, 1e3, 1e4, 1e5, 1e6];
const MAX_BODY = 1_000_000_000;

type Column =
  | {
      name: string;
      type: 'i32' | 'f64' | 'u8' | 'text';
      length: number;
      bytes: number;
      scale?: number;
      delta?: boolean;
    }
  | { name: string; type: 'sequence'; length: number; bytes: 0; prefix: string; first: number };
type StoredSet = Omit<Document['pointSets'][number], 'points'> & { count: number };
type StoredCurve = Omit<Document['curves'][number], 'nodes'> & { count: number };
export type CompactMetadata<Asset> = {
  document: Omit<StoredProject, 'pointSets' | 'curves'> & { pointSets: StoredSet[]; curves: StoredCurve[] };
  labels: string[];
  columns: Column[];
  assets: Asset[];
};
const NODE_NUMBERS = [
  'diameter',
  'startCutoff',
  'endCutoff',
  'roundingDiameter',
  'measuredDiameter',
] as const satisfies readonly (keyof CurveNode)[];
// Every field has to have a column. A field added to a point or a node fails to compile here until it does.
type Stored = { point: 'id' | 'name' | 'x' | 'y' | 'z'; node: 'id' | 'point' | 'connection' | 'vessel' };
type Unstored =
  | Exclude<keyof DatumPoint, Stored['point']>
  | Exclude<keyof CurveNode, Stored['node'] | (typeof NODE_NUMBERS)[number]>;
const everythingStored: [Unstored] extends [never] ? true : Unstored = true;
void everythingStored;

async function pass(data: Uint8Array, stream: CompressionStream | DecompressionStream, limit = Infinity) {
  const reader = new Blob([data as Uint8Array<ArrayBuffer>]).stream().pipeThrough(stream).getReader();
  const parts: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      throw new Error('MVCAD project data is larger than it declares.');
    }
    parts.push(value);
  }
  const result = new Uint8Array(size);
  let offset = 0;
  for (const part of parts) {
    result.set(part, offset);
    offset += part.byteLength;
  }
  return result;
}

class Writer {
  columns: Column[] = [];
  parts: Uint8Array[] = [];
  private add(column: Column, data: Uint8Array) {
    this.columns.push(column);
    this.parts.push(data);
  }
  strings(name: string, values: string[]) {
    const match = /^(.*?)(0|[1-9]\d{0,8})$/s.exec(values[0] ?? '');
    if (match) {
      const prefix = match[1],
        first = Number(match[2]);
      if (values.every((value, i) => value === prefix + (first + i))) {
        this.add(
          { name, type: 'sequence', length: values.length, bytes: 0, prefix, first },
          new Uint8Array(),
        );
        return;
      }
    }
    const data = new TextEncoder().encode(JSON.stringify(values));
    this.add({ name, type: 'text', length: values.length, bytes: data.byteLength }, data);
  }
  bytes(name: string, values: Uint8Array) {
    this.add({ name, type: 'u8', length: values.length, bytes: values.byteLength }, values);
  }
  // Exact: whole numbers of some decimal step become differences; anything else stays double precision.
  numbers(name: string, values: Float64Array) {
    const scale = SCALES.find((s) =>
      values.every((v) => Number.isNaN(v) || (Math.abs(v * s) < 1e9 && Math.round(v * s) / s === v)),
    );
    if (scale === undefined) {
      const data = new Uint8Array(values.buffer, values.byteOffset, values.byteLength);
      this.add({ name, type: 'f64', length: values.length, bytes: data.byteLength }, data);
      return;
    }
    const ints = new Int32Array(values.length);
    let last = 0;
    for (let i = 0; i < values.length; i++) {
      if (Number.isNaN(values[i])) ints[i] = MISSING;
      else {
        const value = Math.round(values[i] * scale);
        ints[i] = value - last;
        last = value;
      }
    }
    const data = new Uint8Array(ints.buffer);
    this.add({ name, type: 'i32', length: values.length, bytes: data.byteLength, scale, delta: true }, data);
  }
  body() {
    const result = new Uint8Array(this.parts.reduce((sum, part) => sum + part.byteLength, 0));
    let offset = 0;
    for (const part of this.parts) {
      result.set(part, offset);
      offset += part.byteLength;
    }
    return result;
  }
}

export async function packCompact<Asset>(project: StoredProject, assets: Asset[], limit: number) {
  const { pointSets, curves, ...rest } = project;
  const points = pointSets.flatMap((set) => set.points);
  const nodes = curves.flatMap((curve) => curve.nodes);
  const index = new Map<string, Map<string, number>>();
  let count = 0;
  for (const set of pointSets) {
    const ids = new Map<string, number>();
    for (const point of set.points) ids.set(point.id, count++);
    index.set(set.id, ids);
  }
  const writer = new Writer();
  writer.strings(
    'point.id',
    points.map((p) => p.id),
  );
  writer.strings(
    'point.name',
    points.map((p) => p.name),
  );
  for (const axis of ['x', 'y', 'z'] as const)
    writer.numbers(
      `point.${axis}`,
      Float64Array.from(points, (p) => p[axis]),
    );
  writer.strings(
    'node.id',
    nodes.map((n) => n.id),
  );
  writer.numbers(
    'node.point',
    Float64Array.from(nodes, (n) => index.get(n.point!.setId)!.get(n.point!.pointId)!),
  );
  writer.bytes(
    'node.line',
    Uint8Array.from(nodes, (n) => (n.connection === 'line' ? 1 : 0)),
  );
  for (const key of NODE_NUMBERS)
    writer.numbers(
      `node.${key}`,
      Float64Array.from(nodes, (n) => n[key] ?? NaN),
    );
  const labels = [...new Set(nodes.flatMap((n) => (n.vessel === undefined ? [] : [n.vessel])))];
  const label = new Map(labels.map((name, i) => [name, i]));
  writer.numbers(
    'node.vessel',
    Float64Array.from(nodes, (n) => (n.vessel === undefined ? NaN : label.get(n.vessel)!)),
  );
  const metadata: CompactMetadata<Asset> = {
    document: {
      ...rest,
      pointSets: pointSets.map(({ points: list, ...set }) => ({ ...set, count: list.length })),
      curves: curves.map(({ nodes: list, ...curve }) => ({ ...curve, count: list.length })),
    },
    labels,
    columns: writer.columns,
    assets,
  };
  const text = new TextEncoder().encode(JSON.stringify(metadata));
  if (text.byteLength > limit) throw new Error('Project metadata exceeds 50 MB.');
  const [meta, body] = await Promise.all([
    pass(text, new CompressionStream('deflate')),
    pass(writer.body(), new CompressionStream('deflate')),
  ]);
  const header = new Uint8Array(16);
  header.set(new TextEncoder().encode(COMPACT_MAGIC));
  new DataView(header.buffer).setUint32(8, meta.byteLength, true);
  new DataView(header.buffer).setUint32(12, body.byteLength, true);
  return [header, meta, body];
}

// Returns the project without its assets, and where in the file they start.
export async function unpackCompact<Asset>(file: Blob, limit: number) {
  const header = new DataView(await file.slice(0, 16).arrayBuffer());
  if (header.byteLength !== 16) throw new Error('Incomplete MVCAD file.');
  const metaBytes = header.getUint32(8, true),
    bodyBytes = header.getUint32(12, true),
    offset = 16 + metaBytes + bodyBytes;
  if (!metaBytes || metaBytes > limit || offset > file.size) throw new Error('Invalid MVCAD file header.');
  const read = async (start: number, end: number, max: number) =>
    pass(new Uint8Array(await file.slice(start, end).arrayBuffer()), new DecompressionStream('deflate'), max);
  const metadata = JSON.parse(
    new TextDecoder().decode(await read(16, 16 + metaBytes, limit)),
  ) as CompactMetadata<Asset>;
  const { document, labels, columns, assets } = metadata ?? {};
  if (
    !document ||
    ![document.pointSets, document.curves, labels, columns, assets].every(Array.isArray) ||
    columns.length > 100 ||
    columns.some(
      (c) =>
        !c ||
        !Number.isSafeInteger(c.length) ||
        c.length < 0 ||
        c.length > MAX_BODY / 4 ||
        !Number.isSafeInteger(c.bytes) ||
        c.bytes < 0,
    )
  )
    throw new Error('Invalid MVCAD project.');
  const size = columns.reduce((sum, c) => sum + c.bytes, 0);
  if (size > MAX_BODY) throw new Error('Invalid MVCAD project.');
  const body = bodyBytes ? await read(16 + metaBytes, offset, size) : new Uint8Array();
  if (body.byteLength !== size) throw new Error('Invalid or incomplete MVCAD project data.');
  const starts = new Map<string, number>();
  let at = 0;
  for (const column of columns) {
    starts.set(column.name, at);
    at += column.bytes;
  }
  const get = (name: string, length: number) => {
    const column = columns.find((c) => c.name === name);
    if (!column || column.length !== length) throw new Error('Invalid MVCAD project columns.');
    const start = starts.get(name)!;
    return { column, data: body.slice(start, start + column.bytes) };
  };
  const strings = (name: string, length: number): string[] => {
    const { column, data } = get(name, length);
    if (column.type === 'sequence')
      return Array.from({ length }, (_, i) => column.prefix + (column.first + i));
    const values = JSON.parse(new TextDecoder().decode(data));
    if (!Array.isArray(values) || values.length !== length) throw new Error('Invalid MVCAD project columns.');
    return values;
  };
  const numbers = (name: string, length: number): Float64Array => {
    const { column, data } = get(name, length);
    if (column.type === 'f64' && column.bytes === length * 8) return new Float64Array(data.buffer);
    if (column.type !== 'i32' || column.bytes !== length * 4 || !column.scale)
      throw new Error('Invalid MVCAD project columns.');
    const ints = new Int32Array(data.buffer),
      result = new Float64Array(length);
    let last = 0;
    for (let i = 0; i < length; i++) {
      if (ints[i] === MISSING) result[i] = NaN;
      else result[i] = (last += ints[i]) / column.scale;
    }
    return result;
  };
  const total = (list: { count: number }[]) => {
    if (list.some((item) => !item || !Number.isSafeInteger(item.count) || item.count < 0))
      throw new Error('Invalid MVCAD project.');
    return list.reduce((sum, item) => sum + item.count, 0);
  };
  const np = total(document.pointSets),
    nn = total(document.curves);
  const ids = strings('point.id', np),
    names = strings('point.name', np),
    [x, y, z] = ['x', 'y', 'z'].map((axis) => numbers(`point.${axis}`, np));
  let i = 0;
  const owner: string[] = new Array(np);
  const pointSets = document.pointSets.map(({ count, ...set }) => {
    const points: DatumPoint[] = new Array(count);
    for (let k = 0; k < count; k++, i++) {
      points[k] = { id: ids[i], name: names[i], x: x[i], y: y[i], z: z[i] };
      owner[i] = set.id;
    }
    return { ...set, points };
  });
  const nodeIds = strings('node.id', nn),
    point = numbers('node.point', nn),
    line = get('node.line', nn).data,
    vessel = numbers('node.vessel', nn),
    values = NODE_NUMBERS.map((key) => [key, numbers(`node.${key}`, nn)] as const);
  if (line.length !== nn || point.some((p) => !(p >= 0 && p < np)))
    throw new Error('Invalid MVCAD project columns.');
  i = 0;
  const curves = document.curves.map(({ count, ...curve }) => {
    const nodes: CurveNode[] = new Array(count);
    for (let k = 0; k < count; k++, i++) {
      const node: CurveNode = {
        id: nodeIds[i],
        point: { setId: owner[point[i]], pointId: ids[point[i]] },
        connection: line[i] ? 'line' : 'spline',
      };
      for (const [key, column] of values) if (!Number.isNaN(column[i])) node[key] = column[i];
      if (!Number.isNaN(vessel[i])) node.vessel = labels[vessel[i]];
      nodes[k] = node;
    }
    return { ...curve, nodes };
  });
  return { project: { ...document, pointSets, curves } as StoredProject, assets, offset };
}
