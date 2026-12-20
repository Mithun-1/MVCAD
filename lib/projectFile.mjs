// Read and write .mvcad project files (Node). Translated from the app's src/projectFile.ts and
// src/projectAssets.ts; the file formats are unchanged:
//   plain JSON              small projects without references
//   "MVCAD2\r\n" + JSON     projects with reference assets (STL triangles, images) after the metadata
//   "MVCAD3\r\n" compact    5,000 points or more, see compactProject.mjs and tools/mvcad_file.py
import { validateDocument } from './model.mjs';
import { COMPACT_MAGIC, packCompact, unpackCompact } from './compactProject.mjs';
export const assetSize = (asset) => (asset.data instanceof Blob ? asset.data.size : asset.data.byteLength);
export const assetType = (asset) => (asset.data instanceof Blob ? asset.data.type : (asset.mimeType ?? ''));
const geometryCache = new WeakMap();
const imageCache = new Map();
// Reference payloads become assets stored after the metadata; unchanged payloads keep their asset.
export async function packProject(doc) {
  const assets = [];
  const references = [];
  const currentImages = new Set(doc.references?.flatMap((a) => (a.kind === 'image' ? [a.dataUrl] : [])));
  for (const key of imageCache.keys()) if (!currentImages.has(key)) imageCache.delete(key);
  for (const reference of doc.references ?? []) {
    if (reference.kind === 'stl') {
      const { positions, ...metadata } = reference;
      let asset = geometryCache.get(positions);
      if (!asset) {
        const values = Array.isArray(positions) ? new Float64Array(positions) : positions;
        asset = {
          id: crypto.randomUUID(),
          encoding: values instanceof Float32Array ? 'f32' : 'f64',
          data:
            values.byteOffset === 0 && values.byteLength === values.buffer.byteLength
              ? values.buffer
              : values.buffer.slice(values.byteOffset, values.byteOffset + values.byteLength),
        };
        geometryCache.set(positions, asset);
      }
      assets.push(asset);
      references.push({ ...metadata, assetId: asset.id });
    } else {
      const { dataUrl, ...metadata } = reference;
      let asset = imageCache.get(dataUrl);
      if (!asset) {
        const image = await (await fetch(dataUrl)).blob();
        asset = {
          id: crypto.randomUUID(),
          encoding: 'image',
          data: await image.arrayBuffer(),
          mimeType: image.type,
        };
        imageCache.set(dataUrl, asset);
      }
      assets.push(asset);
      references.push({ ...metadata, assetId: asset.id });
    }
  }
  return {
    project: { ...doc, ...(doc.references ? { references } : {}) },
    assets: [...new Map(assets.map((asset) => [asset.id, asset])).values()],
  };
}
export async function unpackProject(project, assets) {
  const references = [];
  for (const reference of project.references ?? []) {
    const asset = assets.get(reference.assetId);
    if (!asset || !(asset.data instanceof Blob || asset.data instanceof ArrayBuffer))
      throw new Error('A saved reference asset is missing.');
    const { assetId: _, ...metadata } = reference;
    if (reference.kind === 'stl' && (asset.encoding === 'f32' || asset.encoding === 'f64')) {
      // Bound allocations before reading an untrusted project asset.
      if (assetSize(asset) > 1.6 * 1024 ** 3 || assetSize(asset) % (asset.encoding === 'f32' ? 4 : 8))
        throw new Error('Invalid reference geometry size.');
      const buffer = asset.data instanceof Blob ? await asset.data.arrayBuffer() : asset.data;
      const positions = asset.encoding === 'f32' ? new Float32Array(buffer) : new Float64Array(buffer);
      geometryCache.set(positions, asset.data === buffer ? asset : { ...asset, data: buffer });
      references.push({ ...metadata, kind: 'stl', positions });
    } else if (reference.kind === 'image' && asset.encoding === 'image') {
      if (assetSize(asset) > 1024 ** 3) throw new Error('Invalid reference image size.');
      const buffer = asset.data instanceof Blob ? await asset.data.arrayBuffer() : asset.data;
      // What FileReader.readAsDataURL gives in the browser.
      const dataUrl = `data:${assetType(asset) || 'application/octet-stream'};base64,${Buffer.from(buffer).toString('base64')}`;
      references.push({ ...metadata, kind: 'image', dataUrl });
      imageCache.set(dataUrl, { ...asset, data: buffer, mimeType: assetType(asset) });
    } else throw new Error('Invalid reference asset type.');
  }
  return validateDocument({ ...project, ...(project.references ? { references } : {}) });
}
const MAGIC = 'MVCAD2\r\n';
const MAX_METADATA = 50_000_000;
// Small projects stay readable JSON; larger ones are stored as compressed columns.
const COMPACT_POINTS = 5000;
const describe = (asset) => ({
  id: asset.id,
  encoding: asset.encoding,
  size: assetSize(asset),
  type: assetType(asset),
});
export async function exportProjectFile(doc) {
  if (doc.pointSets.reduce((sum, set) => sum + set.points.length, 0) >= COMPACT_POINTS) {
    const { project, assets } = await packProject(doc);
    const parts = await packCompact(project, assets.map(describe), MAX_METADATA);
    return new Blob([...parts, ...assets.map((asset) => asset.data)], { type: 'application/octet-stream' });
  }
  if (!doc.references?.length) return new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' });
  const { project, assets } = await packProject(doc);
  const metadata = new TextEncoder().encode(
    JSON.stringify({
      project,
      assets: assets.map(describe),
    }),
  );
  if (metadata.byteLength > MAX_METADATA) throw new Error('Project metadata exceeds 50 MB.');
  const header = new Uint8Array(12);
  header.set(new TextEncoder().encode(MAGIC));
  new DataView(header.buffer).setUint32(8, metadata.byteLength, true);
  return new Blob([header, metadata, ...assets.map((asset) => asset.data)], {
    type: 'application/octet-stream',
  });
}
export async function importProjectFile(file) {
  const header = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const magic = new TextDecoder().decode(header.subarray(0, 8));
  if (magic === COMPACT_MAGIC) {
    const { project, assets, offset } = await unpackCompact(file, MAX_METADATA);
    return readAssets(file, project, assets, offset);
  }
  if (magic !== MAGIC) {
    if (file.size > MAX_METADATA)
      throw new Error(
        'Legacy JSON projects must be 50 MB or smaller. Use the compact MVCAD format for large references.',
      );
    return validateDocument(JSON.parse(await file.text()));
  }
  if (header.byteLength !== 12) throw new Error('Incomplete MVCAD file.');
  const length = new DataView(header.buffer).getUint32(8, true);
  if (!length || length > MAX_METADATA || 12 + length > file.size)
    throw new Error('Invalid MVCAD file header.');
  const { project, assets: descriptors } = JSON.parse(await file.slice(12, 12 + length).text());
  return readAssets(file, project, descriptors, 12 + length);
}
async function readAssets(file, project, descriptors, offset) {
  if (!project || !Array.isArray(descriptors) || descriptors.length > 10000)
    throw new Error('Invalid MVCAD project.');
  const assets = new Map();
  for (const item of descriptors) {
    if (
      !item ||
      typeof item.id !== 'string' ||
      assets.has(item.id) ||
      !['f32', 'f64', 'image'].includes(item.encoding) ||
      !Number.isSafeInteger(item.size) ||
      item.size < 0 ||
      item.size > 1.6 * 1024 ** 3 ||
      offset + item.size > file.size ||
      typeof item.type !== 'string'
    )
      throw new Error('Invalid or incomplete MVCAD reference asset.');
    assets.set(item.id, {
      id: item.id,
      encoding: item.encoding,
      data: file.slice(offset, offset + item.size, item.type),
    });
    offset += item.size;
  }
  if (offset !== file.size) throw new Error('Unexpected data after MVCAD assets.');
  return unpackProject(project, assets);
}
