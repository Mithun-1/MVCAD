"""Step 03, shared face-opening rule (netgraph.prune): a short branch to an image face is an opening only when it
is no wall bump, its mask reaches the face, and (option STEEP, first or last slice) its axis is steep; one opening per vessel end
cut by a face; of two short branches at one junction only the shorter goes per round."""
import _paths  # noqa: F401
import numpy as np
import pytest
from scipy import ndimage as ndi

from pipeline import netgraph as ng

SHAPE = (40, 120, 120)          # depth, row, col (um)


def line(a, b, h=0.5):
    a, b = np.asarray(a, float), np.asarray(b, float)
    n = max(2, int(np.ceil(np.linalg.norm(b - a) / h)) + 1)
    return a + (b - a) * np.linspace(0, 1, n)[:, None]


def paint(mask, a, b, r):
    """a round tube of radius r from a to b (clipped to the volume)"""
    Z, Y, X = np.ogrid[:SHAPE[0], :SHAPE[1], :SHAPE[2]]
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    t = np.clip(((Z - a[0]) * d[0] + (Y - a[1]) * d[1] + (X - a[2]) * d[2]) / max(d @ d, 1e-9), 0, 1)
    mask |= (Z - a[0] - t * d[0]) ** 2 + (Y - a[1] - t * d[1]) ** 2 + (X - a[2] - t * d[2]) ** 2 <= r * r


def volume(tubes):
    m = np.zeros(SHAPE, bool)
    for a, b, r in tubes:
        paint(m, a, b, r)
    m[0] = m[-1] = False
    m[:, 0] = m[:, -1] = False
    m[:, :, 0] = m[:, :, -1] = False           # as step 01 leaves it: the outer layer is empty
    return ndi.distance_transform_edt(np.pad(m, 1, mode='edge'))[1:-1, 1:-1, 1:-1]


def net(nodes, edges):
    return ng.Net(nodes, [(a, b, line(nodes[a], nodes[b])) for a, b in edges])


@pytest.fixture(autouse=True)
def frame():
    ng.configure(SHAPE, px=0.62, dz=1.37)


def trunk_nodes(row=12.0, depth=20.0):
    return {0: (depth, row, 0.0), 1: (depth, row, 60.0), 2: (depth, row, 119.0)}


def test_bump_near_a_face_is_no_opening():
    # trunk 12 um from the row-0 face; a 6 um wall bump points at that face, its mask stops short
    edt = volume([((20, 12, 0), (20, 12, 119), 4), ((20, 12, 60), (20, 6, 60), 2.5)])
    N = trunk_nodes(); N[3] = (20.0, 6.0, 60.0)
    G, ex, cuts = ng.prune(net(N, [(0, 1), (1, 2), (1, 3)]), edt, lambda *a: None)
    assert sorted(ex.values()) == ['x0', 'x1']


def test_branch_whose_lumen_reaches_the_face_is_an_opening():
    # trunk 22 um from the row-0 face; a branch of radius 2.5 runs out through it
    edt = volume([((20, 22, 0), (20, 22, 119), 4), ((20, 22, 60), (20, 0, 60), 2.5)])
    N = trunk_nodes(row=22.0); N[3] = (20.0, 2.0, 60.0)
    G, ex, cuts = ng.prune(net(N, [(0, 1), (1, 2), (1, 3)]), edt, lambda *a: None)
    assert sorted(ex.values()) == ['x0', 'x1', 'y0']


@pytest.mark.parametrize('steep, kept', [(True, True), (False, False)])
def test_short_branch_through_the_first_slice_must_be_steep(steep, kept, monkeypatch):
    monkeypatch.setattr(ng, 'STEEP', 0.25)
    # trunk at depth 14; a branch rises to the first slice, steeply or lying almost flat (it then only grazes it)
    end = (1.0, 60.0, 60.0) if steep else (1.0, 60.0, 82.0)
    start = (14.0, 60.0, 60.0) if steep else (6.0, 60.0, 62.0)
    tubes = [((14, 60, 0), (14, 60, 119), 4), (start, (0, end[1], end[2]), 2.5)]
    if not steep:
        tubes = [((14, 60, 0), (14, 60, 119), 4), ((14, 60, 60), start, 2.5), (start, (0, end[1], end[2]), 2.5)]
    edt = volume(tubes)
    N = {0: (14.0, 60.0, 0.0), 1: (14.0, 60.0, 60.0), 2: (14.0, 60.0, 119.0), 3: end}
    G = ng.Net(N, [(0, 1, line(N[0], N[1])), (1, 2, line(N[1], N[2])),
                   (1, 3, np.vstack([line(N[1], start), line(start, end)[1:]]))])
    G, ex, cuts = ng.prune(G, edt, lambda *a: None)
    assert ('z0' in ex.values()) == kept


