// Tiny DOM helpers. Text always goes in with textContent, so agent-written strings can't inject markup.
export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

// h('div', { class: 'x', onclick: fn, dataset: { id: 1 } }, 'text', child)
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === 'class') el.className = value;
    else if (key === 'dataset') Object.assign(el.dataset, value);
    else if (key === 'style' && typeof value === 'object') Object.assign(el.style, value);
    else if (key.startsWith('on') && typeof value === 'function') el.addEventListener(key.slice(2), value);
    else if (key === 'text') el.textContent = value;
    else if (key in el && typeof value !== 'string') el[key] = value;
    else el.setAttribute(key, value === true ? '' : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

let toastTimer;
export function toast(message, { error = false, ms = 3200 } = {}) {
  const el = $('#toast');
  el.textContent = message;
  el.classList.toggle('error', error);
  el.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), ms);
}

export const fmt = {
  n(v, digits = 1) {
    return v === null || v === undefined || !Number.isFinite(v) ? '–' : v.toFixed(digits);
  },
  int(v) {
    return Number.isFinite(v) ? Math.round(v).toLocaleString('en-US') : '–';
  },
  xyz(p, digits = 1) {
    return p ? `${fmt.n(p[0] ?? p.x, digits)}, ${fmt.n(p[1] ?? p.y, digits)}, ${fmt.n(p[2] ?? p.z, digits)}` : '–';
  },
  when(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    const s = (Date.now() - d.getTime()) / 1000;
    if (s < 60) return 'just now';
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
    return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  },
  ms(v) {
    return Number.isFinite(v) ? `${Math.round(v)} ms` : '–';
  },
};

// Empty-state card: title + body (strings or nodes)
export function emptyState(el, title, ...body) {
  el.replaceChildren(h('strong', { text: title }), ...body.map((b) => (typeof b === 'string' ? h('div', {}, ...codeSplit(b)) : b)));
  el.classList.remove('hidden');
}
// "write `stages/stages.json`" -> text + <code>
export function codeSplit(text) {
  return String(text)
    .split(/(`[^`]+`)/)
    .map((part) => (part.startsWith('`') && part.endsWith('`') ? h('code', { text: part.slice(1, -1) }) : part));
}

// replaceChildren without the null / false entries
export function fill(el, ...children) {
  el.replaceChildren(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}
