// Case folders: the contract between agents, the CLI and the viewer (docs/CASE_FORMAT.md).
//   initCase   make the folder skeleton and case.json
//   checkCase  validate the case files, with readable messages
//   buildCase  full-fidelity build of the case model into model/full, with build_status.json
import { spawn } from 'node:child_process';
import { closeSync, createReadStream, createWriteStream, existsSync, openSync, readFileSync } from 'node:fs';
import { copyFile, mkdir, readdir, rename, rm, writeFile } from 'node:fs/promises';
import { basename, dirname, isAbsolute, join, normalize, relative, resolve, sep } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { FLAG_STATUS, FLAGS_FILE, readFlags } from './flags.mjs';
import { networkInput } from './networkInput.mjs';
import { buildNetwork, kernel, openProject } from './network.mjs';

const cli = join(dirname(fileURLToPath(import.meta.url)), '..', 'mvcad.mjs');
const STAGE_KINDS = ['centerlines', 'points', 'mesh', 'image'];
const STAGE_STATUS = ['pending', 'running', 'done', 'failed'];
const BUILD_STATES = ['idle', 'running', 'done', 'failed'];
const FACES = ['xmin', 'xmax', 'ymin', 'ymax', 'zmin', 'zmax'];
const LAB_MAX_MESH = 0.4056;
const now = () => new Date().toISOString().replace(/\.\d+Z$/, 'Z');

// Write through a temporary file, so a reader never sees half a file.
export async function writeJson(path, value) {
  await mkdir(dirname(path), { recursive: true });
  const tmp = `${path}.${process.pid}.${Date.now()}.tmp`;
  await writeFile(tmp, stringify(value));
  await rename(tmp, path);
}
// Two-space JSON with short lists of numbers or strings on one line, so people can read the case files.
export const stringify = (value) =>
  JSON.stringify(value, null, 2).replace(
    /\[\s+([^[\]{}]*?)\s+\]/g,
    (_, inner) => `[${inner.split(/,\s+/).join(', ')}]`,
  ) + '\n';
const readJson = (path) => JSON.parse(readFileSync(path, 'utf8'));
// Mesh names follow `<Name>_Mesh` (lab rule 10); keep them to safe file name characters.
export const meshName = (name) => String(name || 'Model').replace(/[^A-Za-z0-9_.-]+/g, '_');

export function defaultCase(name) {
  return {
    schema: 1,
    name,
    description: '',
    units: 'um',
    domain: null,
    Lstar_um: null,
    grid: null,
    mesh: { size_um: 0.385 },
    frame: null,
    model: null,
  };
}

export async function initCase(folder, { name, model } = {}) {
  const dir = resolve(folder);
  const file = join(dir, 'case.json');
  const existed = existsSync(file);
  for (const sub of ['reference/stack', 'stages', 'views', 'review', 'model/full'])
    await mkdir(join(dir, sub), { recursive: true });
  const blank = async (path, value) => existsSync(join(dir, path)) || writeJson(join(dir, path), value);
  await blank('stages/stages.json', { stages: [] });
  await blank('reference/references.json', { items: [] });
  await blank(FLAGS_FILE, readFlags(dir)); // takes over the comments.json of an older case
  await blank('model/full/build_status.json', { state: 'idle' });
  const data = existed ? readJson(file) : defaultCase(name || basename(dir));
  if (name) data.name = name;
  if (model) {
    const doc = await openProject(model);
    const target = join(dir, 'model', basename(model));
    if (resolve(model) !== target) await copyFile(model, target);
    data.model = `model/${basename(model)}`;
    const { box } = networkInput(doc);
    data.domain = { min: [0, 0, 0], max: box };
    if (!data.name) data.name = doc.name;
  }
  await writeJson(file, data);
  return { dir, created: !existed, case: data };
}

// ---------------------------------------------------------------------------------------------------------
// check

