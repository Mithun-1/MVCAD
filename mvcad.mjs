#!/usr/bin/env node
// MVCAD command line. Needs only Node 22 or newer; run `node mvcad.mjs help`.
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = dirname(fileURLToPath(import.meta.url));

const HELP = `MVCAD: vessel network geometry for CFD, built by your coding agent, reviewed by you in the browser.

usage: node mvcad.mjs <command> ...

  init <case> [--name N] [--model FILE.mvcad]
        Make a case folder (default place: cases/<name>) with case.json and empty stage, reference,
        view and review files. --model copies a project in and takes the domain from its box.
  serve <case> [--port 5180] [--no-open]
        Start the review viewer at http://127.0.0.1:5180 and open the browser.
  check <case> [--json]
        Validate the case files against docs/CASE_FORMAT.md. Exit code 1 if there are errors.
  build <case> [--background] [--size UM] [--threads N] [--out DIR]
        Full-fidelity build of the case model (case.json "model") for the case.json domain:
        <Name>_Mesh (solver mesh), MyGeom.dat (Tecplot, µm), MyGeom_nondim.dat (coordinates /
        Lstar_um, when L* is set), <Name>.surf and <Name>_openings.csv go to --out, else case.json
        output_dir, else <case>/model/full. build.log and build_status.json always go to
        <case>/model/full. --background returns at once; follow build_status.json.
  info <file.mvcad>
        Summary of a project as JSON: points, curves, box, joints, openings, diameters.
  network info|convert|build|compile|kernel ...
        The project and kernel tools (formerly scripts/network.mjs), same flags:
          network info PROJECT.mvcad
          network convert PROJECT.mvcad OUT.mvcad [--json]
          network build PROJECT.mvcad OUT [--size 0.4] [--inp] [--dat] [--surf] [--spots] [--threads N]
          network compile [--native | --all]    compile the kernel here (--all: engine/bin for every platform)
          network kernel                         print which kernel would run
  help
        This text.

Read AGENTS.md for the case format, the review loop and the lab rules.`;

function options(args, flags = []) {
  const rest = [],
    opts = {};
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a.startsWith('--')) {
      const key = a.slice(2);
      if (flags.includes(key)) opts[key] = true;
      else if (i + 1 < args.length) opts[key] = args[++i];
      else throw new Error(`${a} needs a value`);
    } else rest.push(a);
  }
  return { rest, opts };
}
const number = (value, name) => {
  if (value === undefined) return undefined;
  const n = Number(value);
  if (!(n > 0)) throw new Error(`--${name} must be a positive number`);
  return n;
};
// A bare name means cases/<name>; anything with a path separator, or that exists, is a folder.
function caseFolder(name) {
  if (!name) throw new Error('Name the case folder, e.g. node mvcad.mjs init cases/InVivo1');
  if (/[\\/]/.test(name) || existsSync(name) || name.startsWith('.')) return resolve(name);
  return join(root, 'cases', name);
}

async function main(argv) {
  const [command, ...args] = argv;
  if (!command || ['help', '--help', '-h'].includes(command)) return console.log(HELP);
  if (command === 'network') return (await import('./lib/network.mjs')).networkCommand(args);
  if (command === 'info') {
    const { openProject, projectInfo } = await import('./lib/network.mjs');
    if (!args[0]) throw new Error('usage: node mvcad.mjs info FILE.mvcad');
    return console.log(JSON.stringify(projectInfo(await openProject(args[0]))));
  }
  if (command === 'init') {
    const { rest, opts } = options(args);
    const { initCase } = await import('./lib/case.mjs');
    const result = await initCase(caseFolder(rest[0]), { name: opts.name, model: opts.model });
    console.log(`${result.created ? 'Made' : 'Updated'} case ${result.case.name} in ${result.dir}`);
    if (!result.case.domain)
      console.log('Next: set the domain and L* on the viewer input page (node mvcad.mjs serve ...).');
    return;
  }
  if (command === 'check') {
    const { rest, opts } = options(args, ['json']);
    const { checkCase } = await import('./lib/case.mjs');
    const dir = caseFolder(rest[0]);
    const report = await checkCase(dir);
    if (opts.json)
      console.log(
        JSON.stringify(
          { case: dir, errors: report.errors, warnings: report.warnings, items: report.items },
          null,
          2,
        ),
      );
    else {
      for (const i of report.items)
        console.log(`${i.level === 'error' ? 'ERROR  ' : 'warning'}  ${i.file}: ${i.message}`);
      console.log(`${report.errors} error(s), ${report.warnings} warning(s) in ${dir}`);
    }
    if (report.errors) process.exitCode = 1;
    return;
  }
  if (command === 'build') {
    const { rest, opts } = options(args, ['background', 'child']);
    const { buildCase } = await import('./lib/case.mjs');
    const status = await buildCase(caseFolder(rest[0]), {
      background: !!opts.background,
      child: !!opts.child,
      size: number(opts.size, 'size'),
      threads: number(opts.threads, 'threads'),
      out: opts.out,
    });
    if (opts.background) console.log(JSON.stringify(status));
    return;
  }
  if (command === 'serve') {
    if (!args[0]) throw new Error('usage: node mvcad.mjs serve <case> [--port 5180] [--no-open]');
    const server = join(root, 'viewer', 'server.mjs');
    if (!existsSync(server)) throw new Error('viewer/server.mjs is missing from this copy of MVCAD.');
    const child = spawn(process.execPath, [server, caseFolder(args[0]), ...args.slice(1)], {
      stdio: 'inherit',
    });
    for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));
    return new Promise((done) =>
      child.on('exit', (code) => {
        process.exitCode = code ?? 0;
        done();
      }),
    );
  }
  throw new Error(`Unknown command "${command}". Run: node mvcad.mjs help`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href)
  await main(process.argv.slice(2)).catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
