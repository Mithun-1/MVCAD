// `node mvcad.mjs status <case>`: where a case stands and what comes next, for an agent (or person) picking it up.
import { existsSync, readFileSync, statSync } from 'node:fs';
import { isAbsolute, join, relative, resolve, sep } from 'node:path';
import { readFlags } from './flags.mjs';
import { sliceReviewState, sliceReviewText } from './sliceReview.mjs';

const STEPS = 12; // pipeline steps 01 to 12

export function caseStatus(folder) {
  const dir = resolve(folder);
  const rel = relative(process.cwd(), dir),
    path = rel && !rel.startsWith('..') && !isAbsolute(rel) ? rel.split(sep).join('/') : dir,
    q = /\s/.test(path) ? `"${path}"` : path; // works for node and python alike
  const read = (path, fallback = null) => {
    try {
      return JSON.parse(readFileSync(join(dir, path), 'utf8'));
    } catch {
      return fallback;
    }
  };
  if (!existsSync(join(dir, 'case.json'))) throw new Error(`${dir} is not a case folder (make one with: node mvcad.mjs init ${q})`);
  const c = read('case.json');
  if (!c) throw new Error('case.json is not valid JSON');
  const stages = read('stages/stages.json')?.stages ?? [],
    items = read('reference/references.json')?.items ?? [],
    flags = readFlags(dir).flags,
    build = read('model/full/build_status.json', { state: 'idle' }),
    verify = read('model/full/verify.json');
  const count = (status) => flags.filter((f) => f?.status === status).length;
  const slices = sliceReviewState(dir, stages);
  const done = (n) => stages.some((s) => s.id?.startsWith(`${String(n).padStart(2, '0')}_`) && s.status === 'done');
  const failed = stages.filter((s) => s.status === 'failed'),
    running = stages.filter((s) => s.status === 'running');
  const model = c.model && existsSync(join(dir, c.model)) ? c.model : null;
  const has = (kind) => items.some((i) => (kind === 'stack' ? i.kind === 'stack' : i.kind !== 'stack'));
  const stale = build.state === 'done' && model && (statSync(join(dir, model)).mtimeMs > Date.parse(build.started) + 1000 || JSON.stringify(build.input?.domain) !== JSON.stringify(c.domain));

  const next = [];
  if (count('open')) next.push(`${count('open')} open flag(s) from the human. Work on them first: node mvcad.mjs flags ${q}`);
  for (const s of failed) next.push(`Stage ${s.id} failed: ${String(s.notes ?? 'see work/log.txt').split('\n')[0]}`);
  const refused = (read('work/edits_report.json')?.failed ?? []).filter((e) => e.refused);
  if (refused.length)
    next.push(`${refused.length} delete edit(s) refused: two vessels lie about as near the point (work/edits_report.json). Move each point onto the vessel to go, or add "force": true, and rebuild from 03.`);
  const urgent = next.length; // with a model, the slice review comes before the build
  if (!model) {
    if (!c.frame?.image_to_model)
      next.push(`Set the image frame and the box from the stack: python tools/stack_setup.py SourceFiles/FOLDER --case ${q} --pixel UM --spacing UM (guide: "Set up the TIFF reference"). Starting from a CAD centerline? Then write model/<name>.mvcad and set "model" in case.json.`);
    else if (!c.domain) next.push('No domain yet: propose one in case.json, and ask the human to set Lx, L* and the grid in the Domain panel.');
    else if (!has('stack') || !done(1)) next.push(`Make the TIFF reference (step 01): python pipeline/run.py ${q} --step 01 --stack PATH_TO_TIFFS --mode mask|raw`);
    else {
      let k = 2;
      while (k <= STEPS && done(k)) k++;
      if (k <= STEPS) next.push(`Pipeline step ${String(k).padStart(2, '0')} is next: python pipeline/run.py ${q} --from ${String(k).padStart(2, '0')}`);
    }
  } else if (build.state === 'running') next.push('The full build is running: follow model/full/build_status.json.');
  else if (build.state === 'failed') next.push(`The full build failed: ${build.error ?? 'see model/full/build.log'}`);
  else if (stale) next.push(`The full build is older than the model: node mvcad.mjs build ${q} --background`);
  else if (build.state !== 'done') next.push(`When the human says the geometry is right: node mvcad.mjs check ${q}, then node mvcad.mjs build ${q} --background`);
  else if (verify?.build_started !== build.started) next.push(`Check the full build: node mvcad.mjs verify ${q}`);
  else if (verify.state === 'failed') next.push('The full build failed a check: see model/full/verify.json, fix the model and rebuild.');
  else next.push('The full build is checked. Report the numbers of model/full/verify.json, and what was not checked.');
  if (slices && !slices.complete && !running.length)
    next.splice(
      model ? urgent : next.length,
      0,
      `Check every vessel on its raw slices (${sliceReviewText(slices)}): python tools/slice_review.py ${q}, look at the pictures, then --decide each vessel. Do it before you show the stage to the human and before the full build.`,
    );
  if (count('addressed')) next.push(`${count('addressed')} flag(s) need the human ("Needs you"): they answer, or resolve them, in the viewer.`);
  if (c.Lstar_um == null) next.push('L* is not set: ask the human to set it in the Domain panel (needed for the non-dimensional Tecplot file).');

  return {
    case: dir,
    name: c.name,
    domain_um: c.domain ? c.domain.max.map((v, k) => v - c.domain.min[k]) : null,
    Lstar_um: c.Lstar_um ?? null,
    grid: c.grid ?? null,
    mesh_um: c.mesh?.size_um ?? null,
    reference: { tiff_slices: has('stack'), surface: has('surface') },
    stages: { done: stages.filter((s) => s.status === 'done').length, running: running.map((s) => s.id), failed: failed.map((s) => s.id), total: stages.length },
    slice_review: slices,
    flags: { ...Object.fromEntries(['open', 'addressed', 'wontfix', 'resolved'].map((s) => [s, count(s)])), needs_you: count('addressed') },
    model,
    full_build: stale ? 'out of date' : build.state,
    verify: verify && verify.build_started === build.started ? verify.state : null,
    next,
  };
}

export function printStatus(s) {
  const yes = (v) => (v ? 'yes' : 'no');
  console.log(`${s.name}  (${s.case})
  domain      ${s.domain_um ? `${s.domain_um.join(' x ')} µm` : 'not set'}, L* ${s.Lstar_um ? `${s.Lstar_um} µm` : 'not set'}, grid ${s.grid?.N?.join(' x ') ?? 'not set'}, mesh ${s.mesh_um ?? '?'} µm
  reference   TIFF slices: ${yes(s.reference.tiff_slices)}, surface: ${yes(s.reference.surface)}
  stages      ${s.stages.done} of ${s.stages.total} done${s.stages.running.length ? `, running ${s.stages.running.join(', ')}` : ''}${s.stages.failed.length ? `, FAILED ${s.stages.failed.join(', ')}` : ''}
  slice review ${sliceReviewText(s.slice_review)}
  flags       ${s.flags.open} open, ${s.flags.addressed} need the human, ${s.flags.resolved + s.flags.wontfix} resolved
  model       ${s.model ?? 'none yet'}
  full build  ${s.full_build}${s.verify ? `, checks ${s.verify}` : ''}

Next:
${s.next.map((n) => `  - ${n}`).join('\n')}`);
}
