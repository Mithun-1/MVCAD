// Headless browser check of the viewer (node --test tests/viewer/browser.test.mjs).
//
// Needs playwright-core (any recent version) and Chrome or Chromium. It is skipped when either is missing.
//   CHROME_PATH            browser executable (default: google-chrome / chromium in the usual places)
//   PLAYWRIGHT_CORE        path of a playwright-core folder, if it is not resolvable from here
//   MVCAD_DEMO_PROJECT     an .mvcad project for the demo case (e.g. InVivo1.mvcad); without it a small
//                          synthetic network is used and the stack / reference checks are skipped
//   MVCAD_SCREENS          folder for the screenshots (default: <tmp>/mvcad-viewer-screens)
//   MVCAD_PERF=1           also run the 15k-segment / 1M-point performance check
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { mkdtemp, mkdir, readFile, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { startServer } from '../../viewer/server.mjs';
import { makeDivingCase } from './make_diving_case.mjs';
import { makeLargeCase } from './make_large_case.mjs';

const SCREENS = process.env.MVCAD_SCREENS || join(tmpdir(), 'mvcad-viewer-screens');
const chromePath = [process.env.CHROME_PATH, '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'].find((p) => p && existsSync(p));
async function loadPlaywright() {
  const tries = [process.env.PLAYWRIGHT_CORE && pathToFileURL(join(process.env.PLAYWRIGHT_CORE, 'index.mjs')).href, 'playwright-core'].filter(Boolean);
  for (const t of tries) {
    try {
      return await import(t);
    } catch {}
  }
  return null;
}
const pw = await loadPlaywright();
const skip = !pw ? 'playwright-core not found' : !chromePath ? 'no Chrome/Chromium found' : false;

async function launch() {
  return pw.chromium.launch({ executablePath: chromePath, args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
}
function watchErrors(page) {
  const errors = [];
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(`console: ${m.text()}`);
  });
  page.on('pageerror', (e) => errors.push(`pageerror: ${e.message}`));
  page.on('requestfailed', (r) => errors.push(`requestfailed: ${r.url()}`));
  return errors;
}
const shot = async (page, name) => {
  await page.waitForTimeout(350);
  await page.screenshot({ path: join(SCREENS, name) });
};
const ready = (page) => page.waitForFunction(() => window.__mvcadReady, null, { timeout: 120000 });
const state = (page, expr) => page.evaluate(`(() => { const s = window.__mvcad.state; return ${expr}; })()`);

// Plot panel zone layers: 'lines', 'body' or 'both' (both = see-through body over the lines)
async function setLayers(page, mode) {
  await page.setChecked('#layer-lines', mode !== 'body');
  await page.setChecked('#layer-body', mode !== 'lines');
}

test('viewer end to end', { skip, timeout: 600000 }, async () => {
  await mkdir(SCREENS, { recursive: true });
  const root = await mkdtemp(join(tmpdir(), 'mvcad viewer e2e '));
  const caseDir = join(root, 'demo case');
  const project = process.env.MVCAD_DEMO_PROJECT;
  const demo = project && existsSync(project);
  if (demo) {
    const { makeDemoCase } = await import('./make_demo_case.mjs');
    await makeDemoCase(project, caseDir);
  } else await makeLargeCase(caseDir, { segments: 400, points: 30000 });
  const server = await startServer({ caseDir, port: 0, open: false, quiet: true, cli: join(root, 'no-cli.mjs') });
  const browser = await launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
    const errors = watchErrors(page);
    await page.goto(server.url);
    await ready(page);
    await shot(page, '01_review_default.png');

    // a centerline stage: select it in the timeline
    const stageId = demo ? '02_crossfix' : 'large';
    await page.click(`.stage-row[data-id="${stageId}"]`);
    await page.waitForFunction((id) => window.__mvcad.state.perf.stage?.id === id, stageId);
    await shot(page, '02_review_centerlines.png');

    // dark by default; the theme button recolours the 3D views too
    const look = () =>
      page.evaluate(() => {
        const { left, right } = window.__mvcad;
        for (const vp of [left, right]) vp.renderNow();
        const fog = (vp) => ({ color: vp.scene.fog.color.getHexString(), on: vp.scene.fog.far < 1e8 });
        return { dark: document.body.classList.contains('theme-dark'), left: fog(left), right: fog(right), scale: document.querySelector('#right-scale').textContent };
      });
    const dark = await look();
    assert.ok(dark.dark && dark.left.on && dark.right.on, 'far vessels fade in both views');
    assert.match(dark.scale, /^[125]0* (µm|mm)$/);
    await page.click('.theme-toggle');
    const light = await look();
    assert.ok(!light.dark && light.left.color !== dark.left.color && light.right.color !== dark.right.color, 'the 3D views follow the theme');
    await shot(page, '02b_light.png');
    await page.click('.theme-toggle');

    // with Flags open, a click on the model plants a flag, opens its note and reads the point; try until a segment is hit
    await page.click('#ribbon [data-panel="flags"]');
    const box = await page.locator('#right-host canvas').boundingBox();
    let probe = null;
    for (const [fx, fy] of [
      [0.5, 0.5],
      [0.45, 0.4],
      [0.55, 0.6],
      [0.4, 0.55],
      [0.6, 0.45],
      [0.5, 0.3],
    ]) {
      await page.mouse.click(box.x + box.width * fx, box.y + box.height * fy);
      await page.waitForTimeout(150);
      probe = await state(page, 's.probe');
      if (probe?.segment !== undefined) break;
    }
    assert.ok(probe?.segment !== undefined, 'a click on the model gives a segment');
    assert.equal(probe.panel, 'model');
    assert.equal(probe.position.length, 3);
    assert.match(await page.textContent('#probe-body'), /Segment.*Diameter/);
    assert.ok(await page.isVisible('#flag-note'));
    await page.fill('#comment-text', 'e2e: is this junction real?');
    await page.click('#comment-save');
    await page.waitForFunction(() => window.__mvcad.state.comments.some((c) => c.text === 'e2e: is this junction real?'));
    const saved = JSON.parse(await readFile(join(caseDir, 'review', 'flags.json'), 'utf8')).flags.find((c) => c.text === 'e2e: is this junction real?');
    assert.equal(saved.segment, probe.segment);
    assert.equal(saved.stage, stageId);
    assert.equal(saved.status, 'open');
    assert.ok(saved.camera?.position);
    assert.equal(await page.isVisible('#flag-note'), false);
    await shot(page, '03_probe_comment.png');

    // Flags panel open: the cursor is a flag
    assert.equal(await state(page, 's.panel'), 'flags');
    assert.match(await page.locator('#right-host canvas').evaluate((c) => getComputedStyle(c).cursor), /url\(.*crosshair/);
    const [px, py] = await page.evaluate((p) => window.__mvcad.right.project(p), probe.position);
    await page.mouse.click(box.x + px, box.y + py + 2);
    await page.waitForFunction(() => window.__mvcad.state.draft);
    assert.deepEqual(await page.evaluate(() => [window.__mvcad.left, window.__mvcad.right].map((vp) => vp.pins.userData.items.some((i) => i.draft))), [true, true]);
    assert.ok(await page.evaluate(() => document.activeElement.id === 'comment-text'));
    await page.keyboard.press('Escape');
    assert.equal(await state(page, 's.draft'), null);
    assert.ok(await page.isVisible('#right-sidebar'), 'Esc on a flag that is not saved only lets go of the flag');
    await page.mouse.click(box.x + px, box.y + py + 2);
    await shot(page, '03b_flag_note.png');
    await page.keyboard.press('Enter'); // the note is optional
    await page.waitForFunction(() => window.__mvcad.state.comments.some((c) => c.text === '' && c.position));
    assert.ok(await state(page, 's.probe?.segment !== undefined'), 'a saved flag keeps showing its point');
    await page.click('#ribbon [data-panel="stages"]');
    assert.doesNotMatch(await page.locator('#right-host canvas').evaluate((c) => getComputedStyle(c).cursor), /url/);
    // in another section a click on the model neither plants nor reads, and the section stays
    await page.setChecked('#show-flags', false); // so the click meets the vessel and not the flag planted there
    await page.mouse.click(box.x + px, box.y + py + 2);
    assert.deepEqual(await page.evaluate(() => [window.__mvcad.state.draft, window.__mvcad.state.panel, document.querySelector('#main').classList.contains('right-closed')]), [null, 'stages', false]);
    await page.setChecked('#show-flags', true);

    // Plot panel: layers and colour
    await setLayers(page, 'body');
    await page.selectOption('#color-select', 'diameter');
    assert.equal(await state(page, 's.display.color'), 'diameter');
    await shot(page, '04_body_by_diameter.png');
    await setLayers(page, 'both');
    await page.selectOption('#color-select', 'label');

    // View Controls: Flags hides the flags; In-Vivo picks the TIFF slice, the mesh or both
    const pins = () => page.evaluate(() => window.__mvcad.right.pins.userData.items.length);
    const planted = await pins();
    assert.ok(planted >= 2);
    await page.setChecked('#show-flags', false);
    assert.equal(await pins(), 0);
    await page.setChecked('#show-flags', true);
    assert.equal(await pins(), planted);
    if (demo) {
      const refs = () => page.evaluate(() => window.__mvcad.left.shown.map((v) => v.kind).join());
      assert.equal(await refs(), 'mesh,stack');
      await page.setChecked('#ref-mesh', false);
      await page.waitForFunction(() => window.__mvcad.left.shown.map((v) => v.kind).join() === 'stack');
      const last = Number(await page.getAttribute('#ref-slice', 'max'));
      await page.fill('#ref-slice', String(last));
      assert.equal(await page.evaluate(() => window.__mvcad.state.sliceIndex), last);
      await page.fill('#ref-slice', '0');
      await page.setChecked('#ref-binary', true);
      assert.equal(await page.evaluate(() => window.__mvcad.state.sliceBinary), true);
      await page.setChecked('#ref-binary', false);
      await shot(page, '04b_tiff_slice.png');
      await page.setChecked('#ref-mesh', true);
      await page.setChecked('#ref-stack', false);
      await page.waitForFunction(() => window.__mvcad.left.shown.map((v) => v.kind).join() === 'mesh');
      await page.setChecked('#ref-stack', true);
      await page.waitForFunction(() => window.__mvcad.left.shown.length === 2);
    } else assert.ok(await page.isDisabled('#ref-stack'));

    // view drop-down: one panel or side by side
    await page.selectOption('#view-select', 'model');
    assert.equal(await page.getAttribute('#workspace', 'data-layout'), 'model');
    assert.equal(await page.isVisible('#left-panel'), false);
    await page.waitForTimeout(100);
    const wide = (await page.locator('#right-host canvas').boundingBox()).width;
    assert.ok(wide > 1000, `the model fills the workspace (${wide} px)`);
    await page.selectOption('#view-select', 'reference');
    assert.equal(await page.isVisible('#right-panel'), false);
    await page.selectOption('#view-select', 'split');
    assert.equal(await page.isVisible('#left-panel'), true);
    assert.equal(await page.isVisible('#right-panel'), true);

    // section slab on both panels
    await page.check('#section-on');
    await page.click('#section-axis button[data-value="y"]');
    await page.click('#view-buttons button[data-view="front"]');
    await shot(page, '05_section_y.png');
    // step buttons beside every slider: › one step, » ten, clamped at the ends
    const steps = (id, n) => page.click(`.range-steps:has(#${id}) .step-button[data-steps="${n}"]`);
    assert.equal(await page.locator('.range-steps .step-button').count(), 4 * (await page.locator('input[type="range"]').count()));
    await page.locator('#section-thickness').fill('10');
    await steps('section-thickness', 1);
    assert.equal(await page.inputValue('#section-thickness'), '11');
    await steps('section-thickness', 10);
    assert.equal(await state(page, 's.section.thickness'), 21, 'a step button moves the slab like the slider');
    await steps('section-thickness', -10);
    await steps('section-thickness', -10);
    await steps('section-thickness', -10);
    assert.equal(await page.inputValue('#section-thickness'), '1', 'never below the slider minimum');
    const c0 = Number(await page.inputValue('#section-center'));
    await steps('section-center', -1);
    assert.equal(Number(await page.inputValue('#section-center')), Math.max(Number(await page.getAttribute('#section-center', 'min')), c0 - 1), 'the section moves 1 µm a step');
    await page.locator('#section-thickness').fill('10');

    // slice page: slider + arrow keys
    // no Slice tab: agent views (layout "slice") and #/slice open the overlay
    assert.equal(await page.locator('[data-page="slice"], [data-panel="slice"]').count(), 0);
    await page.evaluate(() => window.__mvcad.setPage('slice'));
    await page.waitForTimeout(500);
    const before = await state(page, 's.sliceIndex');
    await page.locator('#slice-host canvas').click({ position: { x: 5, y: 5 } });
    for (let i = 0; i < 4; i++) await page.keyboard.press('ArrowRight');
    const afterKeys = await state(page, 's.sliceIndex');
    assert.equal(afterKeys, before + 4, 'arrow keys move the slice');
    // the section slider moves the slice when the slab runs along the stack axis
    const mid = await page.evaluate(() => { const f = window.__mvcad.state.stack; return f ? f.sliceCoord(Math.floor(f.count / 2)) : null; });
    if (mid !== null) {
      await page.locator('#section-center').fill(String(mid));
      assert.equal(await state(page, 's.sliceIndex'), await page.evaluate((m) => window.__mvcad.state.stack.sliceAt(m), mid), 'the section slider moves the slice');
      assert.match(await page.textContent('#section-center-value'), /^\d+\.\d µm$/);
    }
    // flag on the slice
    await page.click('#ribbon [data-panel="flags"]');
    const sb = await page.locator('#slice-host canvas').boundingBox();
    await page.mouse.click(sb.x + sb.width / 2, sb.y + sb.height / 2);
    await page.waitForFunction(() => window.__mvcad.state.probe?.panel === 'slice');
    await shot(page, '06_slice.png');
    await page.keyboard.press('Escape');

    // the slice overlay closes back to the 3D review
    await page.click('#slice-close');
    await page.waitForFunction(() => window.__mvcad.state.page === 'review');

    // agent views open by link, also while the viewer is open
    const openView = (id) => page.evaluate((v) => (location.hash = `#/view/${v}`), id);
    if (demo) {
      await openView('spot_A');
      await page.waitForFunction(() => window.__mvcad.state.activeView === 'spot_A' && window.__mvcad.state.perf.stage?.id === '01_skeleton');
      assert.ok(await state(page, 's.highlight.segments.size === 1'));
      await shot(page, '08_view_spot_A.png');
      await openView('spot_A_slice');
      await page.waitForFunction(() => window.__mvcad.state.page === 'slice');
      await shot(page, '09_view_slice_overlay.png');
      // flags can be planted on the slice too
      assert.equal(await state(page, 's.panel'), 'flags');
      await page.locator('#slice-host canvas').click({ position: { x: 200, y: 500 } });
      assert.equal(await state(page, 's.draft?.panel'), 'slice');
      assert.ok(await page.isVisible('#left-panel #flag-note'));
      await page.keyboard.press('Escape');
      await page.click('#ribbon [data-panel="stages"]');
      // the link of a page-only view leads to its page
      const tab = await browser.newPage();
      await tab.goto(`${server.url}#/view/diameters`);
      await tab.locator('table tr').nth(1).waitFor();
      await shot(tab, '10_custom_page.png');
      await tab.close();
      await page.click('#slice-close');
      // the same link opens it again
      await openView('spot_A');
      await page.waitForFunction(() => window.__mvcad.state.activeView === 'spot_A');
      await page.click('#view-notes-close');
    }

    // the case name in the header is edited in place and saved to case.json
    await page.fill('#case-title', 'Renamed case');
    await page.press('#case-title', 'Enter');
    await page.waitForFunction(() => window.__mvcad.state.case?.name === 'Renamed case');
    assert.equal(JSON.parse(await readFile(join(caseDir, 'case.json'), 'utf8')).name, 'Renamed case');

    // the mouse shows as a ring at the same place in the other view, while the cameras are linked
    const rings = () => page.evaluate(() => ['left', 'right'].map((side) => {
      const host = document.querySelector(`#${side}-host`).getBoundingClientRect();
      const ring = document.querySelector(`#${side}-host .mirror-cursor`).getBoundingClientRect();
      return ring.width ? [ring.x + ring.width / 2 - host.x - host.width / 2, ring.y + ring.height / 2 - host.y] : null;
    }));
    const host = await page.locator('#right-host').boundingBox();
    await page.mouse.move(host.x + host.width / 2 + 40, host.y + 150);
    let [inLeft, inRight] = await rings();
    assert.equal(inRight, null, 'no ring beside the real cursor');
    assert.ok(Math.abs(inLeft[0] - 40) < 1.5 && Math.abs(inLeft[1] - 150) < 1.5, `the ring is where the mouse is: ${inLeft}`);
    await page.uncheck('#link-cameras');
    await page.mouse.move(host.x + host.width / 2 + 50, host.y + 160);
    assert.deepEqual(await rings(), [null, null], 'no ring when the cameras are not linked');
    await page.check('#link-cameras');

    // a typed point, like Tecplot's Probe At
    await page.click('#ribbon [data-panel="build"]'); // pressing the open panel's button would close it
    await page.click('#ribbon [data-panel="flags"]');
    const target = await page.evaluate(() => { const b = window.__mvcad.state.case.domain; return b.max.map((v, k) => Math.round((v + b.min[k]) / 2)); });
    for (const [k, a] of ['x', 'y', 'z'].entries()) await page.fill(`#probe-at-${a}`, String(target[k]));
    await page.click('#probe-at-go');
    await page.waitForFunction((t) => window.__mvcad.state.probe?.position.join() === t.join(), target);
    assert.ok((await state(page, 's.probe')).segment !== undefined, 'a typed point names the nearest segment');
    await shot(page, '10b_typed_point.png');
    await page.keyboard.press('Escape');
    await page.click('#ribbon [data-panel="stages"]');

    // comments panel: resolve one
    await page.click('#ribbon [data-panel="flags"]');
    await page.click('#comment-filter button[data-value="all"]');
    await page.locator('#comment-list .comment-item').first().click();
    await shot(page, '11_comments.png');
    await page.locator('#comment-list .comment-item .primary-button', { hasText: 'Mark resolved' }).first().click();
    await page.waitForFunction(() => window.__mvcad.state.comments.some((c) => c.status === 'resolved'));

    // domain: L* and grid
    await page.click('#ribbon [data-panel="domain"]');
    await page.waitForFunction(() => window.__mvcad.state.page === 'domain');
    await page.fill('#lstar', '5.2');
    // Ly and Lz follow from Lx and the counts: dx = Lx / Nx, Ly = (Ny - 1) dx, Lz = Nz dx
    const side = JSON.parse(await readFile(join(caseDir, 'case.json'), 'utf8')).domain.max;
    const counts = [side[0] / 0.4, side[1] / 0.4 + 1, side[2] / 0.4].map(Math.round);
    await page.fill('#domain-lx', String(side[0]));
    for (const [k, a] of ['x', 'y', 'z'].entries()) await page.fill(`#grid-n${a}`, String(counts[k]));
    await page.click('#domain-save');
    await page.waitForFunction(() => window.__mvcad.state.case?.Lstar_um === 5.2);
    const c = JSON.parse(await readFile(join(caseDir, 'case.json'), 'utf8'));
    assert.equal(c.Lstar_um, 5.2);
    assert.ok(Math.abs(c.grid.dx_um - 0.4) < 1e-9);
    assert.deepEqual(c.grid.N, counts);
    c.domain.max.forEach((v, k) => assert.ok(Math.abs(v - side[k]) < 1e-6));
    await shot(page, '12_domain.png');

    // live reload: the agent writes a new stage and answers the comment
    await page.click('#ribbon [data-panel="stages"]');
    await page.waitForFunction(() => window.__mvcad.state.page === 'review');
    const stages = JSON.parse(await readFile(join(caseDir, 'stages', 'stages.json'), 'utf8'));
    const src = stages.stages.find((s) => s.id === stageId);
    const data = JSON.parse(await readFile(join(caseDir, 'stages', src.file), 'utf8'));
    data.segments[0].flag = 'live: new flag';
    await writeFile(join(caseDir, 'stages', '05_live.json'), JSON.stringify(data));
    stages.stages.push({ id: '05_live', title: 'Live update', kind: 'centerlines', file: '05_live.json', status: 'done', notes: 'written while the viewer was open' });
    await writeFile(join(caseDir, 'stages', 'stages.json'), JSON.stringify(stages));
    await page.waitForFunction(() => window.__mvcad.state.stages.some((s) => s.id === '05_live'), null, { timeout: 15000 });
    const comments = JSON.parse(await readFile(join(caseDir, 'review', 'flags.json'), 'utf8'));
    const mine = comments.flags.find((x) => x.text === 'e2e: is this junction real?');
    // the agent has seen it and works on it: the track under the flag follows, and a half-typed reply stays
    const track = () => page.evaluate((id) => [...document.querySelectorAll(`#comment-list [data-id="${id}"] .flag-track .done`)].map((e) => e.textContent).join(), mine.id);
    const write = () => writeFile(join(caseDir, 'review', 'flags.json'), JSON.stringify(comments));
    await page.click('#ribbon [data-panel="flags"]');
    await page.click(`#comment-list [data-id="${mine.id}"] .comment-text`);
    await page.fill(`#comment-list [data-id="${mine.id}"] textarea`, 'half a rep');
    assert.equal(await track(), '');
    mine.seen = mine.working = new Date().toISOString();
    await write();
    await page.waitForFunction((id) => window.__mvcad.state.comments.find((c) => c.id === id).working, mine.id, { timeout: 15000 });
    assert.equal(await track(), 'Seen,Working');
    assert.match(await page.textContent(`#comment-list [data-id="${mine.id}"] .flag-status`), /working on it/);
    await page.keyboard.type('ly');
    assert.equal(await page.inputValue(`#comment-list [data-id="${mine.id}"] textarea`), 'half a reply');
    await shot(page, '12b_flag_working.png');
    delete mine.working;
    mine.status = 'addressed';
    mine.replies.push({ author: 'agent', created: new Date().toISOString(), text: 'e2e: split it in 05_live' });
    await write();
    await page.waitForFunction(() => window.__mvcad.state.comments.some((c) => c.replies?.some((r) => r.text === 'e2e: split it in 05_live')), null, { timeout: 15000 });
    assert.equal(await track(), 'Seen,Working,Needs you');
    // the filters: Needs you lists it; the check mark resolves it without opening it, and Resolved lists it then
    const listed = () => page.evaluate(() => [...document.querySelectorAll('#comment-list .comment-item')].map((e) => e.dataset.id));
    await page.click('#comment-filter button[data-value="needs"]');
    assert.deepEqual(await listed(), [mine.id]);
    assert.match(await page.textContent('#comment-filter button[data-value="needs"]'), /Needs you\s*1/);
    await page.click(`#comment-list [data-id="${mine.id}"] .flag-check`);
    await page.waitForFunction((id) => window.__mvcad.state.comments.find((c) => c.id === id).status === 'resolved', mine.id);
    assert.deepEqual(await listed(), []);
    await page.click('#comment-filter button[data-value="resolved"]');
    assert.ok((await listed()).includes(mine.id));
    assert.equal(JSON.parse(await readFile(join(caseDir, 'review', 'flags.json'), 'utf8')).flags.find((f) => f.id === mine.id).resolved_by, 'human');
    // numbers: #N in a note links to that flag
    const withRef = JSON.parse(await readFile(join(caseDir, 'review', 'flags.json'), 'utf8'));
    const minesNumber = withRef.flags.find((f) => f.id === mine.id).n;
    assert.ok(Number.isInteger(minesNumber));
    withRef.flags.push({ id: 'f_e2e_ref', n: 900, created: new Date().toISOString(), author: 'human', status: 'open', text: `same as #${minesNumber}`, replies: [] });
    await writeFile(join(caseDir, 'review', 'flags.json'), JSON.stringify(withRef));
    // All: resolved flags fold into a closed section at the bottom of the list
    await page.click('#comment-filter button[data-value="all"]');
    await page.evaluate(() => (window.__mvcad.state.selectedComment = null));
    await page.click('#comment-filter button[data-value="all"]');
    // it opened earlier, when a selected flag was resolved; it stays open until closed, also across redraws
    if (await page.evaluate(() => document.querySelector('#comment-list .resolved-group').open)) await page.click('#comment-list .resolved-group > summary');
    await page.click('#comment-filter button[data-value="all"]');
    assert.equal(await page.locator(`#comment-list .resolved-group [data-id="${mine.id}"]`).count(), 1);
    assert.equal(await page.locator(`#comment-list > [data-id="${mine.id}"]`).count(), 0);
    assert.equal(await page.evaluate(() => document.querySelector('#comment-list .resolved-group').open), false);
    assert.ok(await page.evaluate(() => document.querySelector('#comment-list > :last-child').classList.contains('resolved-item')));
    await page.waitForSelector('#comment-list [data-id="f_e2e_ref"] .flag-ref', { timeout: 15000 });
    assert.equal(await page.textContent('#comment-list [data-id="f_e2e_ref"] .flag-number'), '#900');
    await page.click('#comment-list [data-id="f_e2e_ref"] .flag-ref');
    await page.waitForFunction((id) => window.__mvcad.state.selectedComment === id, mine.id);
    // a link to a resolved flag opens the section
    assert.equal(await page.evaluate(() => document.querySelector('#comment-list .resolved-group').open), true);
    // the X/Y/Z row stays below the filters, however long the list (the heading must not shrink)
    const [headBottom, atTop] = await page.evaluate(() => [document.querySelector('#panel-flags .panel-heading').getBoundingClientRect().bottom, document.querySelector('#probe-at').getBoundingClientRect().top]);
    assert.ok(headBottom <= atTop + 0.5, `filters ${headBottom} run under the X/Y/Z row ${atTop}`);
    await page.click('#ribbon [data-panel="stages"]');
    await page.click('.stage-row[data-id="05_live"]');
    await page.waitForFunction(() => window.__mvcad.state.perf.stage?.id === '05_live');
    await page.click('#ribbon [data-panel="flags"]');
    await page.click('#comment-filter button[data-value="all"]');
    await shot(page, '13_live_reload.png');

    // the agent's message board follows its file
    assert.equal(await page.textContent('#board-text'), 'No message yet.');
    await writeFile(join(caseDir, 'review', 'board.json'), JSON.stringify({ text: 'Rebuilding from step 03. About 8 minutes.', updated: new Date().toISOString() }));
    await page.waitForFunction(() => document.querySelector('#board-text').textContent.startsWith('Rebuilding'), null, { timeout: 15000 });
    assert.equal(await page.textContent('#board-when'), 'just now');

    // Edits: a click picks a vessel; a new diameter and a removal show at once and reach the agent
    await page.click('#ribbon [data-panel="stages"]');
    await page.click(`.stage-row[data-id="${stageId}"]`);
    await page.waitForFunction((id) => window.__mvcad.state.perf.stage?.id === id, stageId);
    await page.click('#ribbon [data-panel="edits"]');
    await page.evaluate(() => window.__mvcad.right.fit?.());
    const pick = async () => {
      for (const [fx, fy] of [[0.5, 0.5], [0.45, 0.4], [0.55, 0.6], [0.4, 0.55], [0.6, 0.45], [0.5, 0.3]]) {
        await page.mouse.click(box.x + box.width * fx, box.y + box.height * fy);
        await page.waitForTimeout(150);
        if ((await state(page, 's.vessel')) !== null) return state(page, 's.vessel');
      }
    };
    const shown = (id) => page.evaluate((k) => window.__mvcad.right.shown.find((v) => v.kind === 'centerlines').data.cl.byId.get(k)?.d ?? null, id);
    const inFile = async () => JSON.parse(await readFile(join(caseDir, 'review', 'flags.json'), 'utf8')).flags.filter((f) => f.edit);
    const count = (await state(page, 's.comments')).length;
    const vessel = await pick();
    assert.ok(vessel !== undefined, 'a click picks a vessel');
    assert.equal(await page.isVisible('#flag-note'), false);
    const old = await shown(vessel);
    await page.fill('#edit-diameter', '7.7');
    await page.press('#edit-diameter', 'Enter');
    await page.waitForFunction((k) => window.__mvcad.right.shown.find((v) => v.kind === 'centerlines')?.data.cl.byId.get(k)?.d === 7.7, vessel);
    assert.equal((await inFile())[0].edit.d, 7.7);
    assert.equal(JSON.parse(await readFile(join(caseDir, 'edits', 'diameters.json'), 'utf8')).segments[0].d, 7.7);
    await shot(page, '13b_edits.png');
    await page.click('#edit-remove');
    await page.waitForFunction((k) => !window.__mvcad.right.shown.find((v) => v.kind === 'centerlines')?.data.cl.byId.has(k), vessel);
    assert.match(await page.textContent('#edit-list .selected'), new RegExp(`Removed segment ${vessel}`));
    assert.equal(await page.textContent('#edits-count'), '2');
    assert.equal(await page.isVisible('#edit-body'), false);
    await shot(page, '13c_removed.png');
    // Undo brings the vessel back, then its first diameter
    await page.click('#edit-list .selected button:text("Undo")');
    await page.waitForFunction((k) => window.__mvcad.right.shown.find((v) => v.kind === 'centerlines')?.data.cl.byId.has(k), vessel);
    await page.click('#edit-list .comment-text');
    await page.click('#edit-list .selected button:text("Undo")');
    await page.waitForFunction((n) => window.__mvcad.state.comments.length === n, count);
    assert.equal(await shown(vessel), old);
    assert.ok(!existsSync(join(caseDir, 'edits', 'diameters.json')));

    // build page (the CLI is a missing stand-in here, so the button reports that)
    await page.click('#ribbon [data-panel="build"]');
    // pick the save folder with the folder browser
    await page.click('#page-build .out-row button');
    await page.locator('.folder-picker .folder-path').waitFor();
    const first = await page.textContent('.folder-picker .folder-path span');
    await page.click('.folder-picker .folder-path button'); // up one folder
    await page.waitForFunction((was) => document.querySelector('.folder-picker .folder-path span')?.textContent !== was, first);
    const picked = await page.textContent('.folder-picker .folder-path span');
    await shot(page, '14_build_picker.png');
    await page.click('.folder-picker .primary-button');
    await page.waitForFunction(() => !document.querySelector('.folder-picker'));
    const outDir = JSON.parse(await readFile(join(caseDir, 'case.json'), 'utf8')).output_dir;
    assert.equal(resolve(caseDir, outDir), picked);
    await page.fill('#page-build .out-dir', 'export');
    await page.press('#page-build .out-dir', 'Enter');
    await page.waitForFunction(() => window.__mvcad.state.case?.output_dir === 'export');
    await shot(page, '14_build.png');

    // pressing the open section again hides the right panel; Ctrl+Shift+B brings it back
    const closed = (cls) => page.evaluate((c) => document.querySelector('#main').classList.contains(c), cls);
    await page.click('#ribbon [data-panel="build"]');
    assert.ok(await closed('right-closed'));
    await page.keyboard.press('Control+Shift+b');
    assert.ok(!(await closed('right-closed')));
    // and so does a click in empty space, but not a drag, nor a click while something typed is not saved
    const empty = async () => {
      const b = await page.locator('#right-host canvas').boundingBox();
      return [b.x + 6, b.y + b.height / 2];
    };
    let [ex, ey] = await empty();
    await page.mouse.move(ex, ey);
    await page.mouse.down();
    await page.mouse.move(ex + 30, ey + 10, { steps: 3 });
    await page.mouse.up();
    assert.ok(!(await closed('right-closed')), 'a drag keeps the panel');
    await page.click('#view-buttons button >> nth=0');
    await page.mouse.click(ex, ey);
    assert.ok(await closed('right-closed'), 'a click in empty space closes the panel');
    assert.equal(await state(page, 's.draft'), null);
    await page.click('#ribbon [data-panel="domain"]');
    const lx = await page.inputValue('#domain-lx');
    await page.fill('#domain-lx', String(Number(lx) + 1));
    [ex, ey] = await empty();
    await page.mouse.click(ex, ey);
    assert.ok(!(await closed('right-closed')), 'typed domain values are kept');
    assert.equal(await page.inputValue('#domain-lx'), String(Number(lx) + 1));
    await page.click('#domain-form-section .secondary-button');
    await page.mouse.click(ex, ey);
    assert.ok(await closed('right-closed'));
    assert.equal(await state(page, 's.page'), 'review');
    // Esc leaves a text box first, then closes the panel
    await page.click('#ribbon [data-panel="domain"]');
    await page.click('#domain-lx');
    await page.keyboard.press('Escape');
    assert.ok(!(await closed('right-closed')));
    await page.keyboard.press('Escape');
    assert.ok(await closed('right-closed'), 'Esc closes the panel');
    await page.keyboard.press('Control+Shift+b');
    assert.ok(!(await closed('right-closed')));
    // Ctrl+B hides and shows the Plot panel
    await page.keyboard.press('Control+b');
    assert.ok(await closed('sidebar-closed'));
    await page.keyboard.press('Control+b');
    assert.ok(!(await closed('sidebar-closed')));

    assert.deepEqual(errors, [], 'no console errors');
  } finally {
    await browser.close();
    await server.close();
    await rm(root, { recursive: true, force: true });
  }
});

// The model view as it is drawn now. vessels: for each name tag its text and the colour (A, V, N or -) at 12 points down
// that vessel; name tags and their points on the screen; how much else is drawn (inked: share of the pixels that are not
// background) and how strong (strongest: 0-255 from the background).
const lookAt = (page) =>
  page.evaluate(() => {
    const { right } = window.__mvcad,
      { front } = right.shown[0];
    const read = () => {
      right.renderNow();
      const gl = right.renderer.getContext(),
        [w, h] = [gl.drawingBufferWidth, gl.drawingBufferHeight],
        px = new Uint8Array(4 * w * h);
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
      return { px, at: (x, y) => px.subarray(4 * ((h - 1 - Math.round(y)) * w + Math.round(x))) };
    };
    const { at } = read();
    const kind = (x, y) => {
      let best = [0, 0, 0];
      for (const dx of [-1, 0, 1]) for (const dy of [-1, 0, 1]) {
        const c = [...at(x + dx, y + dy).subarray(0, 3)];
        if (Math.max(...c) - Math.min(...c) > Math.max(...best) - Math.min(...best)) best = c;
      }
      const [r, g, b] = best;
      return r > 1.6 * g && r > 1.6 * b ? 'A' : b > 1.4 * r && b > 1.2 * g ? 'V' : r > 1.5 * b && g > 1.4 * b ? 'N' : '-';
    };
    const vessels = (front?.tags ?? []).map(({ text, points }) => {
      const n = points.length / 3;
      return [text, Array.from({ length: 12 }, (_, k) => 3 * Math.floor(((k + 0.5) / 12) * n)).map((i) => kind(...right.project(points.slice(i, i + 3)))).join('')];
    });
    const host = right.host.getBoundingClientRect();
    const tags = [...right.host.querySelectorAll('.name-tags span')].filter((e) => e.getClientRects().length).map((e) => {
      const r = e.getBoundingClientRect();
      return { text: e.textContent, x: r.x + r.width / 2 - host.x, y: r.y + r.height / 2 - host.y };
    });
    // the rest alone
    const hidden = [right.overlay, ...(front ? [front.lines.object, front.body.object] : [])].map((o) => [o, o.visible]);
    for (const [o] of hidden) o.visible = false;
    const { px } = read();
    for (const [o, visible] of hidden) o.visible = visible;
    right.renderNow();
    let strongest = 0,
      inked = 0;
    for (let i = 0; i < px.length; i += 4) {
      const d = Math.max(...[0, 1, 2].map((k) => Math.abs(px[i + k] - px[k]))); // the first pixel is a corner of the view
      strongest = Math.max(strongest, d);
      if (d > 8) inked++;
    }
    return { vessels: Object.fromEntries(vessels), tags, strongest, inked: inked / (px.length / 4), faded: right.veil?.visible ? 1 - right.veil.material.blendAlpha : null };
  });
// The picture and what it took to draw it, to compare two of them
const drawn = (page) =>
  page.evaluate(async () => {
    const { right } = window.__mvcad;
    right.renderNow();
    const gl = right.renderer.getContext(),
      px = new Uint8Array(4 * gl.drawingBufferWidth * gl.drawingBufferHeight);
    gl.readPixels(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight, gl.RGBA, gl.UNSIGNED_BYTE, px);
    const { calls, triangles } = right.renderer.info.render;
    const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', px))].map((b) => b.toString(16)).join('');
    return { hash, calls, triangles, tags: right.host.querySelectorAll('.name-tags span').length };
  });

test('diving vessels: in colour and named, in front of the faded network', { skip, timeout: 300000 }, async () => {
  await mkdir(SCREENS, { recursive: true });
  const root = await mkdtemp(join(tmpdir(), 'mvcad viewer diving '));
  const browser = await launch();
  try {
    // a small network is drawn as smooth tubes, a big one as cylinders and, while the camera moves, as coarse lines
    for (const [size, options] of Object.entries({ small: {}, big: { capillaries: 2600, step: 0.5 } })) {
      const caseDir = join(root, size);
      const { diving } = await makeDivingCase(caseDir, options);
      const file = join(caseDir, 'edits', 'diving.json');
      const write = (json) => writeFile(file, JSON.stringify(json));
      const server = await startServer({ caseDir, port: 0, open: false, quiet: true });
      const page = await browser.newPage({ viewport: { width: 1000, height: 700 } });
      try {
        const errors = watchErrors(page);
        const legend = () => page.textContent('#right-legend');
        await page.goto(server.url);
        await ready(page);
        await page.selectOption('#view-select', 'model');
        await page.click('#view-buttons button[data-view="front"]');
        await page.click('#view-buttons button[data-view="fit"]');
        await page.waitForTimeout(300);
        assert.deepEqual(await page.evaluate(() => { const v = window.__mvcad.right.shown[0]; return [v.heavy, v.body.stats.sides < 14, v.lines.stats.coarse !== null]; }), size === 'big' ? [true, true, true] : [false, false, false]);
        const label = await drawn(page);
        assert.equal(label.tags, 0);

        // without the file: a note, and the picture stays as it was
        await page.selectOption('#color-select', 'diving');
        assert.equal(await page.textContent('#toast'), 'No diving vessels are labelled in this case yet.');
        assert.ok(await page.isVisible('#toast'));
        assert.match(await legend(), /^No diving vessels are labelled in this case yet\..*unlabelled$/);
        assert.deepEqual(await drawn(page), label);

        // the view follows the file
        await mkdir(join(caseDir, 'edits'));
        await write(diving);
        await page.waitForFunction(() => window.__mvcad.right.shown[0].front, null, { timeout: 15000 });
        assert.equal(await legend(), 'arteriole (1)venule (1)not decided (1)other vessels faded');
        const check = async (what, { vessels = { A1: 'A', V1: 'V', N1: 'N' } } = {}) => {
          const now = await lookAt(page);
          assert.deepEqual(now.vessels, Object.fromEntries(Object.entries(vessels).map(([name, c]) => [name, c.repeat(12)])), `${size}, ${what}: the vessels stand in front in their colours`);
          assert.ok(now.faded > 0.1 && now.faded < 0.4, `${size}, ${what}: the rest is faded`);
          assert.ok(now.strongest > 20 && now.strongest <= 255 * now.faded + 2, `${size}, ${what}: many faded vessels do not add up (${now.strongest})`);
          assert.ok(now.inked > 0.02, `${size}, ${what}: the faded network is there (${now.inked})`);
          return now;
        };
        // the tag of a vessel is beside the point of its middle line at this depth
        const tagAt = async (now, name, z) => {
          const tag = now.tags.find((t) => t.text === name);
          const [x, y] = await page.evaluate(([n, height]) => {
            const { right } = window.__mvcad,
              { points } = right.shown[0].front.tags.find((t) => t.text === n);
            const i = points.findIndex((v, k) => k % 3 === 2 && v <= height);
            return right.project(points.slice(i - 2, i + 1));
          }, [name, z]);
          assert.ok(tag && Math.hypot(tag.x - x, tag.y - y) < 45, `${size}: ${name} is named at z = ${z} (${JSON.stringify(tag)}, ${[x, y]})`);
        };
        let now = await check('dark');
        assert.deepEqual(now.tags.map((t) => t.text), ['A1', 'V1', 'N1']);
        for (const name of ['A1', 'V1', 'N1']) await tagAt(now, name, 290);
        await shot(page, `20_diving_${size}.png`);
        await setLayers(page, 'lines');
        await check('lines');
        await setLayers(page, 'body');
        await check('body');
        await setLayers(page, 'both');
        await page.click('.theme-toggle');
        await check('light');
        await shot(page, `20_diving_${size}_light.png`);
        await page.click('.theme-toggle');

        // while the camera moves
        const box = await page.locator('#right-host canvas').boundingBox();
        await page.mouse.move(box.x + 20, box.y + 300);
        await page.mouse.down();
        await page.mouse.move(box.x + 50, box.y + 310, { steps: 3 });
        await page.waitForFunction(() => window.__mvcad.right.moving);
        assert.equal(await page.evaluate(() => window.__mvcad.right.shown[0].body.object.visible), size === 'small', 'a big network is simplified meanwhile');
        await check('moving');
        await page.mouse.up();
        await page.waitForFunction(() => !window.__mvcad.right.moving && window.__mvcad.right.shown[0].body.object.visible);

        // a section view cuts them too; the name goes to the first part that is left
        await page.click('#view-buttons button[data-view="front"]');
        await page.check('#section-on');
        await page.click('#section-axis button[data-value="z"]');
        await page.fill('#section-thickness', '40');
        await page.fill('#section-center', '150');
        now = await lookAt(page);
        assert.deepEqual(Object.values(now.vessels).map((v) => v.replace(/^-+|-+$/g, '')).map((v) => v.length > 0 && v.length < 4), [true, true, true]);
        for (const name of ['A1', 'V1', 'N1']) await tagAt(now, name, 169);
        await shot(page, `20_diving_${size}_section.png`);
        await page.uncheck('#section-on');

        // a click on one names it, with the evidence
        await page.click('#ribbon [data-panel="flags"]');
        await page.waitForTimeout(300);
        const on = await page.locator('#right-host canvas').boundingBox();
        const [x, y] = await page.evaluate(() => { const { points } = window.__mvcad.right.shown[0].front.tags[0]; return window.__mvcad.right.project(points.slice(300, 303)); });
        await page.mouse.click(on.x + x, on.y + y);
        assert.match(await page.textContent('#probe-body'), /Diving vesselA1 · arterioleWhymade to be an arteriole/);
        await shot(page, `20_diving_${size}_point.png`);
        await page.keyboard.press('Escape');
        await page.click('#ribbon [data-panel="stages"]');

        // the other colours are drawn as if nothing had been
        await page.selectOption('#color-select', 'label');
        await page.waitForTimeout(300);
        assert.deepEqual(await drawn(page), label);

        // changes in the file, one that is not in this network, one with a wrong path, and a file that is wrong
        await page.selectOption('#color-select', 'diving');
        const away = { name: 'V9', type: 'V', path: [[10, 10, 290], [10, 10, 270]] },
          wrong = { name: 'A8', type: 'A', path: [[80, 150]] };
        await write({ ...diving, vessels: [...diving.vessels.filter((v) => v.name !== 'A1'), away, wrong] });
        await page.waitForFunction(() => document.querySelector('#right-legend').textContent.includes('V9'), null, { timeout: 15000 });
        assert.equal(await legend(), 'arteriole (0)venule (1)not decided (1)other vessels fadednot found here: V9, A8');
        await check('changed', { vessels: { V1: 'V', N1: 'N' } });
        await write({ vessels: [away] });
        await page.waitForFunction(() => !window.__mvcad.right.shown[0].front, null, { timeout: 15000 });
        assert.match(await legend(), /^None of the labelled diving vessels \(1\) is in this stage\./);
        await write({ frame: 'stack', vessels: [] });
        await page.waitForFunction(() => document.querySelector('#right-legend').textContent.includes('"frame": "model"'), null, { timeout: 15000 });
        assert.deepEqual(await drawn(page), label);
        assert.deepEqual(errors, [], 'no console errors');
      } finally {
        await page.close();
        await server.close();
      }
    }
  } finally {
    await browser.close();
    await rm(root, { recursive: true, force: true });
  }
});

test('viewer performance at 15k segments / 1M points', { skip: skip || (process.env.MVCAD_PERF !== '1' && 'set MVCAD_PERF=1'), timeout: 600000 }, async () => {
  await mkdir(SCREENS, { recursive: true });
  const root = await mkdtemp(join(tmpdir(), 'mvcad viewer perf '));
  const caseDir = join(root, 'large');
  const made = await makeLargeCase(caseDir);
  const server = await startServer({ caseDir, port: 0, open: false, quiet: true });
  const browser = await launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
    const errors = watchErrors(page);
    const t0 = Date.now();
    await page.goto(server.url);
    await page.waitForFunction(() => window.__mvcadReady && window.__mvcad.state.perf.stage, null, { timeout: 120000 });
    const readyMs = Date.now() - t0;
    const stage = await state(page, 's.perf.stage');
    await shot(page, 'perf_15k_review.png');
    const frames = {};
    frames.moving_coarse = await page.evaluate(() => window.__mvcad.benchmark({ frames: 20, moving: true }));
    for (const mode of ['lines', 'body', 'both']) {
      await setLayers(page, mode);
      frames[mode] = await page.evaluate(() => window.__mvcad.benchmark({ frames: 12 }));
    }
    await page.click('#ribbon [data-panel="flags"]');
    const box = await page.locator('#right-host canvas').boundingBox();
    const pick = {};
    for (const mode of ['body', 'lines']) {
      await setLayers(page, mode);
      await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
      await page.waitForTimeout(300);
      pick[mode] = await state(page, '({ ms: s.perf.pickMs, segment: s.probe?.segment })');
    }
    const info = await page.evaluate(() => ({ renderer: (() => { const gl = window.__mvcad.right.renderer.getContext(); const ext = gl.getExtension('WEBGL_debug_renderer_info'); return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown'; })() }));
    const report = { case: made, readyMs, stage, frames, pick, gpu: info.renderer };
    console.log(JSON.stringify(report, null, 2));
    await writeFile(join(SCREENS, 'perf_15k.json'), JSON.stringify(report, null, 2));
    assert.ok(readyMs < 60000, 'loads within a minute even on a software renderer');
    assert.ok(pick.body.segment !== undefined || pick.lines.segment !== undefined, 'probing works at this size');
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
    await server.close();
    await rm(root, { recursive: true, force: true });
  }
});
