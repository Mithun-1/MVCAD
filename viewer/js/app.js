// MVCAD review viewer: state, data loading, the two 3D panels, probing, comments and live reload.
import * as THREE from '../vendor/three.module.min.js';
import { STLLoader } from '../vendor/addons/loaders/STLLoader.js';
import * as C from '../lib/case.js';
import {
  parseCenterlines,
  buildLines,
  buildBody,
  segmentColorer,
  pickBody,
  pickNearestPoint,
  nearestOnCenterline,
  segmentMidpoint,
  segmentsBox,
  diameterAtPoint,
  LABEL_COLORS,
  setLabelTheme,
  FLAG_COLOR,
  HIGHLIGHT_COLOR,
} from '../lib/centerlines.js';
import { Viewport, linkCameras } from '../lib/viewport.js';
import { SliceView, SLICE_COLORS } from '../lib/slice.js';
import { $, $$, h, toast, fmt, emptyState, codeSplit, fill } from './dom.js';
import * as pages from './pages.js';

const AXES = ['x', 'y', 'z'];
const STATUS_COLORS = { open: '#d8343f', addressed: '#326fc0', resolved: '#4f8a6d', wontfix: '#8b9aaa' };
export const BASE_VIEWS = [
  { id: 'overview', title: 'Overview', layout: 'split', base: true, notes: 'In vivo reference on the left, the selected stage on the right, cameras linked.' },
  { id: 'section', title: 'Section', layout: 'split', base: true, notes: 'A clip slab through both panels. Move it with the Section slider or the arrow keys.' },
  { id: 'slice', title: 'Slice overlay', layout: 'slice', base: true, notes: 'The stack slice with the model cross-sections drawn on it.' },
  { id: 'comments', title: 'Comments', layout: 'comments', base: true, notes: 'All review comments with their status and the agent replies.' },
];

// ---------------------------------------------------------------- state
const state = {
  info: null,
  case: null,
  caseError: null,
  stages: [],
  stagesMissing: false,
  stagesError: null,
  references: [],
  referencesMissing: false,
  referencesError: null,
  views: [],
  viewErrors: [],
  comments: [],
  build: null,
  stack: null, // stack frame (lib/case.js) of the first reference item of kind "stack"
  stackError: null,
  selectedStage: null,
  followLatest: true,
  display: { lines: true, body: true, color: 'label', flags: true, translucent: false, opacity: 0.5 },
  section: { on: false, axis: 'y', center: 0, thickness: 10 },
  sliceIndex: 0,
  sliceInModel: false,
  page: 'review',
  panel: 'stages',
  activeView: 'overview',
  layout: 'split',
  leftSource: 'reference',
  rightSource: 'stage',
  highlight: { segments: new Set(), points: [] },
  probe: null,
  commenting: false,
  selectedComment: null,
  commentFilter: 'open',
  refHidden: new Set(),
  refOpacity: {},
  fileVersion: new Map(), // case-relative path -> change counter, to bust caches
  perf: {},
  domainDraft: null,
};
const app = {
  state,
  BASE_VIEWS,
  STATUS_COLORS,
  render: () => renderAll(),
  setPage,
  applyView,
  selectComment,
  reloadComments,
  reloadCase,
  reloadBuild,
  setDomainDraft,
  modelBounds,
  goToComment,
  commentItem: (c, o) => commentItem(c, o),
};
window.__mvcad = app;

// ---------------------------------------------------------------- viewports
const left = new Viewport($('#left-host'), { name: 'reference', label: 'In vivo reference' });
const right = new Viewport($('#right-host'), { name: 'model', label: 'Model' });
const link = linkCameras(left, right);
const sliceView = new SliceView($('#slice-host'), {
  onProbe: (info) => probeFromSlice(info),
  onPin: (pin) => selectComment(pin.id, { fly: false }),
});
const viewports = [left, right];
app.left = left;
app.right = right;
for (const vp of viewports) {
  vp.visuals = new Map();
  vp.on('render', () => updatePerfStatus());
  const bar = $(vp === left ? '#left-scale' : '#right-scale');
  vp.on('render', () => {
    const { um, px } = vp.scaleBar();
    bar.classList.toggle('hidden', !vp.shown?.some((v) => v.group && !v.pending));
    bar.style.width = `${px}px`;
    bar.textContent = um >= 1000 ? `${um / 1000} mm` : `${Number(um.toPrecision(1))} µm`;
  });
}

// ---------------------------------------------------------------- theme
// The page colours are CSS tokens (styles.css); these are the colours inside the 3D views.
const THEMES = {
  light: { box: 0xb4babd, ground: 0x5a6468, hemisphere: 1.9, light: 1.9, fade: [0.25, 1.35], points: '#2f4b66', slice: 0x1b2a3a },
  dark: { box: 0x4a5156, ground: 0x101416, hemisphere: 1.3, light: 2.3, fade: [0.05, 1.12], points: '#9fb4c8', slice: 0xdfe6ea },
};
const isDark = () => document.body.classList.contains('theme-dark');
const theme = () => THEMES[isDark() ? 'dark' : 'light'];
const token = (name) => getComputedStyle(document.body).getPropertyValue(name).trim();
// Older cases carry the former default gold in references.json; that is not a chosen colour.
const ownColor = (item) => (item.color && item.color.toLowerCase() !== '#d9a441' ? item.color : null);
const refColor = (item) => ownColor(item) ?? token('--in-vivo');
function applyTheme() {
  setLabelTheme(isDark());
  for (const vp of viewports) {
    vp.setTheme({ ...theme(), background: token('--view') });
    for (const v of vp.visuals.values()) v.retheme?.();
  }
}
applyTheme();
window.addEventListener('mvcad-theme', () => {
  applyTheme();
  refreshDisplay();
  renderRefList();
});

// ---------------------------------------------------------------- loading
const version = (rel) => state.fileVersion.get(rel) ?? 0;
const dataCache = new Map(); // key -> Promise<data>

function stageKey(stage) {
  return `stage:${stage.id}|${stage.file}|${stage.updated ?? ''}|${version(`stages/${stage.file}`)}`;
}
function refKey(item) {
  return `ref:${item.id}|${item.file}|${version(`reference/${item.file}`)}|${version('reference/references.json')}`;
}
const extOf = (file) => String(file ?? '').toLowerCase().split('.').pop();

async function loadStageData(stage) {
  const key = stageKey(stage);
  if (!dataCache.has(key)) {
    const job = (async () => {
      const rel = `stages/${stage.file}`;
      const t0 = performance.now();
      if (stage.kind === 'centerlines' || (!stage.kind && extOf(stage.file) === 'json')) {
        const response = await fetch(C.caseUrl(rel), { cache: 'no-store' });
        if (!response.ok) throw new Error(`${rel}: ${response.status === 404 ? 'file not found' : response.statusText}`);
        const text = await response.text();
        const t1 = performance.now();
        const json = JSON.parse(text);
        const t2 = performance.now();
        const cl = parseCenterlines(json, { name: rel });
        const t3 = performance.now();
        return { kind: 'centerlines', cl, timing: { fetch: t1 - t0, json: t2 - t1, parse: t3 - t2, bytes: text.length } };
      }
      if (stage.kind === 'points') {
        const json = await C.loadJson(rel);
        return { kind: 'points', points: new Float32Array(json.points ?? []) };
      }
      if (stage.kind === 'mesh') return { kind: 'mesh', geometry: await loadMeshGeometry(rel) };
      if (stage.kind === 'image') return { kind: 'image', url: `${C.caseUrl(rel)}?v=${version(rel)}` };
      throw new Error(`Unknown stage kind "${stage.kind}". Use centerlines, points, mesh or image.`);
    })();
    dataCache.set(key, job);
    job.catch(() => dataCache.delete(key));
  }
  return dataCache.get(key);
}
async function loadMeshGeometry(rel) {
  const ext = extOf(rel);
  if (ext === 'stl') {
    const buffer = await C.loadBinary(rel);
    const geometry = new STLLoader().parse(buffer);
    if (!geometry.attributes.normal) geometry.computeVertexNormals();
    geometry.computeBoundingBox();
    geometry.computeBoundingSphere();
    return geometry;
  }
  if (ext === 'glb' || ext === 'gltf') {
    const { GLTFLoader } = await import('../vendor/addons/loaders/GLTFLoader.js');
    const buffer = await C.loadBinary(rel);
    const gltf = await new Promise((ok, fail) => new GLTFLoader().parse(buffer, C.caseUrl(rel.slice(0, rel.lastIndexOf('/') + 1)), ok, fail));
    return { scene: gltf.scene };
  }
  throw new Error(`${rel}: only .stl, .glb and .gltf surfaces are supported.`);
}
async function loadRefData(item) {
  const key = refKey(item);
  if (!dataCache.has(key)) {
    const job = (async () => {
      const rel = `reference/${item.file}`;
      if (item.kind === 'stl' || item.kind === 'glb' || item.kind === 'gltf' || item.kind === 'mesh')
        return { kind: 'mesh', geometry: await loadMeshGeometry(rel) };
      if (item.kind === 'stack') return { kind: 'stack', frame: await C.loadStack(rel) };
      if (item.kind === 'centerlines') return { kind: 'centerlines', cl: parseCenterlines(await C.loadJson(rel), { name: rel }) };
      if (item.kind === 'points') return { kind: 'points', points: new Float32Array((await C.loadJson(rel)).points ?? []) };
      throw new Error(`Unknown reference kind "${item.kind}". Use stl, glb, stack, centerlines or points.`);
    })();
    dataCache.set(key, job);
    job.catch(() => dataCache.delete(key));
  }
  return dataCache.get(key);
}

async function reloadCase() {
  try {
    state.case = await C.getCase();
    state.caseError = null;
  } catch (error) {
    state.case = null;
    state.caseError = error.message;
  }
  const name = state.case?.name ?? state.info?.case_folder ?? 'case';
  const title = $('#case-title');
  if (document.activeElement !== title) title.value = name;
  title.disabled = !state.case;
  document.title = `${name} · MVCAD review`;
  for (const vp of viewports) vp.setDomain(state.case?.domain);
  updateSectionRange();
}
async function reloadStages() {
  try {
    const data = await C.getStages();
    state.stages = data.stages.filter((s) => s && typeof s.id === 'string');
    state.stagesMissing = !!data.missing;
    state.stagesError = null;
  } catch (error) {
    state.stages = [];
    state.stagesError = error.message;
  }
  const ids = new Set(state.stages.map((s) => s.id));
  if (state.followLatest || !ids.has(state.selectedStage)) state.selectedStage = latestStage()?.id ?? null;
}
function latestStage() {
  // the newest pipeline result; comparison stages (role "comparison", e.g. a delivered model) are never the default
  const own = state.stages.filter((s) => s.file && s.role !== 'comparison');
  const done = own.filter((s) => s.status === 'done');
  return done[done.length - 1] ?? own[0] ?? state.stages.find((s) => s.file) ?? null;
}
async function reloadReferences() {
  try {
    const data = await C.getReferences();
    state.references = (Array.isArray(data.items) ? data.items : []).filter((r) => r && r.id && r.kind);
    state.referencesMissing = !!data.missing;
    state.referencesError = null;
  } catch (error) {
    state.references = [];
    state.referencesError = error.message;
  }
  const stackItem = state.references.find((r) => r.kind === 'stack');
  state.stack = null;
  state.stackError = null;
  if (stackItem) {
    try {
      state.stack = (await loadRefData(stackItem)).frame;
      state.sliceIndex = Math.min(state.sliceIndex, state.stack.count - 1);
      if (!state.sectionTouched) state.section.axis = state.stack.axis;
    } catch (error) {
      state.stackError = error.message;
    }
  }
}
async function reloadViews() {
  try {
    const data = await C.getViews();
    state.views = data.views ?? [];
    state.viewErrors = data.errors ?? [];
  } catch (error) {
    state.views = [];
    state.viewErrors = [{ file: 'views/', error: error.message }];
  }
}
async function reloadComments() {
  try {
    state.comments = (await C.getComments()).comments.filter((c) => c && c.id);
  } catch (error) {
    state.comments = [];
    toast(`review/comments.json: ${error.message}`, { error: true });
  }
  renderComments();
  updatePins();
}
async function reloadBuild() {
  try {
    state.build = await C.getBuild();
  } catch (error) {
    state.build = { status: { state: 'unknown', error: error.message } };
  }
  const chip = $('#build-chip');
  const s = state.build?.status?.state;
  chip.textContent = s && s !== 'idle' ? s : '';
  chip.className = `ribbon-badge chip ${s ?? ''}`;
  pages.refresh(app, 'build');
}

