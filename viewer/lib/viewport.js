// A 3D panel: renderer, orthographic camera (z up), orbit controls, render on demand, a clip slab,
// the domain box, the human's flags, probe marker and highlight markers.
//
//   import { Viewport } from '/viewer/lib/viewport.js';
//   const vp = new Viewport(document.querySelector('#host'));
//   vp.content.add(object); vp.fit(box); vp.setClip({ axis: 'y', center: 28, thickness: 10 });
import * as THREE from '../vendor/three.module.min.js';
import { OrbitControls } from '../vendor/addons/controls/OrbitControls.js';
import { drawFlag } from './flag.js';

const AXIS = { x: 0, y: 1, z: 2 };
export const VIEW_DIRECTIONS = {
  iso: [0.62, -0.95, 0.55],
  front: [0, -1, 0],
  back: [0, 1, 0],
  right: [1, 0, 0],
  left: [-1, 0, 0],
  top: [0, -0.0001, 1],
  bottom: [0, 0.0001, -1],
};

function markerTexture(draw, size = 64) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const c = canvas.getContext('2d');
  draw(c, size);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}
let textures;
function getTextures() {
  return (textures ??= {
    ring: markerTexture((c, s) => {
      c.strokeStyle = '#fff';
      c.lineWidth = s * 0.1;
      c.beginPath();
      c.arc(s / 2, s / 2, s * 0.38, 0, Math.PI * 2);
      c.stroke();
    }),
    // the sprite's centre is the arrow's tip, so the flag fills the upper half
    flag: markerTexture((c, s) => drawFlag(c, s / 2, s / 2, s * 0.47, '#fff'), 128),
    cross: markerTexture((c, s) => {
      c.strokeStyle = '#fff';
      c.lineWidth = s * 0.09;
      c.beginPath();
      for (const [a, b, d, e] of [
        [0.08, 0.5, 0.36, 0.5],
        [0.64, 0.5, 0.92, 0.5],
        [0.5, 0.08, 0.5, 0.36],
        [0.5, 0.64, 0.5, 0.92],
      ]) {
        c.moveTo(a * s, b * s);
        c.lineTo(d * s, e * s);
      }
      c.stroke();
      c.beginPath();
      c.arc(s / 2, s / 2, s * 0.06, 0, Math.PI * 2);
      c.fillStyle = '#fff';
      c.fill();
    }),
    probe: markerTexture((c, s) => {
      // a crosshair with a dark rim so it reads on light and dark backgrounds; white parts take the colour
      const arms = [
        [0.06, 0.5, 0.34, 0.5],
        [0.66, 0.5, 0.94, 0.5],
        [0.5, 0.06, 0.5, 0.34],
        [0.5, 0.66, 0.5, 0.94],
      ];
      for (const [width, style] of [
        [0.16, '#000'],
        [0.08, '#fff'],
      ]) {
        c.strokeStyle = style;
        c.lineWidth = s * width;
        c.lineCap = 'round';
        c.beginPath();
        for (const [a, b, d, e] of arms) {
          c.moveTo(a * s, b * s);
          c.lineTo(d * s, e * s);
        }
        c.stroke();
        c.beginPath();
        c.arc(s / 2, s / 2, s * 0.2, 0, Math.PI * 2);
        c.stroke();
      }
    }),
  });
}

export function markerPoints(texture, size, { depthTest = false } = {}) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute([], 3));
  geometry.setAttribute('color', new THREE.Float32BufferAttribute([], 3));
  const material = new THREE.PointsMaterial({
    size,
    sizeAttenuation: false,
    map: texture,
    vertexColors: true,
    transparent: true,
    alphaTest: 0.2,
    depthTest,
    depthWrite: false,
    fog: false,
  });
  const points = new THREE.Points(geometry, material);
  points.renderOrder = 20;
  points.frustumCulled = false;
  points.raycast = () => {};
  points.userData.set = (list) => {
    // list: [{ position: [x,y,z], color: '#hex' }]
    const pos = new Float32Array(list.length * 3),
      col = new Float32Array(list.length * 3),
      c = new THREE.Color();
    list.forEach((item, i) => {
      pos.set(item.position, 3 * i);
      c.set(item.color ?? '#ffffff');
      col.set([c.r, c.g, c.b], 3 * i);
    });
    geometry.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geometry.setAttribute('color', new THREE.BufferAttribute(col, 3));
    points.userData.items = list;
  };
  points.userData.items = [];
  return points;
}