class Report {
  items = [];
  error(file, message) {
    this.items.push({ level: 'error', file, message });
  }
  warn(file, message) {
    this.items.push({ level: 'warning', file, message });
  }
  get errors() {
    return this.items.filter((i) => i.level === 'error').length;
  }
  get warnings() {
    return this.items.filter((i) => i.level === 'warning').length;
  }
}
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const isVec3 = (v) => Array.isArray(v) && v.length === 3 && v.every(isNum);
const isMatrix34 = (m) =>
  Array.isArray(m) && m.length === 3 && m.every((r) => Array.isArray(r) && r.length === 4 && r.every(isNum));
const isObject = (v) => !!v && typeof v === 'object' && !Array.isArray(v);
const isInt = (v) => Number.isInteger(v);

// A file named in a case file must be a relative path inside the case folder.
function inside(dir, base, path) {
  if (typeof path !== 'string' || !path || isAbsolute(path) || /^[a-zA-Z]:/.test(path)) return null;
  const full = normalize(join(base, path));
  const rel = relative(dir, full);
  return rel.startsWith('..') || isAbsolute(rel) || rel.split(sep).includes('..') ? null : full;
}
function load(report, dir, name, { required = true } = {}) {
  const path = join(dir, name);
  if (!existsSync(path)) {
    if (required) report.error(name, 'missing');
    return undefined;
  }
  try {
    return readJson(path);
  } catch (error) {
    report.error(name, `not valid JSON: ${error.message}`);
    return undefined;
  }
}

export function checkCaseJson(report, c, file = 'case.json') {
  if (!isObject(c)) return report.error(file, 'must be a JSON object');
  if (c.schema !== 1) report.error(file, `schema must be 1 (found ${JSON.stringify(c.schema)})`);
  if (typeof c.name !== 'string' || !c.name.trim()) report.error(file, 'name must be a non-empty string');
  if (c.units !== undefined && c.units !== 'um')
    report.error(file, 'units must be "um": all lengths are in µm');
  const d = c.domain;
  if (d === null || d === undefined)
    report.warn(file, 'domain is not set yet. The human sets it in the Domain panel of the viewer; the full build needs it');
  else if (!isObject(d) || !isVec3(d.min) || !isVec3(d.max))
    report.error(file, 'domain must be { "min": [x, y, z], "max": [x, y, z] } in µm');
  else if (d.max.some((v, i) => v <= d.min[i]))
    report.error(file, 'domain.max must be larger than domain.min on every axis');
  else {
    const size = d.max.map((v, i) => v - d.min[i]);
    if (!(size[1] <= size[0] && size[1] <= size[2]))
      report.warn(file, `lab rule 7: the shortest side should be y (domain is ${size.join(' x ')} µm)`);
    if (d.min.some((v) => v !== 0))
      report.error(
        file,
        'domain.min must be [0, 0, 0]: the kernel cuts the network at 0 and at domain.max, so put the model frame origin at the domain corner',
      );
  }
  if (c.Lstar_um !== null && c.Lstar_um !== undefined && !(isNum(c.Lstar_um) && c.Lstar_um > 0))
    report.error(file, 'Lstar_um must be a positive number in µm, or null until it is set');
  if (c.Lstar_um === null || c.Lstar_um === undefined)
    report.warn(file, 'Lstar_um is not set: the full build will not write MyGeom_nondim.dat');
  const size = c.mesh?.size_um;
  if (!isObject(c.mesh) || !(isNum(size) && size > 0))
    report.error(file, 'mesh.size_um must be a positive number (mean triangle side, µm)');
  else if (size > LAB_MAX_MESH)
    report.warn(file, `lab rule 8: mesh.size_um ${size} is above the lab's maximum of ${LAB_MAX_MESH} µm`);
  if (c.grid !== null && c.grid !== undefined) {
    const g = c.grid;
    if (!isObject(g) || !(isNum(g.dx_um) && g.dx_um > 0))
      report.error(file, 'grid.dx_um must be a positive number');
    else if (isObject(d) && isVec3(d.min) && isVec3(d.max)) {
      const cells = d.max.map((v, i) => (v - d.min[i]) / g.dx_um);
      cells.forEach((n, i) => {
        if (Math.abs(n - Math.round(n)) > 1e-6)
          report.error(
            file,
            `grid: the domain ${'xyz'[i]} side (${d.max[i] - d.min[i]} µm) is ${n.toFixed(4)} cells of ${g.dx_um} µm, not a whole number`,
          );
      });
      if (g.N !== undefined) {
        if (!Array.isArray(g.N) || g.N.length !== 3 || !g.N.every((n) => isInt(n) && n > 0))
          report.error(file, 'grid.N must be three positive whole numbers');
        else
          g.N.forEach((n, i) => {
            const whole = Math.round(cells[i]);
            if (n !== whole && n !== whole + 1)
              report.warn(
                file,
                `grid.N[${i}] is ${n}, but the side holds ${whole} cells (${whole + 1} grid points; the guide uses NY - 1 = Ly / dx)`,
              );
          });
      }
    }
  }
  if (c.output_dir !== null && c.output_dir !== undefined && (typeof c.output_dir !== 'string' || !c.output_dir.trim()))
    report.error(file, 'output_dir must be a folder path (relative to the case folder, or absolute), or null');
  if (c.frame !== null && c.frame !== undefined) {
    if (!isObject(c.frame)) report.error(file, 'frame must be an object');
    else if (c.frame.image_to_model !== undefined && !isMatrix34(c.frame.image_to_model))
      report.error(file, 'frame.image_to_model must be a 3 x 4 matrix of numbers');
    else if (c.frame.image_to_model) {
      const m = c.frame.image_to_model;
      const det =
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) -
        m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) +
        m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]);
      if (det < 0)
        report.warn(
          file,
          'frame.image_to_model is a mirror image (determinant < 0); the guide wants a rotation',
        );
    }
  }
  if (c.model !== null && c.model !== undefined && typeof c.model !== 'string')
    report.error(file, 'model must be the path of the .mvcad file, relative to the case folder');
}