// ---------------------------------------------------------------- frames (slice geometry)
function sliceFrame() {
  if (state.stack) return state.stack;
  const domain = state.case?.domain ?? boxToDomain(modelBounds());
  if (!domain) return null;
  const axis = state.section.axis;
  const key = `${axis}|${domain.min}|${domain.max}`;
  if (state.virtualKey !== key) {
    state.virtualKey = key;
    state.virtualFrame = C.virtualStack(domain, axis, 1);
  }
  return state.virtualFrame;
}
function boxToDomain(box) {
  return box && !box.isEmpty() ? { min: box.min.toArray(), max: box.max.toArray() } : null;
}
function modelBounds() {
  const box = new THREE.Box3();
  for (const vp of viewports)
    for (const v of vp.visuals.values()) if (v.group.visible) box.union(v.box ?? new THREE.Box3().setFromObject(v.group));
  return box;
}
function domainBox() {
  const d = state.case?.domain;
  if (d?.min && d?.max) return new THREE.Box3(new THREE.Vector3().fromArray(d.min), new THREE.Vector3().fromArray(d.max));
  return modelBounds();
}

// ---------------------------------------------------------------- visuals
// A visual is what one source item (a stage or a reference) looks like in one viewport.
function sourceItems(source) {
  if (source === 'reference')
    return state.references.filter((r) => !state.refHidden.has(r.id)).map((r) => ({ type: 'ref', item: r }));
  if (source.startsWith('reference:')) {
    const r = state.references.find((x) => x.id === source.slice(10));
    return r ? [{ type: 'ref', item: r }] : [{ type: 'missing', label: source }];
  }
  if (source === 'stage' || source.startsWith('stage:')) {
    const id = source === 'stage' ? state.selectedStage : source.slice(6);
    const s = state.stages.find((x) => x.id === id);
    return s ? [{ type: 'stage', item: s }] : id ? [{ type: 'missing', label: `stage:${id}` }] : [];
  }
  return [{ type: 'missing', label: source }];
}

async function buildVisual(vp, entry) {
  const { type, item } = entry;
  const data = type === 'stage' ? await loadStageData(item) : await loadRefData(item);
  const group = new THREE.Group();
  const visual = { group, data, entry, kind: data.kind };
  const clip = vp.clipPlanes;
  if (data.kind === 'centerlines') {
    const t0 = performance.now();
    const options = { clippingPlanes: clip, ...colorOptions() };
    visual.lines = buildLines(data.cl, options);
    const t1 = performance.now();
    visual.body = buildBody(data.cl, options);
    const t2 = performance.now();
    visual.colorKey = colorKey();
    group.add(visual.lines.object, visual.body.object, visual.body.lod);
    // big networks draw coarse lines while the camera moves
    visual.heavy = visual.body.stats.triangles > 1.5e6 || data.cl.stats.spans > 300000;
    visual.box = data.cl.box.clone();
    visual.timing = { ...(data.timing ?? {}), lines: t1 - t0, body: t2 - t1 };
    visual.flagged = data.cl.segments.filter((s) => s.flag);
  } else if (data.kind === 'mesh') {
    const color = type === 'stage' ? (item.color ?? '#b8323a') : refColor(item);
    const opacity = state.refOpacity[item.id] ?? item.opacity ?? 1;
    if (data.geometry.isBufferGeometry) {
      const material = new THREE.MeshLambertMaterial({ color, side: THREE.DoubleSide, clippingPlanes: clip });
      setOpacity(material, opacity);
      const mesh = new THREE.Mesh(data.geometry, material);
      group.add(mesh);
      visual.material = [material];
      if (type !== 'stage') visual.retheme = () => material.color.set(refColor(item));
      visual.box = data.geometry.boundingBox.clone();
    } else {
      const scene = data.geometry.scene.clone(true);
      visual.material = [];
      scene.traverse((o) => {
        if (o.isMesh) {
          o.material = (Array.isArray(o.material) ? o.material : [o.material]).map((m) => {
            const c = m.clone();
            c.clippingPlanes = clip;
            c.side = THREE.DoubleSide;
            if (item.color) c.color?.set(item.color);
            setOpacity(c, opacity);
            visual.material.push(c);
            return c;
          });
          if (o.material.length === 1) o.material = o.material[0];
        }
      });
      group.add(scene);
      visual.box = new THREE.Box3().setFromObject(scene);
    }
  } else if (data.kind === 'points') {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(data.points, 3));
    geometry.computeBoundingBox();
    const material = new THREE.PointsMaterial({ color: item.color ?? theme().points, size: 2, sizeAttenuation: false, clippingPlanes: clip });
    group.add(new THREE.Points(geometry, material));
    if (!item.color) visual.retheme = () => material.color.set(theme().points);
    visual.box = geometry.boundingBox.clone();
  } else if (data.kind === 'stack') {
    visual.frame = data.frame;
    visual.plane = makeSlicePlane(data.frame);
    group.add(visual.plane);
    visual.box = stackBox(data.frame);
    const outline = new THREE.Box3Helper(visual.box, theme().box);
    outline.material.fog = false;
    group.add(outline);
    visual.retheme = () => {
      visual.plane.material.color.set(theme().slice);
      outline.material.color.set(theme().box);
    };
  } else if (data.kind === 'image') {
    visual.url = data.url;
  }
  return visual;
}
function setOpacity(material, opacity) {
  material.opacity = opacity;
  material.transparent = opacity < 1;
  material.depthWrite = true; // one layer of a see-through surface, not every layer stacked
  material.needsUpdate = true;
}
function stackBox(frame) {
  const box = new THREE.Box3();
  for (const c of [-0.5, frame.width - 0.5]) for (const r of [-0.5, frame.height - 0.5]) for (const s of [0, frame.count - 1]) box.expandByPoint(new THREE.Vector3().fromArray(frame.toModel(c, r, s)));
  return box;
}
function makeSlicePlane(frame) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(new Float32Array(12), 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute([0, 1, 1, 1, 1, 0, 0, 0], 2));
  geometry.setIndex([0, 1, 2, 0, 2, 3]);
  // The slice is drawn as ink: bright (vessel) pixels in ink (light in dark mode) and opaque, the black background clear,
  // so the surface behind the plane stays visible. The Slice page shows the raw image.
  const material = new THREE.MeshBasicMaterial({ color: theme().slice, side: THREE.DoubleSide, transparent: true, opacity: 1, depthWrite: false, fog: false });
  const mesh = new THREE.Mesh(geometry, material);
  mesh.renderOrder = 5;
  mesh.userData.frame = frame;
  mesh.userData.index = -1;
  return mesh;
}
const textureCache = new Map();
async function updateSlicePlane(mesh, index) {
  const frame = mesh.userData.frame;
  index = Math.max(0, Math.min(frame.count - 1, index));
  const pos = mesh.geometry.attributes.position;
  const corners = [
    [-0.5, -0.5],
    [frame.width - 0.5, -0.5],
    [frame.width - 0.5, frame.height - 0.5],
    [-0.5, frame.height - 0.5],
  ];
  corners.forEach(([c, r], i) => pos.setXYZ(i, ...frame.toModel(c, r, index)));
  pos.needsUpdate = true;
  mesh.geometry.computeBoundingBox();
  mesh.geometry.computeBoundingSphere();
  mesh.userData.index = index;
  const url = frame.imageUrl(index);
  if (!url) {
    mesh.visible = false;
    return;
  }
  mesh.visible = true;
  try {
    const key = `${url}|${version('reference/stack')}`;
    let texture = textureCache.get(key);
    if (!texture) {
      const img = await C.loadImage(url);
      texture = new THREE.Texture(img);
      texture.colorSpace = THREE.SRGBColorSpace;
      texture.needsUpdate = true;
      textureCache.set(key, texture);
      if (textureCache.size > 80) {
        const first = textureCache.keys().next().value;
        textureCache.get(first).dispose();
        textureCache.delete(first);
      }
    }
    if (mesh.userData.index !== index) return;
    mesh.material.alphaMap = texture;
    mesh.material.needsUpdate = true;
  } catch (error) {
    console.warn(error);
  }
  for (const vp of viewports) vp.requestRender();
}

function colorOptions() {
  return { mode: state.display.color, highlight: state.highlight.segments, showFlags: state.display.flags };
}
const colorKey = () => `${isDark()}|${state.display.color}|${state.display.flags}|${[...state.highlight.segments].join(',')}`;
function applyDisplay(visual) {
  if (visual.kind !== 'centerlines') return;
  const d = state.display;
  visual.lines.object.visible = d.lines;
  visual.body.object.visible = d.body;
  visual.body.setOpacity(d.translucent ? d.opacity : 1);
  const key = colorKey();
  if (visual.colorKey !== key) {
    const colorer = segmentColorer(visual.data.cl, colorOptions());
    visual.lines.colorize(colorer);
    visual.body.colorize(colorer);
    visual.colorKey = key;
  }
}

