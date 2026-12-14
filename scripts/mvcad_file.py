"""Read and write compact MVCAD projects (MVCAD3) as numpy columns. Layout: src/compactProject.ts.

    doc = read('network.mvcad')
    doc['xyz']                      n x 3 points
    doc['node']['point']            point index of every curve node, curves one after another
    doc['node']['diameter']         diameter of the span that ends at the node, nan where unset
    doc['curve_start']              first node of each curve (and the end)
    write('copy.mvcad', doc)
"""
import json
import struct
import sys
import zlib

import numpy as np

MAGIC = b'MVCAD3\r\n'
MISSING = -(2**31)
NUMBERS = ('diameter', 'startCutoff', 'endCutoff', 'roundingDiameter', 'measuredDiameter')


def _decode(column, data):
    if column['type'] == 'sequence':
        return [f"{column['prefix']}{column['first'] + i}" for i in range(column['length'])]
    if column['type'] == 'text':
        return json.loads(data)
    if column['type'] == 'f64':
        return np.frombuffer(data, '<f8').copy()
    if column['type'] == 'u8':
        return np.frombuffer(data, 'u1').copy()
    ints = np.frombuffer(data, '<i4').astype(np.int64)
    missing = ints == MISSING
    values = np.cumsum(np.where(missing, 0, ints)) / column['scale']
    values[missing] = np.nan
    return values


def _encode(name, values):
    if isinstance(values, list):
        head = values[0].rstrip('0123456789') if values else ''
        digits = values[0][len(head):] if values else ''
        if digits and str(int(digits)) == digits and len(digits) < 10:
            first = int(digits)
            if all(v == f'{head}{first + i}' for i, v in enumerate(values)):
                return dict(name=name, type='sequence', length=len(values), bytes=0, prefix=head, first=first), b''
        data = json.dumps(values).encode()
        return dict(name=name, type='text', length=len(values), bytes=len(data)), data
    values = np.asarray(values)
    if values.dtype == np.uint8:
        return dict(name=name, type='u8', length=len(values), bytes=len(values)), values.tobytes()
    values = values.astype(float)
    known = ~np.isnan(values)
    for scale in (1, 100, 1000, 10000, 100000, 1000000):
        v = values[known]
        ints = np.floor(v * scale + 0.5)
        if (np.abs(v * scale) < 1e9).all() and (ints / scale == v).all():
            out = np.full(len(values), MISSING, np.int64)
            out[known] = np.diff(ints.astype(np.int64), prepend=0)
            data = out.astype('<i4').tobytes()
            return dict(name=name, type='i32', length=len(values), bytes=len(data), scale=scale, delta=True), data
    data = values.astype('<f8').tobytes()
    return dict(name=name, type='f64', length=len(values), bytes=len(data)), data


def read(path):
    raw = open(path, 'rb').read()
    if raw[:8] != MAGIC:
        raise ValueError('Not a compact MVCAD project. Convert it with: node scripts/network.mjs convert IN OUT')
    meta_bytes, body_bytes = struct.unpack('<II', raw[8:16])
    meta = json.loads(zlib.decompress(raw[16 : 16 + meta_bytes]))
    body = zlib.decompress(raw[16 + meta_bytes : 16 + meta_bytes + body_bytes])
    column, at = {}, 0
    for c in meta['columns']:
        column[c['name']] = _decode(c, body[at : at + c['bytes']])
        at += c['bytes']
    node = {k[5:]: v for k, v in column.items() if k.startswith('node.')}
    node['point'] = node['point'].astype(np.int64)
    labels = meta['labels']
    node['vessel'] = [None if np.isnan(v) else labels[int(v)] for v in node['vessel']]
    return dict(
        document=meta['document'],
        assets=meta['assets'],
        asset_data=raw[16 + meta_bytes + body_bytes :],
        point_id=column['point.id'],
        point_name=column['point.name'],
        xyz=np.column_stack([column[f'point.{a}'] for a in 'xyz']),
        node=node,
        curve_start=np.cumsum([0] + [c['count'] for c in meta['document']['curves']]),
    )


def write(path, doc):
    node, columns, parts = doc['node'], [], []

    def add(name, values):
        column, data = _encode(name, values)
        columns.append(column)
        parts.append(data)

    add('point.id', doc['point_id'])
    add('point.name', doc['point_name'])
    for k, a in enumerate('xyz'):
        add(f'point.{a}', np.asarray(doc['xyz'])[:, k])
    add('node.id', node['id'])
    add('node.point', np.asarray(node['point'], float))
    count = len(node['id'])
    add('node.line', np.asarray(node.get('line', np.zeros(count)), np.uint8))
    for name in NUMBERS:
        add(f'node.{name}', np.asarray(node.get(name, np.full(count, np.nan)), float))
    vessel = node.get('vessel', [None] * count)
    labels = list(dict.fromkeys(v for v in vessel if v is not None))
    number = {v: i for i, v in enumerate(labels)}
    add('node.vessel', np.array([np.nan if v is None else number[v] for v in vessel], float))
    meta = dict(document=doc['document'], labels=labels, columns=columns, assets=doc.get('assets', []))
    head = zlib.compress(json.dumps(meta).encode())
    body = zlib.compress(b''.join(parts))
    with open(path, 'wb') as f:
        f.write(MAGIC + struct.pack('<II', len(head), len(body)) + head + body + doc.get('asset_data', b''))


if __name__ == '__main__':
    d = read(sys.argv[1])
    print(d['document']['name'], len(d['xyz']), 'points', len(d['curve_start']) - 1, 'curves')
