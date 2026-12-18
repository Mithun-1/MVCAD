// Command line work on MVCAD projects, without the app, a window or any rendering.
//
//   node scripts/network.mjs info     PROJECT.mvcad
//   node scripts/network.mjs convert  PROJECT.mvcad OUT.mvcad        rewrite in the current file format
//                                     --json: as plain JSON, which every version of MVCAD can open
//   node scripts/network.mjs compile                                 build the native kernel (needs Zig, see README)
//   node scripts/network.mjs build    PROJECT.mvcad OUT [options]    closed, rounded surface of the whole network
//
// build options: --size 0.4   mean triangle side, in the units of the project
//                --inp        OUT.inp, Abaqus-style surface mesh with one node set per opening
//                --dat        OUT.dat, Tecplot
//                --surf       OUT.surf, binary (see `save` in engine/network.cpp)
//                --spots      list places where the surface is poor
//                --threads N  default: all
// OUT_openings.csv is always written. The last line of the output is a JSON summary.
import { readFile, writeFile, mkdtemp, rm, stat, mkdir } from 'node:fs/promises';
import { existsSync, readdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { exportProjectFile, importProjectFile } from '../src/projectFile.ts';
import { networkInput } from '../src/networkInput.ts';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const windows = process.platform === 'win32';
const kernel = join(root, '.tools', windows ? 'network.exe' : 'network');
const source = join(root, 'engine', 'network.cpp');

export async function compileKernel(force = false) {
  if (!force && existsSync(kernel) && (await stat(kernel)).mtimeMs > (await stat(source)).mtimeMs)
    return kernel;
  const tools = join(root, '.tools'),
    name = windows ? 'zig.exe' : 'zig';
  await mkdir(tools, { recursive: true });
  const local = readdirSync(tools).find((x) => x.startsWith('zig-') && existsSync(join(tools, x, name)));
  const zig = process.env.ZIG || (local ? join(tools, local, name) : 'zig');
  const result = spawnSync(zig, ['c++', source, '-O3', '-march=native', '-std=c++17', '-o', kernel], {
    stdio: ['ignore', 'inherit', 'inherit'],
    env: { ...process.env, ZIG_GLOBAL_CACHE_DIR: join(tools, 'zig-cache') },
  });
  if (result.error) throw new Error('Install Zig, or set ZIG to its path, to compile the network kernel.');
  if (result.status !== 0) throw new Error('The network kernel did not compile.');
  return kernel;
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

export async function buildNetwork(doc, out, { size = 0.4, inp, dat, surf, spots, threads, quiet } = {}) {
  if (!(size > 0)) throw new Error('The triangle size must be positive.');
  const input = networkInput(doc),
    exe = await compileKernel(),
    folder = await mkdtemp(join(tmpdir(), 'mvcad-network-'));
  try {
    const net = join(folder, 'input.net');
    await writeFile(net, Buffer.from(input.data));
    const args = [
      net,
      surf ? `${out}.surf` : '-',
      String(size),
      '--title',
      doc.name.replace(/["\r\n]+/g, ' '),
      '--openings',
      `${out}_openings.csv`,
    ];
    // Splitting a coarser mesh is much faster, but it has to resolve the smallest vessel first.
    const thinnest = thinnestSpan(doc);
    if (size * 2 < thinnest / 3) args.push('--refine');
    if (inp) args.push('--inp', `${out}.inp`);
    if (dat) args.push('--dat', `${out}.dat`);
    if (spots) args.push('--spots');
    if (threads) args.push('--threads', String(threads));
    const run = spawnSync(exe, args, { encoding: 'utf8', maxBuffer: 1e8 });
    if (!quiet) process.stdout.write(run.stdout ?? '');
    if (run.status !== 0)
      throw new Error((run.stderr || run.error?.message || 'The network kernel stopped.').trim());
    const line =
      /surface: (\d+) triangles, mean side ([\d.]+), longest ([\d.]+), angles ([\d.]+) to ([\d.]+) .*at most ([\d.]+), Euler (-?\d+)/.exec(
        run.stdout,
      );
    const pieces = /(\d+) openings, (\d+) connected pieces/.exec(run.stdout);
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
      seconds: Number(/([\d.]+)s\s+done/.exec(run.stdout)[1]),
    };
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
}

async function main([command, file, out, ...rest]) {
  if (command === 'compile') return console.log(await compileKernel(true));
  if (!['info', 'convert', 'build'].includes(command) || !file || (command !== 'info' && !out))
    throw new Error(
      'usage: node scripts/network.mjs info|convert|build|compile PROJECT.mvcad [OUT] [options]',
    );
  const doc = await openProject(file);
  if (command === 'info') {
    const spans = doc.curves.flatMap((c) => c.nodes.slice(1)),
      diameters = spans.flatMap((n) => (n.diameter === undefined ? [] : [n.diameter]));
    let network;
    try {
      const { box, joints, openings } = networkInput(doc);
      network = { box, joints, openings: openings.length };
    } catch (error) {
      network = { problem: error.message };
    }
    return console.log(
      JSON.stringify({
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
      }),
    );
  }
  if (command === 'convert') {
    if (!rest.includes('--json')) return saveProject(doc, out);
    if (doc.references?.length) throw new Error('Projects with references cannot be written as JSON.');
    return writeFile(out, JSON.stringify(doc));
  }
  const value = (name) => (rest.includes(name) ? Number(rest[rest.indexOf(name) + 1]) : undefined);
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
if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href)
  await main(process.argv.slice(2)).catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