// Show a source in a viewport: build missing visuals, hide the rest. Returns the shown visuals.
async function showSource(vp, source, panelEl) {
  const token = (vp.token = (vp.token ?? 0) + 1);
  const items = sourceItems(source);
  const wanted = new Set();
  const shown = [];
  const errors = [];
  const busy = panelEl === 'right' ? $('#right-busy') : null;
  for (const entry of items) {
    if (entry.type === 'missing') {
      errors.push(`${entry.label} is not in the case.`);
      continue;
    }
    const key = entry.type === 'stage' ? stageKey(entry.item) : refKey(entry.item);
    wanted.add(key);
    if (entry.type === 'stage' && (!entry.item.file || entry.item.status === 'pending')) {
      shown.push({ entry, pending: true });
      continue;
    }
    let visual = vp.visuals.get(key);
    if (!visual) {
      busy?.classList.remove('hidden');
      try {
        visual = await buildVisual(vp, entry);
      } catch (error) {
        errors.push(`${entry.item.label ?? entry.item.title ?? entry.item.id}: ${error.message}`);
        console.warn(error);
        continue;
      } finally {
        busy?.classList.add('hidden');
      }
      if (token !== vp.token) {
        disposeVisual(visual);
        return null;
      }
      vp.visuals.set(key, visual);
      vp.content.add(visual.group);
    }
    shown.push(visual);
  }
  if (token !== vp.token) return null;
  for (const [key, visual] of vp.visuals) {
    const keep = wanted.has(key);
    visual.group.visible = keep;
    // drop stale visuals (older versions of a file) to free memory
    if (!keep && !isCurrentKey(key)) {
      vp.content.remove(visual.group);
      disposeVisual(visual);
      vp.visuals.delete(key);
    }
  }
  for (const v of shown) if (v.group) applyDisplay(v);
  vp.shown = shown;
  vp.errors = errors;
  vp.requestRender();
  return shown;
}
function isCurrentKey(key) {
  return state.stages.some((s) => stageKey(s) === key) || state.references.some((r) => refKey(r) === key);
}
function disposeVisual(visual) {
  visual.lines?.dispose();
  visual.body?.dispose();
  visual.group?.traverse((o) => {
    if (o.isMesh && !o.isInstancedMesh && o.geometry !== visual.data?.geometry) o.geometry?.dispose?.();
  });
}

// ---------------------------------------------------------------- rendering of the workspace
let firstFit = true;
async function renderPanels() {
  const slicePage = state.page === 'slice';
  const leftSource = slicePage ? null : state.leftSource;
  const [leftShown, rightShown] = await Promise.all([leftSource ? showSource(left, leftSource, 'left') : Promise.resolve([]), showSource(right, state.rightSource, 'right')]);
  if (leftShown === null || rightShown === null) return; // superseded
  updateSliceObjects();
  renderStageList();
  renderPanelChrome();
  updateFlags();
  updateHighlights();
  updatePins();
  updateSliceView();
  if (firstFit && (state.case?.domain || !modelBounds().isEmpty())) {
    firstFit = false;
    fitAll('iso');
  }
  renderFlagList();
  updateStatus();
}

function currentModel(vp = right) {
  return vp.shown?.find((v) => v.kind === 'centerlines') ?? null;
}

function renderPanelChrome() {
  // left heading / empty state
  const leftEmpty = $('#left-empty');
  leftEmpty.classList.add('hidden');
  leftEmpty.classList.remove('error');
  if (state.page === 'slice') {
    $('#left-kicker').textContent = 'Slice';
    const frame = sliceFrame();
    $('#left-title').textContent = frame
      ? `${frame.virtual ? 'no stack, model only' : 'stack'} · slice ${state.sliceIndex + 1}/${frame.count} · ${frame.axis} = ${fmt.n(frame.sliceCoord(state.sliceIndex), 1)} µm`
      : '';
    if (!frame) emptyState(leftEmpty, 'Nothing to slice yet', 'Set the domain in `case.json` or write a stack: `reference/stack/stack.json` + PNG slices.');
    else if (state.stackError) emptyState(leftEmpty, 'Stack could not be read', state.stackError);
  } else {
    const src = state.leftSource;
    $('#left-kicker').textContent = src.startsWith('stage') ? 'Compare stage' : 'In vivo';
    $('#left-title').textContent = (left.shown ?? []).map((v) => v.entry?.item?.label ?? v.entry?.item?.title ?? v.entry?.item?.id).join(' + ') || '';
    if (state.referencesError) {
      emptyState(leftEmpty, 'reference/references.json has a problem', state.referencesError);
      leftEmpty.classList.add('error');
    } else if (src === 'reference' && !state.references.length)
      emptyState(
        leftEmpty,
        'No in vivo reference yet',
        'The agent should write `reference/references.json` with items such as a surface extracted from the image stack (`kind: "stl"` or `"glb"`) and the stack itself (`kind: "stack"`, PNG slices in `reference/stack/` with `stack.json`).',
      );
    else if (left.errors?.length) {
      emptyState(leftEmpty, 'Could not show the reference', ...left.errors);
      leftEmpty.classList.add('error');
    }
  }
  // right heading / empty state
  const rightEmpty = $('#right-empty');
  rightEmpty.classList.add('hidden');
  rightEmpty.classList.remove('error');
  const img = $('#stage-image');
  img.classList.add('hidden');
  const stage = state.rightSource === 'stage' ? state.stages.find((s) => s.id === state.selectedStage) : state.stages.find((s) => `stage:${s.id}` === state.rightSource);
  $('#right-kicker').textContent = 'Model';
  $('#right-title').textContent = stage ? `${stage.title ?? stage.id}${stage.status && stage.status !== 'done' ? ` · ${stage.status}` : ''}` : '';
  if (state.stagesError) {
    emptyState(rightEmpty, 'stages/stages.json has a problem', state.stagesError);
    rightEmpty.classList.add('error');
  } else if (!state.stages.length)
    emptyState(
      rightEmpty,
      'No stages yet',
      'Write `stages/stages.json`: an ordered list of pipeline stages (`centerlines`, `points`, `mesh` or `image`), each with its data file in `stages/`. The newest finished stage is shown here and the view refreshes when the agent writes a new one.',
    );
  else if (right.errors?.length) {
    emptyState(rightEmpty, 'Could not show this stage', ...right.errors);
    rightEmpty.classList.add('error');
  } else if (right.shown?.[0]?.pending) {
    const s = right.shown[0].entry.item;
    emptyState(rightEmpty, `${s.title ?? s.id} is ${s.status ?? 'pending'}`, s.file ? `Waiting for the agent to write \`stages/${s.file}\`.` : 'This stage has no file yet.', s.notes ? h('div', { class: 'muted' }, s.notes) : '');
  } else if (right.shown?.[0]?.kind === 'image') {
    img.src = right.shown[0].url;
    img.classList.remove('hidden');
  }
  if (stage?.status === 'failed' && stage.notes && !right.errors?.length) {
    emptyState(rightEmpty, `${stage.title ?? stage.id} failed`, stage.notes);
    rightEmpty.classList.add('error');
  }
  // stepper (the stage timeline inside the model panel)
  const stepper = $('#stage-stepper');
  fill(stepper, 
    ...state.stages.filter((s) => s.file).map((s) =>
      h(
        'button',
        {
          class: s.id === state.selectedStage && state.rightSource === 'stage' ? 'selected' : '',
          dataset: { status: s.status ?? 'pending' },
          title: `${stageLabel(s)}${s.notes ? `\n${s.notes}` : ''}`,
          'aria-label': stageLabel(s),
          onclick: () => selectStage(s.id),
        },
        s.role === 'comparison' ? 'Compare' : String(stageNumber(s)),
      ),
    ),
  );
  stepper.querySelector('button.selected')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  // legends
  fill($('#right-legend'), ...legendFor(currentModel(right)));
  fill($('#left-legend'), 
    ...(state.page === 'slice'
      ? legendFor(currentModel(right), true)
      : (left.shown ?? [])
          .filter((v) => v.entry?.item)
          .map((v) => h('span', {}, h('i', { style: { background: v.kind === 'stack' ? '#8a9095' : refColor(v.entry.item) } }), v.entry.item.label ?? v.entry.item.id))),
  );
  $('#workspace').classList.toggle('slice-active', state.page === 'slice');
}
function legendFor(visual, slice = false) {
  if (!visual) return [];
  const out = [];
  const palette = slice ? SLICE_COLORS : LABEL_COLORS;
  if (state.display.color === 'label' || slice) {
    const labels = visual.data.cl.stats.labels;
    for (const [key, name] of [
      ['A', 'arteriole'],
      ['V', 'venule'],
      ['C', 'capillary'],
    ])
      if (Object.keys(labels).some((l) => l.charAt(0).toUpperCase() === key)) out.push(h('span', {}, h('i', { style: { background: palette[key] } }), name));
    if (labels['-']) out.push(h('span', {}, h('i', { style: { background: palette.null } }), 'unlabelled'));
  } else if (state.display.color === 'diameter') {
    const r = visual.data.cl.diameterRange;
    out.push(h('span', {}, `${fmt.n(r?.[0])} µm`, h('i', { class: 'ramp' }), `${fmt.n(r?.[1])} µm`));
  } else out.push(h('span', {}, 'one colour per segment'));
  if (state.display.flags && visual.flagged.length) out.push(h('span', {}, h('i', { style: { background: FLAG_COLOR } }), `flagged (${visual.flagged.length})`));
  if (state.highlight.segments.size) out.push(h('span', {}, h('i', { style: { background: slice ? SLICE_COLORS.highlight : HIGHLIGHT_COLOR } }), 'highlighted'));
  return out;
}

// ---------------------------------------------------------------- markers
function updateFlags() {
  for (const vp of viewports) {
    const list = [];
    if (state.display.flags) for (const v of vp.shown ?? []) if (v.kind === 'centerlines') for (const s of v.flagged) list.push({ position: segmentMidpoint(v.data.cl, s).toArray(), color: FLAG_COLOR, seg: s.id });
    vp.flags.userData.set(list.slice(0, 5000));
    vp.requestRender();
  }
}
function updateHighlights() {
  const pts = state.highlight.points.map((p) => ({ position: p, color: HIGHLIGHT_COLOR }));
  const sel = state.comments.find((c) => c.id === state.selectedComment);
  if (sel?.position) pts.push({ position: sel.position, color: '#ffb000' });
  for (const vp of viewports) {
    vp.highlights.userData.set(pts);
    vp.probeMarker.userData.set(state.probe?.position ? [{ position: state.probe.position, color: '#ff2d8a' }] : []);
    vp.requestRender();
  }
  sliceView.probe = state.probe?.position ?? null;
  sliceView.draw();
}
function updatePins() {
  const pins = state.comments
    .filter((c) => Array.isArray(c.position) && (state.commentFilter === 'all' || !['resolved', 'wontfix'].includes(c.status)))
    .map((c) => ({ position: c.position, color: STATUS_COLORS[c.status] ?? STATUS_COLORS.open, id: c.id, selected: c.id === state.selectedComment }));
  for (const vp of viewports) {
    vp.pins.userData.set(pins);
    vp.requestRender();
  }
  sliceView.pins = pins;
  sliceView.draw();
  updateHighlights();
}