// A sheet of the background colour over all that is drawn before it, at the back of the scene: see setFaded.
function makeVeil(color) {
  const material = new THREE.ShaderMaterial({
    vertexShader: 'void main() { gl_Position = vec4(position.xy, 1.0, 1.0); }',
    fragmentShader: `
      uniform vec3 color;
      void main() {
        gl_FragColor = vec4(color, 1.0);
        #include <colorspace_fragment>
      }`,
    uniforms: { color: { value: color } },
    depthFunc: THREE.AlwaysDepth,
    blending: THREE.CustomBlending,
    blendSrc: THREE.ConstantAlphaFactor,
    blendDst: THREE.OneMinusConstantAlphaFactor,
    blendSrcAlpha: THREE.ZeroFactor,
    blendDstAlpha: THREE.OneFactor,
  });
  const veil = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), material);
  veil.renderOrder = FADED;
  veil.frustumCulled = false;
  veil.raycast = () => {};
  return veil;
}
export const FADED = -1; // renderOrder of the groups that setFaded fades

export class Viewport {
  constructor(host, { name = 'viewport', label = '' } = {}) {
    this.host = host;
    this.name = name;
    this.listeners = { change: new Set(), click: new Set(), render: new Set(), motion: new Set() };
    try {
      this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
    } catch {
      this.failed = true;
      const note = document.createElement('div');
      note.className = 'viewport-error';
      note.textContent = 'The 3D view needs WebGL. Enable hardware acceleration or try another browser.';
      host.append(note);
      return;
    }
    const r = this.renderer;
    r.localClippingEnabled = true;
    r.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    r.setClearColor(0x000000, 0);
    r.domElement.setAttribute('aria-label', `${label || name} 3D view. Drag to orbit, right-drag to pan, scroll to zoom, click to probe.`);
    r.domElement.tabIndex = -1;
    host.append(r.domElement);
    this.scene = new THREE.Scene();
    this.camera = new THREE.OrthographicCamera(-100, 100, 100, -100, -1e6, 1e6);
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(1, -1, 1);
    this.baseHeight = 200;
    this.makeControls(new THREE.Vector3());
    // far vessels fade into the background (setTheme, updateFade); off until a theme is set
    this.scene.fog = new THREE.Fog(0xffffff, 1e8, 1e9);
    this.depthFade = true;
    this.fade = null;
    this.hemisphere = new THREE.HemisphereLight(0xffffff, 0x52647d, 2.1);
    this.scene.add(this.hemisphere);
    const light = new THREE.DirectionalLight(0xffffff, 1.8);
    this.light = light;
    this.scene.add(light, light.target);
    this.content = new THREE.Group();
    this.content.name = 'content';
    this.overlay = new THREE.Group();
    this.overlay.name = 'overlay';
    this.scene.add(this.content, this.overlay);
    // clip slab: two planes, always present so materials never recompile when toggled
    this.clipPlanes = [new THREE.Plane(new THREE.Vector3(0, 1, 0), 1e9), new THREE.Plane(new THREE.Vector3(0, -1, 0), 1e9)];
    this.clip = null;
    const t = getTextures();
    this.pins = markerPoints(t.flag, 46);
    this.flags = markerPoints(t.ring, 20);
    this.highlights = markerPoints(t.ring, 26);
    this.probeMarker = markerPoints(t.probe, 34);
    this.overlay.add(this.flags, this.highlights, this.pins, this.probeMarker);
    this.domainBox = null;
    this.draftBox = null;
    this.axes = new THREE.AxesHelper(1);
    this.axes.setColors(0xc96765, 0x669473, 0x5984bd);
    this.axes.raycast = () => {};
    this.axes.material.fog = false;
    this.boxColor = 0x326fc0;
    this.overlay.add(this.axes);
    this.size = { width: 1, height: 1 };
    new ResizeObserver(() => this.resize()).observe(host);
    this.bindPointer();
    this.resize();
  }
  makeControls(target) {
    const position = this.camera.position.clone();
    this.controls?.dispose();
    const c = new OrbitControls(this.camera, this.renderer.domElement);
    c.enableDamping = false;
    c.minZoom = 1e-4;
    c.maxZoom = 1e4;
    c.zoomSpeed = 1.2;
    c.zoomToCursor = true;
    c.screenSpacePanning = true;
    this.camera.position.copy(position);
    c.target.copy(target);
    c.update();
    // 'motion' (true/false) brackets camera moves, so heavy content can draw a coarse version meanwhile
    c.addEventListener('start', () => (this.armed = true));
    c.addEventListener('end', () => {
      this.armed = false;
      if (this.moving) this.setMoving(false);
    });
    c.addEventListener('change', () => {
      if (this.armed && !this.moving) this.setMoving(true);
      this.requestRender();
      if (!this.silent) for (const fn of this.listeners.change) fn(this);
    });
    this.controls = c;
  }
  setMoving(moving) {
    clearTimeout(this.motionTimer);
    if (moving) {
      if (!this.moving) {
        this.moving = true;
        for (const fn of this.listeners.motion) fn(true, this);
      }
    } else
      this.motionTimer = setTimeout(() => {
        this.moving = false;
        for (const fn of this.listeners.motion) fn(false, this);
        this.requestRender();
      }, 220);
  }
  on(event, fn) {
    this.listeners[event].add(fn);
    return () => this.listeners[event].delete(fn);
  }
  bindPointer() {
    const el = this.renderer.domElement;
    let down = null;
    el.addEventListener('pointerdown', (e) => {
      if (e.button === 0) down = { x: e.clientX, y: e.clientY, time: performance.now() };
    });
    el.addEventListener('pointerup', (e) => {
      if (!down || e.button !== 0) return;
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y);
      down = null;
      if (moved > 4) return;
      const rect = el.getBoundingClientRect();
      const x = e.clientX - rect.left,
        y = e.clientY - rect.top;
      const ndc = new THREE.Vector2((x / rect.width) * 2 - 1, -(y / rect.height) * 2 + 1);
      const ray = new THREE.Raycaster();
      ray.setFromCamera(ndc, this.camera);
      for (const fn of this.listeners.click) fn({ x, y, ndc, ray: ray.ray, raycaster: ray, event: e, viewport: this });
    });
  }
  resize() {
    if (this.failed) return;
    const rect = this.host.getBoundingClientRect();
    const width = Math.max(1, Math.floor(rect.width)),
      height = Math.max(1, Math.floor(rect.height));
    this.size = { width, height };
    this.renderer.setSize(width, height, false);
    this.renderer.domElement.style.width = `${width}px`;
    this.renderer.domElement.style.height = `${height}px`;
    this.updateFrustum();
    this.renderNow();
  }
  updateFrustum() {
    const aspect = this.size.width / this.size.height;
    const h = this.baseHeight / 2;
    const R = Math.max(10, this.radius ?? 1000);
    Object.assign(this.camera, { top: h, bottom: -h, left: -h * aspect, right: h * aspect, near: -R * 10, far: R * 20 });
    this.camera.updateProjectionMatrix();
  }
  requestRender() {
    if (this.failed || this.pending) return;
    this.pending = true;
    requestAnimationFrame(() => {
      this.pending = false;
      this.renderNow();
    });
  }
  renderNow() {
    if (this.failed) return;
    // keep the light over the viewer's shoulder
    const dir = new THREE.Vector3().subVectors(this.camera.position, this.controls.target).normalize();
    this.light.position.copy(this.controls.target).addScaledVector(dir, 1000).addScaledVector(this.camera.up, 300);
    this.light.target.position.copy(this.controls.target);
    this.updateFade();
    const t0 = performance.now();
    this.renderer.render(this.scene, this.camera);
    this.lastRenderMs = performance.now() - t0;
    for (const fn of this.listeners.render) fn(this);
  }
  // Colours that follow the page theme. fade: [start, end] of the depth fade as fractions of the model's depth.
  setTheme({ background, box, ground, hemisphere, light, fade }) {
    if (this.failed) return;
    this.scene.fog.color.set(background);
    this.renderer.setClearColor(background, 1);
    this.hemisphere.groundColor.set(ground);
    this.hemisphere.intensity = hemisphere;
    this.light.intensity = light;
    this.fade = fade;
    this.boxColor = box;
    this.domainBox?.material.color.set(box);
    this.requestRender();
  }
  // Fade the groups with renderOrder FADED to `opacity` (0-1), or null for none. They are drawn first, as they always
  // are; the veil then takes most of their colour away and clears the depth, so the rest of the scene stands in front of
  // them at full strength. As one picture is faded and not each vessel, many behind each other do not add up to a fog.
  setFaded(opacity) {
    if (opacity !== null) {
      if (!this.veil) this.scene.add((this.veil = makeVeil(this.scene.fog.color)));
      this.veil.material.blendAlpha = 1 - opacity;
    }
    if (this.veil) this.veil.visible = opacity !== null;
    this.requestRender();
  }
  // Depth cue for the overview. It eases off when zoomed in, so a deep vessel under inspection keeps its
  // colour, and is off in a section slab and whenever depthFade is false (colours that carry a value).
  updateFade() {
    const fog = this.scene.fog;
    fog.near = 1e8;
    fog.far = 1e9;
    if (!this.fade || !this.depthFade || this.clip || !this.extent) return;
    const { min, max } = this.extent;
    const span = this.baseHeight / this.camera.zoom / (2 * this.radius);
    const k = THREE.MathUtils.smoothstep(span, 0.25, 0.6);
    if (k <= 0) return;
    this.camera.updateMatrixWorld();
    const v = new THREE.Vector3();
    let near = Infinity,
      far = -Infinity;
    for (const x of [min.x, max.x])
      for (const y of [min.y, max.y])
        for (const z of [min.z, max.z]) {
          const depth = -v.set(x, y, z).applyMatrix4(this.camera.matrixWorldInverse).z;
          near = Math.min(near, depth);
          far = Math.max(far, depth);
        }
    const depth = far - near;
    fog.near = near + this.fade[0] * depth;
    fog.far = fog.near + ((this.fade[1] - this.fade[0]) * depth) / k;
  }
  // A round length for a scale bar about maxPx wide: { um, px }
  scaleBar(maxPx = 110) {
    const px = this.size.height / (this.baseHeight / this.camera.zoom);
    const raw = maxPx / px;
    const base = 10 ** Math.floor(Math.log10(raw));
    const um = base * (raw >= 5 * base ? 5 : raw >= 2 * base ? 2 : 1);
    return { um, px: um * px };
  }
  // camera state in model µm: { target, position, up, height } (height = visible height in µm)
  getCamera() {
    return {
      target: this.controls.target.toArray().map(round3),
      position: this.camera.position.toArray().map(round3),
      up: this.camera.up.toArray().map(round3),
      height: round3(this.baseHeight / this.camera.zoom),
    };
  }
  setCamera(state, { silent = false } = {}) {
    if (!state) return;
    const target = new THREE.Vector3().fromArray(state.target ?? this.controls.target.toArray());
    const position = new THREE.Vector3().fromArray(state.position ?? this.camera.position.toArray());
    const up = new THREE.Vector3().fromArray(state.up ?? [0, 0, 1]).normalize();
    this.silent = silent;
    if (!up.equals(this.camera.up)) {
      this.camera.up.copy(up);
      this.camera.position.copy(position);
      this.makeControls(target);
    }
    this.camera.position.copy(position);
    this.controls.target.copy(target);
    if (state.height > 0) this.camera.zoom = this.baseHeight / state.height;
    else if (state.zoom > 0) this.camera.zoom = state.zoom;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.silent = false;
    this.requestRender();
  }
  // Point the camera at the box from a named direction (or a vector), fitting it.
  fit(box, direction = null) {
    if (!box || box.isEmpty()) return;
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3());
    const radius = Math.max(1, size.length() / 2);
    this.radius = radius;
    this.extent = box.clone();
    this.axes.scale.setScalar(Math.max(size.x, size.y, size.z) * 0.08);
    const dir = new THREE.Vector3()
      .fromArray(direction ? (Array.isArray(direction) ? direction : VIEW_DIRECTIONS[direction]) : this.camera.position.clone().sub(this.controls.target).normalize().toArray())
      .normalize();
    if (!Number.isFinite(dir.x) || dir.lengthSq() < 0.5) dir.fromArray(VIEW_DIRECTIONS.iso).normalize();
    // the box's extent on the screen axes for this direction, with a margin
    const look = new THREE.Matrix4().lookAt(dir, new THREE.Vector3(), new THREE.Vector3(0, 0, 1));
    const right = new THREE.Vector3().setFromMatrixColumn(look, 0),
      up = new THREE.Vector3().setFromMatrixColumn(look, 1);
    let w = 0,
      h = 0;
    for (const x of [box.min.x, box.max.x])
      for (const y of [box.min.y, box.max.y])
        for (const z of [box.min.z, box.max.z]) {
          const c = new THREE.Vector3(x, y, z).sub(center);
          w = Math.max(w, Math.abs(c.dot(right)));
          h = Math.max(h, Math.abs(c.dot(up)));
        }
    const aspect = this.size.width / this.size.height;
    this.baseHeight = Math.max(2 * h, (2 * w) / aspect, 1) * 1.12;
    this.updateFrustum();
    this.setCamera({ target: center.toArray(), position: center.clone().addScaledVector(dir, radius * 4).toArray(), up: [0, 0, 1], zoom: 1 });
    for (const fn of this.listeners.change) fn(this);
  }
  view(name) {
    const dir = VIEW_DIRECTIONS[name];
    if (!dir) return;
    const t = this.controls.target.clone();
    const d = new THREE.Vector3().fromArray(dir).normalize();
    this.setCamera({ target: t.toArray(), position: t.clone().addScaledVector(d, (this.radius ?? 100) * 4).toArray(), up: [0, 0, 1], zoom: this.camera.zoom });
    for (const fn of this.listeners.change) fn(this);
  }
  // Smoothly move the target to p (keeping the view direction); height: visible height in µm to end at.
  flyTo(p, { height = null, duration = 380 } = {}) {
    const from = this.getCamera();
    const target = new THREE.Vector3().fromArray(Array.isArray(p) ? p : p.toArray());
    const offset = new THREE.Vector3().fromArray(from.position).sub(new THREE.Vector3().fromArray(from.target));
    const h0 = from.height,
      h1 = height ?? h0;
    const t0 = performance.now();
    this.setMoving(true);
    const step = () => {
      const k = Math.min(1, (performance.now() - t0) / duration);
      if (k >= 1) this.setMoving(false);
      const e = k < 0.5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
      const tgt = new THREE.Vector3().fromArray(from.target).lerp(target, e);
      this.setCamera({ target: tgt.toArray(), position: tgt.clone().add(offset).toArray(), up: from.up, height: h0 * Math.pow(h1 / h0, e) });
      for (const fn of this.listeners.change) fn(this);
      if (k < 1) requestAnimationFrame(step);
    };
    step();
  }
  // clip: null or { axis: 'x'|'y'|'z', center, thickness }
  setClip(clip) {
    this.clip = clip;
    const [a, b] = this.clipPlanes;
    if (!clip) {
      a.set(new THREE.Vector3(0, 1, 0), 1e9);
      b.set(new THREE.Vector3(0, -1, 0), 1e9);
    } else {
      const n = new THREE.Vector3();
      n.setComponent(AXIS[clip.axis], 1);
      const half = Math.max(0.01, clip.thickness / 2);
      // keep points with n·p >= center - half and n·p <= center + half
      a.set(n.clone(), -(clip.center - half));
      b.set(n.clone().negate(), clip.center + half);
    }
    this.requestRender();
  }
  clipRange() {
    if (!this.clip) return null;
    const half = this.clip.thickness / 2;
    return { axis: AXIS[this.clip.axis], min: this.clip.center - half, max: this.clip.center + half };
  }
  setDomain(domain, { draft = false } = {}) {
    const key = draft ? 'draftBox' : 'domainBox';
    if (this[key]) {
      this.overlay.remove(this[key]);
      this[key].geometry.dispose();
      this[key] = null;
    }
    if (domain?.min && domain?.max) {
      const box = new THREE.Box3(new THREE.Vector3().fromArray(domain.min), new THREE.Vector3().fromArray(domain.max));
      const helper = new THREE.Box3Helper(box, draft ? 0xe08a1e : this.boxColor);
      helper.material.transparent = true;
      helper.material.opacity = draft ? 0.95 : 0.55;
      helper.material.depthWrite = false;
      helper.material.fog = false;
      helper.raycast = () => {};
      this.overlay.add(helper);
      this[key] = helper;
      if (!draft) this.axes.position.copy(box.min);
    }
    this.requestRender();
  }
  // project a model point to css px in this viewport
  project(p) {
    const v = new THREE.Vector3().fromArray(Array.isArray(p) ? p : p.toArray()).project(this.camera);
    return [((v.x + 1) / 2) * this.size.width, ((1 - v.y) / 2) * this.size.height, v.z];
  }
  // nearest marker within tolerance px; offset: where the symbol sits from its point
  pickMarker(points, x, y, tolerance = 11, offset = [0, 0]) {
    let best = null,
      bestD = tolerance;
    for (const item of points.userData.items ?? []) {
      const [px, py, pz] = this.project(item.position);
      if (pz < -1 || pz > 1) continue;
      const d = Math.hypot(px + offset[0] - x, py + offset[1] - y);
      if (d < bestD) (bestD = d), (best = item);
    }
    return best;
  }
  dispose() {
    this.controls?.dispose();
    this.renderer?.dispose();
  }
}
const round3 = (v) => Math.round(v * 1000) / 1000;

