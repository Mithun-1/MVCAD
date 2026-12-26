"""Step 1 (guide step 1): image stack -> 1 um volume, vessel mask and wall distance; reference surface and slices.

    python -m pipeline.steps.s01_volume CASE --stack PATH [--mode mask|raw] [--channel 2] [--glob "*.tif"] [--pages 1::2]

--stack: a folder of single-slice TIFFs (sorted by the number in the name), one multi-page TIFF, or a .npy
(slice,row,col). Pixel size and slice spacing come from case.json frame.image_to_model: tools/stack_setup.py writes it.
--mode mask: the images are (soft) masks, e.g. Armaan's 8-bit masks: vessel = 0.5 of full scale. Holes are filled
             and pieces under --min-object um3 (default 200, a thin slab cuts real capillary stubs) dropped.
--mode raw:  raw intensity: smooth 1 um, subtract the background per slice (41 um square), even out brightness over
             depth, hysteresis threshold at Otsu and half of it, close 1 um gaps, fill cavities, drop pieces under
             --min-object (default 1000 um3). Do not trust the diameters of this mask; they are measured later.
             Otsu follows the big bright vessels: where capillaries are much dimmer they are lost, and a warning says so.
             --detect local cuts every vessel at half of its own brightness instead (pipeline/vesselmask.py; pieces
             under 500 um3 dropped). Use it for the Kim lab STPT brains.
Writes work/image.npy (float16, what diameters are read from), soft.npy (skeleton input), mask.npy, edt.npy,
volume.json; reference/mask_surface.stl and reference/stack/ (viewer); stage 01_volume (mask surface).
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import re
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

from .. import bigvol as bv
from .. import vesselmask as vm
from ..common import Case, Log, VOXEL, mc, step_main

ID, TITLE = '01_volume', 'Image volume and mask'


def add_args(ap):
    ap.add_argument('--stack', required=True, help='folder of TIFF slices, a multi-page TIFF, or a .npy (slice,row,col)')
    ap.add_argument('--mode', choices=('mask', 'raw'), default='mask')
    ap.add_argument('--glob', default='*.tif*', help='file pattern inside the folder (default *.tif*)')
    ap.add_argument('--pages', default=None, help='python slice of pages to keep, e.g. 1::2 = every second from the second')
    ap.add_argument('--channel', type=int, default=None, help='channel that holds the vessels, from 1 (TIFFs with several)')
    ap.add_argument('--min-object', type=float, default=None, help='drop mask pieces under this volume, um3')
    ap.add_argument('--level', type=float, default=0.5, help='mask mode: vessel level as a share of full scale')
    ap.add_argument('--detect', choices=('otsu', 'local'), default='otsu',
                    help='raw mode: one brightness level for all vessels, or each vessel at half of its own brightness')
    ap.add_argument('--fix-edges', action='store_true', help='copy the neighbour over a last row/column that is zero')
    ap.add_argument('--max-triangles', type=int, default=300_000, help='budget of the reference surface')
    ap.add_argument('--axial-peak', type=float, default=0.0,
                    help='raw mode: keep only mask voxels at least this share of the brightest value within '
                         '--axial-window um along depth (0 = off). Cuts the depth blur of a dry lens, which joins '
                         'vessel layers into columns; vessels that run along depth keep a flat profile and stay')
    ap.add_argument('--axial-window', type=float, default=6.0, help='raw mode: half window of --axial-peak, um')


def _natural(p):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', p.name)]


def stack_files(path, pattern='*.tif*'):
    path = Path(path)
    if not path.is_dir():
        if not path.exists():
            raise FileNotFoundError(f'{path} does not exist')
        return [path]
    fs = sorted((f for f in path.glob(pattern) if f.is_file()), key=_natural)
    if not fs:
        raise FileNotFoundError(f'no {pattern} files in {path}')
    return fs


def _read_tiff(path, channel=None):
    """one file as (row,col) or (slice,row,col), from one channel (counted from 1) when it holds several"""
    import tifffile
    with tifffile.TiffFile(path) as t:
        a, axes = t.series[0].asarray(), t.series[0].axes
    axes = [x for x, n in zip(axes, a.shape) if n > 1]
    a = np.squeeze(a)
    for x in 'CS':     # C = channels, S = colour samples
        if x in axes and a.ndim > 2:
            k = axes.index(x)
            if channel is None:
                raise ValueError(f'{path.name} has {a.shape[k]} channels: say which one holds the vessels with --channel 1 to {a.shape[k]}')
            if not 1 <= channel <= a.shape[k]:
                raise ValueError(f'--channel {channel}: {path.name} has {a.shape[k]} channels, counted from 1')
            return np.take(a, channel - 1, axis=k)
    if channel not in (None, 1):
        raise ValueError(f'--channel {channel}: {path.name} has no channel axis. If channels take turns page by page, use --pages, '
                         'e.g. 1::2 for every second page from the second')
    return a


def read_stack(path, pattern='*.tif*', pages=None, channel=None):
    """-> (slices array (n,row,col), list of source names)"""
    fs = stack_files(path, pattern)
    if fs[0].suffix.lower() == '.npy':
        S = np.load(fs[0])
    elif Path(path).is_dir():
        S = np.stack([_read_tiff(f, channel) for f in fs])
    else:
        S = _read_tiff(fs[0], channel)
    if S.ndim != 3:
        raise ValueError(f'expected a stack of 2D slices, got shape {S.shape}')
    if pages:
        sl = slice(*[int(x) if x else None for x in pages.split(':')])
        S = S[sl]
    return S, [f.name for f in fs]


def resample_axis(V, step, axis):
    """linear resampling along one axis from spacing `step` um to 1 um planes (first plane kept)"""
    n = V.shape[axis]
    if abs(step - VOXEL) < 1e-9:
        return V
    nt = int(np.floor((n - 1) * step / VOXEL + 1e-9)) + 1
    t = np.arange(nt) * VOXEL / step
    i0 = np.clip(np.floor(t).astype(int), 0, n - 1)
    i1 = np.clip(i0 + 1, 0, n - 1)
    f = (t - i0).astype(np.float32)
    sh = [1, 1, 1]
    sh[axis] = nt
    f = f.reshape(sh)
    return np.take(V, i0, axis=axis) * (1 - f) + np.take(V, i1, axis=axis) * f


def tissue_of(sm):
    """per smoothed slice: the pixels inside the tissue (the air above the pia is black)"""
    on = sm[sm > 0]
    return sm > .4 * np.median(on) if on.size else np.zeros(sm.shape, bool)


def warn_otsu(hi, log):
    if hi > .8:
        log('WARNING: Otsu is %.2f of the bright end of a slice, so only the brightest vessels pass and small ones are '
            'lost. Compare the Binary slice with the raw one; try --detect local' % hi)


def segment_raw(raw, min_object, log, detect='otsu', axial_peak=0.0, axial_window=6.0):
    """s0_volume.py of BG1-2. detect 'local': vesselmask.vessel_mask, for capillaries much dimmer than big vessels;
    axial_peak > 0 (Otsu only) also drops voxels well below the brightest value along depth nearby"""
    from skimage.filters import apply_hysteresis_threshold, threshold_otsu
    v = ndi.gaussian_filter(raw, 1.0)
    if detect == 'local':
        tissue = np.stack([tissue_of(p) for p in v])
    for z in range(len(v)):
        v[z] -= ndi.gaussian_filter(ndi.grey_opening(v[z], size=(41, 41)), 5)
    np.maximum(v, 0, out=v)
    if detect == 'local':
        m = vm.vessel_mask(v, tissue, min_object)
        log('raw mode, local: mask fraction %.4f' % m.mean())
        return m, v
    flat = v.copy() if axial_peak > 0 else None      # depth profile before the brightness is evened out over depth
    lev = ndi.uniform_filter1d(np.array([np.percentile(v[z], 99) for z in range(len(v))]), 15, mode='nearest')
    v /= np.maximum(lev, 1e-12)[:, None, None]
    hi = threshold_otsu(v[::3, ::3, ::3].ravel())
    m = apply_hysteresis_threshold(v, .5 * hi, hi)
    if axial_peak > 0:
        w = int(round(axial_window / VOXEL))
        top = ndi.maximum_filter1d(flat, 2 * w + 1, axis=0, mode='nearest')
        before = m.sum()
        m &= flat >= axial_peak * top
        del flat, top
        log('axial peak %.2f within +-%d um: kept %.1f%% of the mask' % (axial_peak, w, 100 * m.sum() / max(before, 1)))
    m = ndi.binary_fill_holes(ndi.binary_closing(m, ndi.generate_binary_structure(3, 1)))
    lab, n = ndi.label(m)
    k = np.bincount(lab.ravel()) >= min_object
    k[0] = False
    m = k[lab]
    log('raw mode: Otsu %.3g, mask fraction %.4f' % (hi, m.mean()))
    warn_otsu(hi, log)
    return m, v


def run(case: Case, args):
    log = Log(case, ID)
    data = case.data
    fr = case.frame()
    with mc.stage(case.dir, ID, TITLE, kind='mesh', keep=False) as st:
        S, names = read_stack(args.stack, args.glob, args.pages, args.channel)
        log('stack', S.shape, S.dtype, 'from', len(names), 'file(s); pixel %.4g x %.4g um, slice %.4g um' % (fr.px, fr.py, fr.dz))
        full = float(np.iinfo(S.dtype).max) if np.issubdtype(S.dtype, np.integer) else float(S.max())
        levels = len(np.unique(S[::max(1, len(S) // 6)]))
        if args.mode == 'raw' and bv.is_big(S.shape):
            if max(abs(fr.px - VOXEL), abs(fr.py - VOXEL), abs(fr.dz - VOXEL)) < 1e-9:
                run_big_raw(case, args, log, st, S, names, full, levels)
                log.close()
                return
            log('big stack, but not in 1 um cubes: the whole-volume code runs (it needs about 76 bytes per voxel)')
        Sf = S.astype(np.float32) / max(full, 1e-12)
        if args.fix_edges:
            for ax in (1, 2):
                last = np.take(Sf, -1, axis=ax)
                if not last.any():
                    idx = [slice(None)] * 3
                    idx[ax] = -1
                    src = [slice(None)] * 3
                    src[ax] = -2
                    Sf[tuple(idx)] = Sf[tuple(src)]
                    log('last %s was zero: copied the neighbour' % ('row' if ax == 1 else 'column'))
        # volume (depth,row,col), 1 um cubes
        V = resample_axis(Sf, fr.dz, 0)
        V = resample_axis(V, fr.py, 1)
        V = resample_axis(V, fr.px, 2).astype(np.float32)
        log('-> 1 um volume', V.shape, '(depth, row, col)')
        if args.mode == 'mask':
            soft = V / max(args.level / 0.5, 1e-9) if args.level != 0.5 else V
            m = soft >= 0.5
            m = ndi.binary_fill_holes(m)
            mo = 200 if args.min_object is None else args.min_object
            lab, n = ndi.label(m)
            sz = np.bincount(lab.ravel())
            k = sz >= mo
            k[0] = False
            m = k[lab]
            image = soft
            log('mask mode: %d grey levels; objects %d, kept %d; vessel fraction %.4f; largest piece %.3f of the mask'
                % (levels, n, k.sum(), m.mean(), (sz[1:].max() / max(m.sum(), 1)) if n else 0))
        else:
            mo = (500 if args.detect == 'local' else 1000) if args.min_object is None else args.min_object
            m, norm = segment_raw(V.copy(), mo, log, args.detect, getattr(args, 'axial_peak', 0.0), getattr(args, 'axial_window', 6.0))
            lo, hi = np.percentile(V, [1, 99.9])
            image = np.clip((V - lo) / max(hi - lo, 1e-12), 0, 1.5)
            soft = m.astype(np.float32)
        edt = ndi.distance_transform_edt(np.pad(m, 1, mode='edge'))[1:-1, 1:-1, 1:-1].astype(np.float32)
        np.save(case.w('image.npy'), image.astype(np.float16))
        np.save(case.w('soft.npy'), soft.astype(np.float16))
        np.save(case.w('mask.npy'), m)
        np.save(case.w('edt.npy'), edt)
        ridge = edt[(edt >= 1) & (edt == ndi.maximum_filter(edt, 3))]
        log('wall distance at the ridge, percentiles 10/50/90/99:', np.percentile(ridge, [10, 50, 90, 99]).round(1).tolist() if len(ridge) else '-')
        # where the image sits in the model, and the room to each face
        corners = fr.to_model(np.array([[0, 0, 0], np.array(V.shape) - 1.0]))
        lo, hi = corners.min(0), corners.max(0)
        info = dict(shape=list(V.shape), voxel_um=VOXEL, mode=args.mode, source=str(Path(args.stack).name), files=names[:3] + (['...'] if len(names) > 3 else []),
                    n_slices=int(S.shape[0]), slice_shape=list(S.shape[1:]), pixel_um=[fr.px, fr.py], slice_um=fr.dz,
                    grey_levels=int(levels), image_box_model=[lo.tolist(), hi.tolist()], vol_to_model=fr.M.tolist())
        if data.get('domain'):
            dlo, dhi = np.array(data['domain']['min']), np.array(data['domain']['max'])
            room = np.c_[lo - dlo, dhi - hi]
            info['room_to_faces_um'] = room.round(2).tolist()
            log('image voxel centres in the model: x %.1f-%.1f, y %.1f-%.1f, z %.1f-%.1f; room to the faces (min,max) %s'
                % (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2], room.round(1).tolist()))
            if (room < 0).any():
                log('WARNING: the image reaches outside the domain; enlarge the domain or crop the stack')
        (case.w('volume.json')).write_text(json.dumps(info, indent=1), encoding='utf-8')
        # reference for the viewer: mask surface and the source slices
        M = fr.voxel_to_model_index()
        V_, F_ = mc.surface_from_volume(soft if args.mode == 'mask' else m.astype(np.float32), 0.5, M, args.max_triangles)
        mc.write_reference_mesh(case.dir, 'mask_surface', V_, F_, label='Reference STL', opacity=0.6)
        A = mc.image_to_model(data)
        if args.mode == 'mask':
            level = 0.5 * full
        else:   # for looking only: the mask itself comes from the filtered volume above
            from skimage.filters import threshold_otsu
            level = threshold_otsu(S[:, ::3, ::3].ravel())
        mc.write_stack_reference(case.dir, S, A, id='stack', label='Z stack', threshold=level)
        if args.mode == 'raw' and m.shape == S.shape:
            mc.write_mask_slices(case.dir, m)
        log('reference: mask surface %d triangles, %d slices' % (len(F_), len(S)))
        st.mesh(V_, F_, mask_fraction=round(float(m.mean()), 4), volume_shape=list(V.shape), grey_levels=int(levels))
        st.notes('mask %s mode; %d slices -> %s um volume' % (args.mode, len(S), 'x'.join(map(str, V.shape))))
    log.close()


def run_big_raw(case: Case, args, log, st, S, names, full, levels):
    """raw mode for a big stack already in 1 um cubes (about 1 mm3): the steps of run() and segment_raw(), done in
    place and slab by slab so the peak stays near 14 bytes per voxel (13 GB at 980^3) instead of about 76."""
    from skimage.filters import threshold_otsu
    data = case.data
    fr = case.frame()
    shape = S.shape
    n = shape[0]
    # reference slices first, then the stack itself is no longer needed
    A = mc.image_to_model(data)
    level = threshold_otsu(S[::2, ::3, ::3].ravel())
    mc.write_stack_reference(case.dir, S, A, id='stack', label='Z stack', threshold=level)
    V = np.empty(shape, np.float32)
    for a, b, _, _ in bv.slabs(n, 64, 0):
        V[a:b] = S[a:b] / np.float32(max(full, 1e-12))
    del S
    log('-> 1 um volume', shape, '(depth, row, col), slab by slab (big stack)')
    sub = V[::2, ::2, ::2]
    lo, hi = np.percentile(sub, [1, 99.9])
    del sub
    image = np.lib.format.open_memmap(case.w('image.npy'), 'w+', np.float16, shape)
    for a, b, _, _ in bv.slabs(n, 64, 0):
        image[a:b] = np.clip((V[a:b] - lo) / max(hi - lo, 1e-12), 0, 1.5).astype(np.float16)
    image.flush()
    del image
    # segment_raw: Gaussian 1 um, background per slice (41 um opening), brightness evened out over depth
    v = np.empty(shape, np.float32)
    for a, b, l0, h0 in bv.slabs(n, 64, 5):
        v[a:b] = ndi.gaussian_filter(V[l0:h0], 1.0)[a - l0:b - l0]
    del V
    local = args.detect == 'local'
    threads = int(os.environ.get('MVCAD_WORKERS', '0')) or max(1, min(3, (os.cpu_count() or 2) // 2))

    def background(z):
        t = tissue_of(v[z]) if local else None
        v[z] -= ndi.gaussian_filter(ndi.grey_opening(v[z], size=(41, 41)), 5)
        np.maximum(v[z], 0, out=v[z])
        return vm.slice_noise(v[z], t) if local else np.percentile(v[z], 99)
    with cf.ThreadPoolExecutor(threads) as ex:
        lev = list(ex.map(background, range(n)))
    if local:
        med, noise = (vm.fill_levels([x[k] for x in lev]) for k in (0, 1))
        low = np.empty(shape, bool)
        high = np.empty(shape, bool)
        for a, b, l0, h0 in bv.slabs(n, 64, vm.MARGIN):
            c, sd = vm.candidates(v[l0:h0], med[l0:h0], noise[l0:h0], threads)
            low[a:b], high[a:b] = c[a - l0:b - l0], sd[a - l0:b - l0]
        what = 'local: noise %.3g to %.3g counts' % (noise.min() * full, noise.max() * full)
    else:
        lev = ndi.uniform_filter1d(np.array(lev), 15, mode='nearest')
        for z in range(n):
            v[z] /= max(lev[z], 1e-12)
        hi_t = threshold_otsu(v[::3, ::3, ::3].ravel())
        low, high = v > .5 * hi_t, v > hi_t
        what = 'Otsu %.3g' % hi_t
        warn_otsu(hi_t, log)
    del v
    # hysteresis as skimage's apply_hysteresis_threshold: 6-connected pieces of the low mask that hold a high voxel
    lab, nl = ndi.label(low)
    del low
    keep = np.zeros(nl + 1, bool)
    for a, b, _, _ in bv.slabs(n, 64, 0):
        keep[np.unique(lab[a:b][high[a:b]])] = True
    keep[0] = False
    del high
    m = keep[lab]
    del lab
    x = ndi.binary_closing(m, ndi.generate_binary_structure(3, 1))
    m = x | m if local else x
    del x
    m = bv.fill_holes(m)
    mo = (500 if local else 1000) if args.min_object is None else args.min_object
    m = bv.drop_small(m, mo)
    log('raw mode, %s, mask fraction %.4f' % (what, m.mean()))
    np.save(case.w('soft.npy'), m.astype(np.float16))
    np.save(case.w('mask.npy'), m)
    edt = np.lib.format.open_memmap(case.w('edt.npy'), 'w+', np.float32, shape)
    bv.edt_slabs(m, edt)
    ridge = []
    for a, b, l0, h0 in bv.slabs(n, 64, 1):
        e = np.asarray(edt[l0:h0])
        r = e[(e >= 1) & (e == ndi.maximum_filter(e, 3))]
        ridge.append(r[::7])
    ridge = np.concatenate(ridge)
    edt.flush()
    del edt
    log('wall distance at the ridge, percentiles 10/50/90/99 (every 7th):', np.percentile(ridge, [10, 50, 90, 99]).round(1).tolist() if len(ridge) else '-')
    corners = fr.to_model(np.array([[0, 0, 0], np.array(shape) - 1.0]))
    lo_c, hi_c = corners.min(0), corners.max(0)
    info = dict(shape=list(shape), voxel_um=VOXEL, mode='raw', source=str(Path(args.stack).name), files=names[:3] + (['...'] if len(names) > 3 else []),
                n_slices=int(shape[0]), slice_shape=list(shape[1:]), pixel_um=[fr.px, fr.py], slice_um=fr.dz,
                grey_levels=int(levels), image_box_model=[lo_c.tolist(), hi_c.tolist()], vol_to_model=fr.M.tolist(), big=True)
    if data.get('domain'):
        dlo, dhi = np.array(data['domain']['min']), np.array(data['domain']['max'])
        room = np.c_[lo_c - dlo, dhi - hi_c]
        info['room_to_faces_um'] = room.round(2).tolist()
        log('image voxel centres in the model: x %.1f-%.1f, y %.1f-%.1f, z %.1f-%.1f; room to the faces (min,max) %s'
            % (lo_c[0], hi_c[0], lo_c[1], hi_c[1], lo_c[2], hi_c[2], room.round(1).tolist()))
        if (room < 0).any():
            log('WARNING: the image reaches outside the domain; enlarge the domain or crop the stack')
    (case.w('volume.json')).write_text(json.dumps(info, indent=1), encoding='utf-8')
    M = fr.voxel_to_model_index()
    # a coarse block averages a 4 um vessel away at level 0.5: a low level and a bigger budget keep the capillaries
    V_, F_ = mc.surface_from_volume(m, 0.15, M, max(args.max_triangles, 2_000_000))
    mc.write_reference_mesh(case.dir, 'mask_surface', V_, F_, label='Reference STL', opacity=0.6)
    log('reference: mask surface %d triangles, %d slices' % (len(F_), shape[0]))
    mc.write_mask_slices(case.dir, m)
    mc.write_mask_tiles(case.dir, m, M, level=0.25, log=log)   # full detail for the viewer's Section view
    st.mesh(V_, F_, mask_fraction=round(float(m.mean()), 4), volume_shape=list(shape), grey_levels=int(levels))
    st.notes('mask raw mode (big stack, slab by slab); %d slices -> %s um volume' % (shape[0], 'x'.join(map(str, shape))))


if __name__ == '__main__':
    step_main(run, add_args, __doc__)
