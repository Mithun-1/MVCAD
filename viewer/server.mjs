// MVCAD review viewer: a small local web server for one case folder.
//
//   node viewer/server.mjs <caseDir> [--port 5180] [--no-open]
//
// Zero dependencies (Node >= 22). Binds to 127.0.0.1 only. See viewer/README.md for the API.
import http from 'node:http';
import { createReadStream, existsSync, watch as fsWatch } from 'node:fs';
import { readFile, writeFile, rename, stat, readdir, mkdir, realpath, open, unlink } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { dirname, join, resolve, sep, extname, relative, basename, isAbsolute } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { BOARD_FILE, readBoard } from '../lib/board.mjs';
import { addEdit, checkEdit, undoEdit } from '../lib/edits.mjs';
import { FLAG_STATUS, FLAGS_FILE, isClosed, nextNumber, readFlags, statusOf } from '../lib/flags.mjs';

const VIEWER_DIR = dirname(fileURLToPath(import.meta.url));
const KIT_ROOT = resolve(VIEWER_DIR, '..');
const MAX_BODY = 5_000_000;

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.htm': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.md': 'text/markdown; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.log': 'text/plain; charset=utf-8',
  '.csv': 'text/csv; charset=utf-8',
  '.dat': 'text/plain; charset=utf-8',
  '.inp': 'text/plain; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.tif': 'image/tiff',
  '.tiff': 'image/tiff',
  '.stl': 'model/stl',
  '.glb': 'model/gltf-binary',
  '.gltf': 'model/gltf+json',
  '.bin': 'application/octet-stream',
  '.mvcad': 'application/octet-stream',
  '.woff2': 'font/woff2',
};
const mimeOf = (file) => MIME[extname(file).toLowerCase()] ?? 'application/octet-stream';

const PANELS = ['model', 'reference', 'slice'];

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// ---------- small file helpers ----------
async function readJson(file, fallback) {
  let text;
  try {
    text = await readFile(file, 'utf8');
  } catch (error) {
    if (error.code === 'ENOENT' && fallback !== undefined) return fallback;
    throw error;
  }
  try {
    return JSON.parse(text.replace(/^\uFEFF/, ''));
  } catch (error) {
    throw new HttpError(500, `${basename(file)} is not valid JSON: ${error.message}`);
  }
}
// Write tmp + rename, so a reader (the agent, the viewer) never sees half a file.
async function writeJsonAtomic(file, value) {
  await mkdir(dirname(file), { recursive: true });
  const tmp = `${file}.${process.pid}.${randomBytes(4).toString('hex')}.tmp`;
  await writeFile(tmp, JSON.stringify(value, null, 2) + '\n');
  for (let attempt = 0; ; attempt++) {
    try {
      await rename(tmp, file);
      return;
    } catch (error) {
      // Windows refuses the rename while another process has the file open; retry briefly.
      if (attempt < 10 && ['EPERM', 'EACCES', 'EBUSY'].includes(error.code)) {
        await new Promise((r) => setTimeout(r, 50 * (attempt + 1)));
        continue;
      }
      await unlink(tmp).catch(() => {});
      throw error;
    }
  }
}
async function readBody(req) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY) throw new HttpError(413, 'Request body too large.');
    chunks.push(chunk);
  }
  const text = Buffer.concat(chunks).toString('utf8');
  if (!text.trim()) return {};
  try {
    return JSON.parse(text);
  } catch {
    throw new HttpError(400, 'Request body is not valid JSON.');
  }
}
async function tail(file, bytes = 16384) {
  let handle;
  try {
    handle = await open(file, 'r');
    const { size } = await handle.stat();
    const start = Math.max(0, size - bytes);
    const buffer = Buffer.alloc(size - start);
    await handle.read(buffer, 0, buffer.length, start);
    let text = buffer.toString('utf8');
    if (start > 0) text = text.slice(text.indexOf('\n') + 1);
    return text;
  } catch {
    return null;
  } finally {
    await handle?.close();
  }
}
function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === 'EPERM';
  }
}
const isPlainObject = (v) => !!v && typeof v === 'object' && !Array.isArray(v);
const finite = (v) => typeof v === 'number' && Number.isFinite(v);

