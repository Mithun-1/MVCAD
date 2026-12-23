// The human's flags: review/flags.json in the case folder (docs/CASE_FORMAT.md). The viewer writes them, the
// agent reads and answers them:
//   node mvcad.mjs flags <case>                          open flags, with what is at each point; marks them seen
//   node mvcad.mjs flags <case> --working ID             start on one
//   node mvcad.mjs flags <case> --reply ID "text"        answer one and mark it addressed
import { existsSync, readFileSync, statSync } from 'node:fs';
import { mkdir, rename, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';

export const FLAGS_FILE = 'review/flags.json';
const OLD_FILE = 'review/comments.json'; // where cases made before kit 0.3 keep them
export const FLAG_STATUS = ['open', 'addressed', 'wontfix', 'resolved'];
const now = () => new Date().toISOString().replace(/\.\d+Z$/, 'Z');
const isObject = (v) => !!v && typeof v === 'object' && !Array.isArray(v);

// { flags: [...] }, other fields kept. A case from before 0.3 is read from its comments.json; the first write
// makes flags.json.
export function readFlags(dir) {
  const read = (name) => {
    const text = readFileSync(join(dir, name), 'utf8').replace(/^\uFEFF/, '');
    const data = JSON.parse(text);
    if (!isObject(data)) throw new Error(`${name} must be an object`);
    return data;
  };
  if (existsSync(join(dir, FLAGS_FILE))) {
    const data = read(FLAGS_FILE);
    if (!Array.isArray(data.flags)) data.flags = [];
    return data;
  }
  if (existsSync(join(dir, OLD_FILE))) {
    const { comments, ...rest } = read(OLD_FILE);
    return { ...rest, flags: Array.isArray(comments) ? comments : [] };
  }
  return { flags: [] };
}

const mtime = (path) => (existsSync(path) ? statSync(path).mtimeMs : null);

// Read, change, write: again when the viewer wrote the file meanwhile.
export async function editFlags(dir, change) {
  const path = join(dir, FLAGS_FILE);
  for (let attempt = 0; attempt < 10; attempt++) {
    const before = mtime(path);
    const data = readFlags(dir);
    const result = change(data);
    await mkdir(dirname(path), { recursive: true });
    const tmp = `${path}.${process.pid}.${Date.now()}.tmp`;
    await writeFile(tmp, JSON.stringify(data, null, 2) + '\n');
    if (mtime(path) === before) {
      await rename(tmp, path);
      return result;
    }
    await new Promise((done) => setTimeout(done, 50));
  }
  throw new Error(`${FLAGS_FILE} keeps changing; try again`);
}

// The human sees both in the viewer: `seen` when the agent has read the flag, `working` while it is on it.
export async function markSeen(dir, ids) {
  const fresh = (data) => data.flags.filter((f) => ids.includes(f?.id) && f.status === 'open' && !f.seen);
  if (fresh(readFlags(dir)).length) await editFlags(dir, (data) => fresh(data).forEach((f) => (f.seen = now())));
}
export function startFlag(dir, id) {
  return editFlags(dir, (data) => {
    const flag = data.flags.find((f) => f?.id === id);
    if (!flag) throw new Error(`No flag ${id} in ${FLAGS_FILE}`);
    if (flag.status === 'resolved') throw new Error(`The human has resolved ${id}.`);
    flag.status = 'open';
    flag.working = now();
    flag.seen ??= flag.working;
    return flag;
  });
}

export function replyFlag(dir, id, text, status = 'addressed') {
  if (!text?.trim()) throw new Error('Say what you changed: flags <case> --reply ID "text"');
  if (!['open', 'addressed', 'wontfix'].includes(status))
    throw new Error('--status must be addressed, wontfix or open. Only the human resolves a flag, in the viewer.');
  return editFlags(dir, (data) => {
    const flag = data.flags.find((f) => f?.id === id);
    if (!flag) throw new Error(`No flag ${id} in ${FLAGS_FILE}`);
    (flag.replies ??= []).push({ author: 'agent', created: now(), text: text.trim() });
    flag.status = status;
    flag.seen ??= now();
    delete flag.working;
    flag.updated = now();
    return flag;
  });
}

// What the flagged stage has at the point: the segment, and the junction when one is close.
export function whatIsThere(dir, flag, cache = new Map()) {
  if (!flag.stage || !Array.isArray(flag.position)) return null;
  if (!cache.has(flag.stage)) {
    let stage = null;
    try {
      const list = JSON.parse(readFileSync(join(dir, 'stages', 'stages.json'), 'utf8')).stages;
      const entry = list.find((s) => s.id === flag.stage);
      if (entry?.kind === 'centerlines' && entry.file) stage = JSON.parse(readFileSync(join(dir, 'stages', entry.file), 'utf8'));
    } catch {}
    cache.set(flag.stage, stage);
  }
  const data = cache.get(flag.stage);
  if (!Array.isArray(data?.segments) || !Array.isArray(data.points)) return null;
  const at = (i) => data.points.slice(3 * i, 3 * i + 3);
  const far = (i) => Math.hypot(...at(i).map((v, k) => v - flag.position[k]));
  const out = {};
  const seg = data.segments.find((s) => s.id === flag.segment);
  if (seg) {
    let k = 0;
    seg.p.forEach((i, j) => far(i) < far(seg.p[k]) && (k = j));
    const d = seg.dp?.[k] ?? seg.d;
    Object.assign(out, { segment: seg.id, label: seg.label ?? null, diameter: d === undefined || d === null ? null : Math.round(d * 100) / 100, flag: seg.flag ?? null });
  }
  const uses = new Map();
  for (const s of data.segments) for (const i of new Set(s.p)) uses.set(i, [...(uses.get(i) ?? []), s.id]);
  let best = null;
  for (const [i, ids] of uses) if (ids.length > 1 && (!best || far(i) < best.distance)) best = { distance: far(i), at: at(i), segments: ids };
  if (best && best.distance < 10) out.junction = { ...best, distance: Math.round(best.distance * 10) / 10 };
  return out;
}

export function describeFlags(dir, flags) {
  const cache = new Map();
  const xyz = (p) => p.map((v) => Math.round(v * 100) / 100).join(', ');
  return flags.map((f) => {
    const there = whatIsThere(dir, f, cache);
    const lines = [`${f.id}  ${f.status}  ${f.created ?? ''}${f.author && f.author !== 'human' ? `  by ${f.author}` : ''}`];
    if (f.working) lines.push(`an agent started on it ${f.working}`);
    if (Array.isArray(f.position)) lines.push(`at [${xyz(f.position)}] µm, model frame (use it as is in an edit file with "frame": "model")`);
    const where = [f.stage && `stage ${f.stage}`, f.panel && `clicked in the ${f.panel} view`, f.slice && `slice ${f.slice.index} (${f.slice.axis}, from 0)`].filter(Boolean);
    if (where.length) lines.push(where.join(', '));
    if (there?.segment !== undefined)
      lines.push(`segment ${there.segment}${there.label ? `, label ${there.label}` : ''}${there.diameter ? `, ${there.diameter} µm wide` : ''}${there.flag ? `, stage note "${there.flag}"` : ''}`);
    else if (f.segment !== null && f.segment !== undefined) lines.push(`segment ${f.segment}`);
    if (there?.junction) lines.push(`${there.junction.distance} µm from the junction of segments ${there.junction.segments.join(', ')} at [${xyz(there.junction.at)}]`);
    if (f.edit)
      lines.push(
        f.edit.undone
          ? 'the human took this edit back: rebuild, so that the model is as before'
          : `EDIT made by the human, already saved in ${f.edit.file}: keep it, and rebuild from step ${f.edit.op === 'remove' ? '03' : '08'}`,
      );
    lines.push(f.text ? `${f.edit ? 'edit' : 'note'}: ${f.text}` : 'no note: check this place against the image');
    for (const r of f.replies ?? []) lines.push(`${r.author ?? '?'} replied: ${r.text}`);
    return lines.join('\n  ');
  });
}

// `node mvcad.mjs flags`
export async function flagsCommand(dir, { reply, working, text, status, all, json, wait, timeout } = {}) {
  if (working) {
    const flag = await startFlag(dir, working);
    return console.log(`${flag.id}: the human sees that you are working on it. Answer it with --reply when it is done.`);
  }
  if (reply) {
    const flag = await replyFlag(dir, reply, text, status);
    return console.log(`${flag.id} is now ${flag.status}. The human sees the reply in the viewer and resolves it.`);
  }
  const pick = () => readFlags(dir).flags.filter((f) => all || f?.status === 'open');
  let flags = pick();
  const end = Date.now() + (timeout ?? Infinity) * 1000;
  while (wait && !flags.length && Date.now() < end) {
    await new Promise((done) => setTimeout(done, 1000));
    try {
      flags = pick();
    } catch {} // caught mid-write: look again
  }
  await markSeen(dir, flags.map((f) => f.id));
  if (json) return console.log(JSON.stringify(flags.map((f) => ({ ...f, there: whatIsThere(dir, f) })), null, 2));
  if (!flags.length) return console.log(all ? 'No flags yet.' : 'No open flags.');
  console.log(`${flags.length} ${all ? '' : 'open '}flag(s) in ${FLAGS_FILE}\n`);
  console.log(describeFlags(dir, flags).join('\n\n'));
  console.log(
    '\nFor each one: say that you start on it, compare the place with the image, fix the cause (usually an edit file in' +
      '\nedits/, see "Resolving flags" in docs/HOW_TO_BUILD_GEOMETRY.md), rebuild from the step it affects, look at the' +
      '\nresult, then answer:' +
      '\n  node mvcad.mjs flags <case> --working ID' +
      '\n  node mvcad.mjs flags <case> --reply ID "what you changed and where"' +
      '\n  node mvcad.mjs flags <case> --reply ID "why it stays" --status wontfix',
  );
}
