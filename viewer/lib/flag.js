// The flag the human plants: a swallowtail on a pole whose foot is an arrow. The arrow's tip is the flagged point.
// One drawing for the cursor, the markers in the 3D and slice views, and the icons in the list.
export const FLAG_BOX = 24;
export const FLAG_TIP = [6, 23];
export const FLAG_CLOTH = [6, -16]; // centre of the cloth from the tip, in the same units (for picking)
const POLE = 'M6 3V17';
const CLOTH = 'M6 2.5H19L15.6 6.5 19 10.5H6Z';
const ARROW = 'M2.6 16H9.4L6 23Z';
const RIM = '#101416';

// Draw with the tip at (x, y); `size` is the height of the flag in px.
export function drawFlag(c, x, y, size, color) {
  const pole = new Path2D(POLE),
    solid = [new Path2D(CLOTH), new Path2D(ARROW)];
  c.save();
  c.translate(x, y);
  c.scale(size / FLAG_BOX, size / FLAG_BOX);
  c.translate(-FLAG_TIP[0], -FLAG_TIP[1]);
  c.lineJoin = c.lineCap = 'round';
  c.strokeStyle = RIM;
  c.lineWidth = 2.4;
  for (const p of solid) c.stroke(p);
  c.lineWidth = 4;
  c.stroke(pole);
  c.fillStyle = c.strokeStyle = color;
  c.lineWidth = 1.8;
  c.stroke(pole);
  for (const p of solid) c.fill(p);
  c.restore();
}

// CSS `cursor` value: the tip is the hot spot
export function flagCursor(color, size = 28) {
  const pad = 2;
  const image = (scale) => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = (size + 2 * pad) * scale;
    const c = canvas.getContext('2d');
    c.scale(scale, scale);
    drawFlag(c, ...spot, size, color);
    return `url(${canvas.toDataURL()})`;
  };
  const spot = FLAG_TIP.map((v) => Math.round((v * size) / FLAG_BOX + pad));
  const sharp = `image-set(${image(1)} 1x, ${image(2)} 2x) ${spot.join(' ')}, crosshair`;
  return CSS.supports('cursor', sharp) ? sharp : `${image(1)} ${spot.join(' ')}, crosshair`;
}

export function flagIcon(color, size = 15) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  for (const [k, v] of Object.entries({ width: size, height: size, viewBox: '0 0 24 25', 'aria-hidden': 'true', class: 'flag-icon' })) svg.setAttribute(k, v);
  const add = (d, fill, stroke, width) => {
    const path = document.createElementNS(svg.namespaceURI, 'path');
    for (const [k, v] of Object.entries({ d, fill, stroke, 'stroke-width': width, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' })) path.setAttribute(k, v);
    svg.append(path);
  };
  add(POLE, 'none', RIM, 4);
  add(CLOTH + ARROW, RIM, RIM, 2.4);
  add(POLE, 'none', color, 1.8);
  add(CLOTH + ARROW, color, 'none', 0);
  return svg;
}