// ---------------------------------------------------------------- section & slice
function updateSectionRange() {
  const box = domainBox();
  const k = AXES.indexOf(state.section.axis);
  const slider = $('#section-center');
  if (box.isEmpty()) return;
  const lo = box.min.getComponent(k),
    hi = box.max.getComponent(k);
  slider.min = String(Math.floor(lo));
  slider.max = String(Math.ceil(hi));
  if (!state.sectionInit || state.section.center < lo || state.section.center > hi) {
    state.section.center = Math.round((lo + hi) / 2);
    state.sectionInit = true;
  }
  slider.value = String(state.section.center);
}
function applySection() {
  const s = state.section;
  const on = s.on || state.page === 'slice';
  // a slab along the stack axis shows the stack slice at its centre
  const frame = sliceFrame();
  if (on && frame && frame.axis === s.axis && frame.sliceAt(s.center) !== state.sliceIndex) {
    state.sliceIndex = frame.sliceAt(s.center);
    updateSliceView();
  }
  const clip = on ? { axis: s.axis, center: s.center, thickness: s.thickness } : null;
  for (const vp of viewports) vp.setClip(clip);
  $('#section-on').checked = on;
  $('#section-tools').classList.toggle('off', !on);
  $$('#section-axis button').forEach((b) => b.classList.toggle('active', b.dataset.value === s.axis));
  $('#section-center').value = String(s.center);
  $('#section-center-value').textContent = `${s.axis} = ${fmt.n(s.center, 1)} µm${frame && frame.axis === s.axis ? ` · slice ${state.sliceIndex + 1}/${frame.count}` : ''}`;
  $('#section-thickness').value = String(s.thickness);
  updateSliceObjects();
}
function setSectionCenter(value, { fromSlice = false } = {}) {
  state.section.center = value;
  const frame = sliceFrame();
  if (!fromSlice && frame && frame.axis === state.section.axis) state.sliceIndex = frame.sliceAt(value);
  applySection();
  updateSliceView();
}
function setSlice(index) {
  const frame = sliceFrame();
  if (!frame) return;
  index = Math.max(0, Math.min(frame.count - 1, Math.round(index)));
  state.sliceIndex = index;
  if (frame.axis === state.section.axis) {
    state.section.center = Math.round(frame.sliceCoord(index) * 1000) / 1000;
    applySection();
  }
  updateSliceObjects();
  updateSliceView();
  if (state.page === 'slice') renderPanelChrome();
}
function updateSliceObjects() {
  // the stack plane in the reference panel, and optionally in the model panel
  for (const vp of viewports) {
    for (const v of vp.visuals.values()) if (v.kind === 'stack' && v.group.visible) updateSlicePlane(v.plane, state.sliceIndex);
  }
  if (state.stack) {
    if (!right.modelPlane || right.modelPlane.userData.frame !== state.stack) {
      if (right.modelPlane) right.overlay.remove(right.modelPlane);
      right.modelPlane = makeSlicePlane(state.stack);
      right.modelPlane.material.opacity = 0.8;
      right.modelPlane.material.color.set('#8a6a1c');
      right.overlay.add(right.modelPlane);
    }
    right.modelPlane.visible = state.sliceInModel;
    if (state.sliceInModel) updateSlicePlane(right.modelPlane, state.sliceIndex);
    right.requestRender();
  } else if (right.modelPlane) right.modelPlane.visible = false;
}
function updateSliceView() {
  if (state.page !== 'slice') return;
  const frame = sliceFrame();
  if (!frame) return;
  sliceView.setFrame(frame);
  sliceView.setModel(currentModel(right)?.data.cl ?? null);
  sliceView.highlight = state.highlight.segments;
  sliceView.marks = state.highlight.points;
  sliceView.setSlice(state.sliceIndex);
}

// ---------------------------------------------------------------- probing
function probeModel(event) {
  const t0 = performance.now();
  probeModelNow(event);
  state.perf.pickMs = performance.now() - t0;
}
function probeModelNow({ x, y, ray, viewport }) {
  const marker = viewport.pickMarker(viewport.pins, x, y);
  if (marker) return selectComment(marker.id, { fly: false });
  const flag = viewport.pickMarker(viewport.flags, x, y, 8);
  const visual = currentModel(viewport);
  const clip = viewport.clipRange();
  let result = null;
  if (visual) {
    const cl = visual.data.cl;
    const bodyOn = state.display.body,
      linesOn = state.display.lines;
    if (bodyOn) {
      const hit = pickBody(cl, visual.body, ray.origin, ray.direction, clip);
      if (hit) {
        const seg = cl.segments[hit.seg];
        const near = nearestInSegment(cl, seg, hit.point);
        result = { position: hit.point.toArray(), seg, index: near.index, centerline: near.point };
      }
    }
    if (!result && linesOn) {
      const pick = pickNearestPoint(cl, viewport.camera, x, y, viewport.size.width, viewport.size.height, 9, clip);
      if (pick) result = { position: pick.point.toArray(), seg: cl.segments[cl.pointSeg[pick.index]], index: pick.index, centerline: pick.point.toArray() };
    }
    if (!result && flag) {
      const seg = cl.byId.get(flag.seg);
      const mid = segmentMidpoint(cl, seg);
      result = { position: mid.toArray(), seg, index: seg.p[Math.floor(seg.p.length / 2)], centerline: mid.toArray() };
    }
    if (result) {
      const cl2 = cl;
      return setProbe({
        panel: viewport === left ? 'reference' : 'model',
        position: result.position.map(r3),
        centerline: result.centerline.map(r3),
        segment: result.seg.id,
        label: result.seg.label,
        flag: result.seg.flag,
        diameter: diameterAtPoint(cl2, result.index, result.seg.index),
        junction: !!cl2.junction[result.index],
        segmentPoints: result.seg.p.length,
        stage: stageOf(viewport),
      });
    }
  }
  // meshes / points (mesh stages, references shown in this panel)
  const hit = raycastContent(viewport, ray, clip);
  if (hit) return setProbe(describeHit(viewport, hit));
  setProbe(null);
}
function stageOf(vp) {
  const v = vp.shown?.find((x) => x.entry?.type === 'stage');
  return v?.entry.item.id ?? (vp === right ? state.selectedStage : null);
}
const r3 = (v) => Math.round(v * 1000) / 1000;
function nearestInSegment(cl, seg, p) {
  let best = 0,
    bestD = Infinity;
  const P = cl.points;
  for (const i of seg.p) {
    const d = (P[3 * i] - p.x) ** 2 + (P[3 * i + 1] - p.y) ** 2 + (P[3 * i + 2] - p.z) ** 2;
    if (d < bestD) (bestD = d), (best = i);
  }
  return { index: best, point: [P[3 * best], P[3 * best + 1], P[3 * best + 2]] };
}
function raycastContent(vp, ray, clip) {
  const raycaster = new THREE.Raycaster(ray.origin.clone(), ray.direction.clone());
  raycaster.params.Points.threshold = 2;
  const targets = [];
  vp.content.traverseVisible((o) => {
    if ((o.isMesh && !o.isInstancedMesh) || o.isPoints) targets.push(o);
  });
  if (vp.modelPlane?.visible) targets.push(vp.modelPlane);
  const hits = raycaster.intersectObjects(targets, false);
  return hits.find((h) => !clip || h.object.userData.frame || (h.point.getComponent(clip.axis) >= clip.min && h.point.getComponent(clip.axis) <= clip.max)) ?? null;
}
function describeHit(vp, hit) {
  const info = { panel: vp === left ? 'reference' : 'model', position: hit.point.toArray().map(r3), stage: vp === right ? stageOf(vp) : null };
  const frame = hit.object.userData.frame;
  if (frame && hit.uv) {
    const col = hit.uv.x * frame.width - 0.5,
      row = (1 - hit.uv.y) * frame.height - 0.5;
    info.image = { col: Math.round(col), row: Math.round(row), slice: hit.object.userData.index, intensity: sliceView.intensity && pixelValue(frame, hit.object.userData.index, col, row) };
  } else {
    const item = [...vp.visuals.values()].find((v) => v.group.getObjectById(hit.object.id))?.entry?.item;
    info.reference = item?.label ?? item?.id;
  }
  // nearest model segment, so the comment can name it
  const model = currentModel(right);
  if (model) {
    const near = nearestOnCenterline(model.data.cl, hit.point, 25);
    if (near) Object.assign(info, { segment: near.seg.id, label: near.seg.label, flag: near.seg.flag, diameter: near.diameter, distance: r3(near.distance), junction: near.junction });
  }
  return info;
}
const pixelCanvas = document.createElement('canvas');
function pixelValue(frame, index, col, row) {
  const url = frame.imageUrl(index);
  const tex = [...textureCache.entries()].find(([k]) => k.startsWith(url))?.[1];
  const img = tex?.image;
  if (!img) return null;
  const c = Math.round(col),
    r = Math.round(row);
  if (c < 0 || r < 0 || c >= img.naturalWidth || r >= img.naturalHeight) return null;
  pixelCanvas.width = 1;
  pixelCanvas.height = 1;
  const ctx = pixelCanvas.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(img, c, r, 1, 1, 0, 0, 1, 1);
  return ctx.getImageData(0, 0, 1, 1).data[0];
}
function probeFromSlice(info) {
  const near = info.nearest;
  setProbe({
    panel: 'slice',
    position: info.position.map(r3),
    image: { col: Math.round(info.col), row: Math.round(info.row), slice: info.slice, intensity: info.intensity },
    stage: state.selectedStage,
    ...(near ? { segment: near.seg.id, label: near.seg.label, flag: near.seg.flag, diameter: near.diameter, distance: r3(near.distance), junction: near.junction } : {}),
  });
}
function setProbe(probe) {
  state.probe = probe;
  if (probe && state.panel !== 'probe') setPanel('probe');
  state.commenting = false;
  renderProbe();
  updateHighlights();
  $('#status-probe').textContent = probe ? `probe ${fmt.xyz(probe.position)} µm${probe.segment !== undefined ? ` · segment ${probe.segment}` : ''}` : '';
}
for (const vp of viewports) vp.on('click', probeModel);
function onMotion(moving, source) {
  for (const vp of link.on ? viewports : [source]) {
    for (const v of vp.visuals.values()) {
      if (v.kind !== 'centerlines' || !v.heavy || !v.group.visible) continue;
      if (moving) {
        v.lines.object.visible = false;
        v.body.object.visible = false;
        v.body.lod.visible = true;
      } else {
        v.body.lod.visible = false;
        applyDisplay(v);
      }
    }
    vp.requestRender();
  }
}
for (const vp of viewports) vp.on('motion', onMotion);

