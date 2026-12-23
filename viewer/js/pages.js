// The Build and Domain sections of the side panel.
import * as C from '../lib/case.js';
import { $, h, toast, fmt, codeSplit, fill } from './dom.js';

const AXES = ['x', 'y', 'z'];

export function refresh(app, page) {
  if (page === 'build') renderBuild(app);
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
  const chip = $('#build-state');
  chip.className = `state-chip ${stateName}`;
  chip.textContent = running && s.step ? `running · ${s.step}` : stateName;
  chip.title = chip.textContent;
  fill(
    root,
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
// The solver's box from Lx and its grid counts: cubic cells, NX cells along x, NZ along z, and NY nodes
// (NY - 1 cells) along y. Null until all four numbers make sense.
export function solverBox(lx, [nx, ny, nz]) {
  const whole = (n, min) => Number.isInteger(n) && n >= min;
  if (!(lx > 0) || !whole(nx, 1) || !whole(ny, 2) || !whole(nz, 1)) return null;
  const round = (v) => Math.round(v * 1e9) / 1e9; // drop the float noise, far below the 1e-6 um the kernel needs
  return { dx: lx / nx, L: [lx, round(((ny - 1) * lx) / nx), round((nz * lx) / nx)] };
}

export function renderDomainForm(app, root) {
  const c = app.state.case;
  if (!c) {
    fill(root, h('div', { class: 'panel-heading' }, h('h2', { text: 'Computational domain' })), h('p', { class: 'empty-note' }, ...codeSplit(app.state.caseError ? `case.json: ${app.state.caseError}` : 'No `case.json` yet: run `node mvcad.mjs init <case>`.')));
    return;
  }
  const num = (id, value, attrs = {}) => h('input', { type: 'number', step: 'any', min: 0, id, value: value ?? '', ...attrs });
  const val = (input) => (input.value === '' ? null : Number(input.value));
  // what the case holds now, as the solver's numbers. The counts come from the box and dx, because grid.N of an
  // older case holds NY without the extra node.
  const L0 = c.domain ? c.domain.max.map((v, k) => v - c.domain.min[k]) : null;
  const dx0 = c.grid?.dx_um;
  const N0 = L0 && dx0 > 0 ? L0.map((l, k) => Math.round(l / dx0) + (k === 1 ? 1 : 0)) : [null, null, null];
  const lx = num('domain-lx', L0?.[0]);
  const lstar = num('lstar', c.Lstar_um);
  const counts = N0.map((n, k) => num(`grid-n${AXES[k]}`, n, { step: 1, min: k === 1 ? 2 : 1 }));
  const mesh = num('mesh-size', c.mesh?.size_um);
  const table = h('table', { class: 'grid-table' });
  const meshHint = h('p', { class: 'field-hint' });
  const error = h('p', { class: 'form-error' });
  const inputs = [lx, lstar, ...counts, mesh];
  const update = () => {
    const box = solverBox(val(lx), counts.map(val));
    app.setDomainDraft(box ? { min: [0, 0, 0], max: box.L } : null);
    const L = box?.L ?? [val(lx) > 0 ? val(lx) : null, null, null];
    const ls = val(lstar);
    fill(
      table,
      h('tr', {}, ...['', 'µm', 'non-dimensional'].map((t) => h('th', { text: t }))),
      ...[...AXES.map((a, k) => [`L${a}`, L[k], 3]), ['dx', box?.dx ?? null, 5]].map(([name, v, digits]) =>
        h('tr', {}, h('td', { text: name }), h('td', { text: v === null ? '–' : fmt.n(v, digits) }), h('td', { text: v === null || !(ls > 0) ? '–' : fmt.n(v / ls, digits) })),
      ),
    );
    const size = val(mesh);
    meshHint.textContent = box && size > box.dx * 1.014 ? `Larger than the grid cell (${fmt.n(box.dx, 4)} µm).` : '';
    error.textContent = '';
  };
  for (const i of inputs) i.addEventListener('input', update);
  const save = async () => {
    const box = solverBox(val(lx), counts.map(val));
    if (!box) return void (error.textContent = 'Lx must be above 0, Nx and Nz whole numbers from 1, Ny a whole number from 2.');
    try {
      await C.putCase({
        domain: { min: [0, 0, 0], max: box.L },
        Lstar_um: val(lstar),
        grid: { dx_um: box.dx, N: counts.map(val) },
        mesh: { size_um: val(mesh) },
      });
      toast('Saved case.json');
      await app.reloadCase();
      app.setDomainDraft(null);
      renderDomainForm(app, root);
    } catch (e) {
      error.textContent = e.message;
    }
  };
  const row = (name, input, unit) => [h('label', { for: input.id, text: name }), unit ? h('div', { class: 'unit-input' }, input, h('span', { text: unit })) : input];
  fill(
    root,
    h('div', { class: 'panel-heading' }, h('h2', { text: 'Computational domain' })),
    h(
      'div',
      { class: 'form-body' },
      h('div', { class: 'domain-grid' }, ...row('Lx', lx, 'µm'), ...row('L*', lstar), ...counts.flatMap((input, k) => row(`N${AXES[k]}`, input))),
      h('label', { class: 'field', text: 'Computed Eulerian Mesh' }),
      table,
      h('p', { class: 'field-hint', text: 'dx = Lx / Nx, Ly = (Ny − 1) dx, Lz = Nz dx' }),
      h('label', { class: 'field', for: 'mesh-size', text: 'Lagrangian Mesh Size (µm)' }),
      mesh,
      meshHint,
      error,
      h('div', { class: 'form-actions' }, h('button', { class: 'primary-button', id: 'domain-save', onclick: save }, 'Save'), h('button', { class: 'secondary-button', onclick: () => renderDomainForm(app, root) }, 'Reset')),
    ),
  );
  update();
}
