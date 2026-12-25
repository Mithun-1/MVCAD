// Centerline data (stage files of kind "centerlines") -> fast three.js geometry, picking and lookup.
//
//   import { parseCenterlines, buildLines, buildBody, colorize } from '/viewer/lib/centerlines.js';
//   const cl = parseCenterlines(await loadJson('stages/02_final.json'));
//   scene.add(buildLines(cl).object, buildBody(cl).object);
//
// Lines are drawn exactly, through every point, as round lines a few pixels wide. The "body" is a quick look only: a
// round tube swept along a lightly simplified copy of each polyline, plus instanced spheres at
// junctions, ends and sharp bends. Networks too big for that get instanced 8-sided cylinders. It is meant to show blobs, wrong junctions and wrong
// connections at a glance, at 15k segments / 1M points, not to be the real surface.
import * as THREE from '../vendor/three.module.min.js';

const LABEL_THEMES = {
  light: { A: '#d5362c', V: '#1f62c8', C: '#8f979c', null: '#5d6a74', undecided: '#b8860b' },
  dark: { A: '#ff4d42', V: '#3f8cff', C: '#cfd3d6', null: '#8fa3b5', undecided: '#ffcf33' },
};
// arteriole, venule, capillary, unlabelled; undecided: a diving vessel that is not called yet. setLabelTheme swaps the
// values; recolour what is already built.
export const LABEL_COLORS = { ...LABEL_THEMES.light };
export function setLabelTheme(dark) {
  Object.assign(LABEL_COLORS, dark ? LABEL_THEMES.dark : LABEL_THEMES.light);
}
export const FLAG_COLOR = '#ff8a24';
export const HIGHLIGHT_COLOR = '#c0129f';
const DEFAULT_RADIUS = 1.5;

// ---------- parse ----------
export function parseCenterlines(json, { name = 'centerlines' } = {}) {
  if (!json || typeof json !== 'object') throw new Error(`${name}: not a JSON object.`);
  const raw = json.points;
  if (!Array.isArray(raw) || raw.length % 3) throw new Error(`${name}: "points" must be a flat [x,y,z,...] list.`);
  const points = new Float32Array(raw);
  const n = points.length / 3;
  if (!Array.isArray(json.segments)) throw new Error(`${name}: "segments" must be a list.`);
  const segments = [];
  const uses = new Uint8Array(n);
  const pointSeg = new Int32Array(n).fill(-1);
  const pointPos = new Int32Array(n);
  let bad = 0,
    fine = 0;
  json.segments.forEach((s, index) => {
    const p = s?.p;
    if (!Array.isArray(p) || p.length < 2 || p.some((i) => !Number.isInteger(i) || i < 0 || i >= n)) {
      bad++;
      return;
    }
    const seg = {
      id: s.id ?? index,
      index: segments.length,
      p: Int32Array.from(p),
      d: Number.isFinite(s.d) ? s.d : null,
      dp: Array.isArray(s.dp) && s.dp.length === p.length ? Float32Array.from(s.dp) : null,
      label: s.label ?? null,
      flag: s.flag ?? null,
      raw: s,
    };
    segments.push(seg);
    fine += p.length - 1;
    for (let k = 0; k < p.length; k++) {
      const i = p[k];
      // a point that occurs in 2+ segments (or twice in one, a loop) is a junction
      uses[i] = Math.min(255, uses[i] + 1);
      if (pointSeg[i] === -1) {
        pointSeg[i] = seg.index;
        pointPos[i] = k;
      }
    }
  });
  const junction = new Uint8Array(n);
  for (let i = 0; i < n; i++) if (uses[i] >= 2) junction[i] = 1;
  if (Array.isArray(json.junctions)) for (const i of json.junctions) if (Number.isInteger(i) && i >= 0 && i < n) junction[i] = 1;
  const box = new THREE.Box3();
  for (let i = 0; i < n; i++) box.expandByPoint(new THREE.Vector3(points[3 * i], points[3 * i + 1], points[3 * i + 2]));
  let dmin = Infinity,
    dmax = -Infinity;
  for (const s of segments) {
    if (s.dp) for (const v of s.dp) (dmin = Math.min(dmin, v)), (dmax = Math.max(dmax, v));
    else if (s.d !== null) (dmin = Math.min(dmin, s.d)), (dmax = Math.max(dmax, s.d));
  }
  const byId = new Map(segments.map((s) => [s.id, s]));
  const labels = {};
  for (const s of segments) labels[s.label ?? '-'] = (labels[s.label ?? '-'] ?? 0) + 1;
  let junctions = 0;
  for (let i = 0; i < n; i++) junctions += junction[i];
  const cl = {
    kind: 'centerlines',
    points,
    segments,
    byId,
    junction,
    pointSeg,
    pointPos,
    openings: Array.isArray(json.openings) ? json.openings : [],
    box,
    diameterRange: Number.isFinite(dmin) ? [dmin, dmax] : null,
    stats: {
      segments: segments.length,
      points: n,
      spans: fine,
      junctions,
      flagged: segments.filter((s) => s.flag).length,
      labels,
      skipped: bad,
    },
  };
  cl.spans = fineSpans(cl);
  return cl;
}

// Some segments of a network as a network of its own, to draw them apart from the rest.
export function pickSegments(cl, segments) {
  const points = [],
    taken = new Map(); // point of cl -> its number here
  const take = (i) => {
    if (!taken.has(i)) taken.set(i, points.push(cl.points[3 * i], cl.points[3 * i + 1], cl.points[3 * i + 2]) / 3 - 1);
    return taken.get(i);
  };
  const picked = segments.map((s) => ({ id: s.id, p: Array.from(s.p, take), d: s.d, dp: s.dp && Array.from(s.dp), label: s.label, flag: s.flag }));
  return parseCenterlines({ points, segments: picked, junctions: [...taken.keys()].filter((i) => cl.junction[i]).map(take) });
}