// Probe At…: type a model-frame point (µm), like Tecplot's Probe At dialog.
function showProbeAt(show) {
  const box = $('#probe-at');
  box.classList.toggle('hidden', !show);
  $('#probe-at-toggle').setAttribute('aria-pressed', String(show));
  if (!show) return;
  const start =
    state.probe?.position ??
    (() => {
      const b = domainBox();
      return b.isEmpty() ? [0, 0, 0] : b.getCenter(new THREE.Vector3()).toArray().map((v) => Math.round(v * 10) / 10);
    })();
  const inputs = AXES.map((a, k) => h('input', { type: 'number', step: 'any', value: String(start[k]), 'aria-label': a, id: `probe-at-${a}` }));
  const go = () => {
    const p = inputs.map((i) => Number(i.value));
    if (!p.every(Number.isFinite)) return toast('Type three numbers (µm).', { error: true });
    probeAt(p);
  };
  for (const i of inputs)
    i.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') go();
      if (e.key === 'Escape') showProbeAt(false);
    });
  fill(
    box,
    h('div', { class: 'probe-at-grid' }, ...AXES.flatMap((a, k) => [h('label', { for: `probe-at-${a}`, text: a.toUpperCase() }), inputs[k]]), h('span', { class: 'muted small', text: 'µm' })),
    h('div', { class: 'button-row' }, h('button', { class: 'primary-button', id: 'probe-at-go', onclick: go }, 'Probe'), h('button', { class: 'secondary-button', onclick: () => showProbeAt(false) }, 'Close')),
  );
  requestAnimationFrame(() => inputs[0].select());
}
function probeAt(position) {
  const info = { panel: 'model', typed: true, position: position.map(r3), stage: state.selectedStage };
  const model = currentModel(right);
  if (model) {
    const near = nearestOnCenterline(model.data.cl, new THREE.Vector3(...position));
    if (near) Object.assign(info, { segment: near.seg.id, label: near.seg.label, flag: near.seg.flag, diameter: near.diameter, distance: r3(near.distance), junction: near.junction });
  }
  if (state.stack) {
    const [col, row, slice] = state.stack.toImage(position);
    const c = Math.round(col),
      r = Math.round(row),
      k = Math.round(slice);
    if (c >= 0 && r >= 0 && k >= 0 && c < state.stack.width && r < state.stack.height && k < state.stack.count)
      info.image = { col: c, row: r, slice: k, intensity: pixelValue(state.stack, k, col, row) };
  }
  setProbe(info);
}

function renderProbe() {
  const body = $('#probe-body');
  const p = state.probe;
  if (!p) {
    fill(body, 
      h('p', { class: 'empty-note', style: { padding: '0' } }, 'Click a panel to read a point.'),
    );
    return;
  }
  const rows = [
    ['Panel', p.typed ? 'typed point (Probe At)' : p.panel + (p.reference ? ` · ${p.reference}` : '')],
    ['Point (µm)', fmt.xyz(p.position, 2)],
  ];
  if (p.segment !== undefined) {
    rows.push(['Segment', `${p.segment}${p.label ? ` · ${p.label}` : ''}`]);
    rows.push(['Diameter', p.diameter !== null && p.diameter !== undefined ? `${fmt.n(p.diameter, 2)} µm` : 'not set']);
    if (p.distance !== undefined) rows.push(['From centerline', `${fmt.n(p.distance, 2)} µm`]);
    if (p.junction) rows.push(['Junction', 'yes']);
  }
  if (p.flag) rows.push(['Flag', p.flag]);
  if (p.image) rows.push(['Image px', `col ${p.image.col}, row ${p.image.row}, slice ${p.image.slice}${p.image.intensity !== null && p.image.intensity !== undefined ? ` · I ${p.image.intensity}` : ''}`]);
  if (p.stage) rows.push(['Stage', p.stage]);
  const dl = h('dl', {}, ...rows.flatMap(([k, v]) => [h('dt', { text: k }), h('dd', { text: String(v) })]));
  const actions = h(
    'div',
    { class: 'button-row' },
    h('button', { class: 'primary-button', id: 'probe-comment', onclick: () => ((state.commenting = true), renderProbe(), $('#comment-text')?.focus()) }, 'Comment here'),
    h('button', { class: 'secondary-button', onclick: () => flyTo(p.position, 60) }, 'Zoom here'),
    p.segment !== undefined ? h('button', { class: 'secondary-button', onclick: () => toggleHighlightSegment(p.segment) }, state.highlight.segments.has(p.segment) ? 'Unmark' : 'Mark seg') : null,
    h('button', { class: 'link-button', onclick: () => setProbe(null) }, 'Clear'),
  );
  fill(body, dl, state.commenting ? commentForm(p) : actions);
}
function commentForm(p) {
  const text = h('textarea', { id: 'comment-text', placeholder: 'What is wrong here? e.g. "this junction looks like a crossing"' });
  const save = async () => {
    if (!text.value.trim()) return text.focus();
    const vp = p.panel === 'reference' ? left : right;
    const frame = sliceFrame();
    const body = {
      text: text.value,
      position: p.position,
      panel: p.panel,
      stage: p.stage ?? state.selectedStage,
      view: state.page === 'slice' ? 'slice' : state.activeView,
      segment: p.segment ?? null,
      camera: p.panel === 'slice' ? null : vp.getCamera(),
    };
    if (state.section.on || state.page === 'slice') body.clip = { ...state.section, on: undefined };
    if (frame && (p.panel === 'slice' || p.image)) body.slice = { axis: frame.axis, index: p.image?.slice ?? state.sliceIndex };
    try {
      const created = await C.postComment(body);
      state.commenting = false;
      await reloadComments();
      selectComment(created.id, { fly: false });
      renderProbe();
      toast('Comment saved to review/comments.json');
    } catch (error) {
      toast(error.message, { error: true });
    }
  };
  text.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) save();
    if (e.key === 'Escape') ((state.commenting = false), renderProbe());
  });
  return h(
    'div',
    { class: 'comment-form' },
    h('div', { class: 'form-meta', text: `${p.panel} · ${p.stage ?? 'no stage'}${p.segment !== undefined ? ` · segment ${p.segment}` : ''}` }),
    text,
    h('div', { class: 'button-row' }, h('button', { class: 'primary-button', id: 'comment-save', onclick: save }, 'Save comment'), h('button', { class: 'secondary-button', onclick: () => ((state.commenting = false), renderProbe()) }, 'Cancel'), h('span', { class: 'muted small' }, 'Ctrl+Enter')),
  );
}
function toggleHighlightSegment(id) {
  const set = state.highlight.segments;
  if (set.has(id)) set.delete(id);
  else set.add(id);
  refreshDisplay();
  renderProbe();
}

// ---------------------------------------------------------------- comments (sidebar list)
function renderComments() {
  const list = $('#comment-list');
  const open = state.comments.filter((c) => !['resolved', 'wontfix'].includes(c.status));
  const count = $('#comments-count');
  count.textContent = open.length ? String(open.length) : '';
  count.classList.toggle('alert', state.comments.some((c) => c.status === 'addressed'));
  count.title = 'open + addressed comments';
  const shown = (state.commentFilter === 'all' ? state.comments : open).slice().reverse();
  $$('#comment-filter button').forEach((b) => b.classList.toggle('active', b.dataset.value === state.commentFilter));
  if (!shown.length) {
    fill(list, 
      h(
        'li',
        { class: 'empty-note' },
        state.comments.length
          ? 'No open comments.'
          : 'No comments yet.',
      ),
    );
    return;
  }
  fill(list, ...shown.map((c) => commentItem(c, { compact: true })));
}
function commentItem(c, { compact = false } = {}) {
  const selected = c.id === state.selectedComment;
  const li = h(
    'li',
    { class: `comment-item ${selected ? 'selected' : ''}`, dataset: { id: c.id }, onclick: (e) => (e.target.closest('button,textarea,a') ? null : selectComment(c.id)) },
    h('div', { class: 'comment-head' }, h('span', { class: `chip ${c.status ?? 'open'}`, text: c.status ?? 'open' }), h('span', { text: [c.stage, c.segment !== null && c.segment !== undefined ? `seg ${c.segment}` : null, c.panel].filter(Boolean).join(' · ') }), h('span', { class: 'when', text: fmt.when(c.created) })),
    h('div', { class: 'comment-text', text: c.text ?? '' }),
  );
  const replies = Array.isArray(c.replies) ? c.replies : [];
  if (replies.length && (selected || !compact))
    li.append(h('div', { class: 'replies' }, ...replies.map((r) => h('div', { class: `reply ${r.author === 'agent' ? 'agent' : ''}` }, h('span', { class: 'who', text: r.author ?? 'agent' }), r.text ?? ''))));
  else if (replies.length) li.append(h('div', { class: 'muted small', style: { marginTop: '4px' } }, `${replies.length} repl${replies.length === 1 ? 'y' : 'ies'}${replies.some((r) => r.author === 'agent') ? ' from the agent' : ''}`));
  if (selected || !compact) {
    const resolved = ['resolved', 'wontfix'].includes(c.status);
    const replyBox = h('textarea', { placeholder: 'Reply…', rows: 2 });
    li.append(
      h(
        'div',
        { class: 'comment-actions' },
        h('div', { class: 'reply-form' }, replyBox),
        h(
          'div',
          { class: 'button-row' },
          h('button', { class: 'secondary-button', onclick: () => goToComment(c) }, 'Show'),
          h('button', { class: resolved ? 'secondary-button' : 'primary-button', onclick: () => patchStatus(c, resolved ? 'open' : 'resolved') }, resolved ? 'Reopen' : 'Mark resolved'),
          h(
            'button',
            {
              class: 'link-button',
              onclick: async () => {
                if (!replyBox.value.trim()) return replyBox.focus();
                await patch(c, { reply: { text: replyBox.value, author: 'human' }, ...(c.status === 'addressed' ? { status: 'open' } : {}) });
              },
            },
            'Reply',
          ),
        ),
      ),
    );
  }
  return li;
}
async function patch(c, changes) {
  try {
    await C.patchComment(c.id, changes);
    await reloadComments();
  } catch (error) {
    toast(error.message, { error: true });
  }
}
const patchStatus = (c, status) => patch(c, { status });

