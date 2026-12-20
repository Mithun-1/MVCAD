// The document pages: Comments, Build, and the Domain form (shown in the left sidebar).
import * as C from '../lib/case.js';
import { $, h, toast, fmt, codeSplit, fill } from './dom.js';

const AXES = ['x', 'y', 'z'];
let commentFilter = 'all';

export function refresh(app, page, force = false) {
  if (!force && app.state.page !== page) return;
  if (page === 'comments') renderCommentsPage(app);
  if (page === 'build') renderBuild(app);
}

// ---------------------------------------------------------------- comments
function renderCommentsPage(app) {
  const root = $('#page-comments');
  const { state } = app;
  const counts = {};
  for (const c of state.comments) counts[c.status ?? 'open'] = (counts[c.status ?? 'open'] ?? 0) + 1;
  const filters = ['all', 'open', 'addressed', 'resolved', 'wontfix'];
  const list = state.comments.filter((c) => commentFilter === 'all' || (c.status ?? 'open') === commentFilter).slice().reverse();
  fill(root, 
    h('h1', { text: 'Comments' }),
    h(
      'div',
      { class: 'segmented', style: { marginBottom: '14px' } },
      ...filters.map((f) => h('button', { class: f === commentFilter ? 'active' : '', onclick: () => ((commentFilter = f), renderCommentsPage(app)) }, `${f} ${f === 'all' ? state.comments.length : (counts[f] ?? 0)}`)),
    ),
    list.length ? h('ul', { class: 'comment-table', style: { listStyle: 'none', padding: 0, margin: 0 } }, ...list.map((c) => app.commentItem(c, { compact: false }))) : h('p', { class: 'empty-note', style: { padding: 0 }, text: state.comments.length ? 'Nothing with this status.' : 'No comments yet. Click a point on the model to add one.' }),
  );
}

// ---------------------------------------------------------------- build
let picker = null; // folder browser state: { path, parent, folders, relative } or null when closed

function renderBuild(app) {
  const root = $('#page-build');
  const b = app.state.build ?? {};
  const s = b.status ?? { state: 'idle' };
  const stateName = s.state ?? 'idle';
  const running = stateName === 'running';
  const c = app.state.case;
  const saveDir = async (value) => {
    try {
      await C.putCase({ output_dir: value && value !== 'model/full' ? value : null });
      await app.reloadCase();
    } catch (error) {
      toast(error.message, { error: true });
    }
    picker = null;
    renderBuild(app);
  };
  const dirField = h('input', {
    type: 'text',
    class: 'out-dir',
    value: c?.output_dir ?? 'model/full',
    spellcheck: 'false',
    disabled: running || !c,
    'aria-label': 'Folder to save the model in',
    title: 'Relative to the case folder, or a full path',
    onchange: (e) => saveDir(e.target.value.trim()),
    onkeydown: (e) => e.stopPropagation(),
  });
  const browse = async (path) => {
    try {
      picker = await C.getFolders(path);
    } catch (error) {
      toast(error.message, { error: true });
    }
    renderBuild(app);
  };
  const startButton = h(
    'button',
    {
      class: 'primary-button',
      id: 'build-start',
      disabled: running || b.cli_available === false,
      onclick: async (e) => {
        e.target.disabled = true;
        try {
          await C.startBuild();
          toast('Build started. It keeps running if you close the browser.');
        } catch (error) {
          toast(error.message, { error: true, ms: 8000 });
        }
        await app.reloadBuild();
      },
    },
    running ? 'Building…' : 'Build full model',
  );
  const outputs = Object.entries(s.outputs ?? {}).filter(([, v]) => typeof v === 'string');
  const outside = (v) => /^([a-zA-Z]:)?[\\/]/.test(v);
  const meta = [
    c?.mesh?.size_um ? `${c.mesh.size_um} µm mesh` : 'mesh size not set',
    c?.domain ? `${c.domain.max.map((v, k) => fmt.n(v - c.domain.min[k], 0)).join(' × ')} µm` : 'domain not set',
    c?.Lstar_um ? `L* ${c.Lstar_um} µm` : null,
  ].filter(Boolean).join(' · ');
  const log = b.log_tail ?? b.last_spawn?.output ?? '';
  fill(
    root,
    h('div', { class: 'build-head' }, h('h1', { text: 'Full model' }), h('span', { class: `state-chip ${stateName}`, text: running && s.step ? `running · ${s.step}` : stateName })),
    h('label', { class: 'field', text: 'Save to' }),
    h('div', { class: 'out-row' }, dirField, h('button', { class: 'secondary-button', disabled: running || !c, onclick: () => (picker ? ((picker = null), renderBuild(app)) : browse(dirField.value)) }, picker ? 'Close' : 'Browse…')),
    picker
      ? h(
          'div',
          { class: 'folder-picker' },
          h('div', { class: 'folder-path', title: picker.path }, picker.parent ? h('button', { class: 'icon-button', title: 'Up one folder', onclick: () => browse(picker.parent) }, '↑') : null, h('span', { text: picker.path })),
          h(
            'ul',
            { class: 'folder-list' },
            picker.folders.length
              ? picker.folders.map((name) => h('li', { onclick: () => browse(`${picker.path}${picker.path.endsWith(picker.sep) ? '' : picker.sep}${name}`) }, h('span', { class: 'folder-icon', text: '▸' }), name))
              : h('li', { class: 'muted', text: 'No subfolders' }),
          ),
          h('div', { class: 'button-row' }, h('button', { class: 'primary-button', onclick: () => saveDir(picker.relative ?? picker.path) }, 'Use this folder')),
        )
      : null,
    h('div', { class: 'button-row build-actions' }, startButton, h('span', { class: 'muted small', text: meta })),
    s.error ? h('p', { class: 'form-error', text: typeof s.error === 'string' ? s.error : JSON.stringify(s.error) }) : null,
    b.cli_available === false ? h('p', { class: 'form-error', text: 'mvcad.mjs is missing next to viewer/, so the build cannot start here.' }) : null,
    outputs.length
      ? h(
          'ul',
          { class: 'output-list' },
          ...outputs.map(([, v]) => h('li', {}, outside(v) ? h('span', { text: v }) : h('a', { href: C.caseUrl(v), target: '_blank', rel: 'noopener', text: v }))),
        )
      : null,
    s.finished ? h('p', { class: 'muted small', text: `${stateName} ${fmt.when(s.finished)}` }) : null,
    log ? h('details', { class: 'log-box', open: running || stateName === 'failed' }, h('summary', { text: 'Log' }), h('pre', { class: 'log', id: 'build-log', text: log })) : null,
  );
  const logEl = $('#build-log');
  if (logEl) logEl.scrollTop = logEl.scrollHeight;
}

