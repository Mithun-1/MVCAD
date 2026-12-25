// Case loading helpers for the MVCAD viewer and for agent-made custom pages.
//
//   import { api, caseUrl, loadJson, loadStack, onCaseChange } from '/viewer/lib/case.js';
//
// Everything talks to the local viewer server (viewer/server.mjs): /api/* for the API and
// /case/<path> for the case files (read-only).

export class ApiError extends Error {
  constructor(status, message, body) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

// URL of a file inside the case folder ("stages/01 skeleton.json" -> "/case/stages/01%20skeleton.json").
export function caseUrl(rel) {
  return '/case/' + String(rel).replace(/\\/g, '/').split('/').filter(Boolean).map(encodeURIComponent).join('/');
}

export async function api(path, { method = 'GET', body } = {}) {
  const response = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
  });
  const text = await response.text();
  let value = null;
  try {
    value = text ? JSON.parse(text) : null;
  } catch {
    value = { error: text };
  }
  if (!response.ok) throw new ApiError(response.status, value?.error ?? `${method} ${path}: ${response.status}`, value);
  return value;
}

export const getInfo = () => api('/api/info');
export const getCase = () => api('/api/case');
export const putCase = (changes) => api('/api/case', { method: 'PUT', body: changes });
export const getStages = () => api('/api/stages');
export const getReferences = () => api('/api/references');
export const getViews = () => api('/api/views');
export const getBoard = () => api('/api/board');
export const getDiving = () => api('/api/diving');
export const getFlags = () => api('/api/flags');
export const postFlag = (flag) => api('/api/flags', { method: 'POST', body: flag });
export const postEdit = (edit) => api('/api/edits', { method: 'POST', body: edit });
export const undoEdit = (id) => api(`/api/edits/${encodeURIComponent(id)}`, { method: 'DELETE' });
export const patchFlag = (id, changes) => api(`/api/flags/${encodeURIComponent(id)}`, { method: 'PATCH', body: changes });
export const getBuild = () => api('/api/build');
export const startBuild = () => api('/api/build', { method: 'POST', body: {} });
export const getFolders = (path) => api(`/api/folders${path ? `?path=${encodeURIComponent(path)}` : ''}`);

// Fetch a JSON file of the case.
export async function loadJson(rel) {
  const response = await fetch(caseUrl(rel), { cache: 'no-store' });
  if (!response.ok) throw new ApiError(response.status, `${rel}: ${response.status === 404 ? 'file not found' : response.statusText}`);
  const text = await response.text();
  try {
    return JSON.parse(text);
  } catch (error) {
    throw new ApiError(500, `${rel} is not valid JSON (${error.message})`);
  }
}
export async function loadBinary(rel) {
  const response = await fetch(caseUrl(rel), { cache: 'no-store' });
  if (!response.ok) throw new ApiError(response.status, `${rel}: ${response.status === 404 ? 'file not found' : response.statusText}`);
  return response.arrayBuffer();
}

// Subscribe to file changes in the case folder. callback(paths: string[]) gets case-relative paths
// with forward slashes ("stages/stages.json"). Returns a function that unsubscribes.
export function onCaseChange(callback, { onStatus } = {}) {
  let source = null,
    closed = false;
  const connect = () => {
    source = new EventSource('/api/events');
    source.addEventListener('hello', () => onStatus?.('live'));
    source.addEventListener('change', (event) => {
      try {
        callback(JSON.parse(event.data).paths ?? []);
      } catch (error) {
        console.warn('mvcad: bad change event', error);
      }
    });
    source.onerror = () => onStatus?.(closed ? 'closed' : 'reconnecting');
  };
  connect();
  return () => {
    closed = true;
    source?.close();
  };
}