function checkCenterlines(report, file, s) {
  if (!isObject(s)) return report.error(file, 'must be a JSON object');
  if (s.schema !== 1) report.error(file, 'schema must be 1');
  const p = s.points;
  if (!Array.isArray(p) || p.length % 3)
    return report.error(file, 'points must be a flat array [x0, y0, z0, x1, ...]');
  const n = p.length / 3;
  for (let i = 0; i < p.length; i++)
    if (!isNum(p[i])) return report.error(file, `points[${i}] is not a finite number`);
  if (!Array.isArray(s.segments)) return report.error(file, 'segments must be an array');
  const ids = new Set();
  let shown = 0;
  const bad = (message) => shown++ < 10 && report.error(file, message);
  s.segments.forEach((g, k) => {
    const where = `segments[${k}]${isObject(g) && g.id !== undefined ? ` (id ${g.id})` : ''}`;
    if (!isObject(g)) return bad(`${where} must be an object`);
    if (g.id === undefined || ids.has(g.id)) bad(`${where}: id missing or repeated`);
    ids.add(g.id);
    if (!Array.isArray(g.p) || g.p.length < 2 || !g.p.every((i) => isInt(i) && i >= 0 && i < n))
      bad(`${where}: p must list at least two point indices from 0 to ${n - 1}`);
    if (g.d !== undefined && g.d !== null && !(isNum(g.d) && g.d > 0))
      bad(`${where}: d must be a positive diameter`);
    if (
      g.dp !== undefined &&
      (!Array.isArray(g.dp) || g.dp.length !== g.p?.length || !g.dp.every((v) => isNum(v) && v >= 0))
    )
      bad(`${where}: dp must have one diameter per point of p`);
    if (g.label !== undefined && g.label !== null && !['A', 'V', 'C'].includes(g.label))
      bad(`${where}: label must be "A", "V", "C" or null`);
    if (g.flag !== undefined && g.flag !== null && typeof g.flag !== 'string')
      bad(`${where}: flag must be a string or null`);
  });
  if (shown > 10) report.error(file, `... and ${shown - 10} more segment problems`);
  if (
    s.junctions !== undefined &&
    (!Array.isArray(s.junctions) || !s.junctions.every((i) => isInt(i) && i >= 0 && i < n))
  )
    report.error(file, 'junctions must be point indices');
  if (s.openings !== undefined) {
    if (!Array.isArray(s.openings)) report.error(file, 'openings must be an array');
    else
      s.openings.forEach((o, k) => {
        if (!isObject(o) || !isInt(o.p) || o.p < 0 || o.p >= n)
          report.error(file, `openings[${k}].p must be a point index`);
        else if (o.face !== undefined && !FACES.includes(o.face))
          report.error(file, `openings[${k}].face must be one of ${FACES.join(', ')}`);
      });
  }
}

