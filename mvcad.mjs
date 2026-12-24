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
  status <case> [--json]
        Where the case stands and what to do next. Start here when you pick up a case.
  flags <case> [--all] [--json] [--wait [--timeout SEC]]
        The flags the human planted in the viewer (review/flags.json): the open ones, with their
        number, the point, the segment, the note and the flags they refer to (#12). --wait returns
        when there is an open flag. The human sees that they were seen.
  flags <case> --working ID
        Say that you start on a flag, so that the human sees it. ID is its number (12) or its id.
  flags <case> --resolve ID "text"
        A simple, clear fix that is done: say what you changed, and the flag is resolved. The human
        can reopen it.
  flags <case> --reply ID "text" [--status needs_you|open|resolved]
        Answer a flag that needs the human: a question, or a change they should judge. It goes to
        their "Needs you" list unless you say otherwise.
  say <case> "text"
        Put a short text on the agent's message board in the viewer (review/board.json): what you are
        doing now, at most 200 characters. It replaces the last one; "" clears the board.
  check <case> [--json]
        Validate the case files against docs/CASE_FORMAT.md. Exit code 1 if there are errors.
  build <case> [--background] [--size UM] [--threads N] [--out DIR]
        Full-fidelity build of the case model (case.json "model") for the case.json domain:
        <Name>_Mesh (solver mesh), MyGeom.dat (Tecplot, µm), MyGeom_nondim.dat (coordinates /
        Lstar_um, when L* is set), <Name>.surf and <Name>_openings.csv go to --out, else case.json
        output_dir, else <case>/model/full. build.log and build_status.json always go to
        <case>/model/full. --background returns at once; follow build_status.json.
  verify <case> [--json]
        Check the finished full build: closed wall, triangle quality, openings, Euler number against the
        vessel graph, bends, crossings, open flags. Writes model/full/verify.json. Exit code 1 on a failure.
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

Read AGENTS.md first: the way of working, the review loop and the lab rules.`;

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
      console.log('Next: node mvcad.mjs status <case>. The human sets the box, L* and the grid in the Domain panel of the viewer.');
    return;
  }
  if (command === 'status') {
    const { rest, opts } = options(args, ['json']);
    const { caseStatus, printStatus } = await import('./lib/status.mjs');
    const status = caseStatus(caseFolder(rest[0]));
    return opts.json ? console.log(JSON.stringify(status, null, 2)) : printStatus(status);
  }
  if (command === 'flags') {
    const { rest, opts } = options(args, ['all', 'json', 'wait']);
    const { flagsCommand } = await import('./lib/flags.mjs');
    const dir = caseFolder(rest[0]);
    if (!existsSync(join(dir, 'case.json'))) throw new Error(`${dir} is not a case folder`);
    return flagsCommand(dir, { ...opts, text: rest[1], timeout: number(opts.timeout, 'timeout') });
  }
  if (command === 'say') {
    const { writeBoard } = await import('./lib/board.mjs');
    const dir = caseFolder(args[0]);
    if (!existsSync(join(dir, 'case.json'))) throw new Error(`${dir} is not a case folder`);
    if (args.length !== 2) throw new Error('usage: node mvcad.mjs say <case> "what you are doing now"');
    return writeBoard(dir, args[1]);
  }
  if (command === 'verify') {
    const { rest, opts } = options(args, ['json']);
    const { verifyCase } = await import('./lib/verify.mjs');
    const result = await verifyCase(caseFolder(rest[0]));
    if (opts.json) console.log(JSON.stringify(result, null, 2));
    else {
      for (const k of result.checks) console.log(`${k.result.toUpperCase().padEnd(5)} ${k.name}: ${k.value}  (${k.limit})`);
      for (const text of result.not_checked) console.log(`NOT CHECKED  ${text}`);
      console.log(`\n${{ passed: 'All checks passed.', look: 'No check failed. Look at the LOOK lines and explain each one.', failed: 'Some checks failed: change the model (or the mesh size), never the mesh file, and build again.' }[result.state]} Written to model/full/verify.json`);
    }
    if (result.state === 'failed') process.exitCode = 1;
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
