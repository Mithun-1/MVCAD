// MVCAD review viewer: state, data loading, the two 3D panels, flags and live reload.
import * as THREE from '../vendor/three.module.min.js';
import { STLLoader } from '../vendor/addons/loaders/STLLoader.js';
import * as C from '../lib/case.js';
import {
  parseCenterlines,
  buildLines,
  buildBody,
  pickSegments,
  segmentColorer,
  pickBody,
  pickNearestPoint,
  nearestOnCenterline,
  segmentMidpoint,
  segmentsBox,
  segmentEnds,
  diameterAtPoint,
  LABEL_COLORS,
  setLabelTheme,
  FLAG_COLOR,
  HIGHLIGHT_COLOR,
} from '../lib/centerlines.js';
import { readDiving, matchDiving, fromTheTop } from '../lib/diving.js';
import { FLAG_BOX, FLAG_CLOTH, flagCursor, flagIcon } from '../lib/flag.js';
import { Tags } from '../lib/tags.js';
import { Viewport, FADED, linkCameras, mirrorCursor } from '../lib/viewport.js';
import { SliceView, SLICE_COLORS } from '../lib/slice.js';
import { $, $$, h, toast, fmt, emptyState, codeSplit, fill } from './dom.js';
import * as pages from './pages.js';
import { addSteppers } from './steppers.js';

const AXES = ['x', 'y', 'z'];
// the human's flags by status; apart from the vessel colours and the agent's orange marks
const STATUS_COLORS = { open: '#ffd60a', addressed: '#5ad1ff', resolved: '#6fcf97', wontfix: '#aeb6bb' };
export const BASE_VIEWS = [
  { id: 'overview', title: 'Overview', layout: 'split', base: true, notes: 'In vivo reference on the left, the selected stage on the right, cameras linked.' },
  { id: 'section', title: 'Section', layout: 'split', base: true, notes: 'A clip slab through both panels. Move it with the Section slider or the arrow keys.' },
  { id: 'slice', title: 'Slice overlay', layout: 'slice', base: true, notes: 'The stack slice with the model cross-sections drawn on it.' },
  { id: 'flags', title: 'Flags', layout: 'flags', base: true, notes: 'All flags with their status and the agent replies.' },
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
  diving: [], // the diving vessels of edits/diving.json (lib/diving.js)
  divingError: null,
  build: null,
  stack: null, // stack frame (lib/case.js) of the first reference item of kind "stack"
  stackError: null,
  selectedStage: null,
  followLatest: true,
  display: { lines: true, body: true, color: 'label', flags: true },
  section: { on: false, axis: 'y', center: 0, thickness: 10 },
  sliceIndex: 0,
  sliceBinary: false, // the slice in black and white instead of its gray values
  sliceInModel: false,
  page: 'review',
  panel: 'stages',
  activeView: 'overview',
  layout: 'split',
  leftSource: 'reference',
  rightSource: 'stage',
  highlight: { segments: new Set(), points: [] },
  probe: null, // what is known about the flagged point: position, segment, diameter, ...
  draft: null, // the same, while its flag is not saved yet
  selectedComment: null,
  vessel: null, // id of the segment picked in Edits
  commentFilter: 'all', // all | seen | needs | resolved (the Flags list; see flagFilter)
  resolvedOpen: false, // All folds the resolved flags into a section at the bottom of the list; is it open?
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
mirrorCursor(left, right, () => link.on);
const sliceView = new SliceView($('#slice-host'), {
  onProbe: (info) => pointPicked(sliceInfo(info)),
  onDraw: () => placeNote(),
  onPin: (pin) => pin.draft || selectComment(pin.id, { fly: false }),
});
const viewports = [left, right];
app.left = left;
app.right = right;
for (const vp of viewports) {
  vp.visuals = new Map();
  vp.tags = new Tags(vp);
  vp.on('render', () => updatePerfStatus());
  vp.on('render', () => placeNote());
  const bar = $(vp === left ? '#left-scale' : '#right-scale');
  vp.on('render', () => {
    const { um, px } = vp.scaleBar();
    bar.classList.toggle('hidden', !vp.shown?.some((v) => v.group && !v.pending));
    bar.style.width = `${px}px`;
    bar.textContent = um >= 1000 ? `${um / 1000} mm` : `${Number(um.toPrecision(1))} µm`;
  });
}

// ---------------------------------------------------------------- theme
// The page colours are CSS tokens (styles.css); these are the colours inside the 3D views. faded: opacity of the vessels
// round the diving ones.
const THEMES = {
  light: { box: 0xb4babd, ground: 0x5a6468, hemisphere: 1.9, light: 1.9, fade: [0.25, 1.35], points: '#2f4b66', slice: 0x1b2a3a, faded: 0.32 },
  dark: { box: 0x4a5156, ground: 0x101416, hemisphere: 1.3, light: 2.3, fade: [0.05, 1.12], points: '#9fb4c8', slice: 0xdfe6ea, faded: 0.25 },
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
});

// ---------------------------------------------------------------- loading
const version = (rel) => state.fileVersion.get(rel) ?? 0;
const dataCache = new Map(); // key -> Promise<data>