function checkStages(report, dir) {
  const data = load(report, dir, 'stages/stages.json');
  if (data === undefined) return new Set();
  if (!isObject(data) || !Array.isArray(data.stages)) {
    report.error('stages/stages.json', 'must be { "stages": [ ... ] }');
    return new Set();
  }
  const ids = new Set();
  data.stages.forEach((st, k) => {
    const where = `stages/stages.json stages[${k}]${st?.id ? ` (${st.id})` : ''}`;
    if (!isObject(st)) return report.error(where, 'must be an object');
    if (typeof st.id !== 'string' || !/^[A-Za-z0-9_.-]+$/.test(st.id))
      report.error(where, 'id must use letters, digits, _ . - only');
    else if (ids.has(st.id)) report.error(where, 'id is repeated');
    ids.add(st.id);
    if (typeof st.title !== 'string') report.warn(where, 'title is missing');
    if (!STAGE_KINDS.includes(st.kind)) report.error(where, `kind must be one of ${STAGE_KINDS.join(', ')}`);
    if (!STAGE_STATUS.includes(st.status))
      report.error(where, `status must be one of ${STAGE_STATUS.join(', ')}`);
    if (st.updated !== undefined && Number.isNaN(Date.parse(st.updated)))
      report.warn(where, 'updated is not an ISO time');
    if (st.stats !== undefined && !isObject(st.stats)) report.error(where, 'stats must be an object');
    if (st.role !== undefined && st.role !== 'comparison') report.error(where, 'role must be "comparison" or absent');
    // no file: a checklist-only step (an intermediate result the agent did not keep)
    if (st.file === undefined || st.file === null) return;
    const path = inside(dir, join(dir, 'stages'), st.file);
    if (!path) return report.error(where, `file "${st.file}" must be a relative path inside stages/`);
    if (!existsSync(path)) {
      if (st.status === 'done') report.error(where, `file stages/${st.file} does not exist`);
      return;
    }
    const name = relative(dir, path).split(sep).join('/');
    if (st.kind === 'centerlines' || st.kind === 'points') {
      let s;
      try {
        s = readJson(path);
      } catch (error) {
        return report.error(name, `not valid JSON: ${error.message}`);
      }
      if (st.kind === 'centerlines') checkCenterlines(report, name, s);
      else if (!isObject(s) || !Array.isArray(s.points) || s.points.length % 3 || !s.points.every(isNum))
        report.error(name, 'a points stage needs { "points": [x0, y0, z0, ...] }');
    } else if (st.kind === 'mesh' && !/\.(stl|glb)$/i.test(path))
      report.error(where, 'a mesh stage file must be .stl or .glb');
    else if (st.kind === 'image' && !/\.(png|jpe?g|webp)$/i.test(path))
      report.error(where, 'an image stage file must be .png, .jpg or .webp');
  });
  return ids;
}

function checkReferences(report, dir) {
  const name = 'reference/references.json';
  const data = load(report, dir, name);
  if (data === undefined) return new Set();
  if (!isObject(data) || !Array.isArray(data.items)) {
    report.error(name, 'must be { "items": [ ... ] }');
    return new Set();
  }
  const ids = new Set();
  data.items.forEach((item, k) => {
    const where = `${name} items[${k}]${item?.id ? ` (${item.id})` : ''}`;
    if (!isObject(item)) return report.error(where, 'must be an object');
    if (typeof item.id !== 'string' || !item.id) report.error(where, 'id is missing');
    else if (ids.has(item.id)) report.error(where, 'id is repeated');
    ids.add(item.id);
    if (!['stl', 'glb', 'stack', 'image', 'centerlines', 'points'].includes(item.kind))
      report.warn(where, `kind "${item.kind}" is not one the base viewer knows (stl, glb, stack)`);
    if (item.opacity !== undefined && !(isNum(item.opacity) && item.opacity >= 0 && item.opacity <= 1))
      report.error(where, 'opacity must be from 0 to 1');
    const path = inside(dir, join(dir, 'reference'), item.file);
    if (!path) return report.error(where, `file "${item.file}" must be a relative path inside reference/`);
    if (!existsSync(path)) return report.error(where, `file reference/${item.file} does not exist`);
    if (item.kind === 'stack') checkStack(report, dir, path);
  });
  return ids;
}