function selectComment(id, { fly = true } = {}) {
  state.selectedComment = state.selectedComment === id && !fly ? id : id;
  renderComments();
  updatePins();
  const c = state.comments.find((x) => x.id === id);
  if (c && fly) goToComment(c);
  if (state.panel !== 'comments') setPanel('comments');
  $(`#comment-list [data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: 'nearest' });
}
function goToComment(c) {
  state.selectedComment = c.id;
  if (c.stage && state.stages.some((s) => s.id === c.stage) && c.stage !== state.selectedStage) {
    state.selectedStage = c.stage;
    state.followLatest = false;
  }
  const page = c.panel === 'slice' ? 'slice' : 'review';
  if (c.slice?.index !== undefined) state.sliceIndex = c.slice.index;
  if (c.clip?.axis) Object.assign(state.section, { on: true, axis: c.clip.axis, center: c.clip.center, thickness: c.clip.thickness ?? state.section.thickness });
  setPage(page, { keepView: true });
  if (c.camera?.position && c.camera?.target) {
    right.setCamera(c.camera);
    for (const fn of right.listeners.change) fn(right);
  } else if (c.position) flyTo(c.position, 80);
  renderComments();
  updatePins();
}

// ---------------------------------------------------------------- sidebar: stages, references, flags
function renderStageList() {
  const list = $('#stage-list');
  $('#stages-note').textContent = state.stages.length ? `${state.stages.filter((s) => s.status === 'done').length}/${state.stages.length} done` : '';
  if (!state.stages.length) {
    fill(list, h('li', { class: 'empty-note' }, ...codeSplit(state.stagesError ? `stages/stages.json: ${state.stagesError}` : 'No stages yet.')));
    return;
  }
  // a compact checklist: one line per step. Steps with a data file can be opened (eye); the rest are ticks only.
  // Notes and numbers sit in the tooltip; only a failed step shows its error inline.
  fill(list, 
    ...state.stages.map((s) => {
      const stats = s.stats && typeof s.stats === 'object' ? Object.entries(s.stats).map(([k, v]) => `${k} ${typeof v === 'number' ? v.toLocaleString('en-US') : v}`).join('\n') : '';
      const viewable = !!s.file;
      return h(
        'li',
        {
          class: `stage-row ${viewable ? 'viewable' : ''} ${s.id === state.selectedStage ? 'selected' : ''} ${s.role === 'comparison' ? 'comparison' : ''}`,
          dataset: { status: s.status ?? 'pending', id: s.id },
          onclick: viewable ? () => selectStage(s.id) : null,
          title: [s.notes, stats].filter(Boolean).join('\n\n'),
        },
        h('span', { class: 'tick' }),
        h('span', { class: 'stage-title', text: stageLabel(s) }),
        viewable ? h('span', { class: 'eye', title: 'Show this step on the right' }) : h('span'),
        s.status === 'failed' && s.notes ? h('div', { class: 'stage-error', text: s.notes.length > 160 ? `${s.notes.slice(0, 160)}…` : s.notes }) : null,
      );
    }),
  );
}
// "7. Crossing audit": step numbers count pipeline steps only; a comparison stage has no number
function stageLabel(s) {
  if (s.role === 'comparison') return s.title ?? s.id;
  return `${stageNumber(s)}. ${s.title ?? s.id}`;
}
const stageNumber = (s) => state.stages.filter((x) => x.role !== 'comparison').indexOf(s) + 1;
function selectStage(id) {
  state.selectedStage = id;
  state.followLatest = id === latestStage()?.id;
  if (state.rightSource !== 'stage') state.rightSource = 'stage';
  renderStageList();
  renderPanels();
}
function renderRefList() {
  const list = $('#ref-list');
  if (!state.references.length) {
    fill(list, h('li', { class: 'empty-note' }, ...codeSplit(state.referencesError ? `references.json: ${state.referencesError}` : 'No reference yet.')));
    return;
  }
  fill(list, 
    ...state.references.map((r) => {
      const check = h('input', {
        type: 'checkbox',
        checked: !state.refHidden.has(r.id),
        onchange: () => {
          if (check.checked) state.refHidden.delete(r.id);
          else state.refHidden.add(r.id);
          renderPanels();
        },
      });
      const isSurface = r.kind === 'stl' || r.kind === 'glb' || r.kind === 'gltf' || r.kind === 'mesh';
      const opacityValue = h('output', { class: 'num' });
      const showOpacity = (v) => (opacityValue.textContent = `${Math.round(v * 100)}%`);
      const opacity = isSurface
        ? h(
            'label',
            { class: 'ref-opacity', title: 'Opacity of this surface' },
            h('span', { text: 'Opacity' }),
            h('input', {
              type: 'range',
              min: 0.05,
              max: 1,
              step: 0.05,
              value: state.refOpacity[r.id] ?? r.opacity ?? 1,
              'aria-label': `Opacity of ${r.label ?? r.id}`,
              oninput: (e) => {
                state.refOpacity[r.id] = Number(e.target.value);
                showOpacity(state.refOpacity[r.id]);
                for (const vp of viewports) for (const v of vp.visuals.values()) if (v.entry?.item?.id === r.id) for (const m of v.material ?? []) setOpacity(m, state.refOpacity[r.id]);
                for (const vp of viewports) vp.requestRender();
              },
            }),
            opacityValue,
          )
        : null;
      if (isSurface) showOpacity(state.refOpacity[r.id] ?? r.opacity ?? 1);
      const meta = r.kind === 'stack' && state.stack ? `${state.stack.count} slices ${state.stack.width}×${state.stack.height} · ${state.stack.axis} step ${fmt.n(state.stack.sliceStep, 2)} µm` : r.file;
      return h(
        'li',
        { class: 'ref-row' },
        check,
        h('span', { class: 'swatch', style: { background: r.kind === 'stack' ? 'linear-gradient(#222,#ccc)' : refColor(r) } }),
        h('span', { text: r.label ?? r.id }),
        h('span', { class: 'ref-meta', text: meta }),
        r.kind === 'stack' && state.stackError ? h('span', { class: 'ref-error', text: state.stackError }) : null,
        opacity,
      );
    }),
  );
}
// The agent's review views (views/<id>.json), above the flagged segments. Titles such as
// "H bridge at [354, 50, 187]" are grouped by kind and listed by their point; other titles come first as they are.
const VIEW_AT = /^(.+?)\s+at\s+\[?\s*(-?[\d.]+),\s*(-?[\d.]+),\s*(-?[\d.]+)\s*\]?$/;
const SHOWN_PER_KIND = 8;
const openKinds = new Set();
function renderViewList() {
  const list = $('#view-list');
  const plain = [],
    kinds = new Map();
  for (const view of state.views) {
    const m = VIEW_AT.exec(view.title ?? '');
    if (!m) plain.push(view);
    else if (kinds.has(m[1])) kinds.get(m[1]).push({ view, at: m.slice(2) });
    else kinds.set(m[1], [{ view, at: m.slice(2) }]);
  }
  const row = (view, at = null) =>
    h(
      'li',
      {
        class: `flag-row view-row ${state.activeView === view.id ? 'selected' : ''}`,
        title: [at ? view.title : null, view.notes].filter(Boolean).join('\n\n'),
        dataset: { view: view.id },
        onclick: () => {
          applyView(view);
          renderViewList();
        },
      },
      at ? h('span', { class: 'at' }, ...at.map((v) => h('span', { text: v }))) : h('span', { text: view.title ?? view.id }),
      view.page ? h('i', { class: 'view-page-mark', text: '↗', title: 'opens a page' }) : null,
    );
  const group = ([kind, items]) => {
    // a long group shows its first rows; the open view is never hidden
    const all = items.length <= SHOWN_PER_KIND + 1 || openKinds.has(kind) || items.slice(SHOWN_PER_KIND).some((x) => x.view.id === state.activeView);
    return [
      h('li', { class: 'check-kind' }, kind.charAt(0).toUpperCase() + kind.slice(1), h('span', { text: String(items.length) })),
      ...(all ? items : items.slice(0, SHOWN_PER_KIND)).map((x) => row(x.view, x.at)),
      all ? null : h('li', { class: 'check-more' }, h('button', { onclick: () => (openKinds.add(kind), renderViewList()) }, `${items.length - SHOWN_PER_KIND} more`)),
    ];
  };
  fill(list, ...plain.map((view) => row(view)), ...[...kinds].map(group), ...state.viewErrors.map((e) => h('li', { class: 'form-error', text: `${e.file}: ${e.error}` })));
  list.classList.toggle('hidden', !state.views.length && !state.viewErrors.length);
}

// The case name in the header: edit in place, Enter or leaving the field saves case.json.
{
  const title = $('#case-title');
  const save = async () => {
    const name = title.value.trim();
    if (!state.case || !name || name === state.case.name) return void (title.value = state.case?.name ?? title.value);
    try {
      await C.putCase({ name });
      await reloadCase();
      toast('Name saved');
    } catch (error) {
      toast(error.message, { error: true });
      title.value = state.case.name;
    }
  };
  title.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') title.blur();
    if (e.key === 'Escape') {
      title.value = state.case?.name ?? '';
      title.blur();
    }
    e.stopPropagation();
  });
  title.addEventListener('blur', save);
}

function renderFlagList() {
  const list = $('#flag-list');
  const visual = currentModel(right);
  const flagged = visual?.flagged ?? [];
  $('#flags-note').textContent = state.views.some((v) => VIEW_AT.test(v.title ?? '')) ? 'x, y, z in µm' : '';
  const total = flagged.length + state.views.length;
  $('#check-count').textContent = total ? String(total) : '';
  if (!visual) {
    fill(list, state.views.length ? null : h('li', { class: 'empty-note', text: 'Nothing to check yet.' }));
    return;
  }
  if (!flagged.length) {
    fill(list, state.views.length ? null : h('li', { class: 'empty-note', text: 'Nothing flagged in this stage.' }));
    return;
  }
  fill(list, 
    h('li', { class: 'check-kind' }, 'Flagged in this stage', h('span', { text: String(flagged.length) })),
    ...flagged.slice(0, 400).map((s) =>
      h(
        'li',
        {
          class: `flag-row ${state.highlight.segments.has(s.id) ? 'selected' : ''}`,
          onclick: () => {
            state.highlight.segments = new Set([s.id]);
            refreshDisplay();
            const box = segmentsBox(visual.data.cl, [s.id]);
            flyTo(box.getCenter(new THREE.Vector3()).toArray(), Math.max(40, box.getSize(new THREE.Vector3()).length() * 2.5));
            renderFlagList();
          },
        },
        h('b', { text: `#${s.id}` }),
        h('span', { text: String(s.flag) }),
      ),
    ),
    flagged.length > 400 ? h('li', { class: 'empty-note', text: `… and ${flagged.length - 400} more` }) : null,
  );
}

// ---------------------------------------------------------------- camera helpers
function fitAll(direction = null) {
  const box = domainBox();
  if (box.isEmpty()) return;
  right.fit(box, direction);
  if (!link.on) left.fit(box, direction);
}
function flyTo(position, height = null) {
  const vp = state.page === 'slice' ? right : right;
  vp.flyTo(position, { height: height ? Math.min(vp.getCamera().height, height) : null });
  if (!link.on) left.flyTo(position, { height: height ? Math.min(left.getCamera().height, height) : null });
  if (state.page === 'slice') {
    const frame = sliceFrame();
    if (frame) {
      const img = frame.toImage(position);
      setSlice(img[2]);
    }
  }
}

// ---------------------------------------------------------------- pages and views
function setPage(page, { keepView = false } = {}) {
  if (!['review', 'slice', 'domain'].includes(page)) page = 'review';
  const was = state.page;
  state.page = page;
  if (!keepView && page === 'review' && state.activeView === 'slice') state.activeView = 'overview';
  // keep other body classes (theme-dark): swap only the page-* class
  for (const c of [...document.body.classList]) if (c.startsWith('page-')) document.body.classList.remove(c);
  document.body.classList.add(`page-${page}`);
  $('#left-host').classList.toggle('hidden', page === 'slice');
  $('#slice-host').classList.toggle('hidden', page !== 'slice');
  $('#workspace').dataset.layout = page === 'slice' ? 'split' : state.layout;
  if (location.hash.split('/')[1] !== page) history.replaceState(null, '', `#/${page}`);
  if (page === 'slice') {
    const frame = sliceFrame();
    if (frame) {
      state.section.axis = frame.axis;
      state.section.thickness = Math.max(state.section.thickness, 0.5);
      setSlice(state.sliceIndex);
    }
    if (was !== 'slice') {
      sliceView.resize();
      const view = { x: 'right', y: 'front', z: 'top' }[state.section.axis];
      right.view(view);
    }
  }
  if (page === 'domain') {
    pages.renderDomainForm(app, $('#domain-form-section'));
    if (was !== 'domain') {
      // show the whole box: no clip, no view notes, fitted
      state.section.on = false;
      state.activeView = 'overview';
      state.highlight = { segments: new Set(), points: [] };
      refreshDisplay();
      $('#view-notes').classList.add('hidden');
      state.layout = 'split';
      $('#workspace').dataset.layout = 'split';
      syncPlotPanel();
      requestAnimationFrame(() => fitAll('iso'));
    }
  }
  else setDomainDraft(null);
  applySection();
  renderPanels();
  requestAnimationFrame(() => {
    for (const vp of viewports) vp.resize();
  });
}
function setDomainDraft(domain) {
  state.domainDraft = domain;
  for (const vp of viewports) vp.setDomain(domain, { draft: true });
}

