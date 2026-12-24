// The human's edits from the viewer's Edits section: a new diameter for a vessel, or a vessel removed. Each one is
// saved twice: where the pipeline reads it on every rebuild, and as a flag with an `edit`, which tells the agent.
//   remove     edits/NN_human.json     {"op": "delete", "whole": true, "at": P}   applied by step 03, in number order
//   diameter   edits/diameters.json    {"at": P, "d": um}             applied by step 08
import { randomBytes } from 'node:crypto';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { rm } from 'node:fs/promises';
import { join } from 'node:path';
import { writeJson } from './case.mjs';
import { editFlags, nextNumber, readFlags } from './flags.mjs';

const DIAMETERS = 'edits/diameters.json';
const point = (p) => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite);
const um = (v) => `${Math.round(v * 100) / 100} µm`;
const id = () => `f_${new Date().toISOString().replace(/[-:]/g, '').slice(0, 15)}_${randomBytes(2).toString('hex')}`;

function readList(dir, file, key) {
  const path = join(dir, file);
  const data = existsSync(path) ? JSON.parse(readFileSync(path, 'utf8').replace(/^\uFEFF/, '')) : { frame: 'model' };
  if (data.frame !== 'model' || (data[key] !== undefined && !Array.isArray(data[key]))) throw new Error(`${file} must have "frame": "model" and a list "${key}"`);
  data[key] ??= [];
  return data;
}

// The newest NN_human.json, or the next number when other edits came after it: edits are applied in the order in
// which they were made.
function removalFile(dir) {
  const files = existsSync(join(dir, 'edits')) ? readdirSync(join(dir, 'edits')).filter((f) => /^\d.*\.json$/.test(f)).sort() : [];
  const last = files.at(-1);
  if (last && /^\d+_human\.json$/.test(last)) return `edits/${last}`;
  const number = Math.max(0, ...files.map((f) => parseInt(f, 10))) + 1;
  return `edits/${String(number).padStart(2, '0')}_human.json`;
}

// {op: "remove" | "diameter", stage, segment, position: [x, y, z] on the vessel, d, was, label, ends: [{at, segments, opening}]}
export function checkEdit(body) {
  if (!['remove', 'diameter'].includes(body?.op)) return 'op must be remove or diameter.';
  if (typeof body.stage !== 'string' || !['string', 'number'].includes(typeof body.segment)) return 'stage and segment are needed.';
  if (!point(body.position)) return 'position must be [x, y, z].';
  if (body.op === 'diameter' && !(Number.isFinite(body.d) && body.d >= 1 && body.d <= 200)) return 'The diameter must be 1 to 200 µm.';
  if (body.ends !== undefined && !(Array.isArray(body.ends) && body.ends.every((e) => point(e?.at) && Array.isArray(e.segments)))) return 'ends must be a list of {at, segments}.';
  return null;
}

function describe({ op, segment, label, d, was, ends = [] }) {
  if (op === 'diameter') return `Set the diameter of segment ${segment} to ${um(d)}${was ? ` (was ${um(was)})` : ''}.`;
  const what = [label && `label ${label}`, was && um(was)].filter(Boolean).join(', ');
  const met = ends.map((e) => {
    const at = `[${e.at.map((v) => Math.round(v * 10) / 10).join(', ')}]`;
    if (e.segments.length) return `At ${at} it met segment${e.segments.length > 1 ? 's' : ''} ${e.segments.join(', ')}.`;
    return e.opening ? `Its end at ${at} was an opening.` : `Its end at ${at} was free.`;
  });
  return [`Removed segment ${segment}${what ? ` (${what})` : ''}.`, ...met, ...(ends.some((e) => e.segments.length) ? ['Check whether those vessels have to change now.'] : [])].join(' ');
}

export async function addEdit(dir, body) {
  const now = new Date().toISOString();
  const { op, stage, segment, position } = body;
  // a second new diameter for the same vessel replaces the first one, as long as the agent has not answered it
  const old = op === 'diameter' && readFlags(dir).flags.find((f) => f?.edit?.op === op && !f.edit.undone && f.status === 'open' && f.stage === stage && f.segment === segment);
  const flagId = old ? old.id : id();
  const was = old ? old.edit.was : (body.was ?? null);
  const edit = { op, ...(op === 'diameter' ? { d: body.d } : { ends: body.ends ?? [] }), was, changed: now, file: op === 'diameter' ? DIAMETERS : removalFile(dir) };
  const text = describe({ ...body, was });

  const key = op === 'diameter' ? 'segments' : 'edits';
  const data = readList(dir, edit.file, key);
  data[key] = data[key].filter((e) => e.flag !== flagId);
  data[key].push(op === 'diameter' ? { at: position, d: body.d, flag: flagId, why: text } : { op: 'delete', whole: true, at: position, flag: flagId, why: text });
  await writeJson(join(dir, edit.file), data);

  return editFlags(dir, (all) => {
    let flag = all.flags.find((f) => f?.id === flagId);
    if (!flag) all.flags.push((flag = { id: flagId, n: nextNumber(all), created: now, author: 'human', status: 'open', panel: 'model', stage, segment, replies: [] }));
    Object.assign(flag, { position, text, edit, updated: now });
    delete flag.seen;
    return flag;
  });
}

// Takes the edit out of the pipeline's file. An agent that has read it is told; otherwise nothing is left of it.
export async function undoEdit(dir, flagId) {
  const flag = readFlags(dir).flags.find((f) => f?.id === flagId);
  if (!flag?.edit || flag.edit.undone) return null;
  const { op, file } = flag.edit,
    key = op === 'diameter' ? 'segments' : 'edits';
  if (existsSync(join(dir, file))) {
    const data = readList(dir, file, key);
    data[key] = data[key].filter((e) => e.flag !== flagId);
    if (data[key].length) await writeJson(join(dir, file), data);
    else await rm(join(dir, file));
  }
  return editFlags(dir, (all) => {
    const i = all.flags.findIndex((f) => f?.id === flagId),
      f = all.flags[i];
    if (!f.seen && f.status === 'open') return all.flags.splice(i, 1)[0];
    const now = new Date().toISOString();
    f.edit.undone = now;
    (f.replies ??= []).push({ author: 'human', created: now, text: op === 'remove' ? 'Undone: the vessel stays.' : `Undone: back to ${f.edit.was ? um(f.edit.was) : 'the fitted diameter'}.` });
    f.status = 'open';
    f.updated = now;
    delete f.seen;
    delete f.working;
    return f;
  });
}