// Keep two viewports' cameras in step. Returns { set(on), get on }.
export function linkCameras(a, b) {
  let on = true,
    busy = false;
  const sync = (from, to) => () => {
    if (!on || busy || from.failed || to.failed) return;
    busy = true;
    to.baseHeight = from.baseHeight;
    to.extent = from.extent?.clone(); // the depth fade spans the same box in both views
    to.radius = from.radius;
    to.updateFrustum();
    to.setCamera(from.getCamera(), { silent: true });
    busy = false;
  };
  a.on('change', sync(a, b));
  b.on('change', sync(b, a));
  return {
    get on() {
      return on;
    },
    set(value, source = a) {
      on = value;
      if (on) sync(source, source === a ? b : a)();
    },
  };
}

// Show where the mouse is in the other of two linked viewports: a dashed ring, so it is never taken for the real
// cursor. Linked orthographic cameras see the same point at the same distance from the middle, in view heights.
export function mirrorCursor(a, b, enabled = () => true) {
  for (const [from, to] of [
    [a, b],
    [b, a],
  ]) {
    if (from.failed || to.failed) continue;
    const ring = document.createElement('div');
    ring.className = 'mirror-cursor hidden';
    ring.setAttribute('aria-hidden', 'true');
    ring.innerHTML = '<svg viewBox="-15 -15 30 30" width="30" height="30"><g fill="none"><circle class="rim" r="10.5"/><circle class="dash" r="10.5"/></g><circle class="point" r="2.2"/></svg>';
    to.host.append(ring);
    const el = from.renderer.domElement;
    const hide = () => ring.classList.add('hidden');
    el.addEventListener('pointermove', (e) => {
      if (e.pointerType === 'touch' || !enabled() || !to.host.clientWidth) return hide();
      const rect = el.getBoundingClientRect(),
        scale = to.size.height / rect.height;
      const x = to.size.width / 2 + (e.clientX - rect.left - rect.width / 2) * scale,
        y = (e.clientY - rect.top) * scale;
      // the views can differ in width: nothing to show beyond the edge, nor while a drag leaves this view
      const out = x < 0 || y < 0 || x > to.size.width || y > to.size.height || e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom;
      ring.classList.toggle('hidden', out);
      ring.style.transform = `translate(${x}px, ${y}px)`;
    });
    el.addEventListener('pointerleave', hide);
    el.addEventListener('pointercancel', hide);
  }
}