function checkStack(report, dir, path) {
  const name = relative(dir, path).split(sep).join('/');
  let s;
  try {
    s = readJson(path);
  } catch (error) {
    return report.error(name, `not valid JSON: ${error.message}`);
  }
  if (!isObject(s)) return report.error(name, 'must be an object');
  if (!(isInt(s.count) && s.count > 0)) report.error(name, 'count must be the number of slices');
  if (!(isInt(s.width) && s.width > 0 && isInt(s.height) && s.height > 0))
    report.error(name, 'width and height must be pixel counts');
  if (!Array.isArray(s.files) || s.files.length !== s.count)
    report.error(name, 'files must list one image per slice (count of them)');
  else {
    const missing = s.files.filter((f) => {
      const p = inside(dir, dirname(path), f);
      return !p || !existsSync(p);
    });
    if (missing.length) report.error(name, `${missing.length} slice images are missing, first ${missing[0]}`);
  }
  if (!isMatrix34(s.image_to_model))
    report.error(name, 'image_to_model must be a 3 x 4 matrix (pixel col,row,slice,1 -> model µm)');
  if (s.slice_axis_model !== undefined && !['x', 'y', 'z'].includes(s.slice_axis_model))
    report.error(name, 'slice_axis_model must be "x", "y" or "z"');
}

async function checkViews(report, dir, stages, references) {
  const folder = join(dir, 'views');
  if (!existsSync(folder)) return report.warn('views/', 'missing (no extra views)');
  for (const entry of await readdir(folder, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (!existsSync(join(folder, entry.name, 'index.html')))
        report.warn(`views/${entry.name}/`, 'a custom page folder needs index.html');
      continue;
    }
    if (!entry.name.endsWith('.json')) continue;
    const name = `views/${entry.name}`;
    const v = load(report, dir, name);
    if (v === undefined) continue;
    if (!isObject(v)) {
      report.error(name, 'must be an object');
      continue;
    }
    if (v.id !== entry.name.slice(0, -5))
      report.error(name, `id must be "${entry.name.slice(0, -5)}", the file name`);
    if (typeof v.title !== 'string') report.warn(name, 'title is missing');
    if (v.layout !== undefined && !['split', 'single', 'slice'].includes(v.layout))
      report.error(name, 'layout must be "split", "single" or "slice"');
    for (const side of ['left', 'right']) {
      const src = v[side]?.source;
      if (src === undefined) continue;
      const [kind, id] = String(src).split(':');
      if (kind === 'stage' ? !stages.has(id) : kind === 'reference' ? !references.has(id) : true)
        report.error(
          name,
          `${side}.source "${src}" must be stage:<id> or reference:<id> of an existing stage or reference`,
        );
    }
    if (
      v.camera !== undefined &&
      !(
        isObject(v.camera) &&
        ['target', 'position', 'up'].every((k) => v.camera[k] === undefined || isVec3(v.camera[k]))
      )
    )
      report.error(name, 'camera target, position and up must be [x, y, z]');
    if (
      v.clip !== undefined &&
      !(isObject(v.clip) && ['x', 'y', 'z'].includes(v.clip.axis) && isNum(v.clip.center))
    )
      report.error(name, 'clip must be { "axis": "x"|"y"|"z", "center": µm, "thickness": µm }');
    if (v.slice !== undefined && !(isObject(v.slice) && isInt(v.slice.index) && v.slice.index >= 0))
      report.error(name, 'slice.index must be a slice number');
    if (
      v.highlight?.points !== undefined &&
      !(Array.isArray(v.highlight.points) && v.highlight.points.every(isVec3))
    )
      report.error(name, 'highlight.points must be a list of [x, y, z]');
  }
}

