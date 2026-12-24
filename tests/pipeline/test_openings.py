"""pipeline/openings.py: a link between depths needs a vessel ridge along its own path (07_audit, 10_checks)."""
import _paths  # noqa: F401
import numpy as np
from scipy import ndimage as ndi

from pipeline.openings import contrast, link_signal

SHAPE = (50, 80, 80)


def image(tubes, blur=(1.5, .6, .6)):
    Z, Y, X = np.ogrid[:SHAPE[0], :SHAPE[1], :SHAPE[2]]
    m = np.zeros(SHAPE, np.float32)
    for a, b, r in tubes:
        a, b = np.asarray(a, float), np.asarray(b, float)
        d = b - a
        t = np.clip(((Z - a[0]) * d[0] + (Y - a[1]) * d[1] + (X - a[2]) * d[2]) / (d @ d), 0, 1)
        m = np.maximum(m, ((Z - a[0] - t * d[0]) ** 2 + (Y - a[1] - t * d[1]) ** 2 + (X - a[2] - t * d[2]) ** 2 <= r * r).astype(np.float32))
    rng = np.random.default_rng(1)
    return ndi.gaussian_filter(m, blur) + rng.normal(0, .03, SHAPE).astype(np.float32)


def link(a, b, n=40):
    return np.asarray(a, float) + (np.asarray(b, float) - np.asarray(a, float)) * np.linspace(0, 1, n)[:, None]


def test_crossing_link_has_no_signal_but_a_riser_has():
    upper = ((12, 40, 0), (12, 40, 79), 3)          # along columns at depth 12
    lower = ((32, 0, 40), (32, 79, 40), 3)          # along rows at depth 32, crossing under it
    I_cross = image([upper, lower])
    I_riser = image([upper, lower, ((12, 40, 40), (32, 40, 40), 2.5)])
    P = link((12, 40, 40), (32, 40, 40))
    ref = float(np.median(contrast(I_cross, link((12, 40, 5), (12, 40, 30)), 3)))
    assert link_signal(P, I_cross, 2.5, 3, 3, ref=ref) < .6
    assert link_signal(P, I_riser, 2.5, 3, 3, ref=ref) >= .6


def test_contrast_is_high_on_a_vessel_and_low_beside_it():
    I = image([((25, 40, 0), (25, 40, 79), 3)])
    on = contrast(I, link((25, 40, 10), (25, 40, 70)), 3)
    off = contrast(I, link((25, 20, 10), (25, 20, 70)), 3)
    assert np.median(on) > 5 * max(np.median(off), .02)