// ---- image stack ----
// A slice image as a canvas: its pixels can be read and it can be a texture. Through fetch, like every other case file.
const imageCache = new Map();
export function loadImage(url, { reload = false } = {}) {
  if (reload) imageCache.delete(url);
  if (!imageCache.has(url))
    imageCache.set(
      url,
      (async () => {
        try {
          const response = await fetch(url, reload ? { cache: 'reload' } : undefined);
          if (!response.ok) throw new Error(String(response.status));
          const bitmap = await createImageBitmap(await response.blob());
          const canvas = document.createElement('canvas');
          canvas.width = bitmap.width;
          canvas.height = bitmap.height;
          canvas.getContext('2d', { willReadFrequently: true }).drawImage(bitmap, 0, 0);
          bitmap.close();
          return canvas;
        } catch (error) {
          imageCache.delete(url);
          throw new Error(`Could not load image ${decodeURIComponent(url)} (${error.message})`);
        }
      })(),
    );
  return imageCache.get(url);
}
// The slice in black and white: white where the gray value reaches the level (0-255).
export function binaryImage(image, level = 128) {
  const canvas = document.createElement('canvas');
  canvas.width = image.width;
  canvas.height = image.height;
  const ctx = canvas.getContext('2d');
  const data = image.getContext('2d').getImageData(0, 0, image.width, image.height);
  const px = data.data;
  for (let i = 0; i < px.length; i += 4) {
    px[i] = px[i + 1] = px[i + 2] = px[i] >= level ? 255 : 0;
    px[i + 3] = 255;
  }
  ctx.putImageData(data, 0, 0);
  return canvas;
}
export function clearImageCache() {
  imageCache.clear();
}

const AXES = { x: 0, y: 1, z: 2 };
// 3x3 inverse (row-major [[a,b,c],[d,e,f],[g,h,i]]).
function invert3(m) {
  const [[a, b, c], [d, e, f], [g, h, i]] = m;
  const A = e * i - f * h,
    B = -(d * i - f * g),
    C = d * h - e * g;
  const det = a * A + b * B + c * C;
  if (!Number.isFinite(det) || Math.abs(det) < 1e-12) throw new Error('stack.json image_to_model is not invertible.');
  return [
    [A / det, -(b * i - c * h) / det, (b * f - c * e) / det],
    [B / det, (a * i - c * g) / det, -(a * f - c * d) / det],
    [C / det, -(a * h - b * g) / det, (a * e - b * d) / det],
  ];
}

// A stack frame: pixel (col,row,slice) <-> model µm. Works for a real stack.json or a virtual one.
export function makeStackFrame(meta, dirRel = '') {
  const M = meta.image_to_model ?? [
    [1, 0, 0, 0],
    [0, 1, 0, 0],
    [0, 0, 1, 0],
  ];
  if (!Array.isArray(M) || M.length !== 3 || M.some((row) => !Array.isArray(row) || row.length !== 4 || row.some((v) => !Number.isFinite(v))))
    throw new Error('stack.json image_to_model must be 3 rows of 4 numbers.');
  const L = M.map((row) => row.slice(0, 3)),
    t = M.map((row) => row[3]),
    Li = invert3(L);
  const column = (j) => [L[0][j], L[1][j], L[2][j]];
  const len = (v) => Math.hypot(...v);
  const sliceDir = column(2);
  let axis = meta.slice_axis_model;
  if (!(axis in AXES)) axis = 'xyz'[sliceDir.map(Math.abs).indexOf(Math.max(...sliceDir.map(Math.abs)))];
  const axisIndex = AXES[axis];
  const files = Array.isArray(meta.files) ? meta.files : [];
  const count = Number.isInteger(meta.count) ? meta.count : files.length;
  const frame = {
    meta,
    virtual: !!meta.virtual,
    count,
    width: meta.width,
    height: meta.height,
    axis,
    axisIndex,
    // µm per pixel along columns / rows, and per slice.
    colStep: len(column(0)),
    rowStep: len(column(1)),
    sliceStep: len(sliceDir),
    toModel(c, r, s, out = [0, 0, 0]) {
      for (let k = 0; k < 3; k++) out[k] = L[k][0] * c + L[k][1] * r + L[k][2] * s + t[k];
      return out;
    },
    toImage(p, out = [0, 0, 0]) {
      const q = [p[0] - t[0], p[1] - t[1], p[2] - t[2]];
      for (let k = 0; k < 3; k++) out[k] = Li[k][0] * q[0] + Li[k][1] * q[1] + Li[k][2] * q[2];
      return out;
    },
    // Model coordinate along the slice axis of slice s.
    sliceCoord(s) {
      return this.toModel(0, 0, s)[axisIndex];
    },
    // Nearest slice index for a model coordinate along the slice axis.
    sliceAt(value) {
      const a = this.toModel(0, 0, 0)[axisIndex],
        b = this.toModel(0, 0, 1)[axisIndex];
      const s = Math.round((value - a) / (b - a || 1));
      return Math.max(0, Math.min(count - 1, s));
    },
    imageUrl(s) {
      const name = files[s];
      if (!name) return null;
      return caseUrl(dirRel ? `${dirRel}/${name}` : name);
    },
    // The vessel mask of the same slice, when the pipeline wrote one.
    maskUrl(s) {
      const name = meta.mask_files?.[s];
      if (!name) return null;
      return caseUrl(dirRel ? `${dirRel}/${name}` : name);
    },
  };
  return frame;
}