// Apply a base or agent view (views/<id>.json).
function applyView(view) {
  if (!view) return;
  state.activeView = view.id;
  if (view.layout === 'comments') return setPanel('comments');
  if (view.layout === 'page' || (view.page && !view.camera && !view.left && !view.right && !view.clip && !view.slice))
    return void window.open(C.caseUrl(view.page), '_blank', 'noopener');
  state.layout = view.layout === 'single' || view.layout === 'model' ? 'model' : view.layout === 'reference' ? 'reference' : 'split';
  syncPlotPanel();
  state.leftSource = typeof view.left?.source === 'string' ? view.left.source : 'reference';
  state.rightSource = typeof view.right?.source === 'string' ? view.right.source : 'stage';
  if (state.rightSource.startsWith('stage:') && state.stages.some((s) => `stage:${s.id}` === state.rightSource)) {
    state.selectedStage = state.rightSource.slice(6);
    state.rightSource = 'stage';
    state.followLatest = false;
  }
  if (view.highlight) {
    state.highlight.segments = new Set(Array.isArray(view.highlight.segments) ? view.highlight.segments : []);
    state.highlight.points = Array.isArray(view.highlight.points) ? view.highlight.points.filter((p) => Array.isArray(p) && p.length === 3) : [];
  } else if (!view.base) state.highlight = { segments: new Set(), points: [] };
  if (view.id === 'overview') {
    state.section.on = false;
    state.highlight = { segments: new Set(), points: [] };
  }
  if (view.id === 'section') {
    const frame = sliceFrame();
    state.section.on = true;
    if (frame) state.section.axis = frame.axis;
    updateSectionRange();
  }
  if (view.clip?.axis && AXES.includes(view.clip.axis)) {
    state.section.on = view.clip.on !== false;
    state.section.axis = view.clip.axis;
    if (Number.isFinite(view.clip.center)) state.section.center = view.clip.center;
    if (Number.isFinite(view.clip.thickness)) state.section.thickness = view.clip.thickness;
    state.sectionTouched = true;
  } else if (!view.base) state.section.on = false;
  if (Number.isInteger(view.slice?.index)) state.sliceIndex = view.slice.index;
  else if (state.section.on) {
    const frame = sliceFrame();
    if (frame && frame.axis === state.section.axis) state.sliceIndex = frame.sliceAt(state.section.center);
  }
  const page = view.layout === 'slice' ? 'slice' : 'review';
  showViewNotes(view);
  setPage(page, { keepView: true });
  if (view.camera?.target && view.camera?.position) {
    right.setCamera(view.camera);
    left.setCamera(view.camera);
  } else if (view.id === 'overview') fitAll('iso');
  else if (view.id === 'section') right.view({ x: 'right', y: 'front', z: 'top' }[state.section.axis]);
  else if (state.highlight.segments.size && page !== 'slice') {
    const model = currentModel(right);
    if (model) {
      const box = segmentsBox(model.data.cl, [...state.highlight.segments]);
      if (!box.isEmpty()) flyTo(box.getCenter(new THREE.Vector3()).toArray(), Math.max(40, box.getSize(new THREE.Vector3()).length() * 2));
    }
  }
  if (page === 'slice') {
    // centre the slice and the model on what the view points at
    const focus = state.highlight.points[0] ?? view.camera?.target ?? (() => {
      const model = currentModel(right);
      const box = model && state.highlight.segments.size ? segmentsBox(model.data.cl, [...state.highlight.segments]) : null;
      return box && !box.isEmpty() ? box.getCenter(new THREE.Vector3()).toArray() : null;
    })();
    if (focus) {
      requestAnimationFrame(() => sliceView.zoomTo(focus, 90));
      if (!view.camera) {
        right.view({ x: 'right', y: 'front', z: 'top' }[state.section.axis]);
        right.flyTo(focus, { height: 120, duration: 1 });
      }
    } else sliceView.resetView();
  }
  refreshDisplay();
}
function showViewNotes(view) {
  const box = $('#view-notes');
  if (view.base || !view.id) {
    box.classList.add('hidden');
    return;
  }
  $('#view-notes-title').textContent = view.title ?? view.id;
  C.renderNotes(view.notes ?? '', $('#view-notes-body'));
  box.classList.remove('hidden');
}
$('#view-notes-title').addEventListener('click', () => $('#view-notes').classList.toggle('collapsed'));
$('#slice-controls').addEventListener('input', (e) => {
  if (e.target.dataset.show) sliceView.show[e.target.dataset.show] = e.target.checked;
  if (e.target.id === 'slice-opacity') sliceView.opacity = Number(e.target.value);
  sliceView.draw();
});
$('#slice-controls').addEventListener('pointerdown', (e) => e.stopPropagation());
$('#slice-close').addEventListener('click', () => {
  $('#view-notes').classList.add('hidden');
  applyView(BASE_VIEWS[0]);
});
$('#view-notes-close').addEventListener('click', () => {
  $('#view-notes').classList.add('hidden');
  applyView(BASE_VIEWS[0]);
});

// ---------------------------------------------------------------- toolbar
function bindSegmented(id, get, set) {
  const root = $(id);
  const sync = () => $$('button', root).forEach((b) => b.classList.toggle('active', b.dataset.value === get()));
  root.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-value]');
    if (!b) return;
    set(b.dataset.value);
    sync();
  });
  sync();
  return sync;
}
function refreshDisplay() {
  for (const vp of viewports) {
    vp.depthFade = state.display.color === 'label'; // diameter and segment colours must read true
    for (const v of vp.visuals.values()) if (v.group.visible) applyDisplay(v);
    vp.requestRender();
  }
  renderPanelChrome();
  updateFlags();
  updateHighlights();
  renderFlagList();
  sliceView.highlight = state.highlight.segments;
  sliceView.marks = state.highlight.points;
  sliceView.draw();
}
// ---------------------------------------------------------------- Plot panel (left, like Tecplot's)
$('#layer-lines').addEventListener('change', (e) => ((state.display.lines = e.target.checked), refreshDisplay()));
$('#layer-body').addEventListener('change', (e) => ((state.display.body = e.target.checked), refreshDisplay()));
$('#show-flags').addEventListener('change', (e) => ((state.display.flags = e.target.checked), refreshDisplay()));
$('#color-select').addEventListener('change', (e) => ((state.display.color = e.target.value), refreshDisplay()));
$('#translucency').addEventListener('change', (e) => ((state.display.translucent = e.target.checked), syncPlotPanel(), refreshDisplay()));
$('#translucency-value').addEventListener('input', (e) => {
  state.display.opacity = 1 - Number(e.target.value);
  state.display.translucent = true;
  syncPlotPanel();
  refreshDisplay();
});
$('#view-select').addEventListener('change', (e) => setLayout(e.target.value));
// which views are shown: the in vivo reference, the model, or both side by side
function setLayout(layout) {
  state.layout = ['reference', 'model', 'split'].includes(layout) ? layout : 'split';
  if (state.page !== 'slice') $('#workspace').dataset.layout = state.layout;
  try {
    localStorage.setItem('mvcad-layout', state.layout);
  } catch {}
  syncPlotPanel();
  requestAnimationFrame(() => {
    for (const vp of viewports) vp.resize();
  });
}
function syncPlotPanel() {
  const d = state.display;
  $('#layer-lines').checked = d.lines;
  $('#layer-body').checked = d.body;
  $('#show-flags').checked = d.flags;
  $('#color-select').value = d.color;
  $('#translucency').checked = d.translucent;
  $('#translucency-value').value = String(Math.round((1 - d.opacity) * 100) / 100);
  $('#translucency-value').disabled = !d.body;
  $('#view-select').value = state.layout;
  $('.link-check').classList.toggle('hidden', state.layout !== 'split');
}
$('#link-cameras').addEventListener('change', (e) => link.set(e.target.checked, right));
$('#view-buttons').addEventListener('click', (e) => {
  const v = e.target.closest('button')?.dataset.view;
  if (!v) return;
  if (v === 'fit') fitAll();
  else {
    right.view(v);
    if (!link.on) left.view(v);
  }
});
const syncAxis = bindSegmented(
  '#section-axis',
  () => state.section.axis,
  (v) => {
    state.section.axis = v;
    state.section.on = true;
    state.sectionTouched = true;
    state.sectionInit = false;
    updateSectionRange();
    applySection();
  },
);
$('#section-on').addEventListener('change', (e) => {
  state.section.on = e.target.checked;
  applySection();
});
$('#section-center').addEventListener('input', (e) => {
  state.section.on = true;
  setSectionCenter(Number(e.target.value));
});
$('#section-thickness').addEventListener('change', (e) => {
  const v = Number(e.target.value);
  if (v > 0) state.section.thickness = v;
  applySection();
});
$('#comment-filter').addEventListener('click', (e) => {
  const v = e.target.closest('button')?.dataset.value;
  if (!v) return;
  state.commentFilter = v;
  renderComments();
  updatePins();
});
// ---------------------------------------------------------------- ribbon and the one side panel
// Each big ribbon button shows its section in the side panel; pressing the open one again hides the panel.
const PANELS = ['stages', 'refs', 'check', 'probe', 'comments', 'domain', 'build'];
function setPanel(name, { toggle = false } = {}) {
  if (!PANELS.includes(name)) name = 'stages';
  const closed = $('#main').classList.contains('right-closed');
  if (toggle && name === state.panel && !closed) return setRightPanel(false);
  state.panel = name;
  for (const el of $$('#right-sidebar .side-panel')) el.classList.toggle('hidden', el.dataset.panel !== name);
  if (closed) setRightPanel(true);
  else syncRibbon();
  if (name === 'domain' && state.page !== 'domain') setPage('domain');
  if (name !== 'domain' && state.page === 'domain') setPage('review');
  if (name === 'build') pages.refresh(app, 'build');
  try {
    localStorage.setItem('mvcad-panel', name);
  } catch {}
}
function syncRibbon() {
  const open = !$('#main').classList.contains('right-closed');
  for (const b of $$('#ribbon .ribbon-button[data-panel]')) b.setAttribute('aria-pressed', String(open && b.dataset.panel === state.panel));
}
$('#ribbon').addEventListener('click', (e) => {
  const b = e.target.closest('.ribbon-button[data-panel]');
  if (b) setPanel(b.dataset.panel, { toggle: true });
});
$('#probe-at-button').addEventListener('click', () => {
  setPanel('probe');
  showProbeAt(true);
});
$('#probe-at-toggle').addEventListener('click', () => showProbeAt($('#probe-at').classList.contains('hidden')));
// side panel (stages, reference, flags): open or closed, remembered in this browser
function setSidebar(open) {
  $('#main').classList.toggle('sidebar-closed', !open);
  const b = $('#sidebar-toggle');
  b.setAttribute('aria-expanded', String(open));
  b.title = `${open ? 'Hide' : 'Show'} side panel (Ctrl/⌘ B)`;
  try {
    localStorage.setItem('mvcad-sidebar', open ? 'open' : 'closed');
  } catch {}
}
$('#sidebar-toggle').addEventListener('click', () => setSidebar($('#main').classList.contains('sidebar-closed')));
// the right panel shows the section picked on the ribbon
function setRightPanel(open) {
  $('#main').classList.toggle('right-closed', !open);
  try {
    localStorage.setItem('mvcad-right-panel', open ? 'open' : 'closed');
  } catch {}
  syncRibbon();
  if (!open && state.page === 'domain') setPage('review');
  if (open && state.panel === 'domain' && state.page !== 'domain') setPage('domain');
}
try {
  if (localStorage.getItem('mvcad-sidebar') === 'closed') setSidebar(false);
  const saved = localStorage.getItem('mvcad-layout');
  if (saved) state.layout = saved;
} catch {}

