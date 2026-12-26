"""Step 01 --axial-peak: keep only mask voxels at least a share of the brightest value within a window along depth,
which trims the depth smear of a dry lens so two vessel layers are not joined into one column, while a vessel that
runs along depth (a flat profile) stays. Step 04: a loop or double dropped in _prepare can leave a stub with a
free end inside the box; it is pruned when the exits are given."""
import _paths  # noqa: F401
import numpy as np
import pytest
from scipy import ndimage as ndi

from pipeline import netgraph as ng
from pipeline.steps.s01_volume import segment_raw
from pipeline.steps.s04_geometry import _prepare


def smeared_layers(gap=24):
    """two vessels along x, `gap` um apart in depth, a third running down through all depths; depth blur sigma 6 um"""
    z, y, x = np.mgrid[:56, :80, :80].astype(float)
    tube = lambda d: np.exp(-d ** 2 / (2 * 2.0 ** 2))
    raw = tube(np.hypot(z - 14, y - 30)) + tube(np.hypot(z - 14 - gap, y - 34)) + tube(np.hypot(y - 60, x - 60))
    raw = ndi.gaussian_filter(raw.astype(np.float32), (6, .5, .5))
    return raw + np.random.default_rng(0).normal(0, .01, raw.shape).astype(np.float32)


def layers_joined(m, gap=24):
    lab, _ = ndi.label(m[:, 15:50, 10:50])          # away from the down vessel and the faces
    return lab[14, 15, 30] != 0 and lab[14, 15, 30] == lab[14 + gap, 19, 30]


def test_without_the_filter_the_smear_joins_the_layers():
    m, _ = segment_raw(smeared_layers(), 50, lambda *a: None)
    assert layers_joined(m)


@pytest.mark.parametrize('window', [6.0, 9.0])
def test_axial_peak_separates_the_layers_and_keeps_the_down_vessel(window):
    m, _ = segment_raw(smeared_layers(), 50, lambda *a: None, axial_peak=0.6, axial_window=window)
    assert not layers_joined(m)
    depth = np.where(m[:, 30, 40])[0]
    assert 6 <= depth.min() and depth.max() <= 22           # layer 1 (at depth 14) keeps about +-6 um
    assert m[3:53, 56:65, 56:65].any((1, 2)).all()          # the vessel along depth is kept at every depth


@pytest.fixture
def box():
    old = ng.SHAPE
    ng.configure((60, 60, 120))
    yield np.full((60, 60, 120), 2.0, np.float32)          # wall distance 2 um everywhere
    ng.SHAPE = old


def stub_net():
    """main vessel A-B between two exits; from its middle M a 28 um stalk to C, where a small loop hangs"""
    A, M, B, C = map(np.array, ([30., 30, 2], [30., 30, 60], [30., 30, 118], [30., 58, 60]))
    th = np.linspace(0, 2 * np.pi, 30)
    loop = C + np.c_[0 * th, 3 * np.sin(th), 3 * (1 - np.cos(th))]
    line = lambda p, q: np.linspace(p, q, 40)
    edges = [(0, 1, line(A, M)), (1, 2, line(M, B)), (1, 3, line(M, C)), (3, 3, loop)]
    return ng.Net({0: A, 1: M, 2: B, 3: C}, edges), {0: 'z0', 2: 'z1'}


def free_ends(G, ex):
    return [n for n in G.N if G.deg(n) == 1 and n not in ex]


def test_stub_left_by_a_dropped_loop_is_pruned(box):
    G, ex = stub_net()
    G = _prepare(G, box, lambda *a: None, ex)
    assert free_ends(G, ex) == []
    assert len(G.E) == 1                                     # only the main vessel, A to B


def test_without_exits_the_stub_stays(box):
    """the old call (no exits): the loop goes, its 28 um stalk stays as a free end"""
    G, ex = stub_net()
    G = _prepare(G, box, lambda *a: None)
    assert len(free_ends(G, ex)) == 1
