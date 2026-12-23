"""Lab rule 12 in step 10: vessels closer than 3 um are listed, except where they join."""
import _paths  # noqa: F401
import numpy as np
import pytest

from pipeline.steps.s10_checks import close_vessels


def model(gap):
    """a trunk along x (d 6), a branch (d 4) that leaves it at x = 8, and a vessel (d 4) that passes over it at x = 30"""
    t = np.arange(41.)
    trunk = np.c_[t, 0 * t + 20, 0 * t + 20]
    over = np.c_[0 * t + 30, t, 0 * t + 20 + 3 + 2 + gap]
    branch = np.c_[0 * t[:21] + 8, 0 * t[:21] + 20, 20 - t[:21]]
    return dict(P=np.vstack([trunk, over, branch]), off=np.array([0, 41, 82, 103]), D=np.array([6., 6., 4., 4.]),
                runs=np.array([[0, 0, 8, 0], [0, 8, 40, 1], [1, 0, 40, 2], [2, 0, 20, 3]]), J=np.array([[0, 0, 8, 0], [0, 2, 0, 1]]))


@pytest.mark.parametrize('gap, places', [(2.5, 1), (3.01, 0)])
def test_close_vessels(gap, places):
    found = close_vessels(model(gap))
    assert len(found) == places
    if places:
        assert found[0]['segs'] == [1, 2] and found[0]['gap_um'] == gap
        assert np.allclose(found[0]['at'], [30, 20, 23.75], atol=.06)