// ---------- validation ----------
export function validateCase(c) {
  const errors = [];
  if (!isPlainObject(c)) return ['case.json must be a JSON object.'];
  if (c.name !== undefined && typeof c.name !== 'string') errors.push('name must be a string.');
  if (c.units !== undefined && c.units !== 'um') errors.push('units must be "um".');
  if (c.domain !== undefined && c.domain !== null) {
    const { min, max } = c.domain ?? {};
    if (!Array.isArray(min) || min.length !== 3 || !min.every(finite))
      errors.push('domain.min must be 3 numbers.');
    else if (!Array.isArray(max) || max.length !== 3 || !max.every(finite))
      errors.push('domain.max must be 3 numbers.');
    else if (min.some((v, i) => !(max[i] > v))) errors.push('domain.max must be larger than domain.min on every axis.');
  }
  if (c.Lstar_um !== undefined && c.Lstar_um !== null && !(finite(c.Lstar_um) && c.Lstar_um > 0))
    errors.push('Lstar_um must be a positive number or null.');
  if (c.grid !== undefined && c.grid !== null) {
    if (!isPlainObject(c.grid)) errors.push('grid must be an object.');
    else {
      const { dx_um, N } = c.grid;
      if (dx_um !== undefined && dx_um !== null && !(finite(dx_um) && dx_um > 0))
        errors.push('grid.dx_um must be a positive number or null.');
      if (
        N !== undefined &&
        N !== null &&
        !(Array.isArray(N) && N.length === 3 && N.every((n) => Number.isInteger(n) && n > 0))
      )
        errors.push('grid.N must be 3 positive whole numbers or null.');
    }
  }
  if (c.mesh !== undefined && c.mesh !== null) {
    if (!isPlainObject(c.mesh)) errors.push('mesh must be an object.');
    else if (c.mesh.size_um !== undefined && c.mesh.size_um !== null && !(finite(c.mesh.size_um) && c.mesh.size_um > 0))
      errors.push('mesh.size_um must be a positive number or null.');
  }
  if (c.model !== undefined && c.model !== null && typeof c.model !== 'string') errors.push('model must be a path string.');
  if (c.output_dir !== undefined && c.output_dir !== null && (typeof c.output_dir !== 'string' || !c.output_dir.trim()))
    errors.push('output_dir must be a folder path or null.');
  return errors;
}

function newFlagId() {
  const t = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, '');
  return `f_${t}_${randomBytes(2).toString('hex')}`;
}
function validateFlagFields(body, creating) {
  if (!isPlainObject(body)) throw new HttpError(400, 'A flag must be a JSON object.');
  if (body.status !== undefined) body.status = statusOf(body.status);
  if (creating || body.text !== undefined)
    // a flag on a point may come without a note
    if (typeof body.text !== 'string' || (!body.text.trim() && !(creating && Array.isArray(body.position))) || body.text.length > 20000)
      throw new HttpError(400, 'text must be a string of at most 20000 characters, and not empty unless there is a position.');
  if (body.status !== undefined && !FLAG_STATUS.includes(body.status))
    throw new HttpError(400, `status must be one of ${FLAG_STATUS.join(', ')}.`);
  if (body.panel !== undefined && body.panel !== null && !PANELS.includes(body.panel))
    throw new HttpError(400, `panel must be one of ${PANELS.join(', ')}.`);
  if (
    body.position !== undefined &&
    body.position !== null &&
    !(Array.isArray(body.position) && body.position.length === 3 && body.position.every(finite))
  )
    throw new HttpError(400, 'position must be [x, y, z] or null.');
  if (body.replies !== undefined && !Array.isArray(body.replies)) throw new HttpError(400, 'replies must be a list.');
}

