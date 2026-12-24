"""Step 10: a vessel end inside the box that is not an opening and touches no other vessel is a free end."""
import _paths  # noqa: F401
import numpy as np

from pipeline.steps.s10_checks import free_ends


def model(stub):
    """a trunk along x from face to face; a branch from its middle runs to the y = 0 face, or stops inside (a stub)"""
    t = np.arange(41.)
    trunk = np.c_[t, 0 * t + 20, 0 * t + 20]
    end_y = 6. if stub else 0.
    branch = np.c_[0 * t[:21] + 20, np.linspace(20, end_y, 21), 0 * t[:21] + 20]
    opened = [[0, 0], [0, 1]] + ([] if stub else [[1, 1]])
    return dict(P=np.vstack([trunk, branch]), off=np.array([0, 41, 62]), open=np.array(opened))


def test_no_free_end_when_every_end_is_an_opening_or_a_junction():
    assert free_ends(model(stub=False)) == []


def test_stub_is_a_free_end():
    found = free_ends(model(stub=True))
    assert len(found) == 1
    assert found[0]['curve'] == 1 and found[0]['end'] == 1 and np.allclose(found[0]['at'], [20, 6, 20])


def test_curve_closing_on_itself_is_not_a_free_end():
    a = np.linspace(0, 2 * np.pi, 41)
    ring = np.c_[10 + 5 * np.cos(a), 10 + 5 * np.sin(a), 0 * a + 10]
    ring[-1] = ring[0]
    assert free_ends(dict(P=ring, off=np.array([0, 41]), open=np.zeros((0, 2), int))) == []
