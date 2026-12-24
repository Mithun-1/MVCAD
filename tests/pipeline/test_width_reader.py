"""The half-maximum readers of step 04 (geometry_core.fwhm) and step 08 (read_width) against synthetic tubes of known
width: the full width at half the peak of the profile across the tube in the slice plane. The microscope blurs much
more along depth than across, so rays tilted towards depth, half of a level below the peak, or extra smoothing all
read a vessel wider than it is in the slices."""
import _paths  # noqa: F401
import numpy as np
import pytest
from scipy import ndimage as ndi

from pipeline import geometry_core as gc
from pipeline.steps.s08_diameters import read_width


def tube(D, axial=3.0, lateral=0.4, ang=25., rounded=False, off=0.0):
    """1 um volume (depth, row, col) of a straight tube lying in the slice plane at in-plane angle `ang`, lumen
    diameter D, gaussian blur `lateral` / `axial` (sigma, um). rounded: brightness falls towards the wall like the
    depth of lumen above and below (a chord). Returns the volume, centerline points (moved `off` um across the tube),
    and the true width: full width at half the peak of the in-plane profile through the tube's axis."""
    h = .05
    g = np.arange(-25, 25 + h / 2, h)
    U, W = np.meshgrid(g, g, indexing='ij')
    rr = (U ** 2 + W ** 2) / (D / 2) ** 2
    lumen = np.where(rr <= 1, np.sqrt(np.clip(1 - U ** 2 / (D / 2) ** 2, 0, 1)) if rounded else 1., 0.)
    I = ndi.gaussian_filter(lumen, (lateral / h, axial / h))
    p = I[:, len(g) // 2]
    k = int(p.argmax()); half = p[k] / 2
    left = np.where(p[:k] < half)[0][-1]; right = k + np.where(p[k:] < half)[0][0]
    truth = (g[right] - g[left]) - h      # crossing positions to within h
    shape = (40, 81, 81)
    c = np.array([19.5, 40., 40.])
    t = np.deg2rad(ang)
    tdir = np.array([0., np.sin(t), np.cos(t)])
    nrm = np.array([0., np.cos(t), -np.sin(t)])
    Z, Y, X = np.meshgrid(*[np.arange(n, dtype=float) for n in shape], indexing='ij')
    u = (Y - c[1]) * nrm[1] + (X - c[2]) * nrm[2]
    w = Z - c[0]
    V = .03 + .8 * ndi.map_coordinates(I, [(u + 25) / h, (w + 25) / h], order=1, mode='constant')
    V = V + np.random.default_rng(3).normal(0, .01, V.shape)
    P = c + nrm * off + tdir * np.arange(-18, 18.5, 1.)[:, None]
    return V.astype(np.float32), P, truth


def tol(truth):
    """3%; 5% under 4 um, where 1 um voxels sampled linearly flatten a sharp peak (the old readers were 4-11% wide
    on these tubes, up to 7% at 6 um and more)"""
    return .03 if truth >= 4 else .05


CASES = [(D, rounded, off) for D in (4., 6., 10., 14.) for rounded, off in ((False, 0.), (True, min(1., .15 * D)))]


@pytest.mark.parametrize('D, rounded, off', CASES)
def test_step04_reader(D, rounded, off):
    V, P, truth = tube(D, rounded=rounded, off=off)
    got = 2 * float(np.nanmedian(gc.fwhm(V, P, .85 * D / 2)))
    assert abs(got / truth - 1) < tol(truth), (got, truth)


@pytest.mark.parametrize('D, rounded, off', CASES)
def test_step08_reader(D, rounded, off):
    V, P, truth = tube(D, rounded=rounded, off=off)
    m = np.zeros(len(P), bool); m[4:-4] = True
    r_all, st, core, bg, R, d = read_width(V, P, m, max(D / 2, 1.8))
    assert abs(2 * r_all / truth - 1) < tol(truth), (2 * r_all, truth)
    assert abs(2 * np.nanmedian(st) / truth - 1) < tol(truth) + .01


def test_rays_stay_near_the_slice_plane():
    T = np.array([[0, .6, .8], [.5, .5, np.sqrt(.5)], [.99, .1, np.sqrt(1 - .99 ** 2 - .01)]])
    d = gc.across(T / np.linalg.norm(T, axis=1, keepdims=True))
    assert np.allclose(np.einsum('nkj,nj->nk', d, T / np.linalg.norm(T, axis=1, keepdims=True)), 0, atol=1e-9)   # across the vessel
    assert np.abs(d[:2, :, 0]).max() <= np.sin(np.deg2rad(15)) + 1e-9       # within 15 deg of the slice plane


def test_inplane_wall_of_a_flat_trunk():
    """a trunk 20 um wide and 6 um thick in depth: in-plane wall distance at its middle ~10 um, the 3D one ~3 um,
    so only the in-plane one can bound a half-maximum reading of its width"""
    Z, Y, X = np.meshgrid(np.arange(30.), np.arange(60.), np.arange(40.), indexing='ij')
    mask = ((Z - 15) / 3) ** 2 + ((Y - 30) / 10) ** 2 <= 1
    w2 = gc.inplane_wall(mask)
    w3 = ndi.distance_transform_edt(mask)
    assert 9 <= w2[15, 30, 20] <= 11
    assert w3[15, 30, 20] <= 4