export async function loadStack(rel = 'reference/stack/stack.json') {
  const meta = await loadJson(rel);
  if (!Number.isInteger(meta.width) || !Number.isInteger(meta.height)) throw new Error(`${rel}: width and height must be whole numbers.`);
  const dir = rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : '';
  return makeStackFrame(meta, dir);
}

// A stack frame without images, spanning the domain, used when the case has no stack.
export function virtualStack(domain, axis = 'y', step = 1) {
  const a = AXES[axis];
  const [u, v] = [0, 1, 2].filter((k) => k !== a);
  const min = domain.min,
    max = domain.max;
  const size = (k) => Math.max(1, Math.round((max[k] - min[k]) / step) + 1);
  // columns along u, rows along -v (image rows run downwards), slices along a.
  const M = [
    [0, 0, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
  ];
  M[u][0] = step;
  M[u][3] = min[u];
  M[v][1] = -step;
  M[v][3] = max[v];
  M[a][2] = step;
  M[a][3] = min[a];
  return makeStackFrame({ virtual: true, count: size(a), width: size(u), height: size(v), files: [], slice_axis_model: axis, image_to_model: M });
}

// Minimal, safe "markdown-ish" text to DOM: paragraphs, - lists, **bold**, `code`, https links.
export function renderNotes(text, target) {
  target.replaceChildren();
  if (!text) return target;
  const blocks = String(text).split(/\n\s*\n/);
  for (const block of blocks) {
    const lines = block.split('\n');
    if (lines.every((l) => /^\s*[-*] /.test(l))) {
      const ul = document.createElement('ul');
      for (const l of lines) ul.append(inline(document.createElement('li'), l.replace(/^\s*[-*] /, '')));
      target.append(ul);
    } else {
      const p = document.createElement('p');
      lines.forEach((l, i) => {
        if (i) p.append(document.createElement('br'));
        inline(p, l);
      });
      target.append(p);
    }
  }
  return target;
}
function inline(parent, text) {
  const re = /(\*\*[^*]+\*\*|`[^`]+`|https:\/\/[^\s)]+)/g;
  let last = 0,
    m;
  while ((m = re.exec(text))) {
    if (m.index > last) parent.append(text.slice(last, m.index));
    const token = m[0];
    let el;
    if (token.startsWith('**')) (el = document.createElement('strong')).textContent = token.slice(2, -2);
    else if (token.startsWith('`')) (el = document.createElement('code')).textContent = token.slice(1, -1);
    else {
      el = document.createElement('a');
      el.href = token;
      el.target = '_blank';
      el.rel = 'noopener noreferrer';
      el.textContent = token;
    }
    parent.append(el);
    last = m.index + token.length;
  }
  if (last < text.length) parent.append(text.slice(last));
  return parent;
}
