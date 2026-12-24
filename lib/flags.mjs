// The human's flags: review/flags.json in the case folder (docs/CASE_FORMAT.md). The viewer writes them, the
// agent reads and answers them:
//   node mvcad.mjs flags <case>                          open flags, with what is at each point; marks them seen
//   node mvcad.mjs flags <case> --working ID             start on one
//   node mvcad.mjs flags <case> --resolve ID "text"      fixed: say what changed, and the flag is resolved
//   node mvcad.mjs flags <case> --reply ID "text"        needs the human: ask or explain, and it waits for them
// ID is the flag's number (12 or #12) or its id. Every flag has a number `n`, 1, 2, 3, ... in the order they were made,
// and a note or reply that says #12 refers to flag 12.
import { existsSync, readFileSync, statSync } from 'node:fs';
import { mkdir, rename, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';

export const FLAGS_FILE = 'review/flags.json';
const OLD_FILE = 'review/comments.json'; // where cases made before kit 0.3 keep them
// `addressed` is the "Needs you" stage: the agent answered and waits for the human. `wontfix` is resolved, kept as is.
export const FLAG_STATUS = ['open', 'addressed', 'wontfix', 'resolved'];
const ALIASES = { needs_you: 'addressed', 'needs-you': 'addressed', needsyou: 'addressed' };
export const statusOf = (s) => ALIASES[String(s ?? '').toLowerCase()] ?? s;
export const isClosed = (f) => f?.status === 'resolved' || f?.status === 'wontfix';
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
    return numberFlags(data);
  }
  if (existsSync(join(dir, OLD_FILE))) {
    const { comments, ...rest } = read(OLD_FILE);
    return numberFlags({ ...rest, flags: Array.isArray(comments) ? comments : [] });
  }
  return { flags: [] };
}

const isNumber = (n) => Number.isInteger(n) && n > 0;
// Flags from before numbers get theirs in file order, after the highest one in use; the next write keeps them.
export function numberFlags(data) {
  let top = Math.max(0, ...data.flags.map((f) => (isNumber(f?.n) ? f.n : 0)));
  const used = new Set();
  for (const f of data.flags) {
    if (!isObject(f)) continue;
    if (!isNumber(f.n) || used.has(f.n)) f.n = ++top;
    used.add(f.n);
  }
  return data;
}
export const nextNumber = (data) => 1 + Math.max(0, ...data.flags.map((f) => (isNumber(f?.n) ? f.n : 0)));