export const radiusAt = (seg, k) => (seg.dp ? seg.dp[k] / 2 : seg.d !== null ? seg.d / 2 : DEFAULT_RADIUS);
export function diameterAtPoint(cl, pointIndex, segIndex = cl.pointSeg[pointIndex]) {
  const seg = cl.segments[segIndex];
  if (!seg) return null;
  if (seg.dp) {
    const k = seg.p.indexOf(pointIndex);
    return seg.dp[k >= 0 ? k : 0];
  }
  return seg.d;
}

// Every polyline span: a, b point indices, radius, segment index. Used by picking and slicing.
function fineSpans(cl) {
  const count = cl.stats.spans;
  const a = new Int32Array(count),
    b = new Int32Array(count),
    r = new Float32Array(count),
    seg = new Int32Array(count);
  let j = 0;
  for (const s of cl.segments)
    for (let k = 1; k < s.p.length; k++, j++) {
      a[j] = s.p[k - 1];
      b[j] = s.p[k];
      r[j] = (radiusAt(s, k - 1) + radiusAt(s, k)) / 2;
      seg[j] = s.index;
    }
  return { count, a, b, r, seg };
}

// ---------- colors ----------
const tmpColor = new THREE.Color();
const VIRIDIS = ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'].map((c) => new THREE.Color(c));
export function rampColor(t, out = new THREE.Color()) {
  t = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0)) * (VIRIDIS.length - 1);
  const i = Math.min(VIRIDIS.length - 2, Math.floor(t));
  return out.copy(VIRIDIS[i]).lerp(VIRIDIS[i + 1], t - i);
}
function hashColor(id, out) {
  let h = 2166136261;
  for (const ch of String(id)) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
  return out.setHSL(((h >>> 0) % 360) / 360, 0.62, 0.48);
}
// mode: 'label' | 'diameter' | 'segment'. highlight: Set of segment ids. diving: Map of segment id -> { type } of the
// diving vessel it belongs to; with it these take the colour of their type and all others are grey, whatever the mode.
// Returns a function seg -> THREE.Color.
export function segmentColorer(cl, { mode = 'label', highlight = null, showFlags = true, diving = null } = {}) {
  const range = cl.diameterRange ?? [0, 1];
  const span = range[1] - range[0] || 1;
  const labelColors = Object.fromEntries(Object.entries(LABEL_COLORS).map(([k, v]) => [k, new THREE.Color(v)]));
  const flag = new THREE.Color(FLAG_COLOR),
    hi = new THREE.Color(HIGHLIGHT_COLOR);
  return (seg, k = 0, out = tmpColor) => {
    if (highlight?.size && highlight.has(seg.id)) return out.copy(hi);
    if (diving) return out.copy(labelColors[diving.has(seg.id) ? (diving.get(seg.id).type ?? 'undecided') : 'C']);
    if (showFlags && seg.flag) return out.copy(flag);
    if (mode === 'diameter') {
      const d = seg.dp ? seg.dp[k] : seg.d;
      return d === null ? out.set('#bbbbbb') : rampColor((d - range[0]) / span, out);
    }
    if (mode === 'segment') return hashColor(seg.id, out);
    const key = String(seg.label ?? 'null').charAt(0).toUpperCase();
    return out.copy(labelColors[key] ?? labelColors.null);
  };
}

// ---------- lines ----------
// Every span of the polylines, exactly, as a shaded round line of a few pixels: one instanced quad per span whose
// ends are round, so a path has no gaps at its bends. Around each line runs a thin rim in the background colour that
// lies RIM_DEPTH behind it: it cuts the lines that pass farther back, so a crossing shows which vessel is in
// front, while vessels that meet stay joined. Junctions get a dot. A dot is a span of no length.
const LINE = {
  um: 1.5, // width in the model, for a vessel of 5 um
  minPx: 1.7, // CSS px, whatever the zoom
  maxPx: 5.5,
  rimPx: 1.6,
  dot: 1.9, // junction dot over line width
};
const RIM_DEPTH = 1.5; // um
// Big networks have a second set of spans that leaves out the points a straight line passes within `um`. It is drawn
// when that is less than `px` device pixels on the screen, and while the camera moves.
const COARSE = { um: 0.6, px: 0.8, len: 40, from: 100000 };
const lineWidth = (d) => (d === null ? 1 : Math.min(1.9, Math.max(0.85, Math.sqrt(d / 5)))); // wider vessels a little wider
const lineVertex = /* glsl */ `
  #include <common>
  #include <fog_pars_vertex>
  #include <clipping_planes_pars_vertex>
  attribute vec4 start; // position, width
  attribute vec4 end;
  attribute vec3 startColor;
  attribute vec3 endColor;
  uniform vec2 canvas; // device px
  uniform float dpr;
  uniform vec4 width; // um, least px, most px, rim px
  varying vec2 vAt; // px along and across, from the start
  varying float vLength;
  varying float vRadius;
  varying float vPxPerUm;
  varying vec3 vStartColor;
  varying vec3 vEndColor;
  varying vec2 vAcross;
  void main() {
    vec4 a = modelViewMatrix * vec4(start.xyz, 1.0);
    vec4 b = modelViewMatrix * vec4(end.xyz, 1.0);
    vec4 ca = projectionMatrix * a;
    vec4 cb = projectionMatrix * b;
    vec2 pa = 0.5 * canvas * ca.xy / ca.w;
    vec2 pb = 0.5 * canvas * cb.xy / cb.w;
    vLength = distance(pa, pb);
    vec2 along = vLength > 1e-3 ? (pb - pa) / vLength : vec2(1.0, 0.0);
    vAcross = vec2(-along.y, along.x);
    vPxPerUm = 0.5 * canvas.y * projectionMatrix[1][1];
    float size = position.x < 0.5 ? start.w : end.w;
    vRadius = 0.5 * size * clamp(width.x * vPxPerUm, width.y * dpr, width.z * dpr);
    float reach = vRadius + width.w * dpr + 1.0;
    vAt = vec2(position.x < 0.5 ? -reach : vLength + reach, position.y * reach);
    vec4 mvPosition = position.x < 0.5 ? a : b;
    gl_Position = position.x < 0.5 ? ca : cb;
    gl_Position.xy += (along * (position.x < 0.5 ? -reach : reach) + vAcross * vAt.y) * 2.0 / canvas * gl_Position.w;
    vStartColor = startColor;
    vEndColor = endColor;
    #include <clipping_planes_vertex>
    #include <fog_vertex>
  }`;