function checkFlags(report, dir) {
  const name = FLAGS_FILE;
  let data;
  try {
    data = readFlags(dir);
  } catch (error) {
    return report.error(name, `not valid: ${error.message}`);
  }
  if (!existsSync(join(dir, name))) report.warn(name, 'missing: the viewer makes it with the first flag');
  const ids = new Set();
  data.flags.forEach((f, k) => {
    const where = `${name} flags[${k}]${f?.id ? ` (${f.id})` : ''}`;
    if (!isObject(f)) return report.error(where, 'must be an object');
    if (typeof f.id !== 'string' || !f.id) report.error(where, 'id is missing');
    else if (ids.has(f.id)) report.error(where, 'id is repeated');
    ids.add(f.id);
    if (!FLAG_STATUS.includes(f.status)) report.error(where, `status must be one of ${FLAG_STATUS.join(', ')}`);
    if (typeof f.text !== 'string') report.error(where, 'text is missing (it may be empty)');
    if (f.position !== undefined && f.position !== null && !isVec3(f.position))
      report.error(where, 'position must be [x, y, z]');
    if (
      f.replies !== undefined &&
      !(Array.isArray(f.replies) && f.replies.every((r) => isObject(r) && typeof r.text === 'string'))
    )
      report.error(where, 'replies must be a list of { "author", "created", "text" }');
  });
  const open = data.flags.filter((f) => f?.status === 'open').length;
  if (open) report.warn(name, `${open} open flag(s) waiting for the agent: node mvcad.mjs flags <case>`);
}

export async function checkCase(folder) {
  const dir = resolve(folder);
  const report = new Report();
  if (!existsSync(join(dir, 'case.json'))) {
    report.error(
      'case.json',
      `missing: ${dir} is not a case folder (make one with: node mvcad.mjs init ${folder})`,
    );
    return report;
  }
  const c = load(report, dir, 'case.json');
  if (c !== undefined) {
    checkCaseJson(report, c);
    if (typeof c.model === 'string') {
      const path = inside(dir, dir, c.model);
      if (!path)
        report.error('case.json', `model "${c.model}" must be a relative path inside the case folder`);
      else if (!existsSync(path)) report.error('case.json', `model ${c.model} does not exist`);
      else {
        try {
          const doc = await openProject(path);
          const mismatch = domainMismatch(c.domain, networkInput(doc).box);
          if (mismatch) report.error(c.model, mismatch);
        } catch (error) {
          report.error(c.model, error.message);
        }
      }
    } else report.warn('case.json', 'model is not set yet (the .mvcad the full build uses)');
  }
  const stages = checkStages(report, dir);
  const references = checkReferences(report, dir);
  await checkViews(report, dir, stages, references);
  checkFlags(report, dir);
  const status = load(report, dir, 'model/full/build_status.json', { required: false });
  if (status !== undefined && !BUILD_STATES.includes(status?.state))
    report.error('model/full/build_status.json', `state must be one of ${BUILD_STATES.join(', ')}`);
  return report;
}

// The case.json domain is what the human set in the Domain panel, and it wins. The kernel opens vessel ends
// that lie exactly on the faces of the project's box, so the .mvcad has to be made for that same box: a
// different one is an error, never quietly replaced.
export function domainMismatch(domain, box) {
  if (!isObject(domain) || !isVec3(domain.min) || !isVec3(domain.max)) return null;
  const size = domain.max.map((v, i) => v - domain.min[i]);
  if (domain.min.every((v) => v === 0) && size.every((v, i) => Math.abs(v - box[i]) < 1e-6)) return null;
  return (
    `the model's box is 0..[${box.join(', ')}] µm but case.json domain is [${domain.min.join(', ')}]..[${domain.max.join(', ')}] µm. ` +
    'The domain in case.json wins: rebuild the .mvcad for that domain (vessel ends flush with its faces), or set the domain back in the Domain panel.'
  );
}

// ---------------------------------------------------------------------------------------------------------
// build