// A flag by its id, or by its number: 12, "12" or "#12".
export function findFlag(flags, ref) {
  const text = String(ref ?? '').trim();
  const n = /^#?(\d+)$/.exec(text);
  return flags.find((f) => f?.id === text) ?? (n ? flags.find((f) => f?.n === Number(n[1])) : undefined);
}
const getFlag = (data, ref) => {
  const flag = findFlag(data.flags, ref);
  if (!flag) throw new Error(`No flag ${ref} in ${FLAGS_FILE}`);
  return flag;
};
// The numbers a text refers to: "same as #3" -> [3]
export const mentions = (text) => [...new Set([...String(text ?? '').matchAll(/(?<![\w&])#(\d+)\b/g)].map((m) => Number(m[1])))];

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
export function startFlag(dir, ref) {
  return editFlags(dir, (data) => {
    const flag = getFlag(data, ref);
    if (isClosed(flag)) throw new Error(`#${flag.n} is resolved. The human reopens it in the viewer if it needs more work.`);
    flag.status = 'open';
    flag.working = now();
    flag.seen ??= flag.working;
    return flag;
  });
}

// The agent's answer. `resolved`: the fix was simple and is done. `addressed` (needs_you): the human has to answer,
// look or decide; the flag waits in their "Needs you" list. `open` keeps it with the agent.
export function replyFlag(dir, ref, text, status = 'addressed') {
  status = statusOf(status);
  if (!text?.trim()) throw new Error('Say what you changed, or what you need: flags <case> --resolve ID "text" or --reply ID "text"');
  if (!FLAG_STATUS.includes(status)) throw new Error('--status must be resolved, needs_you or open.');
  return editFlags(dir, (data) => {
    const flag = getFlag(data, ref);
    const time = now();
    (flag.replies ??= []).push({ author: 'agent', created: time, text: text.trim() });
    flag.status = status;
    flag.seen ??= time;
    delete flag.working;
    if (isClosed(flag)) Object.assign(flag, { resolved: time, resolved_by: 'agent' });
    else {
      delete flag.resolved;
      delete flag.resolved_by;
    }
    flag.updated = time;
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

const STATUS_TEXT = { open: 'open', addressed: 'needs you (waits for the human)', wontfix: 'resolved, kept as is', resolved: 'resolved' };
const short = (text, k = 90) => (text && text.length > k ? `${text.slice(0, k - 1)}…` : text);

// every flag (`all`) is needed to follow the #N references both ways
export function describeFlags(dir, flags, all = flags) {
  const cache = new Map();
  const xyz = (p) => p.map((v) => Math.round(v * 100) / 100).join(', ');
  const said = (f) => [f.text, ...(f.replies ?? []).map((r) => r?.text)].join('\n');
  return flags.map((f) => {
    const there = whatIsThere(dir, f, cache);
    const lines = [`#${f.n}  ${f.id}  ${STATUS_TEXT[f.status] ?? f.status}  ${f.created ?? ''}${f.author && f.author !== 'human' ? `  by ${f.author}` : ''}`];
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
    for (const n of mentions(said(f))) {
      const other = n !== f.n && all.find((g) => g?.n === n);
      if (other) lines.push(`refers to #${n} (${STATUS_TEXT[other.status] ?? other.status}): ${short(other.text) || 'no note'}`);
    }
    const back = all.filter((g) => g && g.n !== f.n && mentions(said(g)).includes(f.n)).map((g) => `#${g.n}`);
    if (back.length) lines.push(`referred to by ${back.join(', ')}`);
    if (f.resolved_by === 'agent' && isClosed(f)) lines.push('resolved by an agent; the human can reopen it');
    return lines.join('\n  ');
  });
}

// `node mvcad.mjs flags`
export async function flagsCommand(dir, { reply, resolve, working, text, status, all, json, wait, timeout } = {}) {
  if (working) {
    const flag = await startFlag(dir, working);
    return console.log(`#${flag.n}: the human sees that you are working on it. Answer it with --resolve or --reply when it is done.`);
  }
  if (resolve) {
    const flag = await replyFlag(dir, resolve, text, 'resolved');
    return console.log(`#${flag.n} is resolved. The human sees your reply in the viewer and can reopen it.`);
  }
  if (reply) {
    const flag = await replyFlag(dir, reply, text, status);
    const said = { addressed: 'needs the human now: it shows in their "Needs you" list', open: 'stays open with you', resolved: 'is resolved' }[flag.status] ?? `is ${flag.status}`;
    return console.log(`#${flag.n} ${said}.`);
  }
  let every = [];
  const pick = () => (every = readFlags(dir).flags).filter((f) => all || f?.status === 'open');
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
  console.log(describeFlags(dir, flags, every).join('\n\n'));
  console.log(
    '\nFor each one: say that you start on it, compare the place with the image, fix the cause (usually an edit file in' +
      '\nedits/, see "Resolving flags" in docs/HOW_TO_BUILD_GEOMETRY.md), rebuild from the step it affects, look at the' +
      '\nresult, then answer. ID is the number (12) or the id. Write #12 to refer to flag 12.' +
      '\n  node mvcad.mjs flags <case> --working ID' +
      '\n  node mvcad.mjs flags <case> --resolve ID "what you changed and where"     simple, clear fix: you resolve it' +
      '\n  node mvcad.mjs flags <case> --reply ID "your question, or what to judge"  needs the human: "Needs you"',
  );
}