const fileKey = (stage) => `${stage.id}|${stage.file}|${stage.updated ?? ''}|${version(`stages/${stage.file}`)}`;
function stageKey(stage) {
  return `stage:${fileKey(stage)}|${newEdits(stage).map((c) => c.id + c.edit.changed).join()}`;
}
// Edits made after the stage was written show at once, before the agent has rebuilt it
function newEdits(stage) {
  return state.comments.filter((c) => c.edit && !c.edit.undone && c.status !== 'wontfix' && c.stage === stage.id && !(Date.parse(c.edit.changed) <= Date.parse(stage.updated)));
}
function withEdits(json, edits) {
  if (!edits.length || !Array.isArray(json.segments)) return json;
  const removed = new Set(edits.filter((c) => c.edit.op === 'remove').map((c) => c.segment)),
    diameter = new Map(edits.filter((c) => c.edit.op === 'diameter').map((c) => [c.segment, c.edit.d]));
  const segments = json.segments
    .map((s, k) => ({ ...s, id: s.id ?? k }))
    .filter((s) => !removed.has(s.id))
    .map((s) => (diameter.has(s.id) ? { ...s, d: diameter.get(s.id), dp: undefined } : s));
  return { ...json, segments };
}
let lastJson = null; // the stage shown last, as read, so that an edit does not load it again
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
        const edits = newEdits(stage),
          of = fileKey(stage);
        let t1 = t0,
          bytes = 0;
        if (lastJson?.of !== of) {
          const response = await fetch(C.caseUrl(rel), { cache: 'no-store' });
          if (!response.ok) throw new Error(`${rel}: ${response.status === 404 ? 'file not found' : response.statusText}`);
          const text = await response.text();
          t1 = performance.now();
          bytes = text.length;
          lastJson = { of, json: JSON.parse(text) };
        }
        const { json } = lastJson;
        const t2 = performance.now();
        const cl = parseCenterlines(withEdits(json, edits), { name: rel });
        const t3 = performance.now();
        return { kind: 'centerlines', cl, timing: { fetch: t1 - t0, json: t2 - t1, parse: t3 - t2, bytes } };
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
      if (item.kind === 'tiles') return { kind: 'tiles', meta: await C.loadJson(rel), dir: rel.slice(0, rel.lastIndexOf('/') + 1) };
      if (item.kind === 'centerlines') return { kind: 'centerlines', cl: parseCenterlines(await C.loadJson(rel), { name: rel }) };
      if (item.kind === 'points') return { kind: 'points', points: new Float32Array((await C.loadJson(rel)).points ?? []) };
      throw new Error(`Unknown reference kind "${item.kind}". Use stl, glb, tiles, stack, centerlines or points.`);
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
      state.sliceIndex = state.stackSeen ? Math.min(state.sliceIndex, state.stack.count - 1) : state.stack.count >> 1; // start in the middle
      state.stackSeen = true;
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
    state.comments = (await C.getFlags()).flags.filter((c) => c && c.id);
  } catch (error) {
    state.comments = [];
    toast(`review/flags.json: ${error.message}`, { error: true });
  }
  renderComments();
  updatePins();
  // the edits show in the model
  const now = state.stages.map(stageKey).join();
  if (shownStages !== null && now !== shownStages) {
    for (const key of dataCache.keys()) if (key.startsWith('stage:') && !isCurrentKey(key)) dataCache.delete(key);
    await renderPanels();
  }
  shownStages = now;
}
let shownStages = null;
async function reloadDiving() {
  try {
    state.diving = readDiving(await C.getDiving());
    state.divingError = null;
  } catch (error) {
    state.diving = [];
    state.divingError = error.message;
  }
}
// The agent's message board (node mvcad.mjs say <case> "text")
let board = {};
async function reloadBoard() {
  try {
    board = await C.getBoard();
  } catch (error) {
    board = {};
    console.warn('review/board.json', error);
  }
  renderBoard();
}
function renderBoard() {
  $('#board-text').textContent = board.text || 'No message yet.';
  $('#board-text').classList.toggle('muted', !board.text);
  $('#board-when').textContent = board.text ? fmt.when(board.updated) : '';
}
setInterval(renderBoard, 30000); // the age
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
  const clip = vp.clipPlanes;
  const visual = { group, data, entry, kind: data.kind, clippingPlanes: clip };
  if (data.kind === 'centerlines') {
    const t0 = performance.now();
    const options = { clippingPlanes: clip, ...colorOptions(visual) };
    visual.lines = buildLines(data.cl, options);
    const t1 = performance.now();
    visual.body = buildBody(data.cl, options);
    const t2 = performance.now();
    visual.colorKey = colorKey();
    group.add(visual.lines.object, visual.body.object);
    updateFront(visual, options);
    // big networks draw simplified lines while the camera moves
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
  } else if (data.kind === 'tiles') {
    // full-detail surface in tiles: loaded only for the Section view's slab (updateDetail)
    const material = new THREE.MeshLambertMaterial({ color: refColor(item), side: THREE.DoubleSide, clippingPlanes: clip });
    setOpacity(material, state.refOpacity[item.id] ?? item.opacity ?? 1);
    visual.material = [material];
    visual.retheme = () => material.color.set(refColor(item));
    visual.meshes = new Map(); // tile file -> mesh in this viewport
    visual.box = new THREE.Box3();
    for (const t of data.meta.tiles ?? []) visual.box.expandByPoint(new THREE.Vector3(...t.min)).expandByPoint(new THREE.Vector3(...t.max));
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
      styleSlicePlane(visual.plane);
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
  const material = new THREE.MeshBasicMaterial({ color: theme().slice, side: THREE.DoubleSide, transparent: true, opacity: 1, depthWrite: false, fog: false });
  const mesh = new THREE.Mesh(geometry, material);
  mesh.renderOrder = 5;
  mesh.userData.frame = frame;
  mesh.userData.index = -1;
  return mesh;
}
// On its own the slice is the image itself. With the surface shown too it is drawn as ink: bright (vessel) pixels in
// ink (light in dark mode), the black background clear, so the surface behind the plane stays visible.
function styleSlicePlane(mesh) {
  const m = mesh.material,
    texture = mesh.userData.texture ?? null;
  if (mesh !== right.modelPlane) {
    const alone = !$('#ref-mesh').checked;
    m.map = alone ? texture : null;
    m.alphaMap = alone ? null : texture;
    m.color.set(alone ? 0xffffff : theme().slice);
  } else m.alphaMap = texture;
  m.needsUpdate = true;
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
  const binary = state.sliceBinary;
  try {
    const key = `${url}|${version('reference/stack')}|${binary ? 'binary' : 'raw'}`;
    let texture = textureCache.get(key);
    if (!texture) {
      const img = await C.loadImage(url);
      // Binary shows the real vessel mask; without one, the raw slice cut at one gray level
      const mask = binary && frame.maskUrl(index);
      texture = new THREE.Texture(mask ? await C.loadImage(mask) : binary ? C.binaryImage(img, frame.meta.threshold) : img);
      texture.userData.raw = img; // what a click reads
      texture.colorSpace = THREE.SRGBColorSpace;
      texture.needsUpdate = true;
      textureCache.set(key, texture);
      if (textureCache.size > 80) {
        const first = textureCache.keys().next().value;
        textureCache.get(first).dispose();
        textureCache.delete(first);
      }
    }
    if (mesh.userData.index !== index || state.sliceBinary !== binary) return;
    mesh.userData.texture = texture;
    styleSlicePlane(mesh);
  } catch (error) {
    console.warn(error);
  }
  for (const vp of viewports) vp.requestRender();
}

function colorOptions(visual) {
  return { mode: state.display.color, highlight: marked(), showFlags: state.display.flags, diving: divingOf(visual) };
}
const colorKey = () => `${isDark()}|${state.display.color}|${state.display.flags}|${[...marked()].join(',')}`;
function applyDisplay(visual) {
  if (visual.kind !== 'centerlines') return;
  const d = state.display;
  const key = colorKey(),
    options = colorOptions(visual);
  if (visual.colorKey !== key || visual.diving !== options.diving) {
    const colorer = segmentColorer(visual.data.cl, options);
    visual.lines.colorize(colorer);
    visual.body.colorize(colorer);
    updateFront(visual, options);
    visual.colorKey = key;
  }
  for (const { lines, body } of visual.front ? [visual, visual.front] : [visual]) {
    lines.object.visible = d.lines;
    lines.setRim(!d.body);
    body.object.visible = d.body;
  }
}