const statusFile = (dir) => join(dir, 'model', 'full', 'build_status.json');
function readStatus(dir) {
  try {
    return readJson(statusFile(dir));
  } catch {
    return { state: 'idle' };
  }
}
const alive = (pid) => {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === 'EPERM';
  }
};

function prepare(dir) {
  const report = new Report();
  if (!existsSync(join(dir, 'case.json')))
    throw new Error(`${dir} has no case.json (make one with: node mvcad.mjs init)`);
  const c = readJson(join(dir, 'case.json'));
  checkCaseJson(report, c);
  if (!c.domain) report.error('case.json', 'domain is not set');
  if (typeof c.model !== 'string') report.error('case.json', 'model is not set');
  const errors = report.items.filter((i) => i.level === 'error');
  if (errors.length) throw new Error(errors.map((e) => `${e.file}: ${e.message}`).join('\n'));
  const model = inside(dir, dir, c.model);
  if (!model || !existsSync(model)) throw new Error(`case.json: model ${c.model} does not exist`);
  return { c, model };
}

// Where the full build writes its outputs: --out, else case.json output_dir, else model/full. A relative
// path is taken from the case folder. build_status.json and build.log always stay in model/full.
export function outputDir(dir, c, out) {
  const want = out ?? c.output_dir;
  return typeof want === 'string' && want.trim() ? resolve(dir, want.trim()) : join(dir, 'model', 'full');
}
// An output path as build_status.json records it: case-relative with / when inside the case, else absolute.
function recordPath(dir, path) {
  const rel = relative(dir, path);
  return rel && !rel.startsWith('..') && !isAbsolute(rel) ? rel.split(sep).join('/') : path;
}