const lineFragment = /* glsl */ `
  #undef ALPHA_TO_COVERAGE // the clipping chunk's soft cut fails on the far-away planes of a slab that is off
  #include <common>
  #include <fog_pars_fragment>
  #include <clipping_planes_pars_fragment>
  uniform vec4 width;
  uniform float dpr;
  uniform float depthPerUm; // in depth-buffer units
  varying vec2 vAt;
  varying float vLength;
  varying float vRadius;
  varying float vPxPerUm;
  varying vec3 vStartColor;
  varying vec3 vEndColor;
  varying vec2 vAcross;
  void main() {
    #include <clipping_planes_fragment>
    float t = clamp(vAt.x, 0.0, vLength);
    vec2 off = vec2(vAt.x - t, vAt.y);
    float away = length(off);
    float edge = smoothstep(vRadius - 0.6, vRadius + 0.6, away); // 0 on the line, 1 on the rim
    bool dot_ = vLength < 1e-3;
    bool cap = dot_ || off.x != 0.0;
    // the round ends have no rim: it would cut the next span of a path that runs away from the viewer
    bool rim = !cap && width.w > 0.0;
    float reach = rim ? vRadius + width.w * dpr : vRadius;
    float cover = 1.0 - smoothstep(reach - 0.6, reach + 0.6, away);
    if (cover <= 0.0) discard;
    // lit like a round rod (a dot like a ball), from the upper left of the viewer
    vec2 n = vAcross * vAt.y / vRadius;
    if (dot_) n = vAt / vRadius;
    vec3 normal = vec3(n, sqrt(max(0.0, 1.0 - dot(n, n))));
    float light = 0.62 + 0.46 * max(0.0, dot(normal, normalize(vec3(-0.35, 0.55, 1.0))));
    vec3 color = mix(vStartColor, vEndColor, vLength > 0.0 ? t / vLength : 0.0);
    gl_FragColor = vec4(min(color * light, 1.0), cover);
    #include <colorspace_fragment>
    #include <fog_fragment>
    if (rim) gl_FragColor.rgb = mix(gl_FragColor.rgb, fogColor, edge); // the fog colour is the background
    float back = dot_ ? -1.5 * vRadius / vPxPerUm : rim ? edge * ${RIM_DEPTH.toFixed(1)} : 0.0;
    gl_FragDepth = gl_FragCoord.z + back * depthPerUm;
  }`;

// start, end: x, y, z and width per span. shown(px per um): draw this set at this zoom?
function lineMesh(start, end, box, options, shown) {
  const geometry = new THREE.InstancedBufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, 1, 0], 3));
  geometry.setIndex([0, 1, 2, 0, 2, 3]);
  geometry.setAttribute('start', new THREE.InstancedBufferAttribute(start, 4));
  geometry.setAttribute('end', new THREE.InstancedBufferAttribute(end, 4));
  const [startColor, endColor] = ['startColor', 'endColor'].map((name) => {
    const attribute = new THREE.InstancedBufferAttribute(new Float32Array((3 * start.length) / 4), 3);
    geometry.setAttribute(name, attribute);
    return attribute;
  });
  geometry.boundingBox = box.clone();
  geometry.boundingSphere = box.getBoundingSphere(new THREE.Sphere());
  const material = new THREE.ShaderMaterial({
    vertexShader: lineVertex,
    fragmentShader: lineFragment,
    uniforms: {
      ...THREE.UniformsUtils.clone(THREE.UniformsLib.fog),
      canvas: { value: new THREE.Vector2(1, 1) },
      dpr: { value: 1 },
      width: { value: new THREE.Vector4(LINE.um, LINE.minPx, LINE.maxPx, LINE.rimPx) },
      depthPerUm: { value: 0 },
    },
    fog: true,
    alphaToCoverage: true,
    // alpha is only the coverage: it adds to the opaque background, so soft edges do not let the page show through
    blending: THREE.CustomBlending,
    blendSrc: THREE.OneFactor,
    blendDst: THREE.ZeroFactor,
    blendSrcAlpha: THREE.OneFactor,
    blendDstAlpha: THREE.OneFactor,
    clipping: true,
    clippingPlanes: options.clippingPlanes ?? null,
  });
  const object = new THREE.Mesh(geometry, material);
  object.frustumCulled = false;
  object.raycast = () => {}; // picking is analytic, see pickNearestPoint
  object.onBeforeRender = (renderer, scene, camera) => {
    const u = material.uniforms;
    renderer.getDrawingBufferSize(u.canvas.value);
    u.dpr.value = renderer.getPixelRatio();
    u.depthPerUm.value = 1 / (camera.far - camera.near); // orthographic: depth is linear
    material.uniformsNeedUpdate = true;
    const pxPerUm = 0.5 * u.canvas.value.y * camera.projectionMatrix.elements[5];
    geometry.instanceCount = shown(pxPerUm) ? start.length / 4 : 0;
  };
  return {
    object,
    startColor,
    endColor,
    setRim: (on) => (material.uniforms.width.value.w = on ? LINE.rimPx : 0),
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}

