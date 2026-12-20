// Helpers for the synthetic viewer test cases: seeded random numbers, PNG and binary STL writers,
// a quick tube mesh of centerlines.
import { deflateSync } from 'node:zlib';

export function rng(seed = 1) {
  let s = seed >>> 0 || 1;
  const next = () => {
    s ^= s << 13;
    s ^= s >>> 17;
    s ^= s << 5;
    return (s >>> 0) / 4294967296;
  };
  next.normal = () => Math.sqrt(-2 * Math.log(next() + 1e-12)) * Math.cos(2 * Math.PI * next());
  return next;
}

const CRC = new Uint32Array(256).map((_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function chunk(type, data) {
  const out = Buffer.alloc(12 + data.length);
  out.writeUInt32BE(data.length, 0);
  out.write(type, 4, 'ascii');
  data.copy(out, 8);
  out.writeUInt32BE(crc32(out.subarray(4, 8 + data.length)), 8 + data.length);
  return out;
}
// 8-bit grayscale PNG from a Uint8Array of width*height.
export function encodePng(gray, width, height) {
  const raw = Buffer.alloc((width + 1) * height);
  for (let y = 0; y < height; y++) {
    raw[y * (width + 1)] = 0;
    raw.set(gray.subarray(y * width, (y + 1) * width), y * (width + 1) + 1);
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8;
  ihdr[9] = 0;
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw, { level: 6 })), chunk('IEND', Buffer.alloc(0))]);
}

// triangles: Float32Array of 9 floats per triangle
export function encodeStl(triangles, header = 'MVCAD synthetic reference') {
  const n = triangles.length / 9;
  const out = Buffer.alloc(84 + 50 * n);
  out.write(header.slice(0, 79), 0, 'ascii');
  out.writeUInt32LE(n, 80);
  let o = 84;
  for (let t = 0; t < n; t++) {
    const q = 9 * t;
    const ax = triangles[q + 3] - triangles[q],
      ay = triangles[q + 4] - triangles[q + 1],
      az = triangles[q + 5] - triangles[q + 2];
    const bx = triangles[q + 6] - triangles[q],
      by = triangles[q + 7] - triangles[q + 1],
      bz = triangles[q + 8] - triangles[q + 2];
    let nx = ay * bz - az * by,
      ny = az * bx - ax * bz,
      nz = ax * by - ay * bx;
    const l = Math.hypot(nx, ny, nz) || 1;
    out.writeFloatLE(nx / l, o);
    out.writeFloatLE(ny / l, o + 4);
    out.writeFloatLE(nz / l, o + 8);
    for (let k = 0; k < 9; k++) out.writeFloatLE(triangles[q + k], o + 12 + 4 * k);
    o += 50;
  }
  return out;
}

// Tube mesh along polylines. paths: [{ pts: [[x,y,z],...], r: [..] }]. Returns number[] triangles.
export function tubeTriangles(paths, { sides = 10, jitter = 0, random = rng(7) } = {}) {
  const tris = [];
  const ring = (c, t, n1, r) => {
    const n2 = [t[1] * n1[2] - t[2] * n1[1], t[2] * n1[0] - t[0] * n1[2], t[0] * n1[1] - t[1] * n1[0]];
    const out = [];
    for (let k = 0; k < sides; k++) {
      const a = (2 * Math.PI * k) / sides;
      const rr = r * (1 + jitter * random.normal());
      out.push([c[0] + rr * (Math.cos(a) * n1[0] + Math.sin(a) * n2[0]), c[1] + rr * (Math.cos(a) * n1[1] + Math.sin(a) * n2[1]), c[2] + rr * (Math.cos(a) * n1[2] + Math.sin(a) * n2[2])]);
    }
    return out;
  };
  const norm = (v) => {
    const l = Math.hypot(...v) || 1;
    return v.map((x) => x / l);
  };
  for (const { pts, r } of paths) {
    if (pts.length < 2) continue;
    let n1 = null,
      prev = null;
    for (let i = 0; i < pts.length; i++) {
      const a = pts[Math.max(0, i - 1)],
        b = pts[Math.min(pts.length - 1, i + 1)];
      const t = norm([b[0] - a[0], b[1] - a[1], b[2] - a[2]]);
      if (!n1) {
        const w = Math.abs(t[0]) < 0.6 ? [1, 0, 0] : [0, 1, 0];
        n1 = norm([t[1] * w[2] - t[2] * w[1], t[2] * w[0] - t[0] * w[2], t[0] * w[1] - t[1] * w[0]]);
      } else {
        // parallel transport: remove the tangent component
        const d = n1[0] * t[0] + n1[1] * t[1] + n1[2] * t[2];
        n1 = norm([n1[0] - d * t[0], n1[1] - d * t[1], n1[2] - d * t[2]]);
      }
      const cur = ring(pts[i], t, n1, r[i]);
      if (prev)
        for (let k = 0; k < sides; k++) {
          const k2 = (k + 1) % sides;
          tris.push(...prev[k], ...cur[k], ...cur[k2], ...prev[k], ...cur[k2], ...prev[k2]);
        }
      prev = cur;
    }
  }
  return tris;
}

// A lumpy sphere ("blob") as triangles.
export function blobTriangles(center, radius, { random = rng(3), bumps = 0.25, n = 16 } = {}) {
  const tris = [];
  const phase = [random() * 6, random() * 6, random() * 6];
  const p = (u, v) => {
    const th = (u / n) * Math.PI,
      ph = (v / n) * 2 * Math.PI;
    const r = radius * (1 + bumps * Math.sin(3 * th + phase[0]) * Math.cos(2 * ph + phase[1]) + 0.5 * bumps * Math.sin(5 * ph + phase[2]));
    return [center[0] + r * Math.sin(th) * Math.cos(ph), center[1] + 0.7 * r * Math.sin(th) * Math.sin(ph), center[2] + r * Math.cos(th)];
  };
  for (let u = 0; u < n; u++)
    for (let v = 0; v < n; v++) {
      const a = p(u, v),
        b = p(u + 1, v),
        c = p(u + 1, v + 1),
        d = p(u, v + 1);
      tris.push(...a, ...b, ...c, ...a, ...c, ...d);
    }
  return tris;
}

export const round3 = (v) => Math.round(v * 1000) / 1000;
