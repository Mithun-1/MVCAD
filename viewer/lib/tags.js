// Name tags in a 3D view: a small label at the start of each line it is given or, when that is out of sight or cut away
// by the section view, at the first of its points that shows. They follow the camera and keep clear of each other; a
// thin line leads from a tag that had to move to its point.
//
//   const tags = new Tags(viewport);
//   tags.set([{ text: 'A1', color: '#d5362c', points: [x, y, z, x, y, z, ...] }, ...]);   // [] for none

const AREA = { left: 3, top: 34, right: 3, bottom: 32 }; // px kept free along the edges, for the title and the legend
const GAP = 6; // px between a tag and its point,
const ROW = 17; // and for each row further away
const LEADER = 10; // px between them that need a line
const RUN = 30; // px of the line that say where it goes

// The places for a tag, the best first: rows away from its point, and turned from the way it would go. cost: in rows.
const SPOTS = [];
for (const row of [0, 1, 2, 3, 4]) for (const turn of [0, 40, -40, 85, -85]) SPOTS.push({ row, turn: (turn * Math.PI) / 180, cost: row + Math.abs(turn) / 100 });
const COVERED = 16; // cost of lying wholly on other tags
const STAY = 1; // gain of the place it had, so that tags do not jump about while the camera moves
const HIDE = 0.5; // a tag that lies on others by more than this is left out: zoom in to read it

// Where the tags go, one after the other to the best place left. tags: { x, y: its point on the screen, dx, dy: the way
// to go from there (length 1), w, h: its size, spot: the place it had }. area: { left, top, right, bottom }. Returns the
// middle { x, y } and the spot of each, or null for one that is left out. Pure: tests/viewer/diving.test.mjs.
export function placeTags(tags, area) {
  const placed = [];
  return tags.map((t) => {
    let best = { cost: Infinity };
    SPOTS.forEach(({ row, turn, cost }, spot) => {
      const ux = t.dx * Math.cos(turn) - t.dy * Math.sin(turn),
        uy = t.dx * Math.sin(turn) + t.dy * Math.cos(turn);
      const away = GAP + ROW * row + (Math.abs(ux) * t.w + Math.abs(uy) * t.h) / 2;
      const x = clamp(t.x + ux * away, area.left + t.w / 2, area.right - t.w / 2),
        y = clamp(t.y + uy * away, area.top + t.h / 2, area.bottom - t.h / 2);
      let covered = 0;
      for (const p of placed) covered += Math.max(0, (t.w + p.w) / 2 + 1 - Math.abs(x - p.x)) * Math.max(0, (t.h + p.h) / 2 + 1 - Math.abs(y - p.y));
      covered /= t.w * t.h;
      cost += COVERED * covered + Math.hypot(x - t.x - ux * away, y - t.y - uy * away) / ROW - (spot === t.spot ? STAY : 0);
      if (cost < best.cost) best = { x, y, w: t.w, h: t.h, spot, covered, cost };
    });
    if (best.covered > HIDE) return null;
    placed.push(best);
    return best;
  });
}
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

export class Tags {
  constructor(viewport) {
    this.viewport = viewport;
    this.given = [];
    this.tags = [];
    this.root = document.createElement('div');
    this.root.className = 'name-tags';
    this.root.setAttribute('aria-hidden', 'true');
    this.root.innerHTML = '<svg><path/></svg>';
    this.root.hidden = true;
    [this.svg] = this.root.children;
    viewport.host.append(this.root);
  }
  set(list) {
    if (list.length === this.given.length && list.every((t, i) => t === this.given[i])) return;
    this.given = list;
    const spots = new Map(this.tags.map((t) => [t.text, t.spot]));
    this.tags = list.map(({ text, color, points }) => {
      const el = document.createElement('span');
      el.textContent = text;
      el.style.borderColor = color;
      return { text, points, el, spot: spots.get(text) };
    });
    this.root.replaceChildren(this.svg, ...this.tags.map((t) => t.el));
    this.root.hidden = !list.length;
    this.off?.();
    this.off = list.length ? this.viewport.on('render', () => this.draw()) : null;
  }
  draw() {
    const { width, height } = this.viewport.size;
    if (width < 50) return; // this view is not on the page now
    const area = { left: AREA.left, top: AREA.top, right: width - AREA.right, bottom: height - AREA.bottom };
    const shown = this.tags.filter((t) => {
      const start = this.start(t.points, area);
      t.el.hidden = !start;
      if (!start) return false;
      Object.assign(t, start);
      if (!t.w) Object.assign(t, { w: t.el.offsetWidth, h: t.el.offsetHeight });
      return true;
    });
    const places = placeTags(shown, area);
    let lines = '';
    places.forEach((place, i) => {
      const t = shown[i];
      t.el.hidden = !place;
      if (!place) return;
      t.spot = place.spot;
      t.el.style.transform = `translate(${Math.round(place.x - t.w / 2)}px, ${Math.round(place.y - t.h / 2)}px)`;
      const gap = Math.hypot(Math.max(0, Math.abs(place.x - t.x) - t.w / 2), Math.max(0, Math.abs(place.y - t.y) - t.h / 2));
      if (gap > LEADER) lines += `M${t.x.toFixed(1)} ${t.y.toFixed(1)}L${place.x.toFixed(1)} ${place.y.toFixed(1)}`;
    });
    this.svg.firstChild.setAttribute('d', lines);
  }
  // The first of the points that shows and the way to go from there, against the run of the line (up where it is seen
  // end-on). null when none shows. The camera has no perspective, so its matrix is all it takes.
  start(points, area) {
    const { size, camera } = this.viewport;
    const m = camera.projectionMatrix.clone().multiply(camera.matrixWorldInverse).elements,
      clip = this.viewport.clipRange();
    let start = null;
    for (let i = 0; i < points.length; i += 3) {
      if (clip && (points[i + clip.axis] < clip.min || points[i + clip.axis] > clip.max)) continue;
      const [x, y] = [0, 1].map((k) => m[k] * points[i] + m[k + 4] * points[i + 1] + m[k + 8] * points[i + 2] + m[k + 12]);
      const px = ((1 + x) / 2) * size.width,
        py = ((1 - y) / 2) * size.height;
      if (start) {
        const run = Math.hypot(start.x - px, start.y - py);
        if (run > 8) Object.assign(start, { dx: (start.x - px) / run, dy: (start.y - py) / run });
        if (run > RUN) break;
      } else if (px >= area.left && px <= area.right && py >= area.top && py <= area.bottom) start = { x: px, y: py, dx: 0, dy: -1 };
    }
    return start;
  }
}
