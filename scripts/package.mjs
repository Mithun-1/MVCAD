// Write a clean zip of the kit: node scripts/package.mjs [OUT.zip] [--folder MVCAD]
// Leaves out version control, dependencies, cases and SourceFiles (people's data), compiled kernels and caches.
// No dependencies: a small zip writer on node:zlib.
import { readdirSync, readFileSync, statSync, writeFileSync, mkdirSync } from 'node:fs';
import { deflateRawSync } from 'node:zlib';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const SKIP_DIRS = new Set([
  '.git',
  'node_modules',
  'cases',
  '.tools',
  '.zig-cache',
  'zig-cache',
  'zig-out',
  '__pycache__',
  '.pytest_cache',
  '.venv',
  'venv',
  'dist',
  'release',
  'test-results',
  '.idea',
  '.vscode',
]);
const SKIP_FILES = [
  /\.zip$/i,
  /\.pyc$/i,
  /^\.DS_Store$/,
  /^\.env(\..*)?$/,
  /\.tmp$/i,
  /\.log$/i,
  /\.(pem|p12|pfx)$/i,
  /^\.claude$/,
  /^settings\.local\.json$/,
];
const EXECUTABLE = [/^engine\/bin\/network-(linux|macos)-/, /^mvcad\.mjs$/];

export function kitFiles(base = root) {
  const files = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) =>
      a.name < b.name ? -1 : 1,
    )) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (!SKIP_DIRS.has(entry.name) && entry.name !== '.claude') walk(path);
      } else if (entry.isFile() && !SKIP_FILES.some((re) => re.test(entry.name)))
        files.push(relative(base, path).split(sep).join('/'));
    }
  };
  walk(base);
  return files.filter((f) => !f.startsWith('SourceFiles/') || f === 'SourceFiles/README.md');
}

const table = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
function crc32(data) {
  let c = 0xffffffff;
  for (let i = 0; i < data.length; i++) c = table[(c ^ data[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function dosTime(date) {
  const time = (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1);
  const day =
    ((Math.max(1980, date.getFullYear()) - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate();
  return [time, day];
}

export function writeZip(out, { folder = 'MVCAD', base = root } = {}) {
  const locals = [],
    centrals = [];
  let offset = 0;
  const files = kitFiles(base);
  for (const file of files) {
    const data = readFileSync(join(base, file));
    const packed = deflateRawSync(data, { level: 9 });
    const stored = packed.length >= data.length;
    const body = stored ? data : packed;
    const name = Buffer.from(`${folder}/${file}`, 'utf8');
    const [time, day] = dosTime(statSync(join(base, file)).mtime);
    const crc = crc32(data);
    const mode = EXECUTABLE.some((re) => re.test(file)) ? 0o100755 : 0o100644;
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0x0800, 6); // UTF-8 names
    local.writeUInt16LE(stored ? 0 : 8, 8);
    local.writeUInt16LE(time, 10);
    local.writeUInt16LE(day, 12);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(body.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(name.length, 26);
    locals.push(local, name, body);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE((3 << 8) | 20, 4); // made by Unix, so the permission bits below count
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0x0800, 8);
    central.writeUInt16LE(stored ? 0 : 8, 10);
    central.writeUInt16LE(time, 12);
    central.writeUInt16LE(day, 14);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(body.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(name.length, 28);
    central.writeUInt32LE((mode << 16) >>> 0, 38);
    central.writeUInt32LE(offset, 42);
    centrals.push(central, name);
    offset += local.length + name.length + body.length;
  }
  const size = centrals.reduce((sum, b) => sum + b.length, 0);
  if (offset + size > 0xffffffff || files.length > 0xffff)
    throw new Error('The kit is too large for a plain zip.');
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(files.length, 8);
  end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(size, 12);
  end.writeUInt32LE(offset, 16);
  mkdirSync(dirname(resolve(out)), { recursive: true });
  writeFileSync(out, Buffer.concat([...locals, ...centrals, end]));
  return { out: resolve(out), files: files.length, bytes: offset + size + 22 };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const at = args.indexOf('--folder');
  const folder = at >= 0 ? args.splice(at, 2)[1] : 'MVCAD';
  const out = args[0] ?? join(root, 'dist', 'MVCAD-agent-kit.zip');
  const result = writeZip(out, { folder });
  console.log(`${result.out}: ${result.files} files, ${(result.bytes / 1e6).toFixed(1)} MB`);
}