// ---------- the server ----------
// cli: path of the kit CLI used by POST /api/build (default <kit>/mvcad.mjs; tests pass a stand-in).
export async function startServer({ caseDir, port = 5180, open: openBrowser = true, host = '127.0.0.1', quiet = false, cli = join(KIT_ROOT, 'mvcad.mjs') } = {}) {
  if (!caseDir) throw new Error('usage: node viewer/server.mjs <caseDir> [--port 5180] [--no-open]');
  caseDir = resolve(caseDir);
  if (!existsSync(caseDir) || !(await stat(caseDir)).isDirectory())
    throw new Error(`Case folder not found: ${caseDir}`);
  const caseReal = await realpath(caseDir);
  const log = quiet ? () => {} : (...a) => console.log(...a);
  const casePath = (...parts) => join(caseDir, ...parts);

  // Flag writes are queued so two quick edits never lose each other.
  let queue = Promise.resolve();
  const serial = (fn) => {
    const next = queue.then(fn, fn);
    queue = next.catch(() => {});
    return next;
  };
  const loadFlags = async () => {
    try {
      return readFlags(caseDir);
    } catch (error) {
      throw new HttpError(500, `${FLAGS_FILE}: ${error.message}`);
    }
  };

  // ----- file -> path inside the case or viewer folder, refusing anything outside -----
  async function safeFile(root, rootReal, urlPath) {
    let rel;
    try {
      rel = decodeURIComponent(urlPath);
    } catch {
      throw new HttpError(400, 'Bad path.');
    }
    if (rel.includes('\0')) throw new HttpError(400, 'Bad path.');
    const parts = rel.split(/[\\/]+/).filter(Boolean);
    if (parts.some((p) => p === '..' || p === '.' || /^[a-zA-Z]:$/.test(p))) throw new HttpError(403, 'Path not allowed.');
    const full = resolve(root, ...parts);
    if (full !== root && !full.startsWith(root + sep)) throw new HttpError(403, 'Path not allowed.');
    let real;
    try {
      real = await realpath(full);
    } catch {
      throw new HttpError(404, `Not found: ${parts.join('/')}`);
    }
    if (real !== rootReal && !real.startsWith(rootReal + sep)) throw new HttpError(403, 'Path not allowed.');
    let info = await stat(real);
    if (info.isDirectory()) {
      const index = join(real, 'index.html');
      if (!existsSync(index)) throw new HttpError(404, 'Directory listing is not available.');
      real = index;
      info = await stat(real);
    }
    return { file: real, size: info.size, mtime: info.mtime };
  }
  const viewerReal = await realpath(VIEWER_DIR);

  function sendJson(res, status, value) {
    const body = JSON.stringify(value);
    res.writeHead(status, { 'content-type': MIME['.json'], 'cache-control': 'no-store' });
    res.end(body);
  }
  function sendFile(req, res, { file, size }, cache) {
    res.writeHead(200, {
      'content-type': mimeOf(file),
      'content-length': size,
      'cache-control': cache,
      'x-content-type-options': 'nosniff',
    });
    if (req.method === 'HEAD') return res.end();
    createReadStream(file).on('error', () => res.destroy()).pipe(res);
  }

  // ----- events (SSE) -----
  const clients = new Set();
  let pending = new Set(),
    timer = null;
  const lastNotified = new Map();
  const ignored = (rel) => !rel || /(\.tmp|~|\.swp|\.crdownload|\.part)$/i.test(rel) || /(^|[\\/])\.(git|DS_Store)/.test(rel);
  function notify(rel) {
    rel = rel.split(sep).join('/');
    if (ignored(rel)) return;
    lastNotified.set(rel, Date.now());
    pending.add(rel);
    clearTimeout(timer);
    timer = setTimeout(flush, 150);
  }
  function flush() {
    const paths = [...pending];
    pending = new Set();
    if (!paths.length) return;
    const data = `event: change\ndata: ${JSON.stringify({ paths, time: new Date().toISOString() })}\n\n`;
    for (const res of clients) res.write(data);
  }
  // File watching. macOS and Windows: one recursive fs.watch. Linux: one plain watcher per folder
  // (a recursive watch there loses files that are replaced by rename, which is how atomic writes work).
  // Anything else, or any failure: polling. A light poll of the key files backs up all of them.
  const watchers = new Map(); // dir -> FSWatcher
  let poller = null,
    watchMode = 'none';
  const skipDir = (name) => name.startsWith('.') || name.endsWith('_Mesh') || name === 'node_modules';
  async function watchTree(dir, depth = 0) {
    if (watchers.has(dir) || depth > 6) return;
    const w = fsWatch(dir, (_event, name) => {
      const rel = relative(caseDir, join(dir, name ? String(name) : ''));
      notify(rel || '*');
      // a new sub-folder: watch it too
      if (name) stat(join(dir, String(name))).then((s) => s.isDirectory() && !skipDir(String(name)) && watchTree(join(dir, String(name)), depth + 1), () => {});
    });
    w.on('error', () => {
      w.close();
      watchers.delete(dir);
    });
    watchers.set(dir, w);
    let entries = [];
    try {
      entries = await readdir(dir, { withFileTypes: true });
    } catch {}
    for (const e of entries) if (e.isDirectory() && !skipDir(e.name)) await watchTree(join(dir, e.name), depth + 1);
  }
  try {
    if (process.platform === 'linux') {
      await watchTree(caseDir);
      watchMode = 'fs.watch (folders)';
    } else {
      const w = fsWatch(caseDir, { recursive: true }, (_event, name) => notify(name ? String(name) : '*'));
      w.on('error', () => startPolling());
      watchers.set(caseDir, w);
      watchMode = 'fs.watch (recursive)';
    }
  } catch {
    startPolling();
  }
  function startPolling() {
    if (poller) return;
    for (const w of watchers.values()) w.close();
    watchers.clear();
    watchMode = 'polling';
    let previous = new Map();
    const scan = async () => {
      const seen = new Map();
      const walk = async (dir, depth) => {
        let entries;
        try {
          entries = await readdir(dir, { withFileTypes: true });
        } catch {
          return;
        }
        for (const e of entries) {
          const full = join(dir, e.name);
          if (e.isDirectory()) {
            if (depth < 4 && !skipDir(e.name)) await walk(full, depth + 1);
          } else {
            try {
              const s = await stat(full);
              seen.set(relative(caseDir, full), `${s.mtimeMs}:${s.size}`);
            } catch {}
          }
        }
      };
      await walk(caseDir, 0);
      if (previous.size) {
        for (const [k, v] of seen) if (previous.get(k) !== v) notify(k);
        for (const k of previous.keys()) if (!seen.has(k)) notify(k);
      }
      previous = seen;
    };
    scan();
    poller = setInterval(scan, 1000);
  }
  // backup poll of the files the viewer cares most about
  const keyFiles = ['case.json', 'stages/stages.json', 'reference/references.json', FLAGS_FILE, BOARD_FILE, 'edits/diving.json', 'model/full/build_status.json'];
  const keyState = new Map();
  const keyPoll = setInterval(async () => {
    for (const rel of keyFiles) {
      let sig = 'missing';
      try {
        const s = await stat(join(caseDir, rel));
        sig = `${s.mtimeMs}:${s.size}`;
      } catch {}
      if (keyState.has(rel) && keyState.get(rel) !== sig && Date.now() - (lastNotified.get(rel) ?? 0) > 2500) notify(rel);
      keyState.set(rel, sig);
    }
  }, 2000);
  const keepAlive = setInterval(() => {
    for (const res of clients) res.write(': keep-alive\n\n');
  }, 25000);

  // ----- build -----
  let lastSpawn = null;
  async function buildState() {
    const status = await readJson(casePath('model', 'full', 'build_status.json'), null).catch((e) => ({
      state: 'unknown',
      error: e.message,
    }));
    const logRel = status?.log ?? 'model/full/build.log';
    const logFile = resolve(caseDir, logRel);
    const logTail = logFile.startsWith(caseDir + sep) ? await tail(logFile) : null;
    const spawnLog = await tail(casePath('model', 'full', 'viewer_build_spawn.log'), 4096);
    return {
      status: status ?? { state: 'idle' },
      log_tail: logTail,
      cli_available: existsSync(cli),
      last_spawn: lastSpawn && { ...lastSpawn, output: spawnLog },
    };
  }
  async function startBuild() {
    if (!existsSync(cli))
      throw new HttpError(501, `The kit CLI is missing (${cli}). Run the build from a terminal: node mvcad.mjs build <case> --background`);
    const current = await buildState();
    if (current.status?.state === 'running' && (!current.status.pid || alive(current.status.pid)))
      throw new HttpError(409, 'A build is already running (model/full/build_status.json says "running").');
    await mkdir(casePath('model', 'full'), { recursive: true });
    const out = await open(casePath('model', 'full', 'viewer_build_spawn.log'), 'w');
    const child = spawn(process.execPath, [cli, 'build', caseDir, '--background'], {
      cwd: dirname(cli),
      detached: true,
      windowsHide: true,
      stdio: ['ignore', out.fd, out.fd],
    });
    lastSpawn = { pid: child.pid, started: new Date().toISOString(), exit: null, error: null };
    const record = lastSpawn;
    child.on('error', (error) => (record.error = error.message));
    child.on('exit', (code, signal) => (record.exit = signal ?? code));
    child.unref();
    await out.close();
    return { started: true, pid: child.pid, command: ['node', 'mvcad.mjs', 'build', caseDir, '--background'] };
  }

  // ----- views -----
  async function listViews() {
    const dir = casePath('views');
    let entries = [];
    try {
      entries = await readdir(dir, { withFileTypes: true });
    } catch {}
    const views = [],
      errors = [];
    const pages = new Set(
      entries.filter((e) => e.isDirectory() && existsSync(join(dir, e.name, 'index.html'))).map((e) => e.name),
    );
    for (const e of entries.filter((e) => e.isFile() && e.name.endsWith('.json')).sort((a, b) => a.name.localeCompare(b.name))) {
      const id = e.name.slice(0, -5);
      try {
        const view = JSON.parse((await readFile(join(dir, e.name), 'utf8')).replace(/^\uFEFF/, ''));
        if (!isPlainObject(view)) throw new Error('not an object');
        view.id ??= id;
        view.file = `views/${e.name}`;
        if (pages.has(id) && !view.page) view.page = `views/${id}/index.html`;
        pages.delete(id);
        views.push(view);
      } catch (error) {
        errors.push({ file: `views/${e.name}`, error: error.message });
      }
    }
    for (const id of [...pages].sort())
      views.push({ id, title: id, layout: 'page', page: `views/${id}/index.html` });
    return { views, errors };
  }

  // ----- folder picker (Build page: where to save the model) -----
  // Lists the subfolders of a folder on this computer. The server only answers 127.0.0.1 with a local
  // Host header, so this is the browser of the person running the kit. Names only, no file contents.
  async function listFolders(want) {
    const start = typeof want === 'string' && want.trim() ? resolve(caseDir, want.trim()) : caseDir;
    let path = start;
    // walk up to the nearest folder that exists, so a typed new folder name still opens its parent
    while (!(await stat(path).then((s) => s.isDirectory(), () => false))) {
      const up = dirname(path);
      if (up === path) throw new HttpError(404, `No folder ${start}.`);
      path = up;
    }
    let entries = [];
    try {
      entries = await readdir(path, { withFileTypes: true });
    } catch (error) {
      throw new HttpError(403, `Cannot read ${path}: ${error.code ?? error.message}`);
    }
    const folders = entries
      .filter((e) => e.isDirectory() && !e.name.startsWith('.') && !e.name.startsWith('$'))
      .map((e) => e.name)
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' }));
    const parent = dirname(path);
    const rel = relative(caseDir, path);
    return {
      path,
      parent: parent === path ? null : parent,
      relative: rel === '' ? '.' : !rel.startsWith('..') && !isAbsolute(rel) ? rel.split(sep).join('/') : null,
      sep,
      case_dir: caseDir,
      folders,
      exists: path === start,
    };
  }

  // ----- routing -----
  async function handle(req, res) {
    const url = new URL(req.url, 'http://localhost');
    const path = url.pathname;
    const method = req.method;

    if (path === '/api/events' && method === 'GET') {
      res.writeHead(200, {
        'content-type': 'text/event-stream; charset=utf-8',
        'cache-control': 'no-store',
        connection: 'keep-alive',
      });
      res.write(`retry: 2000\nevent: hello\ndata: ${JSON.stringify({ watch: watchMode })}\n\n`);
      clients.add(res);
      req.on('close', () => clients.delete(res));
      return;
    }
    if (path === '/api/folders' && method === 'GET') return sendJson(res, 200, await listFolders(url.searchParams.get('path')));
    if (path === '/api/info' && method === 'GET')
      return sendJson(res, 200, {
        case_dir: caseDir,
        case_folder: basename(caseDir),
        kit_root: KIT_ROOT,
        watch: watchMode,
        cli_available: existsSync(cli),
        node: process.version,
        platform: process.platform,
      });
    if (path === '/api/case') {
      const file = casePath('case.json');
      if (method === 'GET') {
        if (!existsSync(file)) throw new HttpError(404, 'No case.json yet: run `node mvcad.mjs init <case>` or write case.json.');
        return sendJson(res, 200, await readJson(file));
      }
      if (method === 'PUT') {
        const body = await readBody(req);
        if (!isPlainObject(body)) throw new HttpError(400, 'case.json must be a JSON object.');
        return serial(async () => {
          const current = await readJson(file, {});
          const next = { ...current, ...body };
          for (const key of ['grid', 'mesh'])
            if (isPlainObject(current[key]) && isPlainObject(body[key])) next[key] = { ...current[key], ...body[key] };
          next.schema ??= 1;
          const errors = validateCase(next);
          if (errors.length) return sendJson(res, 400, { error: errors.join(' '), errors });
          await writeJsonAtomic(file, next);
          sendJson(res, 200, next);
        });
      }
    }
    if (path === '/api/stages' && method === 'GET') {
      const file = casePath('stages', 'stages.json');
      if (!existsSync(file)) return sendJson(res, 200, { stages: [], missing: true });
      const data = await readJson(file);
      if (!Array.isArray(data?.stages)) throw new HttpError(500, 'stages/stages.json must have a "stages" list.');
      return sendJson(res, 200, data);
    }
    if (path === '/api/board' && method === 'GET') return sendJson(res, 200, readBoard(caseDir));
    if (path === '/api/diving' && method === 'GET') return sendJson(res, 200, await readJson(casePath('edits', 'diving.json'), { vessels: [], missing: true }));
    if (path === '/api/references' && method === 'GET') {
      const file = casePath('reference', 'references.json');
      if (!existsSync(file)) return sendJson(res, 200, { items: [], missing: true });
      return sendJson(res, 200, await readJson(file));
    }
    if (path === '/api/flags') {
      if (method === 'GET') return sendJson(res, 200, await loadFlags());
      if (method === 'POST') {
        const body = await readBody(req);
        validateFlagFields(body, true);
        return serial(async () => {
          const data = await loadFlags();
          const flag = {
            ...body,
            id: newFlagId(),
            n: nextNumber(data),
            created: new Date().toISOString(),
            author: typeof body.author === 'string' && body.author ? body.author : 'human',
            status: body.status ?? 'open',
            replies: Array.isArray(body.replies) ? body.replies : [],
          };
          flag.text = flag.text.trim();
          data.flags.push(flag);
          await writeJsonAtomic(casePath('review', 'flags.json'), data);
          sendJson(res, 201, flag);
        });
      }
    }
    const flagMatch = /^\/api\/flags\/([^/]+)$/.exec(path);
    if (flagMatch && (method === 'PATCH' || method === 'GET')) {
      const id = decodeURIComponent(flagMatch[1]);
      if (method === 'GET') {
        const found = (await loadFlags()).flags.find((c) => c?.id === id);
        if (!found) throw new HttpError(404, `No flag ${id}.`);
        return sendJson(res, 200, found);
      }
      const body = await readBody(req);
      validateFlagFields(body, false);
      return serial(async () => {
        const data = await loadFlags();
        const index = data.flags.findIndex((c) => c?.id === id);
        if (index < 0) throw new HttpError(404, `No flag ${id}.`);
        const { reply, id: _id, created: _created, n: _n, ...changes } = body;
        const next = { ...data.flags[index], ...changes, updated: new Date().toISOString() };
        if (reply !== undefined) {
          const text = typeof reply === 'string' ? reply : reply?.text;
          if (typeof text !== 'string' || !text.trim()) throw new HttpError(400, 'reply must be text or {text}.');
          next.replies = [
            ...(Array.isArray(next.replies) ? next.replies : []),
            { author: (typeof reply === 'object' && reply.author) || 'human', created: new Date().toISOString(), text: text.trim() },
          ];
        }
        // `working` ends when the status changes; a flag that goes back to the agent, or has a new reply, is not seen yet
        const moved = next.status !== data.flags[index].status;
        if (moved) delete next.working;
        if (next.status === 'open' && (moved || reply !== undefined)) delete next.seen;
        // who closed it, and when; a reopened flag drops both
        if (moved && isClosed(next)) Object.assign(next, { resolved: next.updated, resolved_by: typeof body.resolved_by === 'string' ? body.resolved_by : 'human' });
        else if (moved) {
          delete next.resolved;
          delete next.resolved_by;
        }
        data.flags[index] = next;
        await writeJsonAtomic(casePath('review', 'flags.json'), data);
        sendJson(res, 200, next);
      });
    }
    if (path === '/api/edits' && method === 'POST') {
      const body = await readBody(req);
      const wrong = checkEdit(body);
      if (wrong) throw new HttpError(400, wrong);
      return serial(async () => sendJson(res, 201, await addEdit(caseDir, body)));
    }
    const editMatch = /^\/api\/edits\/([^/]+)$/.exec(path);
    if (editMatch && method === 'DELETE')
      return serial(async () => {
        const flag = await undoEdit(caseDir, decodeURIComponent(editMatch[1]));
        if (!flag) throw new HttpError(404, 'No such edit.');
        sendJson(res, 200, flag);
      });
    if (path === '/api/views' && method === 'GET') return sendJson(res, 200, await listViews());
    if (path === '/api/build') {
      if (method === 'GET') return sendJson(res, 200, await buildState());
      if (method === 'POST') return sendJson(res, 202, await startBuild());
    }
    if (path.startsWith('/api/')) throw new HttpError(path.match(/^\/api\/(case|stages|references|flags|edits|board|diving|views|build|events|info|folders)\b/) ? 405 : 404, `No ${method} ${path}.`);

    if (method !== 'GET' && method !== 'HEAD') throw new HttpError(405, 'Read-only.');
    if (path.startsWith('/case/'))
      return sendFile(req, res, await safeFile(caseDir, caseReal, path.slice(6)), 'no-store');
    if (path === '/' || path === '/index.html')
      return sendFile(req, res, await safeFile(VIEWER_DIR, viewerReal, 'index.html'), 'no-cache');
    if (path.startsWith('/viewer/'))
      return sendFile(
        req,
        res,
        await safeFile(VIEWER_DIR, viewerReal, path.slice(8)),
        path.startsWith('/viewer/vendor/') ? 'max-age=3600' : 'no-cache',
      );
    if (path === '/favicon.ico') {
      res.writeHead(204);
      return res.end();
    }
    throw new HttpError(404, `Not found: ${path}`);
  }

  const server = http.createServer((req, res) => {
    // Refuse other sites in the browser from driving the local API (DNS rebinding, CSRF).
    const hostHeader = String(req.headers.host ?? '');
    if (!/^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/i.test(hostHeader)) {
      res.writeHead(403, { 'content-type': 'text/plain' });
      return res.end('Forbidden host.');
    }
    const origin = req.headers.origin;
    if (req.method !== 'GET' && req.method !== 'HEAD' && origin && !/^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/i.test(origin)) {
      res.writeHead(403, { 'content-type': 'text/plain' });
      return res.end('Forbidden origin.');
    }
    handle(req, res).catch((error) => {
      const status = error.status ?? 500;
      if (status >= 500 && !(error instanceof HttpError)) log('viewer:', error);
      if (!res.headersSent) sendJson(res, status, { error: error.message });
      else res.end();
    });
  });

  // Find a free port if the one asked for is busy (unless port 0 = any).
  let actualPort = port;
  for (let attempt = 0; ; attempt++) {
    try {
      await new Promise((ok, fail) => {
        server.once('error', fail);
        server.listen(actualPort, host, () => {
          server.off('error', fail);
          ok();
        });
      });
      break;
    } catch (error) {
      if (error.code !== 'EADDRINUSE' || attempt >= 20 || port === 0) throw error;
      actualPort++;
    }
  }
  const address = server.address();
  const url = `http://127.0.0.1:${address.port}/`;
  log(`MVCAD viewer for ${caseDir}\n  ${url}\n  (Ctrl+C to stop)`);
  if (openBrowser) openUrl(url);

  return {
    url,
    port: address.port,
    server,
    caseDir,
    close: () =>
      new Promise((ok) => {
        clearInterval(keepAlive);
        clearInterval(poller);
        clearInterval(keyPoll);
        for (const w of watchers.values()) w.close();
        for (const res of clients) res.end();
        clients.clear();
        server.close(() => ok());
        server.closeAllConnections?.();
      }),
  };
}