export function buildLines(cl, options = {}) {
  const P = cl.points;
  const width = (s, k) => lineWidth(s.dp ? s.dp[k] : s.d);
  const dots = [];
  const dotWidth = new Float32Array(cl.junction.length);
  for (const s of cl.segments) for (let k = 0; k < s.p.length; k++) if (cl.junction[s.p[k]]) dotWidth[s.p[k]] = Math.max(dotWidth[s.p[k]], width(s, k));
  for (let i = 0; i < cl.junction.length; i++) if (cl.junction[i] && cl.pointSeg[i] >= 0) dots.push(i);
  let moving = false;
  const coarseAt = (pxPerUm) => moving || pxPerUm * COARSE.um < COARSE.px;
  const object = new THREE.Group();
  object.name = 'centerlines';

  // One set of spans: `ks(segment)` lists the positions along the segment that are kept.
  const spanSet = (ks, shown) => {
    const segs = [],
      from = [],
      to = [];
    for (const s of cl.segments) {
      const keep = ks(s);
      for (let m = 1; m < keep.length; m++) segs.push(s.index), from.push(keep[m - 1]), to.push(keep[m]);
    }
    const count = segs.length,
      n = count + dots.length;
    const start = new Float32Array(4 * n),
      end = new Float32Array(4 * n);
    const put = (array, j, i, w) => {
      array[4 * j] = P[3 * i];
      array[4 * j + 1] = P[3 * i + 1];
      array[4 * j + 2] = P[3 * i + 2];
      array[4 * j + 3] = w;
    };
    for (let j = 0; j < count; j++) {
      const s = cl.segments[segs[j]];
      put(start, j, s.p[from[j]], width(s, from[j]));
      put(end, j, s.p[to[j]], width(s, to[j]));
    }
    dots.forEach((i, k) => {
      put(start, count + k, i, dotWidth[i] * LINE.dot);
      put(end, count + k, i, dotWidth[i] * LINE.dot);
    });
    const mesh = lineMesh(start, end, cl.box, options, shown);
    object.add(mesh.object);
    const colorize = (colorer) => {
      const c0 = mesh.startColor.array,
        c1 = mesh.endColor.array;
      const set = (array, j, c) => {
        array[3 * j] = c.r;
        array[3 * j + 1] = c.g;
        array[3 * j + 2] = c.b;
      };
      for (let j = 0; j < count; j++) {
        const s = cl.segments[segs[j]];
        set(c0, j, colorer(s, from[j]));
        set(c1, j, colorer(s, to[j]));
      }
      dots.forEach((i, k) => {
        const c = colorer(cl.segments[cl.pointSeg[i]], cl.pointPos[i]);
        set(c0, count + k, c);
        set(c1, count + k, c);
      });
      mesh.startColor.needsUpdate = mesh.endColor.needsUpdate = true;
    };
    return { ...mesh, count, colorize };
  };
  const big = cl.spans.count > COARSE.from;
  const sets = [spanSet((s) => Array.from(s.p, (_, k) => k), (px) => !big || !coarseAt(px))];
  if (big) {
    const level = { tol: 0, minTol: COARSE.um, len: 0, minLen: COARSE.len, dr: 0.2 };
    sets.push(spanSet((s) => simplify(cl, s, [], level), coarseAt));
  }
  let rim = true;
  const setRim = () => sets.forEach((m) => m.setRim(rim && !moving));
  const lines = {
    object,
    stats: { spans: sets[0].count, coarse: sets[1]?.count ?? null, junctions: dots.length },
    colorize: (colorer) => sets.forEach((m) => m.colorize(colorer)),
    // the rim is off while the body is drawn around the lines
    setRim(on) {
      rim = on;
      setRim();
    },
    // light drawing while the camera moves
    setMoving(on) {
      moving = on;
      setRim();
    },
    dispose: () => sets.forEach((m) => m.dispose()),
  };
  lines.colorize(segmentColorer(cl, options));
  return lines;
}

// ---------- body (approximate) ----------
// Detail levels, finest first. buildBody takes the first one that stays under MAX_TRIANGLES; the last
// one always fits. tol, len: how far the chord may leave the polyline and how long it may get, in radii,
// with their floors in um; dr: the radius change that ends a span; sides: around a tube; ball: sphere segments;
// swept: one mesh with a ring per point, or an instanced open cylinder per span; bend: cos of the bend that
// gets a ball.
const DETAIL = [
  { tol: 0.08, minTol: 0.05, len: 3, minLen: 1.5, dr: 0.05, sides: 24, ball: [24, 16], swept: true, bend: 0.6 },
  { tol: 0.15, minTol: 0.12, len: 5, minLen: 2.5, dr: 0.1, sides: 14, ball: [14, 10], swept: true, bend: 0.6 },
  { tol: 0.3, minTol: 0.25, len: 10, minLen: 4, dr: 0.2, sides: 8, ball: [8, 6], swept: false, bend: 0.85 },
];
const MAX_TRIANGLES = 1e6; // below the 1.5 M where the views switch to coarse lines while moving
const MAX_FINE_POINTS = 400000; // do not even try the finer levels above this