// Drag a side panel's inner edge to resize it; dragging it nearly to the window edge hides the panel.
{
  const main = $('#main');
  const LIMITS = { left: [200, 420], right: [240, 620] };
  const HIDE_BELOW = 120;
  const width = { left: 230, right: 260 };
  const apply = (side) => main.style.setProperty(`--${side}-open-w`, `${width[side]}px`);
  try {
    for (const side of ['left', 'right']) {
      const saved = Number(localStorage.getItem(`mvcad-${side}-width`));
      if (saved >= LIMITS[side][0] && saved <= LIMITS[side][1]) width[side] = saved;
      apply(side);
    }
  } catch {}
  const isOpen = (side) => !main.classList.contains(side === 'left' ? 'sidebar-closed' : 'right-closed');
  const setOpen = (side, open) => (side === 'left' ? setSidebar(open) : setRightPanel(open));
  for (const handle of $$('.resize-handle', main)) {
    const side = handle.dataset.side;
    handle.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      handle.setPointerCapture(e.pointerId);
      handle.classList.add('active');
      main.classList.add('resizing');
      const box = main.getBoundingClientRect();
      const move = (ev) => {
        const w = side === 'left' ? ev.clientX - box.left : box.right - ev.clientX;
        if (w < HIDE_BELOW) {
          if (isOpen(side)) setOpen(side, false);
          return;
        }
        const other = side === 'left' ? 'right' : 'left';
        const room = box.width - 360 - (isOpen(other) ? width[other] : 0); // keep the 3D views usable
        width[side] = Math.round(Math.max(LIMITS[side][0], Math.min(LIMITS[side][1], room, w)));
        apply(side);
        if (!isOpen(side)) setOpen(side, true);
      };
      const up = () => {
        handle.removeEventListener('pointermove', move);
        handle.removeEventListener('pointerup', up);
        handle.removeEventListener('pointercancel', up);
        handle.classList.remove('active');
        main.classList.remove('resizing');
        try {
          localStorage.setItem(`mvcad-${side}-width`, String(width[side]));
        } catch {}
      };
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', up);
      handle.addEventListener('pointercancel', up);
    });
    // double-click an edge to hide or show that panel
    handle.addEventListener('dblclick', () => setOpen(side, !isOpen(side)));
  }
}
window.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'b') {
    e.preventDefault();
    if (e.shiftKey) setRightPanel($('#main').classList.contains('right-closed'));
    else setSidebar($('#main').classList.contains('sidebar-closed'));
    return;
  }
  if (e.target.closest?.('input, textarea, select, [contenteditable]')) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const step = e.shiftKey ? 5 : 1;
  const sliceKeys = state.page === 'slice' || state.section.on;
  if (sliceKeys && (e.key === 'ArrowRight' || e.key === 'ArrowUp')) {
    e.preventDefault();
    moveSection(step);
  } else if (sliceKeys && (e.key === 'ArrowLeft' || e.key === 'ArrowDown')) {
    e.preventDefault();
    moveSection(-step);
  } else if (e.key === 'PageUp') moveSection(5);
  else if (e.key === 'PageDown') moveSection(-5);
  else if (e.key === 'Escape') setProbe(null);
  else if (e.key === 'f') fitAll();
});
function moveSection(steps) {
  const frame = sliceFrame();
  if (frame && (state.page === 'slice' || frame.axis === state.section.axis)) setSlice(state.sliceIndex + steps);
  else setSectionCenter(state.section.center + steps);
}

// ---------------------------------------------------------------- status bar
function updateStatus() {
  const caseEl = $('#status-case span');
  caseEl.textContent = state.info ? `${state.info.case_dir}` : '';
  const v = currentModel(right);
  if (v) {
    const s = v.data.cl.stats;
    const t = v.timing ?? {};
    $('#status-stage').textContent = `${v.entry.item.id}: ${fmt.int(s.segments)} segments · ${fmt.int(s.points)} points · ${fmt.int(s.junctions)} junctions · body ${fmt.int(v.body.stats.cylinders)} tubes + ${fmt.int(v.body.stats.spheres)} balls`;
    state.perf.stage = {
      id: v.entry.item.id,
      segments: s.segments,
      points: s.points,
      fetchMs: t.fetch,
      jsonMs: t.json,
      parseMs: t.parse,
      linesMs: t.lines,
      bodyMs: t.body,
      bytes: t.bytes,
      cylinders: v.body.stats.cylinders,
      spheres: v.body.stats.spheres,
    };
  } else $('#status-stage').textContent = '';
}
let perfTimer = null;
function updatePerfStatus() {
  if (perfTimer) return;
  perfTimer = setTimeout(() => {
    perfTimer = null;
    const t = state.perf.stage;
    $('#status-perf').textContent = `${t ? `load ${fmt.ms((t.fetchMs ?? 0) + (t.jsonMs ?? 0) + (t.parseMs ?? 0) + (t.linesMs ?? 0) + (t.bodyMs ?? 0))} · ` : ''}draw ${fmt.n(right.lastRenderMs, 1)} ms`;
  }, 250);
}

// Benchmark for tests: orbit the model camera for `frames` frames, forcing the GPU to finish each one.
app.benchmark = async ({ frames = 60, viewport = 'model', moving = false } = {}) => {
  const vp = viewport === 'model' ? right : left;
  if (moving) onMotion(true, vp);
  const gl = vp.renderer.getContext();
  const px = new Uint8Array(4);
  const times = [];
  const start = vp.getCamera();
  const target = new THREE.Vector3().fromArray(start.target);
  const offset = new THREE.Vector3().fromArray(start.position).sub(target);
  for (let i = 0; i < frames; i++) {
    await new Promise((r) => requestAnimationFrame(r));
    const t0 = performance.now();
    offset.applyAxisAngle(new THREE.Vector3(0, 0, 1), (Math.PI * 2) / frames);
    vp.camera.position.copy(target).add(offset);
    vp.camera.lookAt(target);
    vp.renderer.render(vp.scene, vp.camera);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    times.push(performance.now() - t0);
  }
  if (moving) onMotion(false, vp);
  vp.setCamera(start);
  times.sort((a, b) => a - b);
  return { frames, mean: times.reduce((a, b) => a + b, 0) / frames, median: times[Math.floor(frames / 2)], p95: times[Math.floor(frames * 0.95)], max: times[frames - 1] };
};

// ---------------------------------------------------------------- live reload
function onChange(paths) {
  const flash = $('#live-status');
  flash.classList.add('flash');
  setTimeout(() => flash.classList.remove('flash'), 400);
  const jobs = new Set();
  for (const raw of paths) {
    const p = raw.replace(/\\/g, '/');
    state.fileVersion.set(p, version(p) + 1);
    if (p === '*' || p === 'case.json') jobs.add('case');
    if (p === '*' || p.startsWith('stages')) jobs.add('stages');
    if (p === '*' || p.startsWith('reference')) {
      jobs.add('references');
      if (p.startsWith('reference/stack')) {
        state.fileVersion.set('reference/stack', version('reference/stack') + 1);
        C.clearImageCache();
      }
    }
    if (p === '*' || p.startsWith('views')) jobs.add('views');
    if (p === '*' || p.startsWith('review')) jobs.add('comments');
    if (p === '*' || p.startsWith('model')) jobs.add('build');
  }
  // stack.json changes: references must reload the frame
  if (jobs.has('references')) for (const key of [...dataCache.keys()]) if (key.startsWith('ref:')) dataCache.delete(key);
  (async () => {
    if (jobs.has('case')) await reloadCase();
    if (jobs.has('references')) {
      for (const vp of viewports)
        for (const [key, v] of vp.visuals)
          if (v.entry.type === 'ref') {
            vp.content.remove(v.group);
            disposeVisual(v);
            vp.visuals.delete(key);
          }
      await reloadReferences();
      renderRefList();
      sliceView.loadImage(true);
    }
    if (jobs.has('stages')) {
      await reloadStages();
      renderStageList();
    }
    if (jobs.has('views')) {
      await reloadViews();
      renderViewList();
    }
    if (jobs.has('comments')) await reloadComments();
    if (jobs.has('build')) await reloadBuild();
    if (jobs.has('stages') || jobs.has('references') || jobs.has('case')) {
      updateSectionRange();
      await renderPanels();
    }
  })().catch((error) => console.warn('reload failed', error));
}

// ---------------------------------------------------------------- start
async function renderAll() {
  renderStageList();
  renderRefList();
  renderComments();
  renderProbe();
  renderViewList();
  updateSectionRange();
  applySection();
  await renderPanels();
}
async function start() {
  try {
    state.info = await C.getInfo();
  } catch (error) {
    toast(`Viewer server not reachable: ${error.message}`, { error: true, ms: 10000 });
  }
  await reloadCase();
  await Promise.all([reloadStages(), reloadReferences(), reloadViews(), reloadComments(), reloadBuild()]);
  C.onCaseChange(onChange, {
    onStatus: (s) => {
      const el = $('#live-status');
      el.className = `live-status ${s}`;
      el.querySelector('span').textContent = s === 'live' ? 'live' : s;
    },
  });
  const [, page, arg] = location.hash.split('/');
  await renderAll();
  let panel = 'stages';
  try {
    panel = localStorage.getItem('mvcad-panel') || panel;
  } catch {}
  if (PANELS.includes(page)) panel = page; // #/comments, #/build, #/domain, ...
  if (panel === 'domain' && page !== 'domain') panel = 'stages';
  let rightClosed = false;
  try {
    rightClosed = localStorage.getItem('mvcad-right-panel') === 'closed';
  } catch {}
  setPanel(panel);
  if (rightClosed) setRightPanel(false);
  setLayout(state.layout);
  if (page === 'view' && arg) {
    const view = [...BASE_VIEWS, ...state.views].find((v) => v.id === decodeURIComponent(arg));
    if (view) applyView(view);
  } else if (page === 'slice') setPage('slice');
  else if (state.page !== 'domain') setPage('review');
  // a tiny poll while a build runs, in case the file watcher misses an update
  setInterval(() => {
    if (state.build?.status?.state === 'running') reloadBuild();
  }, 3000);
  window.__mvcadReady = true;
}
start();
