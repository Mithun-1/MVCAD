// Whole vessel networks from the command line: open and save projects, and run the native surface kernel
// (engine/network.cpp) on a project. Used by `node mvcad.mjs network ...` and `node mvcad.mjs build`.
import { readFile, writeFile, mkdtemp, rm, mkdir } from 'node:fs/promises';
import { chmodSync, existsSync, mkdirSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { spawn, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { exportProjectFile, importProjectFile } from './projectFile.mjs';
import { networkInput } from './networkInput.mjs';

export const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const windows = process.platform === 'win32';
const source = join(root, 'engine', 'network.cpp');
const tools = join(root, '.tools');
const localKernel = join(tools, windows ? 'network.exe' : 'network');

// Prebuilt kernels: engine/bin/network-<platform>-<arch>, built by `node mvcad.mjs network compile --all`.
export const TARGETS = {
  'win-x64': { zig: 'x86_64-windows-gnu', cpu: 'x86_64_v2', file: 'network-win-x64.exe' },
  'linux-x64': { zig: 'x86_64-linux-musl', cpu: 'x86_64_v2', file: 'network-linux-x64' },
  'macos-arm64': { zig: 'aarch64-macos', cpu: 'baseline', file: 'network-macos-arm64' },
  'macos-x64': { zig: 'x86_64-macos', cpu: 'x86_64_v2', file: 'network-macos-x64' },
};
// No fused multiply-add, so every platform and CPU does the same arithmetic.
const FLAGS = ['-O3', '-std=c++17', '-ffp-contract=off', '-s'];
export const hostTarget = () =>
  `${{ win32: 'win', linux: 'linux', darwin: 'macos' }[process.platform] ?? process.platform}-${process.arch}`;
// Hash with LF line endings so a Windows checkout (CRLF) still matches engine/bin/manifest.json.
const sourceHash = () => createHash('sha256').update(readFileSync(source, 'utf8').replace(/\r\n/g, '\n')).digest('hex');
const manifestPath = join(root, 'engine', 'bin', 'manifest.json');

// Zig: $ZIG, a copy unpacked in .tools/zig-*, zig on the PATH, or the Python package (pip install ziglang).
function findZig() {
  const name = windows ? 'zig.exe' : 'zig';
  const local = existsSync(tools)
    ? readdirSync(tools).find((x) => x.startsWith('zig-') && existsSync(join(tools, x, name)))
    : undefined;
  const candidates = [
    ...(process.env.ZIG ? [[process.env.ZIG]] : []),
    ...(local ? [[join(tools, local, name)]] : []),
    ['zig'],
    [windows ? 'python' : 'python3', '-m', 'ziglang'],
    ['python', '-m', 'ziglang'],
  ];
  for (const command of candidates) {
    const run = spawnSync(command[0], [...command.slice(1), 'version'], { encoding: 'utf8' });
    if (run.status === 0) return command;
  }
  return null;
}

export function compileKernel({ target, out = localKernel, native = false } = {}) {
  const zig = findZig();
  if (!zig)
    throw new Error(
      'No network kernel fits this computer, and Zig is not installed to compile one. ' +
        'Install it with `pip install ziglang==0.14.*` (or set ZIG to zig.exe), then run the command again.',
    );
  const spec = target ? TARGETS[target] : null;
  if (target && !spec)
    throw new Error(`Unknown target ${target}. Targets: ${Object.keys(TARGETS).join(', ')}`);
  const args = [
    ...zig.slice(1),
    'c++',
    source,
    ...FLAGS,
    // Without a target, for this computer: the same CPU baseline as the prebuilt kernels, unless --native.
    ...(spec
      ? ['-target', spec.zig, `-mcpu=${spec.cpu}`]
      : [`-mcpu=${native ? 'native' : (TARGETS[hostTarget()]?.cpu ?? 'baseline')}`]),
    '-o',
    out,
  ];
  mkdirSync(dirname(out), { recursive: true });
  const result = spawnSync(zig[0], args, {
    stdio: ['ignore', 'inherit', 'inherit'],
    env: {
      ...process.env,
      ZIG_GLOBAL_CACHE_DIR: join(tools, 'zig-cache'),
      ZIG_LOCAL_CACHE_DIR: join(tools, 'zig-cache'),
    },
  });
  if (result.error || result.status !== 0) throw new Error('The network kernel did not compile.');
  return out;
}

// A kernel runs if it prints its usage line when called without arguments.
function runs(exe) {
  if (!windows) {
    try {
      chmodSync(exe, 0o755);
    } catch {}
    // Files unzipped from a download are quarantined on macOS; the kernel is a plain command line tool.
    if (process.platform === 'darwin') spawnSync('xattr', ['-d', 'com.apple.quarantine', exe]);
  }
  const run = spawnSync(exe, [], { encoding: 'utf8' });
  return !run.error && /usage: network/.test(run.stderr ?? '');
}

let chosen;
// Which kernel to run: $MVCAD_KERNEL; a kernel compiled here with `network compile` that is newer than
// engine/network.cpp; the prebuilt one for this platform if it was built from this network.cpp; else compile
// one into .tools (needs Zig). A prebuilt kernel from an older network.cpp is used, with a warning, only when
// Zig is missing.
export function kernel({ quiet = false } = {}) {
  if (chosen) return chosen;
  const say = (text) => quiet || process.stderr.write(text + '\n');
  if (process.env.MVCAD_KERNEL) return (chosen = process.env.MVCAD_KERNEL);
  if (
    existsSync(localKernel) &&
    statSync(localKernel).mtimeMs > statSync(source).mtimeMs &&
    runs(localKernel)
  )
    return (chosen = localKernel);
  // Windows on Arm runs the x64 kernel under emulation.
  const spec = TARGETS[hostTarget()] ?? (hostTarget() === 'win-arm64' ? TARGETS['win-x64'] : undefined);
  const prebuilt = spec && join(root, 'engine', 'bin', spec.file);
  let stale = false;
  if (prebuilt && existsSync(prebuilt)) {
    let manifest = {};
    try {
      manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
    } catch {}
    stale = manifest.source_sha256 !== sourceHash();
    if (!stale && runs(prebuilt)) return (chosen = prebuilt);
  }
  try {
    say(
      stale
        ? 'engine/network.cpp changed since the prebuilt kernel; compiling it.'
        : 'Compiling the network kernel.',
    );
    compileKernel();
    return (chosen = localKernel);
  } catch (error) {
    if (stale && runs(prebuilt)) {
      say(
        `Warning: ${error.message} Using the prebuilt kernel, which was built from an older engine/network.cpp.`,
      );
      return (chosen = prebuilt);
    }
    throw error;
  }
}

// Build all prebuilt kernels into engine/bin and record which source they come from.
export function compileAll() {
  const bin = join(root, 'engine', 'bin');
  const files = {};
  for (const [name, spec] of Object.entries(TARGETS)) {
    const out = compileKernel({ target: name, out: join(bin, spec.file) });
    const data = readFileSync(out);
    files[spec.file] = {
      target: spec.zig,
      cpu: spec.cpu,
      bytes: data.length,
      sha256: createHash('sha256').update(data).digest('hex'),
    };
  }
  const zig = findZig();
  const version = spawnSync(zig[0], [...zig.slice(1), 'version'], { encoding: 'utf8' }).stdout.trim();
  const manifest = {
    source: 'engine/network.cpp',
    source_sha256: sourceHash(),
    zig: version,
    flags: FLAGS,
    files,
  };
  return writeFile(manifestPath, JSON.stringify(manifest, null, 2) + '\n').then(() => manifest);
}

export async function openProject(path) {
  return importProjectFile(new Blob([await readFile(path)]));
}
export async function saveProject(doc, path) {
  await writeFile(path, Buffer.from(await (await exportProjectFile(doc)).arrayBuffer()));
}
// The smallest span diameter. A loop, not Math.min(...spans): a 1 mm³ capillary
// network has more spans than the call stack allows as arguments.
export function thinnestSpan(doc) {
  let thinnest = Infinity;
  for (const c of doc.curves)
    for (let i = 1; i < c.nodes.length; i++) thinnest = Math.min(thinnest, c.nodes[i].diameter ?? Infinity);
  return thinnest;
}

// Runs the kernel. `out` names the outputs: OUT.surf, OUT.inp, OUT.dat, OUT_openings.csv. `paths` can name
// any of them { surf, inp, dat, openings } instead. `log` gets the kernel's progress lines as they come.
export async function buildNetwork(
  doc,
  out,
  { size = 0.4, inp, dat, surf, spots, threads, quiet, paths = {}, log } = {},
) {
  if (!(size > 0)) throw new Error('The triangle size must be positive.');
  const input = networkInput(doc),
    exe = kernel({ quiet }),
    folder = await mkdtemp(join(tmpdir(), 'mvcad-network-'));
  const file = (key, suffix) => paths[key] ?? `${out}${suffix}`;
  try {
    const net = join(folder, 'input.net');
    await writeFile(net, Buffer.from(input.data));
    const args = [
      net,
      surf ? file('surf', '.surf') : '-',
      String(size),
      '--title',
      doc.name.replace(/["\r\n]+/g, ' '),
      '--openings',
      file('openings', '_openings.csv'),
    ];
    // Splitting a coarser mesh is much faster, but it has to resolve the smallest vessel first.
    const thinnest = thinnestSpan(doc);
    if (size * 2 < thinnest / 3) args.push('--refine');
    if (inp) args.push('--inp', file('inp', '.inp'));
    if (dat) args.push('--dat', file('dat', '.dat'));
    if (spots) args.push('--spots');
    if (threads) args.push('--threads', String(threads));
    const stdout = await runKernel(exe, args, (text) => {
      if (!quiet) process.stdout.write(text);
      log?.(text);
    });
    const line =
      /surface: (\d+) triangles, mean side ([\d.]+), longest ([\d.]+), angles ([\d.]+) to ([\d.]+) .*at most ([\d.]+), Euler (-?\d+)/.exec(
        stdout,
      );
    const pieces = /(\d+) openings, (\d+) connected pieces/.exec(stdout);
    if (!line || !pieces) throw new Error('The network kernel did not report a surface.');
    return {
      vessels: input.vessels.length,
      joints: input.joints,
      openings: Number(pieces[1]),
      pieces: Number(pieces[2]),
      triangles: Number(line[1]),
      meanSide: Number(line[2]),
      longestSide: Number(line[3]),
      angles: [Number(line[4]), Number(line[5])],
      offWall: Number(line[6]),
      euler: Number(line[7]),
      seconds: Number(/([\d.]+)s\s+done/.exec(stdout)[1]),
    };
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
}

function runKernel(exe, args, onOutput) {
  return new Promise((resolvePromise, reject) => {
    const child = spawn(exe, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    let stdout = '',
      stderr = '';
    child.stdout.setEncoding('utf8').on('data', (text) => {
      stdout += text;
      onOutput(text);
    });
    child.stderr.setEncoding('utf8').on('data', (text) => (stderr += text));
    child.on('error', reject);
    child.on('close', (code) =>
      code === 0
        ? resolvePromise(stdout)
        : reject(new Error((stderr || 'The network kernel stopped.').trim())),
    );
  });
}

export function projectInfo(doc) {
  const spans = doc.curves.flatMap((c) => c.nodes.slice(1)),
    diameters = spans.flatMap((n) => (n.diameter === undefined ? [] : [n.diameter]));
  let network;
  try {
    const { box, joints, openings } = networkInput(doc);
    network = { box, joints, openings: openings.length };
  } catch (error) {
    network = { problem: error.message };
  }
  return {
    name: doc.name,
    points: doc.pointSets.reduce((sum, set) => sum + set.points.length, 0),
    curves: doc.curves.length,
    ...network,
    diameters: diameters.length
      ? [diameters.reduce((a, b) => Math.min(a, b)), diameters.reduce((a, b) => Math.max(a, b))]
      : [],
    vessels: Object.fromEntries(
      Object.entries(Object.groupBy(spans, (n) => n.vessel ?? '-')).map(([k, v]) => [k, v.length]),
    ),
    references: doc.references?.length ?? 0,
  };
}

// `node mvcad.mjs network ...`: the commands and flags of the former scripts/network.mjs.
export async function networkCommand([command, file, out, ...rest]) {
  if (command === 'compile') {
    if ([file, out, ...rest].includes('--all'))
      return console.log(JSON.stringify(await compileAll(), null, 2));
    return console.log(compileKernel({ native: [file, out, ...rest].includes('--native') }));
  }
  if (command === 'kernel') return console.log(kernel());
  if (!['info', 'convert', 'build'].includes(command) || !file || (command !== 'info' && !out))
    throw new Error(
      'usage: node mvcad.mjs network info|convert|build PROJECT.mvcad [OUT] [options]\n' +
        '       node mvcad.mjs network compile [--native|--all] | kernel',
    );
  const doc = await openProject(file);
  if (command === 'info') return console.log(JSON.stringify(projectInfo(doc)));
  if (command === 'convert') {
    if (!rest.includes('--json')) return saveProject(doc, out);
    if (doc.references?.length) throw new Error('Projects with references cannot be written as JSON.');
    return writeFile(out, JSON.stringify(doc));
  }
  const value = (name) => (rest.includes(name) ? Number(rest[rest.indexOf(name) + 1]) : undefined);
  await mkdir(dirname(resolve(out)), { recursive: true });
  console.log(
    JSON.stringify(
      await buildNetwork(doc, out, {
        size: value('--size'),
        threads: value('--threads'),
        inp: rest.includes('--inp'),
        dat: rest.includes('--dat'),
        surf: rest.includes('--surf'),
        spots: rest.includes('--spots'),
      }),
    ),
  );
}