// Greedy polyline simplification: keep a point when the chord would leave the polyline by more than
// tol, get longer than maxLen, or the radius changes by more than the level allows.
function simplify(cl, seg, out, level) {
  const P = cl.points,
    p = seg.p;
  let a = 0;
  out.push(0);
  const ax = (i) => P[3 * p[i]],
    ay = (i) => P[3 * p[i] + 1],
    az = (i) => P[3 * p[i] + 2];
  while (a < p.length - 1) {
    const ra = radiusAt(seg, a);
    const tol = Math.max(level.minTol, level.tol * ra),
      maxLen = Math.max(level.minLen, level.len * ra);
    let best = a + 1;
    for (let j = a + 2; j < p.length; j++) {
      const dx = ax(j) - ax(a),
        dy = ay(j) - ay(a),
        dz = az(j) - az(a);
      const len2 = dx * dx + dy * dy + dz * dz;
      if (len2 > maxLen * maxLen) break;
      const rj = radiusAt(seg, j);
      if (Math.abs(rj - ra) > level.dr * ra) break;
      let ok = true;
      for (let i = a + 1; i < j && ok; i++) {
        const qx = ax(i) - ax(a),
          qy = ay(i) - ay(a),
          qz = az(i) - az(a);
        const t = len2 > 0 ? (qx * dx + qy * dy + qz * dz) / len2 : 0;
        const ex = qx - t * dx,
          ey = qy - t * dy,
          ez = qz - t * dz;
        if (ex * ex + ey * ey + ez * ez > tol * tol) ok = false;
      }
      if (!ok) break;
      best = j;
    }
    out.push(best);
    a = best;
  }
  return out;
}

let cylinderGeometry;
const unitCylinder = (sides) => {
  if (!cylinderGeometry) {
    cylinderGeometry = new THREE.CylinderGeometry(1, 1, 1, sides, 1, true);
    cylinderGeometry.translate(0, 0.5, 0);
  }
  return cylinderGeometry;
};
const sphereGeometries = new Map();
const unitSphere = ([w, h]) => {
  if (!sphereGeometries.has(w)) sphereGeometries.set(w, new THREE.SphereGeometry(1, w, h));
  return sphereGeometries.get(w);
};

// The kept points of every segment at the finest level that fits, and that level.
function chooseDetail(cl) {
  let ends = 0;
  for (const seg of cl.segments) ends += seg.p.length > 1 ? 2 : 0; // about one ball per end
  const first = cl.points.length / 3 > MAX_FINE_POINTS ? DETAIL.length - 1 : 0;
  for (const level of DETAIL.slice(first)) {
    const kept = cl.segments.map((seg) => simplify(cl, seg, [], level));
    const spans = kept.reduce((n, k) => n + k.length - 1, 0);
    const triangles = 2 * level.sides * spans + 2 * level.ball[0] * (level.ball[1] - 1) * ends;
    if (triangles <= MAX_TRIANGLES || level === DETAIL[DETAIL.length - 1]) return { level, kept };
  }
}

