// The document pages: Views, Comments, Build, and the Domain form (shown in the left sidebar).
import * as C from '../lib/case.js';
import { $, h, toast, fmt, codeSplit, fill } from './dom.js';

const AXES = ['x', 'y', 'z'];
let pageView = null; // custom page open in the Views tab
let commentFilter = 'all';

export function refresh(app, page, force = false) {
  if (!force && app.state.page !== page) return;
  if (page === 'views') renderViews(app);
  if (page === 'comments') renderCommentsPage(app);
  if (page === 'build') renderBuild(app);
}

// ---------------------------------------------------------------- views
function renderViews(app) {
  const root = $('#page-views');
  const { state } = app;
  if (pageView) {
    const view = state.views.find((v) => v.id === pageView.id) ?? pageView;
    const src = C.caseUrl(view.page);
    root.className = 'doc-page full';
    const current = root.querySelector('iframe');
    if (current && current.dataset.src === src) return;
    fill(root, 
      h(
        'div',
        { class: 'page-frame-bar' },
        h('button', { class: 'secondary-button', onclick: () => ((pageView = null), renderViews(app)) }, '← All views'),
        h('strong', { text: view.title ?? view.id }),
        h('span', { class: 'muted', text: view.page }),
        h('a', { class: 'link-button', href: src, target: '_blank', rel: 'noopener' }, 'Open in a new tab'),
      ),
      h('iframe', { class: 'page-frame', src, dataset: { src }, title: view.title ?? view.id }),
    );
    return;
  }
  root.className = 'doc-page';
  const card = (view) => {
    const isPage = view.layout === 'page' || (view.page && !view.camera && !view.right && !view.left);
    const meta = view.base
      ? 'always available'
      : [view.layout ?? 'split', view.left?.source && `left ${view.left.source}`, view.right?.source && `right ${view.right.source}`, view.clip?.axis && `clip ${view.clip.axis} ${view.clip.center}±${(view.clip.thickness ?? 0) / 2}`, view.slice && `slice ${view.slice.index}`]
          .filter(Boolean)
          .join(' · ');
    return h(
      'div',
      { class: `card ${state.activeView === view.id ? 'active' : ''}`, dataset: { view: view.id } },
      h('h3', {}, h('span', { text: view.title ?? view.id }), view.base ? h('span', { class: 'chip', text: 'base' }) : h('span', { class: 'chip running', text: view.page ? 'page' : 'agent' })),
      h('div', { class: 'card-meta', text: `${view.base ? '' : `views/${view.id}${isPage ? '/index.html' : '.json'} · `}${meta}` }),
      C.renderNotes(view.notes ?? '', h('div', { class: 'card-notes' })),
      h(
        'div',
        { class: 'button-row' },
        isPage ? null : h('button', { class: 'primary-button', onclick: () => app.applyView(view) }, 'Open view'),
        view.page ? h('button', { class: isPage ? 'primary-button' : 'secondary-button', onclick: () => openPage(app, view) }, 'Open page') : null,
        view.base ? null : h('a', { class: 'link-button', href: `#/view/${encodeURIComponent(view.id)}`, title: 'Link to this view' }, 'link'),
      ),
    );
  };
  fill(root, 
    h('h1', { text: 'Views' }),
    h('p', { class: 'lead' }, 'Base views are always here. The agent adds views for this geometry: a JSON file in ', h('code', { text: 'views/<id>.json' }), ' (camera, clip, slice, highlighted segments, notes) or a whole custom page in ', h('code', { text: 'views/<id>/index.html' }), ' that can import ', h('code', { text: '/viewer/lib/*.js' }), '. They appear here as soon as they are written.'),
    h('div', { class: 'section-title', text: 'Base template' }),
    h('div', { class: 'card-grid' }, ...app.BASE_VIEWS.map(card)),
    h('div', { class: 'section-title', text: `Agent views (${state.views.length})` }),
    state.views.length
      ? h('div', { class: 'card-grid' }, ...state.views.map(card))
      : h('p', { class: 'empty-note', style: { padding: 0 } }, ...codeSplit('No agent views yet. The agent writes `views/<id>.json`, for example `{ "id": "spot_A", "title": "False junction", "layout": "split", "camera": {...}, "clip": {"axis": "y", "center": 28, "thickness": 10}, "highlight": {"segments": [17]}, "notes": "..." }`. See viewer/README.md.')),
    state.viewErrors.length ? h('div', { class: 'section-title', text: 'Problems' }) : null,
    ...state.viewErrors.map((e) => h('p', { class: 'form-error', text: `${e.file}: ${e.error}` })),
  );
}
export function openPage(app, view) {
  pageView = view;
  if (app.state.page !== 'views') app.setPage('views');
  else renderViews(app);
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
    h('p', { class: 'lead' }, 'Saved to ', h('code', { text: 'review/comments.json' }), '. The agent reads open comments on its next iteration, fixes the model, sets ', h('code', { text: '"status": "addressed"' }), ' and adds a reply. You check the fix and mark it resolved (or reply to reopen it).'),
    h(
      'div',
      { class: 'segmented', style: { marginBottom: '14px' } },
      ...filters.map((f) => h('button', { class: f === commentFilter ? 'active' : '', onclick: () => ((commentFilter = f), renderCommentsPage(app)) }, `${f} ${f === 'all' ? state.comments.length : (counts[f] ?? 0)}`)),
    ),
    list.length ? h('ul', { class: 'comment-table', style: { listStyle: 'none', padding: 0, margin: 0 } }, ...list.map((c) => app.commentItem(c, { compact: false }))) : h('p', { class: 'empty-note', style: { padding: 0 }, text: state.comments.length ? 'Nothing with this status.' : 'No comments yet. On the Review or Slice page, click a point, then press Comment here.' }),
  );
}