const DIVING_TYPES = { A: 'arteriole', V: 'venule', undecided: 'not decided' }; // by the key of their colour
const typeOf = (vessel) => vessel.type ?? 'undecided';
// With Color set to the diving vessels: their segments in a network, as Map of segment id -> vessel. null when none is
// labelled, or none of them is in this network; it keeps the label colours then (noDiving says so).
function divingOf({ kind, data }) {
  if (state.display.color !== 'diving' || kind !== 'centerlines') return null;
  if (data.diving?.vessels !== state.diving) {
    const segments = new Map();
    matchDiving(data.cl, state.diving).forEach((v, i) => v >= 0 && segments.set(data.cl.segments[i].id, state.diving[v]));
    data.diving = { vessels: state.diving, segments: segments.size ? segments : null };
  }
  return data.diving.segments;
}
// They get a drawing of their own, in front and at full strength, with the marked segments and a name tag each. The
// network itself is drawn as ever, before them, and fades (updateView).
function updateFront(visual, options) {
  dropFront(visual);
  visual.diving = options.diving;
  for (const part of [visual.lines, visual.body]) part.object.renderOrder = options.diving ? FADED : 0;
  if (!options.diving) return;
  const { cl } = visual.data;
  const front = pickSegments(cl, cl.segments.filter((s) => options.diving.has(s.id) || options.highlight.has(s.id)));
  options = { ...options, clippingPlanes: visual.clippingPlanes };
  const tags = divingIn(visual).map((vessel) => {
    const own = front.segments.filter((s) => options.diving.get(s.id) === vessel);
    return { text: vessel.name, color: LABEL_COLORS[typeOf(vessel)], points: fromTheTop(front, own, vessel) };
  });
  visual.front = { cl: front, lines: buildLines(front, options), body: buildBody(front, options), tags };
  visual.group.add(visual.front.lines.object, visual.front.body.object);
}
// The diving vessels that a visual shows, in the order of the file
function divingIn(visual) {
  const found = new Set(visual.diving?.values());
  return state.diving.filter((v) => found.has(v));
}
// The one that a probed segment belongs to
function divingAt({ panel, segment }) {
  const visual = (panel === 'reference' && currentModel(left)) || currentModel(right);
  return visual?.diving?.get(segment) ?? null;
}
// Why there are none to show, when they were asked for
function noDiving(visual) {
  if (state.display.color !== 'diving' || visual?.front) return '';
  if (state.divingError) return state.divingError;
  if (!state.diving.length) return 'No diving vessels are labelled in this case yet.';
  return visual ? `None of the labelled diving vessels (${state.diving.length}) is in this stage.` : '';
}
function dropFront(visual) {
  for (const part of visual.front ? [visual.front.lines, visual.front.body] : []) {
    visual.group.remove(part.object);
    part.dispose();
  }
  visual.front = null;
}
// What a whole view follows: the depth fade (the diameter, segment and diving colours must read true), the faded network
// and the name tags
function updateView(vp) {
  const { color, lines, body } = state.display;
  const fronts = [...vp.visuals.values()].filter((v) => v.group.visible && v.front).map((v) => v.front);
  vp.depthFade = ['label', 'diving'].includes(color) && !fronts.length;
  vp.setFaded(fronts.length ? theme().faded : null);
  vp.tags.set(lines || body ? fronts.flatMap((front) => front.tags) : []);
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
  updateView(vp);
  vp.shown = shown;
  vp.errors = errors;
  vp.requestRender();
  return shown;
}
function isCurrentKey(key) {
  return state.stages.some((s) => stageKey(s) === key) || state.references.some((r) => refKey(r) === key);
}
function disposeVisual(visual) {
  dropFront(visual);
  visual.lines?.dispose();
  visual.body?.dispose();
  visual.group?.traverse((o) => {
    if (o.isMesh && !o.isInstancedMesh && o.geometry !== visual.data?.geometry && !o.userData.tile) o.geometry?.dispose?.();
  });
}

// ---------------------------------------------------------------- full-detail reference tiles
// A big case has a coarse reference surface for the whole box and a full-detail one in tiles (reference kind "tiles").
// While the Section view's slab is at most max_slab_um thick, the tiles it cuts are loaded (nearest the view centre
// first, up to max_triangles) and the coarse surface is hidden; geometry is shared by both panels and kept in an LRU.
const tileCache = new Map(); // url -> { job, geometry, triangles, used }
let tileClock = 0;
function loadTile(url, triangles) {
  let e = tileCache.get(url);
  if (!e) {
    e = { triangles, used: 0, geometry: null };
    e.job = (async () => {
      const { GLTFLoader } = await import('../vendor/addons/loaders/GLTFLoader.js');
      const buffer = await C.loadBinary(url);
      const gltf = await new Promise((ok, fail) => new GLTFLoader().parse(buffer, '', ok, fail));
      let geometry = null;
      gltf.scene.traverse((o) => {
        if (o.isMesh && !geometry) geometry = o.geometry;
      });
      geometry.computeBoundingBox();
      geometry.computeBoundingSphere();
      e.geometry = geometry;
      return geometry;
    })();
    e.job.catch(() => tileCache.delete(url));
    tileCache.set(url, e);
  }
  e.used = ++tileClock;
  return e.job;
}
function trimTileCache(keep) {
  let total = 0;
  for (const e of tileCache.values()) total += e.triangles;
  if (total <= keep) return;
  for (const [url, e] of [...tileCache.entries()].sort((a, b) => a[1].used - b[1].used)) {
    if (total <= keep) break;
    if (!e.geometry || e.used === tileClock) continue;
    for (const vp of viewports)
      for (const v of vp.visuals.values())
        if (v.kind === 'tiles') {
          for (const [file, mesh] of v.meshes)
            if (mesh.geometry === e.geometry) {
              v.group.remove(mesh);
              v.meshes.delete(file);
            }
        }
    e.geometry.dispose();
    tileCache.delete(url);
    total -= e.triangles;
  }
}
function detailWanted(meta) {
  const s = state.section;
  const on = s.on || state.page === 'slice';
  return on && s.thickness <= (meta.max_slab_um ?? 150);
}
async function updateDetail() {
  const s = state.section;
  for (const vp of viewports) {
    for (const visual of vp.visuals.values()) {
      if (visual.kind !== 'tiles') continue;
      const meta = visual.data.meta,
        shownHere = vp.shown?.includes(visual);
      const overview = [...vp.visuals.values()].find((v) => v.entry?.type === 'ref' && v.entry.item.id === meta.overview);
      const active = shownHere && detailWanted(meta);
      if (overview && vp.shown?.includes(overview)) overview.group.visible = !active;
      const token = (visual.detailToken = (visual.detailToken ?? 0) + 1);
      if (!active) {
        for (const mesh of visual.meshes.values()) mesh.visible = false;
        vp.requestRender();
        continue;
      }
      const k = AXES.indexOf(s.axis),
        lo = s.center - s.thickness / 2,
        hi = s.center + s.thickness / 2;
      const target = vp.controls?.target ?? visual.box.getCenter(new THREE.Vector3());
      const cut = (meta.tiles ?? [])
        .filter((t) => t.min[k] <= hi && t.max[k] >= lo)
        .map((t) => ({ t, d: new THREE.Vector3((t.min[0] + t.max[0]) / 2, (t.min[1] + t.max[1]) / 2, (t.min[2] + t.max[2]) / 2).distanceTo(target) }))
        .sort((a, b) => a.d - b.d);
      const cap = meta.max_triangles ?? 6e6;
      const want = new Set();
      let sum = 0;
      for (const { t } of cut) {
        if (sum + t.triangles > cap && want.size) break;
        want.add(t.file);
        sum += t.triangles;
      }
      for (const [file, mesh] of visual.meshes) mesh.visible = want.has(file);
      visual.detail = { tiles: want.size, of: cut.length, triangles: sum };
      vp.requestRender();
      let current = true;
      for (const { t } of cut) {
        if (!want.has(t.file) || visual.meshes.has(t.file)) continue;
        let geometry;
        try {
          geometry = await loadTile(`${visual.data.dir}${t.file}`, t.triangles);
        } catch (error) {
          console.warn(error);
          continue;
        }
        if (token !== visual.detailToken) {
          current = false; // the slab moved on: the newer call carries on
          break;
        }
        const mesh = new THREE.Mesh(geometry, visual.material[0]);
        mesh.userData.tile = true;
        visual.meshes.set(t.file, mesh);
        visual.group.add(mesh);
        vp.requestRender();
      }
      if (current) trimTileCache(2 * cap);
    }
  }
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
  renderVessel();
  updateDetail();
  if (firstFit && (state.case?.domain || !modelBounds().isEmpty())) {
    firstFit = false;
    fitAll('iso');
  }
  // the selected flag reads the stage that is now shown
  const flag = !state.draft && state.comments.find((c) => c.id === state.selectedComment && !c.edit);
  if (flag?.position) setProbe(pointAt(flag.position));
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
  const note = slice ? '' : noDiving(visual);
  if (note) out.push(h('span', {}, note));
  if (state.display.color === 'label' || slice || note) {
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
  } else if (visual.front) {
    const found = divingIn(visual);
    for (const [type, name] of Object.entries(DIVING_TYPES)) {
      const count = found.filter((v) => typeOf(v) === type).length;
      if (count || type !== 'undecided') out.push(h('span', {}, h('i', { style: { background: LABEL_COLORS[type] } }), `${name} (${count})`));
    }
    out.push(h('span', {}, h('i', { style: { background: LABEL_COLORS.C, opacity: theme().faded } }), 'other vessels faded'));
    const lost = state.diving.filter((v) => !found.includes(v)).map((v) => v.name);
    if (lost.length) out.push(h('span', {}, `not found here: ${lost.slice(0, 6).join(', ')}${lost.length > 6 ? ` and ${lost.length - 6} more` : ''}`));
  } else out.push(h('span', {}, 'one colour per segment'));
  if (state.display.flags && visual.flagged.length) out.push(h('span', {}, h('i', { style: { background: FLAG_COLOR } }), `agent marks (${visual.flagged.length})`));
  if (marked().size) out.push(h('span', {}, h('i', { style: { background: slice ? SLICE_COLORS.highlight : HIGHLIGHT_COLOR } }), 'highlighted'));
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
  if (sel?.position && state.display.flags) pts.push({ position: sel.position, color: '#ffb000' });
  for (const vp of viewports) {
    vp.highlights.userData.set(pts);
    vp.requestRender();
  }
  sliceView.draw();
}
// The flags in the model follow the list filter, except that "All" leaves the resolved ones out of the views
// (the selected one always shows).
function updatePins() {
  const shown = (c) => c.id === state.selectedComment || (state.commentFilter === 'all' ? !isClosed(c) : flagFilter(c));
  const pins = state.comments
    .filter((c) => state.display.flags && !c.edit && Array.isArray(c.position) && shown(c))
    .map((c) => ({ position: c.position, color: STATUS_COLORS[c.status] ?? STATUS_COLORS.open, id: c.id, selected: c.id === state.selectedComment }));
  if (state.draft) pins.push({ position: state.draft.position, color: STATUS_COLORS.open, draft: true });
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
  $('#section-center-value').textContent = `${fmt.n(s.center, 1)} µm`;
  $('#section-thickness').value = String(s.thickness);
  $('#section-thickness-value').textContent = `${fmt.n(s.thickness, Number.isInteger(s.thickness) ? 0 : 1)} µm`;
  updateSliceObjects();
  updateDetail();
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
  syncSliceSlider();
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
  sliceView.highlight = marked();
  sliceView.marks = state.highlight.points;
  sliceView.setSlice(state.sliceIndex);
}