// ---------------------------------------------------------------- domain form
export function renderDomainForm(app, root) {
  const c = app.state.case;
  if (!c) {
    fill(root, h('div', { class: 'panel-heading' }, h('h2', { text: 'Computational domain' })), h('p', { class: 'empty-note' }, ...codeSplit(app.state.caseError ? `case.json: ${app.state.caseError}` : 'No `case.json` yet: run `node mvcad.mjs init <case>`.')));
    return;
  }
  const domain = c.domain ?? { min: [0, 0, 0], max: [100, 100, 100] };
  const inputs = { min: [], max: [] };
  const num = (value, attrs = {}) => h('input', { type: 'number', step: 'any', value: value ?? '', ...attrs });
  const rows = AXES.map((a, k) => {
    inputs.min[k] = num(domain.min?.[k], { 'aria-label': `${a} min` });
    inputs.max[k] = num(domain.max?.[k], { 'aria-label': `${a} max` });
    return [h('span', { text: a }), inputs.min[k], inputs.max[k]];
  });
  const lstar = num(c.Lstar_um, { min: 0, placeholder: 'e.g. 5.2', id: 'lstar' });
  const dx = num(c.grid?.dx_um, { min: 0, placeholder: 'e.g. 0.4', id: 'grid-dx' });
  const nx = num(c.grid?.N?.[0], { min: 1, step: 1, placeholder: 'NX', id: 'grid-nx' });
  const mesh = num(c.mesh?.size_um, { min: 0, placeholder: 'e.g. 0.385', id: 'mesh-size' });
  const table = h('table', { class: 'grid-table' });
  const error = h('p', { class: 'form-error' });
  const read = () => {
    const min = inputs.min.map((i) => Number(i.value)),
      max = inputs.max.map((i) => Number(i.value));
    return { min, max, lstar: lstar.value === '' ? null : Number(lstar.value), dx: dx.value === '' ? null : Number(dx.value), mesh: mesh.value === '' ? null : Number(mesh.value) };
  };
  const update = () => {
    const v = read();
    const okBox = v.min.every(Number.isFinite) && v.max.every(Number.isFinite) && v.min.every((m, k) => v.max[k] > m);
    app.setDomainDraft(okBox ? { min: v.min, max: v.max } : null);
    const L = v.min.map((m, k) => v.max[k] - m);
    const head = h('tr', {}, ...['', 'L µm', 'L/dx', 'whole', 'L/L*'].map((t) => h('th', { text: t })));
    const body = AXES.map((a, k) => {
      const n = v.dx > 0 ? L[k] / v.dx : null;
      const whole = n !== null && Math.abs(n - Math.round(n)) < 1e-6;
      return h(
        'tr',
        {},
        h('td', { text: a }),
        h('td', { text: fmt.n(L[k], 2) }),
        h('td', { text: n === null ? '–' : Number.isInteger(Math.round(n * 1e6) / 1e6) ? String(Math.round(n)) : n.toFixed(3) }),
        h('td', { class: n === null ? '' : whole ? 'ok-text' : 'bad-text', text: n === null ? '–' : whole ? 'yes' : 'no' }),
        h('td', { text: v.lstar > 0 ? fmt.n(L[k] / v.lstar, 2) : '–' }),
      );
    });
    fill(table, head, ...body);
    const N = v.dx > 0 ? L.map((l) => l / v.dx) : null;
    fill(hint, 
      ...codeSplit(
        N && N.every((n) => Math.abs(n - Math.round(n)) < 1e-6)
          ? `NX ${Math.round(N[0])}, NY ${Math.round(N[1]) + 1}, NZ ${Math.round(N[2])}`
          : 'L/dx should be whole on every axis.',
      ),
    );
    meshHint.textContent = v.mesh > 0 && v.dx > 0 ? `mesh size / dx = ${fmt.n(v.mesh / v.dx, 3)}${v.mesh > v.dx * 1.014 ? ' (keep under 1.014)' : ''}` : '';
    error.textContent = okBox ? '' : 'Every max must be larger than its min.';
  };
  const hint = h('p', { class: 'field-hint' });
  const meshHint = h('p', { class: 'field-hint' });
  nx.addEventListener('input', () => {
    const v = read();
    const n = Number(nx.value);
    if (n > 0 && v.max[0] > v.min[0]) dx.value = String(Math.round(((v.max[0] - v.min[0]) / n) * 1e9) / 1e9);
    update();
  });
  dx.addEventListener('input', () => {
    const v = read();
    if (v.dx > 0) nx.value = String(Math.round((v.max[0] - v.min[0]) / v.dx));
    update();
  });
  for (const i of [...inputs.min, ...inputs.max, lstar, mesh]) i.addEventListener('input', update);
  const save = async () => {
    const v = read();
    const L = v.min.map((m, k) => v.max[k] - m);
    const N = v.dx > 0 ? L.map((l) => Math.round(l / v.dx)) : null;
    const body = {
      domain: { min: v.min, max: v.max },
      Lstar_um: v.lstar,
      grid: { dx_um: v.dx, N: N && N.every((n) => n > 0) ? N : null },
      mesh: { size_um: v.mesh },
    };
    try {
      await C.putCase(body);
      toast('Saved case.json');
      await app.reloadCase();
      app.setDomainDraft(null);
      renderDomainForm(app, root);
    } catch (e) {
      error.textContent = e.message;
    }
  };
  const fromModel = () => {
    const box = app.modelBounds();
    if (box.isEmpty()) return toast('No model shown to take the bounds from.', { error: true });
    AXES.forEach((_, k) => {
      inputs.min[k].value = String(Math.floor(box.min.getComponent(k)));
      inputs.max[k].value = String(Math.ceil(box.max.getComponent(k)));
    });
    update();
  };
  fill(root, 
    h('div', { class: 'panel-heading' }, h('h2', { text: 'Computational domain' }), ),
    h(
      'div',
      { class: 'form-body' },
      h('label', { class: 'field', text: 'Domain box' }),
      h('div', { class: 'triple' }, h('span'), h('span', { class: 'head', text: 'min' }), h('span', { class: 'head', text: 'max' }), ...rows.flat()),
      h('div', { class: 'button-row', style: { marginTop: '6px' } }, h('button', { class: 'link-button', onclick: fromModel }, 'Use model bounds')),
      h('label', { class: 'field', for: 'lstar', text: 'L* (µm)' }),
      lstar,
      h('label', { class: 'field', for: 'grid-dx', text: 'Grid dx (µm) or NX' }),
      h('div', { class: 'triple', style: { gridTemplateColumns: '1fr 1fr' } }, dx, nx),
      table,
      hint,
      h('label', { class: 'field', for: 'mesh-size', text: 'Mesh size (µm)' }),
      mesh,
      meshHint,
      error,
      h('div', { class: 'form-actions' }, h('button', { class: 'primary-button', id: 'domain-save', onclick: save }, 'Save'), h('button', { class: 'secondary-button', onclick: () => renderDomainForm(app, root) }, 'Reset')),
    ),
  );
  update();
}