// One smooth tube per segment: a ring at every kept point, turned along the path without twisting.
function sweepTubes(cl, kept, sides) {
  const P = cl.points;
  let rings = 0,
    spans = 0;
  for (const k of kept) if (k.length > 1) (rings += k.length), (spans += k.length - 1);
  const position = new Float32Array(rings * sides * 3),
    normal = new Float32Array(rings * sides * 3),
    index = new Uint32Array(spans * sides * 6),
    ringSeg = new Int32Array(rings),
    ringK = new Int32Array(rings);
  const cos = Array.from({ length: sides }, (_, s) => Math.cos((2 * Math.PI * s) / sides)),
    sin = Array.from({ length: sides }, (_, s) => Math.sin((2 * Math.PI * s) / sides));
  let ring = 0,
    at = 0;
  const unit = (v) => {
    const l = Math.hypot(v[0], v[1], v[2]);
    return l > 1e-9 ? [v[0] / l, v[1] / l, v[2] / l] : null;
  };
  cl.segments.forEach((seg, si) => {
    const keep = kept[si],
      n = keep.length;
    if (n < 2) return;
    const dir = [];
    for (let m = 1; m < n; m++) {
      const i = 3 * seg.p[keep[m - 1]],
        j = 3 * seg.p[keep[m]];
      dir.push(unit([P[j] - P[i], P[j + 1] - P[i + 1], P[j + 2] - P[i + 2]]) ?? dir[m - 2] ?? [0, 0, 1]);
    }
    let e = null; // the ring's first axis, carried along
    for (let m = 0; m < n; m++) {
      const u = dir[Math.max(0, m - 1)],
        v = dir[Math.min(n - 2, m)];
      const t = unit([u[0] + v[0], u[1] + v[1], u[2] + v[2]]) ?? v;
      if (e) {
        const d = e[0] * t[0] + e[1] * t[1] + e[2] * t[2];
        e = unit([e[0] - d * t[0], e[1] - d * t[1], e[2] - d * t[2]]);
      }
      if (!e) {
        const w = Math.abs(t[0]) < 0.6 ? [1, 0, 0] : Math.abs(t[1]) < 0.6 ? [0, 1, 0] : [0, 0, 1];
        e = unit([t[1] * w[2] - t[2] * w[1], t[2] * w[0] - t[0] * w[2], t[0] * w[1] - t[1] * w[0]]);
      }
      const f = [t[1] * e[2] - t[2] * e[1], t[2] * e[0] - t[0] * e[2], t[0] * e[1] - t[1] * e[0]];
      const c = 3 * seg.p[keep[m]],
        r = radiusAt(seg, keep[m]);
      for (let s = 0; s < sides; s++) {
        const q = 3 * (ring * sides + s);
        for (let a = 0; a < 3; a++) {
          const o = cos[s] * e[a] + sin[s] * f[a];
          normal[q + a] = o;
          position[q + a] = P[c + a] + r * o;
        }
      }
      if (m > 0)
        for (let s = 0; s < sides; s++) {
          const s2 = (s + 1) % sides,
            a = (ring - 1) * sides + s,
            b = (ring - 1) * sides + s2,
            c0 = ring * sides + s,
            d = ring * sides + s2;
          index[at++] = a;
          index[at++] = b;
          index[at++] = d;
          index[at++] = a;
          index[at++] = d;
          index[at++] = c0;
        }
      ringSeg[ring] = seg.index;
      ringK[ring] = keep[m];
      ring++;
    }
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(position, 3));
  geometry.setAttribute('normal', new THREE.BufferAttribute(normal, 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(new Uint8Array(rings * sides * 3), 3, true));
  geometry.setIndex(new THREE.BufferAttribute(index, 1));
  geometry.boundingBox = cl.box.clone();
  geometry.boundingSphere = cl.box.getBoundingSphere(new THREE.Sphere());
  return { geometry, ringSeg, ringK };
}

export function buildBody(cl, options = {}) {
  const { level, kept } = chooseDetail(cl);
  // body spans: ax ay az bx by bz r, segment index, first fine point index position
  const spans = [];
  const spanSeg = [];
  const spanK = [];
  const balls = [];
  const ballSeg = [];
  const P = cl.points;
  const maxR = new Float32Array(cl.points.length / 3);
  for (const seg of cl.segments)
    for (let k = 0; k < seg.p.length; k++) maxR[seg.p[k]] = Math.max(maxR[seg.p[k]], radiusAt(seg, k));
  for (const [si, seg] of cl.segments.entries()) {
    const keep = kept[si];
    for (let m = 1; m < keep.length; m++) {
      const i = seg.p[keep[m - 1]],
        j = seg.p[keep[m]];
      spans.push(P[3 * i], P[3 * i + 1], P[3 * i + 2], P[3 * j], P[3 * j + 1], P[3 * j + 2], (radiusAt(seg, keep[m - 1]) + radiusAt(seg, keep[m])) / 2);
      spanSeg.push(seg.index);
      spanK.push(keep[m - 1]);
      // sharp bend between this span and the next: cover the gap with a ball
      if (m < keep.length - 1) {
        const k2 = seg.p[keep[m + 1]];
        const ux = P[3 * j] - P[3 * i],
          uy = P[3 * j + 1] - P[3 * i + 1],
          uz = P[3 * j + 2] - P[3 * i + 2];
        const vx = P[3 * k2] - P[3 * j],
          vy = P[3 * k2 + 1] - P[3 * j + 1],
          vz = P[3 * k2 + 2] - P[3 * j + 2];
        const cos = (ux * vx + uy * vy + uz * vz) / (Math.hypot(ux, uy, uz) * Math.hypot(vx, vy, vz) || 1);
        if (cos < level.bend) {
          balls.push(P[3 * j], P[3 * j + 1], P[3 * j + 2], radiusAt(seg, keep[m]));
          ballSeg.push(seg.index);
        }
      }
    }
    for (const k of [0, seg.p.length - 1]) {
      const i = seg.p[k];
      if (cl.junction[i] && cl.pointSeg[i] !== seg.index) continue; // one ball per junction
      balls.push(P[3 * i], P[3 * i + 1], P[3 * i + 2], cl.junction[i] ? maxR[i] * 1.04 : radiusAt(seg, k));
      ballSeg.push(seg.index);
    }
  }
  for (let i = 0; i < cl.junction.length; i++)
    if (cl.junction[i] && cl.pointSeg[i] >= 0 && cl.pointPos[i] !== 0 && cl.pointPos[i] !== cl.segments[cl.pointSeg[i]].p.length - 1) {
      // a junction in the middle of its first segment (the ends were handled above)
      balls.push(P[3 * i], P[3 * i + 1], P[3 * i + 2], maxR[i] * 1.04);
      ballSeg.push(cl.pointSeg[i]);
    }

  const ns = spanSeg.length,
    nb = ballSeg.length;
  const material = new THREE.MeshLambertMaterial({
    color: 0xffffff,
    clippingPlanes: options.clippingPlanes ?? null,
  });
  const swept = level.swept ? sweepTubes(cl, kept, level.sides) : null;
  const sweptMaterial = swept ? new THREE.MeshLambertMaterial({ vertexColors: true, clippingPlanes: options.clippingPlanes ?? null }) : null;
  const tubes = swept ? new THREE.Mesh(swept.geometry, sweptMaterial) : new THREE.InstancedMesh(unitCylinder(level.sides), material, Math.max(1, ns));
  const m = swept ? null : tubes.instanceMatrix.array;
  for (let s = 0; s < (swept ? 0 : ns); s++) {
    const o = 7 * s;
    const ax = spans[o],
      ay = spans[o + 1],
      az = spans[o + 2];
    let dx = spans[o + 3] - ax,
      dy = spans[o + 4] - ay,
      dz = spans[o + 5] - az;
    const r = spans[o + 6];
    const len = Math.hypot(dx, dy, dz) || 1e-6;
    const ux = dx / len,
      uy = dy / len,
      uz = dz / len;
    // e1 = normalize(u x w), w = axis least aligned with u; e2 = e1 x u (right-handed: e1, u, e2)
    let wx = 0,
      wy = 0,
      wz = 0;
    if (Math.abs(ux) < 0.6) wx = 1;
    else if (Math.abs(uy) < 0.6) wy = 1;
    else wz = 1;
    let e1x = uy * wz - uz * wy,
      e1y = uz * wx - ux * wz,
      e1z = ux * wy - uy * wx;
    const l1 = Math.hypot(e1x, e1y, e1z);
    e1x /= l1;
    e1y /= l1;
    e1z /= l1;
    const e2x = e1y * uz - e1z * uy,
      e2y = e1z * ux - e1x * uz,
      e2z = e1x * uy - e1y * ux;
    const q = 16 * s;
    m[q] = e1x * r;
    m[q + 1] = e1y * r;
    m[q + 2] = e1z * r;
    m[q + 3] = 0;
    m[q + 4] = dx;
    m[q + 5] = dy;
    m[q + 6] = dz;
    m[q + 7] = 0;
    m[q + 8] = e2x * r;
    m[q + 9] = e2y * r;
    m[q + 10] = e2z * r;
    m[q + 11] = 0;
    m[q + 12] = ax;
    m[q + 13] = ay;
    m[q + 14] = az;
    m[q + 15] = 1;
  }
  if (!swept) {
    tubes.count = ns;
    tubes.instanceMatrix.needsUpdate = true;
    tubes.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, ns) * 3), 3);
  }
  const balls3 = new THREE.InstancedMesh(unitSphere(level.ball), material, Math.max(1, nb));
  balls3.count = nb;
  const bm = balls3.instanceMatrix.array;
  for (let s = 0; s < nb; s++) {
    const q = 16 * s,
      o = 4 * s,
      r = balls[o + 3];
    bm.fill(0, q, q + 16);
    bm[q] = bm[q + 5] = bm[q + 10] = r;
    bm[q + 12] = balls[o];
    bm[q + 13] = balls[o + 1];
    bm[q + 14] = balls[o + 2];
    bm[q + 15] = 1;
  }
  balls3.instanceMatrix.needsUpdate = true;
  balls3.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, nb) * 3), 3);
  for (const mesh of [tubes, balls3]) {
    mesh.frustumCulled = false;
    mesh.raycast = () => {}; // picking is analytic, see pickBody
  }
  const object = new THREE.Group();
  object.name = 'body';
  object.add(tubes, balls3);
  const spanArr = Float32Array.from(spans);
  const body = {
    object,
    material,
    stats: { cylinders: ns, spheres: nb, sides: level.sides, triangles: 2 * level.sides * ns + (nb * unitSphere(level.ball).index.count) / 3 },
    spans: spanArr,
    spanSeg: Int32Array.from(spanSeg),
    spanK: Int32Array.from(spanK),
    balls: Float32Array.from(balls),
    ballSeg: Int32Array.from(ballSeg),
    colorize(colorer) {
      const c1 = swept ? null : tubes.instanceColor.array;
      for (let s = 0; s < (swept ? 0 : ns); s++) {
        const c = colorer(cl.segments[spanSeg[s]], spanK[s]);
        c1[3 * s] = c.r;
        c1[3 * s + 1] = c.g;
        c1[3 * s + 2] = c.b;
      }
      if (swept) {
        // three.js colours are linear; the shader takes them as they are
        const vc = swept.geometry.attributes.color.array,
          { sides } = level;
        for (let g = 0, q = 0; g < swept.ringSeg.length; g++) {
          const c = colorer(cl.segments[swept.ringSeg[g]], swept.ringK[g]);
          const [cr, cg, cb] = [c.r, c.g, c.b].map((v) => Math.round(255 * Math.min(1, Math.max(0, v))));
          for (let s = 0; s < sides; s++) {
            vc[q++] = cr;
            vc[q++] = cg;
            vc[q++] = cb;
          }
        }
        swept.geometry.attributes.color.needsUpdate = true;
      } else tubes.instanceColor.needsUpdate = true;
      const c2 = balls3.instanceColor.array;
      for (let s = 0; s < nb; s++) {
        const c = colorer(cl.segments[ballSeg[s]], 0);
        c2[3 * s] = c.r;
        c2[3 * s + 1] = c.g;
        c2[3 * s + 2] = c.b;
      }
      balls3.instanceColor.needsUpdate = true;
    },
    dispose() {
      if (swept) {
        swept.geometry.dispose();
        sweptMaterial.dispose();
      } else tubes.dispose();
      balls3.dispose();
      material.dispose();
    },
  };
  body.colorize(segmentColorer(cl, options));
  return body;
}