// ---------------------------------------------------------------- probing
function probeModel(event) {
  const t0 = performance.now();
  probeModelNow(event);
  state.perf.pickMs = performance.now() - t0;
}
function probeModelNow(event) {
  const { x, y, ray, viewport } = event;
  const k = 22 / FLAG_BOX;
  const marker = viewport.pickMarker(viewport.pins, x, y, 9, FLAG_CLOTH.map((v) => v * k));
  if (marker?.draft) return;
  if (marker) return selectComment(marker.id, { fly: false });
  const flag = viewport.pickMarker(viewport.flags, x, y, 8);
  const visual = currentModel(viewport);
  const clip = viewport.clipRange();
  let result = null;
  if (visual) {
    const cl = visual.data.cl;
    // the diving vessels stand in front of the faded network
    const front = visual.front && vesselAt(visual.front, event, 6);
    if (front) {
      const seg = cl.byId.get(front.seg.id);
      result = { ...front, seg, index: nearestInSegment(cl, seg, new THREE.Vector3(...front.centerline)).index };
    } else result = vesselAt({ cl, body: visual.body }, event, 9);
    if (!result && flag) {
      const seg = cl.byId.get(flag.seg);
      const mid = segmentMidpoint(cl, seg);
      result = { position: mid.toArray(), seg, index: seg.p[Math.floor(seg.p.length / 2)], centerline: mid.toArray() };
    }
    if (result) {
      const cl2 = cl;
      return pointPicked({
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
  pointPicked(hit ? describeHit(viewport, hit) : null);
}
// The vessel of a network under the mouse: its body, or its centerline within tolerance px
function vesselAt({ cl, body }, { x, y, ray, viewport }, tolerance) {
  const clip = viewport.clipRange();
  if (state.display.body) {
    const hit = pickBody(cl, body, ray.origin, ray.direction, clip);
    if (hit) {
      const seg = cl.segments[hit.seg];
      const near = nearestInSegment(cl, seg, hit.point);
      return { position: hit.point.toArray(), seg, index: near.index, centerline: near.point };
    }
  }
  if (state.display.lines) {
    const pick = pickNearestPoint(cl, viewport.camera, x, y, viewport.size.width, viewport.size.height, tolerance, clip);
    if (pick) return { position: pick.point.toArray(), seg: cl.segments[cl.pointSeg[pick.index]], index: pick.index, centerline: pick.point.toArray() };
  }
  return null;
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
  const img = tex?.userData.raw;
  if (!img) return null;
  const c = Math.round(col),
    r = Math.round(row);
  if (c < 0 || r < 0 || c >= img.width || r >= img.height) return null;
  pixelCanvas.width = 1;
  pixelCanvas.height = 1;
  const ctx = pixelCanvas.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(img, c, r, 1, 1, 0, 0, 1, 1);
  return ctx.getImageData(0, 0, 1, 1).data[0];
}
function sliceInfo(info) {
  const near = info.nearest;
  return {
    panel: 'slice',
    position: info.position.map(r3),
    image: { col: Math.round(info.col), row: Math.round(info.row), slice: info.slice, intensity: info.intensity },
    stage: state.selectedStage,
    ...(near ? { segment: near.seg.id, label: near.seg.label, flag: near.seg.flag, diameter: near.diameter, distance: r3(near.distance), junction: near.junction } : {}),
  };
}
// With Flags open, a click in a view plants a flag there and reads the point. In any section, a click in empty space (or Esc) lets go of it and
// closes the right panel, unless that would lose a typed note or domain values that are not saved yet
function pointPicked(info) {
  if (!info) dismiss();
  else if (flagging()) plantFlag(info);
  else if (editing()) pickVessel(info.position);
}
function dismiss() {
  clearPoint();
  if (!state.draft && !(state.page === 'domain' && pages.domainFormTyped())) setRightPanel(false);
}
function clearPoint() {
  if (state.draft && note.text.value.trim()) return; // never lose a written note to a stray click
  if (state.draft) dropDraft();
  state.selectedComment = null;
  setProbe(null);
  setVessel(null);
  renderComments();
  updatePins();
}
function setProbe(probe) {
  state.probe = probe;
  renderProbe();
  $('#status-probe').textContent = probe ? `${fmt.xyz(probe.position)} µm${probe.segment !== undefined ? ` · segment ${probe.segment}` : ''}` : '';
}
for (const vp of viewports) vp.on('click', probeModel);
function onMotion(moving, source) {
  for (const vp of link.on ? viewports : [source]) {
    for (const v of vp.visuals.values()) {
      if (v.kind !== 'centerlines' || !v.heavy || !v.group.visible) continue;
      v.lines.setMoving(moving);
      if (moving) {
        v.lines.object.visible = true;
        v.body.object.visible = false;
      } else applyDisplay(v);
    }
    vp.requestRender();
  }
}
for (const vp of viewports) vp.on('motion', onMotion);

// A typed model-frame point (µm), like Tecplot's Probe At. The fields follow the flagged point.
const probeFields = AXES.map((a) => $(`#probe-at-${a}`));
$('#probe-at').addEventListener('submit', (e) => {
  e.preventDefault();
  if (probeFields.some((f) => f.value === '')) return toast('Type three numbers (µm).', { error: true });
  plantFlag(pointAt(probeFields.map((f) => Number(f.value))));
});
// what the shown model and the stack say about a point
function pointAt(position) {
  const info = { panel: 'model', position: position.map(r3), stage: state.selectedStage };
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
  return info;
}

function renderProbe() {
  const body = $('#probe-body');
  const p = state.probe;
  probeFields.forEach((f, k) => (f.value = p ? String(p.position[k]) : ''));
  body.classList.toggle('hidden', !p);
  if (!p) return;
  const rows = [];
  if (p.segment !== undefined) {
    rows.push(['Segment', `${p.segment}${p.label ? ` · ${p.label}` : ''}`]);
    rows.push(['Diameter', p.diameter !== null && p.diameter !== undefined ? `${fmt.n(p.diameter, 2)} µm` : 'not set']);
    if (p.distance !== undefined) rows.push(['From centerline', `${fmt.n(p.distance, 2)} µm`]);
    if (p.junction) rows.push(['Junction', 'yes']);
    const diving = divingAt(p);
    if (diving) rows.push(['Diving vessel', `${diving.name} · ${DIVING_TYPES[typeOf(diving)]}`]);
    if (diving?.why) rows.push(['Why', diving.why]);
  }
  if (p.flag) rows.push(['Agent mark', p.flag]);
  if (p.image) rows.push(['Image px', `col ${p.image.col}, row ${p.image.row}, slice ${p.image.slice}${p.image.intensity !== null && p.image.intensity !== undefined ? ` · I ${p.image.intensity}` : ''}`]);
  if (p.reference) rows.push(['Reference', p.reference]);
  if (p.stage) rows.push(['Stage', p.stage]);
  const dl = h('dl', {}, ...rows.flatMap(([k, v]) => [h('dt', { text: k }), h('dd', { text: String(v) })]));
  const actions = h(
    'div',
    { class: 'button-row' },
    h('button', { class: 'secondary-button small', onclick: () => flyTo(p.position, 60) }, 'Zoom here'),
    p.segment !== undefined ? h('button', { class: 'secondary-button small', onclick: () => toggleHighlightSegment(p.segment) }, state.highlight.segments.has(p.segment) ? 'Unmark segment' : 'Mark segment') : null,
  );
  fill(body, dl, actions);
}

// ---------------------------------------------------------------- planting a flag
// While the Flags panel is open the cursor is a flag. A click plants it, shows the point in the panel and opens an
// optional note beside it. Save (or Enter) keeps the flag, with or without a note; Esc or another click lets it go.
const flagging = () => state.panel === 'flags' && !$('#main').classList.contains('right-closed');
document.body.style.setProperty('--flag-cursor', flagCursor(STATUS_COLORS.open));
const note = {
  text: h('textarea', { id: 'comment-text', rows: 3, placeholder: 'Note for the agent (optional). #3 refers to flag 3.', 'aria-label': 'Note for the agent' }),
};
note.box = h(
  'div',
  { class: 'flag-note hidden', id: 'flag-note' },
  note.text,
  h('div', { class: 'button-row' }, h('button', { class: 'primary-button', id: 'comment-save', title: 'Enter', onclick: () => saveFlag() }, 'Save flag'), h('button', { class: 'link-button', title: 'Esc', onclick: () => dropDraft() }, 'Cancel')),
);
note.text.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    saveFlag();
  }
  if (e.key === 'Escape') dropDraft();
});
// a second click moves the flag and keeps what was typed
function plantFlag(info) {
  showFlags(true);
  state.draft = info;
  state.selectedComment = null;
  setProbe(info);
  note.box.classList.remove('hidden');
  renderComments();
  updatePins();
  placeNote();
  note.text.focus({ preventScroll: true });
}
function dropDraft() {
  state.draft = null;
  setProbe(null);
  note.text.value = '';
  note.box.classList.add('hidden');
  updatePins();
}
// keep the note beside its flag, inside the view it was planted in
function placeNote() {
  const p = state.draft;
  if (!p) return;
  const inSlice = p.panel === 'slice' && state.page === 'slice';
  const vp = state.page !== 'slice' && (state.layout === 'reference' || (p.panel === 'reference' && state.layout === 'split')) ? left : right;
  const host = $(inSlice || vp === left ? '#left-panel' : '#right-panel');
  if (note.box.parentElement !== host) host.append(note.box);
  const [x, y] = inSlice ? sliceView.project(p.position) : vp.project(p.position);
  const { offsetWidth: w, offsetHeight: height } = note.box;
  const beside = x + 24 + w + 8 <= host.clientWidth ? x + 24 : x - w - 12;
  note.box.style.left = `${Math.max(8, Math.min(host.clientWidth - w - 8, beside))}px`;
  note.box.style.top = `${Math.max(40, Math.min(host.clientHeight - height - 40, y - 24))}px`;
}
let savingFlag = false;
async function saveFlag() {
  const p = state.draft;
  if (!p || savingFlag) return;
  const frame = sliceFrame();
  const body = {
    text: note.text.value.trim(),
    position: p.position,
    panel: p.panel,
    stage: p.stage ?? state.selectedStage,
    view: state.page === 'slice' ? 'slice' : state.activeView,
    segment: p.segment ?? null,
    camera: p.panel === 'slice' ? null : (p.panel === 'reference' ? left : right).getCamera(),
  };
  if (state.section.on || state.page === 'slice') body.clip = { ...state.section, on: undefined };
  if (frame && (p.panel === 'slice' || p.image)) body.slice = { axis: frame.axis, index: p.image?.slice ?? state.sliceIndex };
  savingFlag = true;
  try {
    const created = await C.postFlag(body);
    if (state.commentFilter !== 'all') state.commentFilter = 'all'; // a new flag is not seen yet: only All lists it
    dropDraft();
    await reloadComments();
    selectComment(created.id, { fly: false });
    document.activeElement?.blur();
  } catch (error) {
    toast(error.message, { error: true });
  } finally {
    savingFlag = false;
  }
}
function toggleHighlightSegment(id) {
  const set = state.highlight.segments;
  if (set.has(id)) set.delete(id);
  else set.add(id);
  refreshDisplay();
  renderProbe();
}

// ---------------------------------------------------------------- edits: a new diameter for a vessel, or a vessel removed
// While the Edits panel is open a click picks a vessel of the model. The server saves each edit where the pipeline
// reads it and as a flag for the agent (lib/edits.mjs); the edits are the flags that have an `edit`.
const editing = () => state.panel === 'edits' && !$('#main').classList.contains('right-closed');
// segments drawn in the highlight color: the marked ones and the one picked in Edits
function marked() {
  const { segments } = state.highlight;
  return editing() && state.vessel !== null ? new Set([...segments, state.vessel]) : segments;
}
const shownStage = () => state.stages.find((s) => s.id === stageOf(right));
const pickedVessel = () => (state.vessel === null ? null : (currentModel(right)?.data.cl.byId.get(state.vessel) ?? null));
function pickVessel(position) {
  const model = currentModel(right);
  const near = model && nearestOnCenterline(model.data.cl, new THREE.Vector3(...position), 25);
  state.selectedComment = null;
  setVessel(near ? near.seg.id : null);
  renderComments();
}
function setVessel(id) {
  if (state.vessel === id) return;
  state.vessel = id;
  renderVessel();
  refreshDisplay();
}
const onFace = (p) => {
  const box = domainBox();
  return !box.isEmpty() && AXES.some((a, k) => Math.abs(p[k] - box.min[a]) < 0.01 || Math.abs(p[k] - box.max[a]) < 0.01);
};
function renderVessel() {
  const body = $('#edit-body');
  const seg = pickedVessel();
  body.classList.toggle('hidden', !seg);
  if (!seg) return fill(body);
  const { cl } = currentModel(right).data;
  const ends = segmentEnds(cl, seg).map((e) => ({ at: e.at.map(r3), segments: e.segments, ...(onFace(e.at) ? { opening: true } : {}) }));
  const was = diameterAtPoint(cl, seg.p[Math.floor(seg.p.length / 2)], seg.index);
  const input = h('input', { type: 'number', id: 'edit-diameter', min: 1, max: 200, step: 0.1, value: was === null ? '' : String(Math.round(was * 100) / 100), 'aria-label': 'Diameter in µm' });
  if (shownStage()?.role === 'comparison') return fill(body, h('p', { class: 'muted' }, 'This is the delivered model, for comparison only. Pick one of the stages to edit it.'));
  const base = { stage: stageOf(right), segment: seg.id, label: seg.label, was, position: segmentMidpoint(cl, seg).toArray().map(r3), ends };
  fill(
    body,
    h(
      'form',
      {
        class: 'edit-diameter',
        onsubmit: (e) => {
          e.preventDefault();
          const d = Number(input.value);
          if (!(d >= 1 && d <= 200)) return toast('The diameter must be 1 to 200 µm.', { error: true });
          if (was === null || Math.abs(d - was) > 0.005) saveEdit({ ...base, op: 'diameter', d });
        },
      },
      h('label', { for: 'edit-diameter' }, 'Diameter (µm)'),
      input,
      h('button', { class: 'secondary-button' }, 'Apply'),
    ),
    h('div', { class: 'button-row' }, h('button', { class: 'secondary-button danger', id: 'edit-remove', onclick: () => saveEdit({ ...base, op: 'remove' }) }, 'Remove vessel')),
  );
}
let savingEdit = false;
async function saveEdit(body) {
  if (savingEdit) return;
  savingEdit = true;
  try {
    const flag = await C.postEdit(body);
    if (body.op === 'remove') state.vessel = null;
    state.selectedComment = flag.id;
    await reloadComments();
    document.activeElement?.blur();
  } catch (error) {
    toast(error.message, { error: true });
  } finally {
    savingEdit = false;
  }
}
async function undoEdit(c) {
  try {
    await C.undoEdit(c.id);
    await reloadComments();
  } catch (error) {
    toast(error.message, { error: true });
  }
}
function renderEdits() {
  const edits = state.comments.filter((c) => c.edit);
  const open = edits.filter((c) => !isClosed(c));
  const count = $('#edits-count');
  count.textContent = open.length ? String(open.length) : '';
  count.classList.toggle('alert', open.some((c) => c.status === 'addressed'));
  count.title = 'Edits that are not resolved';
  fillList($('#edit-list'), edits, 'Click a vessel to change its diameter or remove it.');
}

// ---------------------------------------------------------------- flags (sidebar list; saved in review/flags.json)
// The Flags list filter. Seen: open flags the agent has read or works on. Needs you: the agent answered and waits for
// the human (status addressed). Resolved: by the human or by the agent (also "kept as is").
const isClosed = (c) => c?.status === 'resolved' || c?.status === 'wontfix';
const FILTERS = {
  all: () => true,
  seen: (c) => c.status === 'open' && !!(c.seen || c.working),
  needs: (c) => c.status === 'addressed',
  resolved: isClosed,
};
const flagFilter = (c) => (FILTERS[state.commentFilter] ?? FILTERS.all)(c);
const EMPTY = { seen: 'No open flag that the agent has seen.', needs: 'Nothing needs you.', resolved: 'No resolved flags yet.' };
function renderComments() {
  renderEdits();
  const flags = state.comments.filter((c) => !c.edit);
  const open = flags.filter((c) => !isClosed(c));
  const needs = flags.filter(FILTERS.needs);
  const count = $('#comments-count');
  count.textContent = open.length ? String(open.length) : '';
  count.classList.toggle('alert', needs.length > 0);
  count.title = needs.length ? `Flags that are not resolved; ${needs.length} need${needs.length === 1 ? 's' : ''} you` : 'Flags that are not resolved';
  $$('#comment-filter button').forEach((b) => {
    b.classList.toggle('active', b.dataset.value === state.commentFilter);
    const k = flags.filter(FILTERS[b.dataset.value] ?? FILTERS.all).length;
    b.querySelector('.filter-count')?.replaceChildren(k ? String(k) : '');
  });
  const list = $('#comment-list');
  if (!flags.length) return fillList(list, [], 'Click a vessel to read it and plant a flag for the agent. The note is optional.');
  if (state.commentFilter !== 'all') return fillList(list, flags.filter(flagFilter), EMPTY[state.commentFilter] ?? 'No flags.');
  // All: the open flags, then the resolved ones folded away at the bottom (open while one of them is selected)
  const done = flags.filter(isClosed);
  if (done.some((c) => c.id === state.selectedComment)) state.resolvedOpen = true;
  fillList(list, open, 'No open flags.', done.length ? resolvedGroup(done) : null);
}
function resolvedGroup(done) {
  const group = h(
    'details',
    { class: 'resolved-group', ontoggle: (e) => e.currentTarget.isConnected && (state.resolvedOpen = e.currentTarget.open) },
    h('summary', {}, h('span', { text: 'Resolved' }), h('span', { class: 'filter-count', text: String(done.length) })),
    h('ul', { class: 'comment-list' }, ...done.slice().reverse().map((c) => commentItem(c, { compact: true }))),
  );
  group.open = !!state.resolvedOpen;
  return h('li', { class: 'resolved-item' }, group);
}
// newest first, then `tail` (the folded resolved flags); the box somebody types in keeps the focus
function fillList(list, items, empty, tail = null) {
  const typing = list.contains(document.activeElement) && document.activeElement.matches('.reply-form textarea') ? document.activeElement : null;
  const at = typing && [typing.closest('.comment-item').dataset.id, typing.selectionStart, typing.selectionEnd];
  fill(list, items.length ? items.slice().reverse().map((c) => commentItem(c, { compact: true })) : h('li', { class: 'empty-note' }, empty), tail);
  const box = at && list.querySelector(`[data-id="${CSS.escape(at[0])}"] .reply-form textarea`);
  if (box) box.focus({ preventScroll: true }), box.setSelectionRange(at[1], at[2]);
}
// where a flag stands: the agent sets `seen` and `working` (lib/flags.mjs); the agent resolves a simple fix itself, and
// sends the rest to the human as "Needs you" (status addressed); the human resolves those, or replies
const byAgent = (c) => c.resolved_by && c.resolved_by !== 'human';
const flagLabel = (c) =>
  ({ addressed: 'Needs you', wontfix: byAgent(c) ? 'Kept as is by the agent' : 'Kept as is', resolved: byAgent(c) ? 'Resolved by the agent' : 'Resolved' })[c.status] ??
  (c.working ? 'Agent is working on it' : c.seen ? 'Seen by the agent' : 'Not seen yet');
function flagTrack(c) {
  const answer = (c.replies ?? []).filter((r) => r.author === 'agent').at(-1)?.created;
  const at = c.status === 'addressed' ? 3 : c.working ? 2 : c.seen ? 1 : 0;
  const steps = [['Seen', c.seen], ['Working', c.working], ['Needs you', answer], ['Resolved']];
  return h(
    'ol',
    { class: `flag-track ${c.status === 'addressed' ? 'needs' : ''}`, 'aria-label': flagLabel(c) },
    ...steps.map(([name, when], k) => h('li', { class: `${k < at ? 'done' : ''} ${(k === 1 && at === 2) || (k === 2 && at === 3) ? 'now' : ''}`, title: k < at && when ? fmt.when(when) : '', text: name })),
  );
}
// "#12" in a note or a reply links to flag 12
function withRefs(text) {
  const parts = [];
  let last = 0;
  for (const m of String(text).matchAll(/(?<![\w&])#(\d+)\b/g)) {
    const target = state.comments.find((c) => c.n === Number(m[1]));
    if (!target) continue;
    parts.push(text.slice(last, m.index));
    parts.push(
      h(
        'button',
        {
          class: 'flag-ref',
          type: 'button',
          title: `#${target.n}: ${target.text || 'No note'}`,
          onclick: () => {
            if (!target.edit && !flagFilter(target)) state.commentFilter = 'all';
            selectComment(target.id);
          },
        },
        m[0],
      ),
    );
    last = m.index + m[0].length;
  }
  parts.push(text.slice(last));
  return parts;
}
// the check mark in the corner: resolve without opening the flag; on a resolved one it reopens it
const CHECK = 'M4 10.5l4 4 8-9';
function checkButton(c) {
  const closed = isClosed(c);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  for (const [k, v] of Object.entries({ width: 14, height: 14, viewBox: '0 0 20 20', 'aria-hidden': 'true' })) svg.setAttribute(k, v);
  const path = document.createElementNS(svg.namespaceURI, 'path');
  for (const [k, v] of Object.entries({ d: CHECK, fill: 'none', stroke: 'currentColor', 'stroke-width': 2.4, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })) path.setAttribute(k, v);
  svg.append(path);
  const label = closed ? `#${c.n} is resolved. Click to reopen it` : `Resolve #${c.n}`;
  return h('button', { class: `flag-check ${closed ? 'on' : ''}`, type: 'button', title: label, 'aria-label': label, 'aria-pressed': String(closed), onclick: () => patchStatus(c, closed ? 'open' : 'resolved') }, svg);
}
const replyDrafts = new Map(); // typed replies survive a redraw of the list
function commentItem(c, { compact = false } = {}) {
  const selected = c.id === state.selectedComment;
  const li = h(
    'li',
    { class: `comment-item ${selected ? 'selected' : ''}`, dataset: { id: c.id }, onclick: (e) => (e.target.closest('button,textarea,a') ? null : selectComment(c.id)) },
    h(
      'div',
      { class: 'comment-head' },
      c.n ? h('span', { class: 'flag-number', text: `#${c.n}` }) : null,
      h('span', { class: `flag-status ${c.status === 'addressed' ? 'needs' : ''}`, title: flagLabel(c) }, flagIcon(STATUS_COLORS[c.status] ?? STATUS_COLORS.open), h('span', { class: 'flag-label', text: flagLabel(c) })),
      h('span', { class: 'flag-where', text: [c.stage, c.segment !== null && c.segment !== undefined ? `seg ${c.segment}` : null, c.panel].filter(Boolean).join(' · ') }),
      h('span', { class: 'when', text: fmt.when(c.created) }),
      checkButton(c),
    ),
    h('div', { class: `comment-text ${c.text ? '' : 'muted'}` }, c.text ? withRefs(c.text) : 'No note'),
    isClosed(c) ? null : flagTrack(c),
  );
  if (c.edit?.undone) li.classList.add('undone');
  const replies = Array.isArray(c.replies) ? c.replies : [];
  if (replies.length && (selected || !compact))
    li.append(h('div', { class: 'replies' }, ...replies.map((r) => h('div', { class: `reply ${r.author === 'agent' ? 'agent' : ''}` }, h('span', { class: 'who', text: r.author ?? 'agent' }), withRefs(r.text ?? '')))));
  else if (replies.length) li.append(h('div', { class: 'muted small', style: { marginTop: '4px' } }, `${replies.length} repl${replies.length === 1 ? 'y' : 'ies'}${replies.some((r) => r.author === 'agent') ? ' from the agent' : ''}`));
  if (selected || !compact) {
    const resolved = isClosed(c);
    const replyBox = h('textarea', { placeholder: 'Reply… (#3 refers to flag 3)', rows: 2, oninput: (e) => replyDrafts.set(c.id, e.target.value) });
    replyBox.value = replyDrafts.get(c.id) ?? '';
    li.append(
      h(
        'div',
        { class: 'comment-actions' },
        h('div', { class: 'reply-form' }, replyBox),
        h(
          'div',
          { class: 'button-row' },
          c.edit && !c.edit.undone && !resolved
            ? h('button', { class: 'secondary-button', title: 'Take this edit back', onclick: () => undoEdit(c) }, 'Undo')
            : h('button', { class: 'secondary-button', onclick: () => goToComment(c) }, 'Show'),
          h('button', { class: resolved ? 'secondary-button' : 'primary-button', onclick: () => patchStatus(c, resolved ? 'open' : 'resolved') }, resolved ? 'Reopen' : 'Mark resolved'),
          h(
            'button',
            {
              class: 'link-button',
              onclick: async () => {
                if (!replyBox.value.trim()) return replyBox.focus();
                replyDrafts.delete(c.id);
                const sent = await patch(c, { reply: { text: replyBox.value, author: 'human' }, ...(c.status === 'addressed' ? { status: 'open' } : {}) });
                if (!sent) replyDrafts.set(c.id, replyBox.value);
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
    await C.patchFlag(c.id, changes);
    await reloadComments();
    return true;
  } catch (error) {
    toast(error.message, { error: true });
    return false;
  }
}
const patchStatus = (c, status) => patch(c, { status });

function selectComment(id, { fly = true } = {}) {
  if (state.draft && !note.text.value.trim()) dropDraft();
  state.selectedComment = id;
  renderComments();
  updatePins();
  const c = state.comments.find((x) => x.id === id);
  if (c?.edit) setVessel(null);
  else if (c?.position) setProbe(pointAt(c.position));
  if (c && fly) goToComment(c);
  const panel = c?.edit ? 'edits' : 'flags';
  if (state.panel !== panel) setPanel(panel);
  $(`#panel-${panel} [data-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: 'nearest' });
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

// ---------------------------------------------------------------- sidebar: stages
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

const isPageView = (view) => Boolean(view.page) && (view.layout === 'page' || (!view.camera && !view.left && !view.right && !view.clip && !view.slice));
// Apply a base or agent view (views/<id>.json).
function applyView(view) {
  if (!view) return;
  state.activeView = view.id;
  if (view.layout === 'flags') return setPanel('flags');
  if (isPageView(view)) return void window.open(C.caseUrl(view.page), '_blank', 'noopener');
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
    // the distance says how much to show: the cameras have no perspective, so it does not zoom by itself
    const { position: p, target: t, height, zoom } = view.camera;
    const camera = height > 0 || zoom > 0 ? view.camera : { ...view.camera, height: Math.max(30, 1.5 * Math.hypot(p[0] - t[0], p[1] - t[1], p[2] - t[2])) };
    right.setCamera(camera);
    left.setCamera(camera);
    firstFit = false; // opened by a link: keep this place, not the whole box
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
function closeView() {
  $('#view-notes').classList.add('hidden');
  applyView(BASE_VIEWS[0]);
}
$('#slice-close').addEventListener('click', closeView);
$('#view-notes-close').addEventListener('click', closeView);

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
    for (const v of vp.visuals.values()) if (v.group.visible) applyDisplay(v);
    updateView(vp);
    vp.requestRender();
  }
  renderPanelChrome();
  updateFlags();
  updateHighlights();
  sliceView.highlight = marked();
  sliceView.marks = state.highlight.points;
  sliceView.draw();
}
// ---------------------------------------------------------------- Plot panel (left, like Tecplot's)
$('#layer-lines').addEventListener('change', (e) => ((state.display.lines = e.target.checked), refreshDisplay()));
$('#layer-body').addEventListener('change', (e) => ((state.display.body = e.target.checked), refreshDisplay()));
$('#show-flags').addEventListener('change', (e) => showFlags(e.target.checked));
// the human's flags and the agent's marks, together
function showFlags(on) {
  if (state.display.flags === on) return;
  state.display.flags = on;
  syncPlotPanel();
  refreshDisplay();
  updatePins();
}
// In-Vivo: the stack slice, the surface, or both
const REF_GROUPS = { '#ref-stack': (r) => r.kind === 'stack', '#ref-mesh': (r) => r.kind !== 'stack' };
for (const [id, inGroup] of Object.entries(REF_GROUPS))
  $(id).addEventListener('change', (e) => {
    for (const r of state.references.filter(inGroup)) {
      if (e.target.checked) state.refHidden.delete(r.id);
      else state.refHidden.add(r.id);
    }
    syncRefChecks();
    renderPanels();
  });
function syncRefChecks() {
  for (const [id, inGroup] of Object.entries(REF_GROUPS)) {
    const items = state.references.filter(inGroup),
      shown = items.filter((r) => !state.refHidden.has(r.id));
    $(id).disabled = !items.length;
    $(id).checked = shown.length > 0;
  }
  const mesh = state.references.find(REF_GROUPS['#ref-mesh']);
  $('#ref-opacity').disabled = !$('#ref-mesh').checked;
  $('#ref-opacity').value = String(mesh ? (state.refOpacity[mesh.id] ?? mesh.opacity ?? 1) : 1);
  syncOpacityValue();
  syncSliceSlider();
}
function syncOpacityValue() {
  const slider = $('#ref-opacity');
  $('#ref-opacity-value').textContent = `${Math.round(100 * Number(slider.value))} %`;
  slider.closest('.plot-slider').classList.toggle('off', slider.disabled);
}
// which slice of the stack is shown; the section view moves it too
function syncSliceSlider() {
  const slider = $('#ref-slice'),
    stack = state.stack;
  slider.disabled = !stack || !$('#ref-stack').checked;
  slider.closest('.plot-slider').classList.toggle('off', slider.disabled);
  $('#ref-binary').disabled = slider.disabled;
  $('#ref-binary').checked = state.sliceBinary;
  slider.max = String(stack ? stack.count - 1 : 0);
  slider.value = String(state.sliceIndex);
  $('#ref-slice-value').textContent = stack ? `${state.sliceIndex + 1} / ${stack.count}` : '';
  slider.title = stack ? `${stack.axis} = ${fmt.n(stack.sliceCoord(state.sliceIndex), 1)} µm` : '';
}
$('#ref-binary').addEventListener('change', (e) => {
  state.sliceBinary = e.target.checked;
  updateSliceObjects();
  for (const vp of viewports) vp.requestRender();
});
$('#ref-slice').addEventListener('input', (e) => setSlice(Number(e.target.value)));
$('#ref-opacity').addEventListener('input', (e) => {
  const opacity = Number(e.target.value);
  syncOpacityValue();
  for (const r of state.references.filter(REF_GROUPS['#ref-mesh'])) state.refOpacity[r.id] = opacity;
  for (const vp of viewports) {
    for (const v of vp.visuals.values()) if (v.entry?.type === 'ref') for (const m of v.material ?? []) setOpacity(m, opacity);
    vp.requestRender();
  }
});
$('#color-select').addEventListener('change', (e) => {
  state.display.color = e.target.value;
  refreshDisplay();
  if (state.probe) renderProbe(); // names the diving vessel
  const note = noDiving(currentModel(right));
  if (note) toast(note);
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
$('#section-thickness').addEventListener('input', (e) => {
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
const PANELS = ['stages', 'flags', 'edits', 'domain', 'build'];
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
  if (name === 'flags') showFlags(true);
  try {
    localStorage.setItem('mvcad-panel', name);
  } catch {}
}
function syncRibbon() {
  const open = !$('#main').classList.contains('right-closed');
  document.body.classList.toggle('flagging', flagging());
  document.body.classList.toggle('editing', editing());
  if (state.vessel !== null) refreshDisplay(); // the picked vessel is highlighted in Edits only
  if (!flagging() && state.draft && !note.text.value.trim()) dropDraft(); // an empty note is not worth keeping
  for (const b of $$('#ribbon .ribbon-button[data-panel]')) b.setAttribute('aria-pressed', String(open && b.dataset.panel === state.panel));
}
$('#ribbon').addEventListener('click', (e) => {
  const b = e.target.closest('.ribbon-button[data-panel]');
  if (b) setPanel(b.dataset.panel, { toggle: true });
});
// left panel (Plot): open or closed, remembered in this browser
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
  if (e.target.closest?.('input, textarea, select, [contenteditable]')) {
    if (e.key === 'Escape' && e.target.closest('#right-sidebar')) e.target.blur(); // the next Esc closes the panel
    return;
  }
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
  else if (e.key === 'Escape') state.draft ? dropDraft() : dismiss();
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
    if (p === '*' || p === 'edits/diving.json') jobs.add('diving');
    if (p === '*' || p === 'review/board.json') jobs.add('board');
    if (p === '*' || (p.startsWith('review') && p !== 'review/board.json')) jobs.add('flags');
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
      syncRefChecks();
      sliceView.loadImage(true);
    }
    if (jobs.has('stages')) {
      await reloadStages();
      renderStageList();
    }
    if (jobs.has('views')) await reloadViews();
    if (jobs.has('diving')) await reloadDiving();
    if (jobs.has('board')) await reloadBoard();
    if (jobs.has('flags')) await reloadComments();
    if (jobs.has('build')) await reloadBuild();
    if (jobs.has('stages') || jobs.has('references') || jobs.has('case')) {
      updateSectionRange();
      await renderPanels();
    } else if (jobs.has('diving')) refreshDisplay();
    if (jobs.has('diving') && state.probe) renderProbe();
  })().catch((error) => console.warn('reload failed', error));
}

// Agent views (views/<id>.json) open by link: #/view/<id>
function openLinkedView() {
  const [, page, arg] = location.hash.split('/');
  if (page !== 'view' || !arg) return;
  const id = decodeURIComponent(arg);
  const view = [...BASE_VIEWS, ...state.views].find((v) => v.id === id);
  if (view && isPageView(view)) location.assign(C.caseUrl(view.page));
  else if (view) {
    if (state.panel === 'domain') setPanel('stages'); // the domain form draws its own box
    applyView(view);
  } else {
    const broken = state.viewErrors.find((e) => e.file.replace(/^views\//, '') === `${id}.json`);
    toast(broken ? `${broken.file}: ${broken.error}` : `No view "${id}" in this case.`, { error: true });
  }
}
window.addEventListener('hashchange', openLinkedView);

// ---------------------------------------------------------------- start
async function renderAll() {
  renderStageList();
  syncRefChecks();
  renderComments();
  renderProbe();
  updateSectionRange();
  applySection();
  await renderPanels();
}
async function start() {
  addSteppers(); // ‹ › and « » beside every slider
  try {
    state.info = await C.getInfo();
  } catch (error) {
    toast(`Viewer server not reachable: ${error.message}`, { error: true, ms: 10000 });
  }
  await reloadCase();
  await Promise.all([reloadStages(), reloadReferences(), reloadViews(), reloadComments(), reloadBuild(), reloadBoard(), reloadDiving()]);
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
  if (page === 'view' && arg) openLinkedView();
  else if (page === 'slice') setPage('slice');
  else if (state.page !== 'domain') setPage('review');
  // a tiny poll while a build runs, in case the file watcher misses an update
  setInterval(() => {
    if (state.build?.status?.state === 'running') reloadBuild();
  }, 3000);
  window.__mvcadReady = true;
}
start();