export function openUrl(url) {
  const [cmd, args] =
    process.platform === 'win32'
      ? ['cmd', ['/c', 'start', '', url]]
      : process.platform === 'darwin'
        ? ['open', [url]]
        : ['xdg-open', [url]];
  try {
    const child = spawn(cmd, args, { detached: true, stdio: 'ignore', windowsHide: true });
    child.on('error', () => console.log(`Open ${url} in your browser.`));
    child.unref();
  } catch {
    console.log(`Open ${url} in your browser.`);
  }
}

function parseArgs(argv) {
  const options = { open: true, port: 5180 };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--no-open') options.open = false;
    else if (a === '--port') options.port = Number(argv[++i]);
    else if (a.startsWith('--port=')) options.port = Number(a.slice(7));
    else if (a === '--help' || a === '-h') options.help = true;
    else if (!options.caseDir) options.caseDir = a;
    else throw new Error(`Unknown argument: ${a}`);
  }
  if (!Number.isInteger(options.port) || options.port < 0 || options.port > 65535) throw new Error('--port must be a port number.');
  return options;
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    const options = parseArgs(process.argv.slice(2));
    if (options.help || !options.caseDir) {
      console.log('usage: node viewer/server.mjs <caseDir> [--port 5180] [--no-open]');
      process.exit(options.help ? 0 : 1);
    }
    const running = await startServer(options);
    const stop = () => running.close().then(() => process.exit(0));
    process.on('SIGINT', stop);
    process.on('SIGTERM', stop);
  } catch (error) {
    console.error(error.message);
    process.exit(1);
  }
}