// ---------- picking ----------
// clip: null or { axis: 0|1|2, min, max } — hits outside the slab are ignored.
const inClip = (clip, x, y, z) => !clip || ((clip.axis === 0 ? x : clip.axis === 1 ? y : z) >= clip.min && (clip.axis === 0 ? x : clip.axis === 1 ? y : z) <= clip.max);

// Ray (origin o, unit direction d) against the body's capsules. Returns { point, seg, distance } or null.
export function pickBody(cl, body, o, d, clip = null) {
  const S = body.spans;
  let bestT = Infinity,
    bestSeg = -1;
  const test = (ax, ay, az, bx, by, bz, r, segIndex) => {
    // closest points between ray o + t d and segment a + s (b - a)
    const ux = bx - ax,
      uy = by - ay,
      uz = bz - az;
    const wx = o.x - ax,
      wy = o.y - ay,
      wz = o.z - az;
    const A = d.x * d.x + d.y * d.y + d.z * d.z,
      B = d.x * ux + d.y * uy + d.z * uz,
      C = ux * ux + uy * uy + uz * uz;
    const D = d.x * wx + d.y * wy + d.z * wz,
      E = ux * wx + uy * wy + uz * wz;
    const den = A * C - B * B;
    let s = den > 1e-9 ? (A * E - B * D) / den : 0;
    s = Math.max(0, Math.min(1, s));
    const px = ax + s * ux,
      py = ay + s * uy,
      pz = az + s * uz;
    const t = d.x * (px - o.x) + d.y * (py - o.y) + d.z * (pz - o.z);
    const qx = o.x + t * d.x - px,
      qy = o.y + t * d.y - py,
      qz = o.z + t * d.z - pz;
    const dist2 = qx * qx + qy * qy + qz * qz;
    if (dist2 > r * r) return;
    const th = t - Math.sqrt(r * r - dist2);
    if (th >= bestT) return;
    const hx = o.x + th * d.x,
      hy = o.y + th * d.y,
      hz = o.z + th * d.z;
    if (!inClip(clip, hx, hy, hz)) {
      // the near side is clipped away: accept the point on the axis if it is inside the slab
      if (!inClip(clip, px, py, pz) || t >= bestT) return;
      bestT = t;
    } else bestT = th;
    bestSeg = segIndex;
  };
  for (let s = 0, n = body.spanSeg.length; s < n; s++) {
    const q = 7 * s;
    test(S[q], S[q + 1], S[q + 2], S[q + 3], S[q + 4], S[q + 5], S[q + 6], body.spanSeg[s]);
  }
  const B = body.balls;
  for (let s = 0, n = body.ballSeg.length; s < n; s++) {
    const q = 4 * s;
    test(B[q], B[q + 1], B[q + 2], B[q], B[q + 1], B[q + 2], B[q + 3], body.ballSeg[s]);
  }
  if (bestSeg < 0) return null;
  return { point: new THREE.Vector3(o.x + bestT * d.x, o.y + bestT * d.y, o.z + bestT * d.z), seg: bestSeg, distance: bestT };
}

