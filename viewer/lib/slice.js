// Slice overlay: where the model's tubes cross an axis-aligned plane, drawn on top of a stack slice.
//
//   import { sliceSections, SliceView } from '/viewer/lib/slice.js';
//   const view = new SliceView(canvasParent);
//   view.setFrame(stackFrame);              // from loadStack() or virtualStack() in case.js
//   view.setModel(cl);                      // from parseCenterlines() in centerlines.js
//   view.setSlice(13);
//
// Cross-sections are exact for the tube model (capsules along each polyline span): the union of
// the circles where each span's swept sphere meets the plane, sampled along the span.
import { loadImage } from './case.js';
import { FLAG_COLOR, nearestOnCenterline } from './centerlines.js';

// Returns { circles: Float32Array [x,y,z,r,...] in model µm (on the plane), seg: Int32Array, dots: Int32Array point indices in the slab }
export function sliceSections(cl, axis, value, { slab = 0, step = 0.5 } = {}) {
  const P = cl.points,
    { a, b, r, seg, count } = cl.spans;
  const out = [],
    outSeg = [];
  for (let j = 0; j < count; j++) {
    const ia = 3 * a[j],
      ib = 3 * b[j],
      rr = r[j];
    const pa = P[ia + axis],
      pb = P[ib + axis];
    if ((pa > value + rr && pb > value + rr) || (pa < value - rr && pb < value - rr)) continue;
    const dx = P[ib] - P[ia],
      dy = P[ib + 1] - P[ia + 1],
      dz = P[ib + 2] - P[ia + 2];
    const len = Math.hypot(dx, dy, dz);
    // range of the span parameter where the centerline is within rr of the plane
    const dv = pb - pa;
    let t0 = 0,
      t1 = 1;
    if (Math.abs(dv) > 1e-9) {
      const ta = (value - rr - pa) / dv,
        tb = (value + rr - pa) / dv;
      t0 = Math.max(0, Math.min(ta, tb));
      t1 = Math.min(1, Math.max(ta, tb));
      if (t1 < t0) continue;
    }
    const n = Math.min(96, Math.max(1, Math.ceil(((t1 - t0) * len) / Math.max(0.2, rr * step))));
    for (let k = 0; k <= n; k++) {
      const t = t0 + ((t1 - t0) * k) / n;
      const x = P[ia] + t * dx,
        y = P[ia + 1] + t * dy,
        z = P[ia + 2] + t * dz;
      const h = (axis === 0 ? x : axis === 1 ? y : z) - value;
      const q = rr * rr - h * h;
      if (q <= 0) continue;
      out.push(x, y, z, Math.sqrt(q));
      outSeg.push(seg[j]);
    }
  }
  const dots = [];
  if (slab > 0) for (let i = 0, n = P.length / 3; i < n; i++) if (Math.abs(P[3 * i + axis] - value) <= slab / 2) dots.push(i);
  return { circles: Float32Array.from(out), seg: Int32Array.from(outSeg), dots: Int32Array.from(dots) };
}

// Brighter label colours that read on a dark image.
export const SLICE_COLORS = { A: '#ff6b5e', V: '#5aa8ff', C: '#39d3c3', null: '#b8f35a', flag: FLAG_COLOR, highlight: '#ff4fd8' };
const colorOf = (s, highlight) =>
  highlight?.has(s.id) ? SLICE_COLORS.highlight : s.flag ? SLICE_COLORS.flag : (SLICE_COLORS[String(s.label ?? 'null').charAt(0).toUpperCase()] ?? SLICE_COLORS.null);