def test_one_opening_per_vessel_end_cut_by_a_face():
    # a wide vessel runs out through the col-119 face; thinning forked at its cut end into two short branches
    edt = volume([((20, 60, 0), (20, 60, 119), 7)])
    N = {0: (20.0, 60.0, 0.0), 1: (20.0, 60.0, 92.0), 2: (20.0, 55.0, 118.0), 3: (20.0, 65.0, 118.0)}
    msgs = []
    G, ex, cuts = ng.prune(net(N, [(0, 1), (1, 2), (1, 3)]), edt, lambda *a: msgs.append(' '.join(map(str, a))))
    assert sorted(ex.values()) == ['x0', 'x1']
    assert 'one vessel end at a face: 1' in msgs[0]          # removed as the second end, not as a bump


def test_two_short_branches_at_one_junction_lose_only_the_shorter():
    # a vessel ends near the row-0 face in a fork of two short branches: one bump (no mask to the face) and the
    # real way out; only the shorter goes in the first round, then the junction is gone and the other is the end
    edt = volume([((20, 30, 0), (20, 30, 60), 4), ((20, 30, 60), (20, 0, 60), 3), ((20, 30, 60), (20, 25, 66), 2.5)])
    N = {0: (20.0, 30.0, 0.0), 1: (20.0, 30.0, 60.0), 2: (20.0, 1.0, 60.0), 3: (20.0, 25.0, 66.0)}
    G, ex, cuts = ng.prune(net(N, [(0, 1), (1, 2), (1, 3)]), edt, lambda *a: None)
    assert sorted(ex.values()) == ['x0', 'y0']
    assert len(cuts) == 1


def test_limits_follow_the_image_steps():
    ng.configure(SHAPE, px=0.62, dz=1.37)
    a = ng.stub_um(4), ng.bump_um(4, 2)
    ng.configure(SHAPE, px=1.0, dz=3.0)
    b = ng.stub_um(4), ng.bump_um(4, 2)
    assert b[0] > a[0] and b[1] > a[1]


def test_reaches_counts_mask_in_the_outer_layer():
    # some volumes fill the outer layer: a vessel that runs out through the col face along row 0 has mask there only
    m = np.zeros(SHAPE, bool)
    m[18:23, 0, 60:] = True
    edt = ndi.distance_transform_edt(m)
    Q = line((20.0, 0.0, 110.0), (20.0, 0.0, 90.0))
    assert ng.reaches(Q, 'x1', edt)


@pytest.mark.parametrize('depth, flat', [(1.0, True), (4.5, False)])
def test_flat_end_only_counts_when_it_lies_in_the_end_slice(depth, flat, monkeypatch):
    monkeypatch.setattr(ng, 'STEEP', 0.25)
    # a branch whose end runs flat: no opening when it lies within its radius of the first slice, else the slope
    # does not matter (a vessel short of the face that the mask carries on to it)
    edt = np.ones(SHAPE)
    Q = line((depth, 60.0, 80.0), (depth + 1.0, 60.0, 60.0))
    w = ng.short_opening(Q, 'z0', 20.0, 3.0, 1.5, edt)
    assert (w == 'lies flat in the end slice') == flat


@pytest.mark.parametrize('to_prune, kept', [(True, True), (False, False)])
def test_short_branch_near_a_face_is_left_to_prune(to_prune, kept, monkeypatch):
    # a branch of radius 1.2 leaves a trunk of radius 4 through the row-0 face; it is as short as a wall bump, so
    # simplify() would remove it unless it leaves those near a face to prune(), which sees its mask reach the face
    monkeypatch.setattr(ng, 'FACE_SPURS_TO_PRUNE', to_prune)
    edt = volume([((20, 11, 0), (20, 11, 119), 4), ((20, 11, 60), (20, 0, 60), 1.2)])
    N = trunk_nodes(row=11.0); N[3] = (20.0, 1.0, 60.0)
    G = ng.simplify(net(N, [(0, 1), (1, 2), (1, 3)]), edt, lambda *a: None)
    G, ex, cuts = ng.prune(G, edt, lambda *a: None)
    assert ('y0' in ex.values()) == kept


def test_image_step_is_capped():
    ng.configure(SHAPE, px=1.0, dz=5.0)          # thick slices must not stretch the length limits without end
    assert ng.res_um() == ng.RES_CAP


def test_slope_test_is_off_by_default():
    Q = line((1.0, 60.0, 80.0), (2.0, 60.0, 60.0))
    assert ng.STEEP == 0
    assert ng.short_opening(Q, 'z0', 20.0, 3.0, 1.5, np.ones(SHAPE)) is None