// Nearest centerline point to a screen position (px), within tolerance px. camera: a three.js camera,
// width/height: canvas size in CSS px. Returns { index, point, px } or null.
export function pickNearestPoint(cl, camera, x, y, width, height, tolerance = 8, clip = null) {
  camera.updateMatrixWorld();
  const m = new THREE.Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse).elements;
  const P = cl.points;
  let best = -1,
    bestD = tolerance * tolerance,
    bestZ = Infinity;
  const hw = width / 2,
    hh = height / 2;
  for (let i = 0, n = P.length / 3; i < n; i++) {
    if (cl.pointSeg[i] < 0) continue; // a point no vessel uses
    const px = P[3 * i],
      py = P[3 * i + 1],
      pz = P[3 * i + 2];
    const w = m[3] * px + m[7] * py + m[11] * pz + m[15];
    const cx = (m[0] * px + m[4] * py + m[8] * pz + m[12]) / w;
    const sx = (cx + 1) * hw - x;
    if (sx > tolerance || sx < -tolerance) continue;
    const cy = (m[1] * px + m[5] * py + m[9] * pz + m[13]) / w;
    const sy = (1 - cy) * hh - y;
    const d2 = sx * sx + sy * sy;
    if (d2 > bestD + 4) continue;
    const cz = (m[2] * px + m[6] * py + m[10] * pz + m[14]) / w;
    if (cz < -1 || cz > 1 || !inClip(clip, px, py, pz)) continue;
    // prefer the nearest to the camera among points within ~2 px of the best
    if (d2 < bestD - 4 || cz < bestZ) {
      best = i;
      bestD = Math.min(bestD, d2);
      bestZ = cz;
    }
  }
  if (best < 0) return null;
  return { index: best, point: new THREE.Vector3(P[3 * best], P[3 * best + 1], P[3 * best + 2]) };
}

// Nearest span to a model point: { seg, point (on the centerline), index (nearest point), distance, diameter }.
export function nearestOnCenterline(cl, p, maxDistance = Infinity) {
  const P = cl.points,
    { a, b, seg, count } = cl.spans;
  let best = -1,
    bestD = maxDistance * maxDistance,
    bestS = 0;
  for (let j = 0; j < count; j++) {
    const i = 3 * a[j],
      k = 3 * b[j];
    const ux = P[k] - P[i],
      uy = P[k + 1] - P[i + 1],
      uz = P[k + 2] - P[i + 2];
    const wx = p.x - P[i],
      wy = p.y - P[i + 1],
      wz = p.z - P[i + 2];
    const L = ux * ux + uy * uy + uz * uz;
    let s = L > 0 ? (wx * ux + wy * uy + wz * uz) / L : 0;
    s = s < 0 ? 0 : s > 1 ? 1 : s;
    const dx = wx - s * ux,
      dy = wy - s * uy,
      dz = wz - s * uz;
    const d2 = dx * dx + dy * dy + dz * dz;
    if (d2 < bestD) {
      bestD = d2;
      best = j;
      bestS = s;
    }
  }
  if (best < 0) return null;
  const i = a[best],
    k = b[best];
  const index = bestS < 0.5 ? i : k;
  const segment = cl.segments[seg[best]];
  const point = new THREE.Vector3(
    P[3 * i] + bestS * (P[3 * k] - P[3 * i]),
    P[3 * i + 1] + bestS * (P[3 * k + 1] - P[3 * i + 1]),
    P[3 * i + 2] + bestS * (P[3 * k + 2] - P[3 * i + 2]),
  );
  return {
    seg: segment,
    index,
    point,
    distance: Math.sqrt(bestD),
    diameter: diameterAtPoint(cl, index, segment.index) ?? null,
    junction: !!cl.junction[index],
  };
}

// Where a segment ends: the point, the other segments that meet it there.
export function segmentEnds(cl, seg) {
  return [seg.p[0], seg.p.at(-1)].map((i) => ({
    at: [cl.points[3 * i], cl.points[3 * i + 1], cl.points[3 * i + 2]],
    segments: cl.junction[i] ? cl.segments.filter((s) => s !== seg && s.p.includes(i)).map((s) => s.id) : [],
  }));
}

// Bounding box of some segments (by id), for flying the camera to them.
export function segmentsBox(cl, ids) {
  const box = new THREE.Box3(),
    v = new THREE.Vector3();
  for (const id of ids) {
    const s = cl.byId.get(id);
    if (!s) continue;
    for (const i of s.p) box.expandByPoint(v.set(cl.points[3 * i], cl.points[3 * i + 1], cl.points[3 * i + 2]));
  }
  return box;
}
export function segmentMidpoint(cl, seg) {
  const i = seg.p[Math.floor(seg.p.length / 2)];
  return new THREE.Vector3(cl.points[3 * i], cl.points[3 * i + 1], cl.points[3 * i + 2]);
}