// A 2D slice viewer: image + cross-sections + dots + pins, with wheel zoom, drag pan and click probing.
export class SliceView {
  constructor(host, { onProbe, onPin } = {}) {
    this.host = host;
    this.canvas = document.createElement('canvas');
    this.canvas.className = 'slice-canvas';
    this.canvas.tabIndex = 0;
    this.canvas.setAttribute('aria-label', 'Slice view. Wheel to zoom, drag to pan, click to probe, arrow keys change slice.');
    host.append(this.canvas);
    this.ctx = this.canvas.getContext('2d');
    this.mask = document.createElement('canvas');
    this.edge = document.createElement('canvas');
    this.frame = null;
    this.cl = null;
    this.index = 0;
    this.show = { sections: true, dots: true, image: true, outline: true };
    this.opacity = 0.3;
    this.highlight = null;
    this.pins = []; // [{position:[x,y,z], color, id}]
    this.probe = null; // model point
    this.image = null;
    this.zoom = 1;
    this.pan = [0, 0];
    this.onProbe = onProbe;
    this.onPin = onPin;
    this.sections = null;
    this.drawPending = false;
    new ResizeObserver(() => this.resize()).observe(host);
    this.bind();
    this.resize();
  }
  bind() {
    const c = this.canvas;
    let drag = null;
    c.addEventListener('pointerdown', (e) => {
      c.focus();
      drag = { x: e.clientX, y: e.clientY, pan: [...this.pan], moved: false };
      c.setPointerCapture(e.pointerId);
    });
    c.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x,
        dy = e.clientY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      if (drag.moved) {
        this.pan = [drag.pan[0] + dx, drag.pan[1] + dy];
        this.draw();
      }
    });
    c.addEventListener('pointerup', (e) => {
      if (drag && !drag.moved) this.click(e);
      drag = null;
    });
    c.addEventListener(
      'wheel',
      (e) => {
        e.preventDefault();
        const rect = c.getBoundingClientRect();
        const mx = e.clientX - rect.left,
          my = e.clientY - rect.top;
        const f = Math.exp(-e.deltaY * 0.0015);
        const z = Math.max(0.2, Math.min(80, this.zoom * f));
        const k = z / this.zoom;
        const { ox, oy } = this.origin();
        // keep the point under the cursor fixed
        this.zoom = z;
        const [bx, by] = this.baseOffset();
        this.pan = [mx - (mx - ox) * k - bx, my - (my - oy) * k - by];
        this.draw();
      },
      { passive: false },
    );
    c.addEventListener('dblclick', () => this.resetView());
  }
  resize() {
    const r = this.host.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.cssW = Math.max(1, r.width);
    this.cssH = Math.max(1, r.height);
    for (const cv of [this.canvas, this.mask, this.edge]) {
      cv.width = Math.round(this.cssW * dpr);
      cv.height = Math.round(this.cssH * dpr);
    }
    this.canvas.style.width = `${this.cssW}px`;
    this.canvas.style.height = `${this.cssH}px`;
    this.dpr = dpr;
    this.draw();
  }
  // pixels of the canvas per image pixel at zoom 1 (fit)
  fitScale() {
    if (!this.frame) return 1;
    const ax = this.frame.colStep,
      ay = this.frame.rowStep;
    const w = this.frame.width * ax,
      h = this.frame.height * ay; // µm
    return Math.min((this.cssW - 24) / w, (this.cssH - 24) / h); // css px per µm
  }
  baseOffset() {
    if (!this.frame) return [0, 0];
    const s = this.fitScale() * this.zoom;
    return [(this.cssW - this.frame.width * this.frame.colStep * s) / 2, (this.cssH - this.frame.height * this.frame.rowStep * s) / 2];
  }
  origin() {
    const [bx, by] = this.baseOffset();
    return { ox: bx + this.pan[0], oy: by + this.pan[1] };
  }
  // image pixel (col,row) -> css px on the canvas (pixel centers at integer coordinates)
  toScreen(c, r) {
    const s = this.fitScale() * this.zoom;
    const { ox, oy } = this.origin();
    return [ox + (c + 0.5) * this.frame.colStep * s, oy + (r + 0.5) * this.frame.rowStep * s];
  }
  toImage(x, y) {
    const s = this.fitScale() * this.zoom;
    const { ox, oy } = this.origin();
    return [(x - ox) / (this.frame.colStep * s) - 0.5, (y - oy) / (this.frame.rowStep * s) - 0.5];
  }
  // Centre the view on a model point, showing about `size` µm across.
  zoomTo(p, size = 80) {
    if (!this.frame) return;
    const img = this.frame.toImage(p);
    const fit = this.fitScale();
    this.zoom = Math.max(0.2, Math.min(80, Math.min(this.cssW, this.cssH) / size / fit));
    const [sx, sy] = this.toScreen(img[0], img[1]);
    this.pan = [this.pan[0] + this.cssW / 2 - sx, this.pan[1] + this.cssH / 2 - sy];
    this.draw();
  }
  resetView() {
    this.zoom = 1;
    this.pan = [0, 0];
    this.draw();
  }
  setFrame(frame) {
    const changed = frame !== this.frame;
    this.frame = frame;
    if (changed) {
      this.index = Math.min(this.index, Math.max(0, frame.count - 1));
      this.sections = null;
      this.loadImage();
    }
    this.draw();
  }
  setModel(cl) {
    this.cl = cl;
    this.sections = null;
    this.draw();
  }
  setSlice(index) {
    if (!this.frame) return;
    index = Math.max(0, Math.min(this.frame.count - 1, Math.round(index)));
    if (index === this.index && this.image?.index === index) return;
    this.index = index;
    this.sections = null;
    this.loadImage();
    this.draw();
  }
  async loadImage(reload = false) {
    const index = this.index,
      url = this.frame?.imageUrl(index);
    if (!url) {
      this.image = null;
      return this.draw();
    }
    try {
      const img = await loadImage(url, { reload });
      if (this.index !== index) return;
      this.image = { index, img };
      this.pixels = null;
      this.draw();
    } catch (error) {
      this.image = { index, error: error.message };
      this.draw();
    }
  }
  // intensity 0-255 of the slice at image pixel (c, r), or null
  intensity(c, r) {
    const img = this.image?.img;
    if (!img) return null;
    if (!this.pixels) {
      const cv = document.createElement('canvas');
      cv.width = img.naturalWidth;
      cv.height = img.naturalHeight;
      const cx = cv.getContext('2d', { willReadFrequently: true });
      cx.drawImage(img, 0, 0);
      this.pixels = cx.getImageData(0, 0, cv.width, cv.height);
    }
    c = Math.round(c);
    r = Math.round(r);
    if (c < 0 || r < 0 || c >= this.pixels.width || r >= this.pixels.height) return null;
    return this.pixels.data[4 * (r * this.pixels.width + c)];
  }
  sliceValue() {
    return this.frame.sliceCoord(this.index);
  }
  computeSections() {
    if (!this.cl || !this.frame) return null;
    if (!this.sections) this.sections = sliceSections(this.cl, this.frame.axisIndex, this.sliceValue(), { slab: this.frame.sliceStep });
    return this.sections;
  }
  draw() {
    if (this.drawPending) return;
    this.drawPending = true;
    requestAnimationFrame(() => {
      this.drawPending = false;
      this.drawNow();
    });
  }
  drawNow() {
    const { ctx, dpr } = this;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#10151b';
    ctx.fillRect(0, 0, this.cssW, this.cssH);
    if (!this.frame) return;
    const s = this.fitScale() * this.zoom;
    const [x0, y0] = this.toScreen(-0.5, -0.5);
    const w = this.frame.width * this.frame.colStep * s,
      h = this.frame.height * this.frame.rowStep * s;
    ctx.fillStyle = '#000';
    ctx.fillRect(x0, y0, w, h);
    if (this.show.image && this.image?.img) {
      ctx.imageSmoothingEnabled = s / Math.max(this.frame.colStep, 1e-6) < 4;
      ctx.drawImage(this.image.img, x0, y0, w, h);
    } else if (this.frame.virtual) {
      // a light grid every 10 µm so the empty slice still reads as a plane
      ctx.strokeStyle = '#1d2a36';
      ctx.lineWidth = 1;
      ctx.beginPath();
      const stepPx = 10 / this.frame.colStep;
      for (let c = 0; c <= this.frame.width; c += stepPx) {
        const [x] = this.toScreen(c - 0.5, 0);
        ctx.moveTo(x, y0);
        ctx.lineTo(x, y0 + h);
      }
      for (let r = 0; r <= this.frame.height; r += 10 / this.frame.rowStep) {
        const [, y] = this.toScreen(0, r - 0.5);
        ctx.moveTo(x0, y);
        ctx.lineTo(x0 + w, y);
      }
      ctx.stroke();
    }
    ctx.strokeStyle = '#4b6073';
    ctx.strokeRect(x0 - 0.5, y0 - 0.5, w + 1, h + 1);
    const sec = this.computeSections();
    if (sec && this.cl) {
      const segs = this.cl.segments;
      const tmp = [0, 0, 0],
        p = [0, 0, 0];
      const rx = s,
        ry = s; // css px per µm (columns/rows already in µm via steps)
      if (this.show.sections && sec.circles.length) {
        // union fill per colour on the mask canvas, then fill + outline on the main canvas
        const m = this.mask.getContext('2d');
        m.setTransform(dpr, 0, 0, dpr, 0, 0);
        m.clearRect(0, 0, this.cssW, this.cssH);
        const groups = new Map();
        for (let k = 0; k < sec.seg.length; k++) {
          const color = colorOf(segs[sec.seg[k]], this.highlight);
          if (!groups.has(color)) groups.set(color, []);
          groups.get(color).push(k);
        }
        const order = [...groups.keys()].sort((a, b) => (a === SLICE_COLORS.highlight) - (b === SLICE_COLORS.highlight) || (a === FLAG_COLOR) - (b === FLAG_COLOR));
        for (const color of order) {
          m.fillStyle = color;
          m.beginPath();
          for (const k of groups.get(color)) {
            p[0] = sec.circles[4 * k];
            p[1] = sec.circles[4 * k + 1];
            p[2] = sec.circles[4 * k + 2];
            this.frame.toImage(p, tmp);
            const [x, y] = this.toScreen(tmp[0], tmp[1]);
            const rr = sec.circles[4 * k + 3];
            m.moveTo(x + rr * rx, y);
            m.ellipse(x, y, Math.max(0.6, rr * rx), Math.max(0.6, rr * ry), 0, 0, Math.PI * 2);
          }
          m.fill();
        }
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.globalAlpha = this.opacity;
        ctx.drawImage(this.mask, 0, 0);
        ctx.globalAlpha = 1;
        if (this.show.outline) {
          const e = this.edge.getContext('2d');
          e.setTransform(1, 0, 0, 1, 0, 0);
          e.globalCompositeOperation = 'source-over';
          e.clearRect(0, 0, this.edge.width, this.edge.height);
          const o = Math.max(1, Math.round(dpr * 1.2));
          for (const [dx, dy] of [
            [o, 0],
            [-o, 0],
            [0, o],
            [0, -o],
          ])
            e.drawImage(this.mask, dx, dy);
          e.globalCompositeOperation = 'destination-out';
          e.drawImage(this.mask, 0, 0);
          e.globalCompositeOperation = 'source-over';
          ctx.drawImage(this.edge, 0, 0);
        }
        ctx.restore();
      }
      if (this.show.dots && sec.dots.length) {
        const P = this.cl.points;
        for (let k = 0; k < sec.dots.length; k++) {
          const i = sec.dots[k];
          p[0] = P[3 * i];
          p[1] = P[3 * i + 1];
          p[2] = P[3 * i + 2];
          this.frame.toImage(p, tmp);
          const [x, y] = this.toScreen(tmp[0], tmp[1]);
          const seg = segs[this.cl.pointSeg[i]];
          ctx.fillStyle = this.cl.junction[i] ? '#ffffff' : seg ? colorOf(seg, this.highlight) : '#fff';
          const size = this.cl.junction[i] ? 3.2 : 2.2;
          ctx.fillRect(x - size / 2, y - size / 2, size, size);
        }
      }
    }
    // pins, highlight marks and probe
    const tmp = [0, 0, 0];
    for (const mark of this.marks ?? []) {
      this.frame.toImage(mark, tmp);
      const [x, y] = this.toScreen(tmp[0], tmp[1]);
      const off = Math.abs(tmp[2] - this.index) * this.frame.sliceStep;
      ctx.strokeStyle = SLICE_COLORS.highlight;
      ctx.globalAlpha = off < this.frame.sliceStep * 2 ? 1 : 0.45;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(x, y, 12, 0, Math.PI * 2);
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    const near = this.frame.sliceStep * 1.5;
    for (const pin of this.pins) {
      this.frame.toImage(pin.position, tmp);
      if (Math.abs(tmp[2] - this.index) * this.frame.sliceStep > near + 4) continue;
      const [x, y] = this.toScreen(tmp[0], tmp[1]);
      drawPin(ctx, x, y, pin.color, pin.selected);
    }
    if (this.probe) {
      this.frame.toImage(this.probe, tmp);
      const [x, y] = this.toScreen(tmp[0], tmp[1]);
      const onSlice = Math.abs(tmp[2] - this.index) < 0.75;
      ctx.strokeStyle = onSlice ? '#ffe600' : '#ffe60088';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(x - 9, y);
      ctx.lineTo(x - 3, y);
      ctx.moveTo(x + 3, y);
      ctx.lineTo(x + 9, y);
      ctx.moveTo(x, y - 9);
      ctx.lineTo(x, y - 3);
      ctx.moveTo(x, y + 3);
      ctx.lineTo(x, y + 9);
      ctx.stroke();
    }
    // scale bar
    const umPerPx = 1 / s;
    const target = 80 * umPerPx;
    const nice = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find((v) => v >= target) ?? 1000;
    const len = nice / umPerPx;
    ctx.fillStyle = '#ffffffcc';
    ctx.fillRect(this.cssW - 16 - len, this.cssH - 22, len, 3);
    ctx.font = '600 10px DM Sans, system-ui, sans-serif';
    ctx.textAlign = 'right';
    ctx.fillText(`${nice} µm`, this.cssW - 16, this.cssH - 28);
    ctx.textAlign = 'left';
    if (this.image?.error) {
      ctx.fillStyle = '#ff9f9f';
      ctx.fillText(this.image.error, 14, 20);
    }
  }
  click(e) {
    if (!this.frame) return;
    const rect = this.canvas.getBoundingClientRect();
    const x = e.clientX - rect.left,
      y = e.clientY - rect.top;
    // pins first
    const tmp = [0, 0, 0];
    for (const pin of this.pins) {
      this.frame.toImage(pin.position, tmp);
      if (Math.abs(tmp[2] - this.index) * this.frame.sliceStep > this.frame.sliceStep * 1.5 + 4) continue;
      const [px, py] = this.toScreen(tmp[0], tmp[1]);
      if (Math.hypot(px - x, py - 6 - y) < 9) return this.onPin?.(pin);
    }
    const [c, r] = this.toImage(x, y);
    const position = this.frame.toModel(c, r, this.index);
    const info = { position, col: c, row: r, slice: this.index, intensity: this.intensity(c, r) };
    if (this.cl) {
      const s = this.fitScale() * this.zoom;
      const near = nearestOnCenterline(this.cl, { x: position[0], y: position[1], z: position[2] }, Math.max(15, 12 / s));
      if (near) info.nearest = near;
    }
    this.probe = position;
    this.draw();
    this.onProbe?.(info);
  }
}

function drawPin(ctx, x, y, color, selected) {
  ctx.save();
  ctx.translate(x, y);
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.bezierCurveTo(-2, -5, -7, -7, -7, -12);
  ctx.arc(0, -12, 7, Math.PI, 0);
  ctx.bezierCurveTo(7, -7, 2, -5, 0, 0);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = selected ? 2.5 : 1.2;
  ctx.strokeStyle = selected ? '#ffe600' : '#fff';
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(0, -12, 2.4, 0, Math.PI * 2);
  ctx.fillStyle = '#fff';
  ctx.fill();
  ctx.restore();
}