// ---------------------------------------------------------------- build
function renderBuild(app) {
  const root = $('#page-build');
  const b = app.state.build ?? {};
  const s = b.status ?? { state: 'idle' };
  const stateName = s.state ?? 'idle';
  const running = stateName === 'running';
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
          toast('Full build started in the background. It keeps running if you close the browser.');
        } catch (error) {
          toast(error.message, { error: true, ms: 8000 });
        }
        await app.reloadBuild();
      },
    },
    running ? 'Building…' : 'Build full model',
  );
  const outputs = Object.entries(s.outputs ?? {}).filter(([, v]) => typeof v === 'string');
  const c = app.state.case;
  const last = b.last_spawn;
  fill(root, 
    h('h1', { text: 'Full-fidelity build' }),
    h('p', { class: 'lead' }, 'The real surface mesh is built in the background from ', h('code', { text: c?.model ?? 'model/<name>.mvcad' }), ' with the domain and mesh size of this case (', h('code', { text: 'node mvcad.mjs build <case> --background' }), '). Output goes to ', h('code', { text: 'model/full/' }), '. Open ', h('code', { text: 'MyGeom.dat' }), ' in Tecplot (File › Load Data).'),
    h(
      'div',
      { class: 'build-grid' },
      h(
        'div',
        { class: 'card' },
        h('div', { class: `state-big ${stateName}`, text: stateName }),
        h(
          'dl',
          { class: 'kv' },
          ...[
            ['Step', s.step ?? '–'],
            ['Started', s.started ? `${fmt.when(s.started)} (${s.started})` : '–'],
            ['Finished', s.finished ? `${fmt.when(s.finished)} (${s.finished})` : '–'],
            ['Model', c?.model ?? '–'],
            ['Mesh size', c?.mesh?.size_um ? `${c.mesh.size_um} µm` : 'not set (Domain page)'],
            ['L*', c?.Lstar_um ? `${c.Lstar_um} µm` : 'not set: no nondimensional Tecplot file'],
            ['Domain', c?.domain ? `${fmt.xyz(c.domain.min, 1)} → ${fmt.xyz(c.domain.max, 1)} µm` : 'not set'],
          ].flatMap(([k, v]) => [h('dt', { text: k }), h('dd', { text: v })]),
        ),
        s.error ? h('p', { class: 'form-error', text: typeof s.error === 'string' ? s.error : JSON.stringify(s.error) }) : null,
        b.cli_available === false ? h('p', { class: 'form-error' }, ...codeSplit('The kit CLI `mvcad.mjs` is missing next to `viewer/`, so the build cannot start from here.')) : null,
        h('div', { class: 'button-row' }, startButton, h('button', { class: 'secondary-button', onclick: () => app.reloadBuild() }, 'Refresh')),
        last ? h('p', { class: 'muted small', text: `last start from the viewer: pid ${last.pid}, ${fmt.when(last.started)}${last.exit !== null && last.exit !== undefined ? `, launcher exited ${last.exit}` : ''}${last.error ? `, error ${last.error}` : ''}` }) : null,
        h('div', { class: 'section-title', text: 'Outputs' }),
        outputs.length
          ? h('ul', { class: 'output-list' }, ...outputs.map(([k, v]) => h('li', {}, h('span', { class: 'muted', text: `${k}: ` }), h('a', { href: C.caseUrl(v), target: '_blank', rel: 'noopener', text: v }))))
          : h('p', { class: 'muted small', text: 'No outputs yet.' }),
        s.summary ? h('div', { class: 'section-title', text: 'Summary' }) : null,
        s.summary ? h('pre', { class: 'log', style: { minHeight: 0 }, text: JSON.stringify(s.summary, null, 2) }) : null,
      ),
      h('div', {}, h('div', { class: 'section-title', style: { marginTop: 0 }, text: `Log · ${s.log ?? 'model/full/build.log'}` }), h('pre', { class: 'log', id: 'build-log', text: b.log_tail ?? last?.output ?? 'No log yet.' })),
    ),
  );
  const log = $('#build-log');
  log.scrollTop = log.scrollHeight;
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
          ? `Solver grid (guide convention NY − 1 = Ly/dx): NX ${Math.round(N[0])}, NY ${Math.round(N[1]) + 1}, NZ ${Math.round(N[2])}. Stored as \`grid.N\` = L/dx per axis.`
          : 'Pick dx (or NX) so that L/dx is a whole number on every axis (cubic cells). The guide counts NY − 1 = Ly/dx; that is a hint here, not enforced.',
      ),
    );
    meshHint.textContent = v.mesh > 0 && v.dx > 0 ? `mesh size / dx = ${fmt.n(v.mesh / v.dx, 3)}${v.mesh > v.dx * 1.014 ? ' (the guide keeps the mean triangle side under about 1.014 dx)' : ''}` : '';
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
    h('div', { class: 'panel-heading' }, h('h2', { text: 'Computational domain' }), h('span', { class: 'muted small', text: 'case.json' })),
    h(
      'div',
      { class: 'form-body' },
      h('p', { class: 'field-hint', style: { marginTop: 0 } }, 'All lengths in µm, model frame. The orange box in both panels follows what you type; Save writes case.json.'),
      h('label', { class: 'field', text: 'Domain box' }),
      h('div', { class: 'triple' }, h('span'), h('span', { class: 'head', text: 'min' }), h('span', { class: 'head', text: 'max' }), ...rows.flat()),
      h('div', { class: 'button-row', style: { marginTop: '6px' } }, h('button', { class: 'link-button', onclick: fromModel }, 'Use model bounds')),
      h('label', { class: 'field', for: 'lstar', text: 'L* reference length (µm)' }),
      lstar,
      h('p', { class: 'field-hint', text: 'Used to write the nondimensional Tecplot file (coordinates / L*).' }),
      h('label', { class: 'field', for: 'grid-dx', text: 'Solver grid: dx (µm) or NX' }),
      h('div', { class: 'triple', style: { gridTemplateColumns: '1fr 1fr' } }, dx, nx),
      table,
      hint,
      h('label', { class: 'field', for: 'mesh-size', text: 'Surface mesh size (µm)' }),
      mesh,
      meshHint,
      error,
      h('div', { class: 'form-actions' }, h('button', { class: 'primary-button', id: 'domain-save', onclick: save }, 'Save'), h('button', { class: 'secondary-button', onclick: () => renderDomainForm(app, root) }, 'Reset')),
    ),
  );
  update();
}