export async function buildCase(folder, { size, threads, out, background = false, child = false } = {}) {
  const dir = resolve(folder);
  const { c, model } = prepare(dir);
  const full = join(dir, 'model', 'full');
  await mkdir(full, { recursive: true });
  const target = outputDir(dir, c, out);
  await mkdir(target, { recursive: true });
  const previous = readStatus(dir);
  if (previous.state === 'running' && previous.pid && previous.pid !== process.pid && alive(previous.pid))
    throw new Error(`A build of this case is already running (process ${previous.pid}).`);
  const log = join(full, 'build.log');
  const relLog = 'model/full/build.log';
  if (background) {
    // Running before the child starts, so a poll right after this returns sees it; the child then writes
    // its own status (with its pid) at every step.
    const status = {
      state: 'running',
      started: now(),
      finished: null,
      pid: null,
      log: relLog,
      outputs: {},
      summary: null,
      error: null,
      step: 'starting',
    };
    await writeJson(statusFile(dir), status);
    const fd = openSync(log, 'w');
    const args = [
      cli,
      'build',
      dir,
      '--child',
      ...(size ? ['--size', String(size)] : []),
      ...(threads ? ['--threads', String(threads)] : []),
      ...(out ? ['--out', target] : []),
    ];
    const proc = spawn(process.execPath, args, {
      detached: true,
      stdio: ['ignore', fd, fd],
      windowsHide: true,
    });
    proc.unref();
    closeSync(fd);
    status.pid = proc.pid;
    const current = readStatus(dir);
    if (current.state === 'running' && current.pid === null) await writeJson(statusFile(dir), status);
    return status;
  }
  const name = meshName(c.name);
  const at = (file) => recordPath(dir, join(target, file));
  const outputs = {
    tecplot: at('MyGeom.dat'),
    ...(c.Lstar_um ? { tecplot_nondim: at('MyGeom_nondim.dat') } : {}),
    mesh: at(`${name}_Mesh`),
    surf: at(`${name}.surf`),
    openings: at(`${name}_openings.csv`),
  };
  const abs = (path) => resolve(dir, path);
  const meshSize = size ?? c.mesh.size_um;
  const status = {
    state: 'running',
    started: now(),
    finished: null,
    pid: process.pid,
    log: relLog,
    outputs: {},
    summary: null,
    error: null,
    input: { model: c.model, domain: c.domain, Lstar_um: c.Lstar_um ?? null, size_um: meshSize, output_dir: recordPath(dir, target) },
    step: 'starting',
  };
  await writeJson(statusFile(dir), status);
  // In a background child the log is already its stdout.
  const file = child ? null : createWriteStream(log);
  const write = (text) => {
    process.stdout.write(text);
    file?.write(text);
  };
  let lastStatus = 0;
  try {
    write(
      `MVCAD full build of ${c.name}: ${c.model}, triangle size ${meshSize} µm, started ${status.started}\n`,
    );
    // No output of an earlier build is left to be mistaken for this one.
    write(`outputs go to ${target}\n`);
    for (const path of [...Object.values(outputs), at('MyGeom_nondim.dat')]) await rm(abs(path), { force: true });
    const doc = await openProject(model);
    const mismatch = domainMismatch(c.domain, networkInput(doc).box);
    if (mismatch) throw new Error(`${c.model}: ${mismatch}`);
    write(`kernel ${kernel()}\n`);
    status.step = 'meshing';
    await writeJson(statusFile(dir), status);
    const summary = await buildNetwork(doc, null, {
      size: meshSize,
      threads,
      inp: true,
      dat: true,
      surf: true,
      quiet: true,
      paths: {
        dat: abs(outputs.tecplot),
        inp: abs(outputs.mesh),
        surf: abs(outputs.surf),
        openings: abs(outputs.openings),
      },
      log: (text) => {
        write(text);
        const lines = text.trim().split('\n');
        status.step = lines.at(-1).trim();
        if (Date.now() - lastStatus > 1000) {
          lastStatus = Date.now();
          writeJson(statusFile(dir), status).catch(() => {});
        }
      },
    });
    if (c.Lstar_um) {
      status.step = `writing MyGeom_nondim.dat (coordinates / ${c.Lstar_um} µm)`;
      await writeJson(statusFile(dir), status);
      write(`${status.step}\n`);
      await scaleTecplot(abs(outputs.tecplot), abs(outputs.tecplot_nondim), c.Lstar_um);
    }
    write(JSON.stringify(summary) + '\n');
    Object.assign(status, { state: 'done', finished: now(), outputs, summary, step: 'done' });
    await writeJson(statusFile(dir), status);
    return status;
  } catch (error) {
    write(`build failed: ${error.message}\n`);
    Object.assign(status, { state: 'failed', finished: now(), error: error.message, step: 'failed' });
    await writeJson(statusFile(dir), status);
    throw error;
  } finally {
    if (file) await new Promise((done) => file.end(done));
  }
}

// C printf("%.12e"): JavaScript writes the exponent without padding.
const e12 = (v) => v.toExponential(12).replace(/e([+-])(\d)$/, 'e$10$2');

// MyGeom.dat with the node coordinates divided by L*; the connectivity is copied as is.
export async function scaleTecplot(source, target, lstar) {
  const input = createInterface({ input: createReadStream(source), crlfDelay: Infinity });
  const tmp = `${target}.tmp`;
  const out = createWriteStream(tmp);
  let line = 0,
    nodes = -1,
    buffer = [];
  const flush = async () => {
    if (!out.write(buffer.join(''))) await new Promise((done) => out.once('drain', done));
    buffer = [];
  };
  for await (const text of input) {
    line++;
    if (nodes < 0 || line <= 4) {
      if (text.startsWith('TITLE')) buffer.push(text.replace(/"\s*$/, ` (x / L*, L* = ${lstar} um)"`) + '\n');
      else buffer.push(text + '\n');
      const m = /^ZONE N=(\d+)/.exec(text);
      if (m) nodes = Number(m[1]);
      continue;
    }
    if (line - 4 <= nodes) {
      const v = text.split(' ');
      v[0] = e12(Number(v[0]) / lstar);
      v[1] = e12(Number(v[1]) / lstar);
      v[2] = e12(Number(v[2]) / lstar);
      buffer.push(v.join(' ') + '\n');
    } else buffer.push(text + '\n');
    if (buffer.length >= 4096) await flush();
  }
  await flush();
  await new Promise((done, fail) => out.end((error) => (error ? fail(error) : done())));
  await rename(tmp, target);
}
