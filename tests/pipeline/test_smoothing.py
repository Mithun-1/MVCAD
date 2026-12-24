"""Step 02: the soft mask is smoothed by 1.0 um (sigma) before thinning. On a tube with wall bumps of about 1 um,
0.7 um left the bumps as short side branches of the skeleton; 1.0 um leaves only the tube's two ends."""
import _paths  # noqa: F401
import numpy as np
from scipy import ndimage as ndi
from skimage.morphology import skeletonize

from pipeline.steps.s02_skeleton import tube


def bumpy_tube(seed, r0=3.5, amp=1.2):
    """soft mask (1 um voxels) of a straight 90 um tube along x whose radius wanders by `amp` um (sd) around r0"""
    rng = np.random.default_rng(seed)
    z, y, x = np.mgrid[:24, :24, :90].astype(float)
    angle = np.arctan2(y - 12, z - 12)
    bump = ndi.gaussian_filter(rng.normal(0, 1, (36, 90)), 1.0, mode='wrap')
    bump *= amp / bump.std()
    R = r0 + bump[((angle + np.pi) / (2 * np.pi) * 36).astype(int) % 36, x.astype(int)]
    return np.clip(R - np.hypot(y - 12, z - 12) + .5, 0, 1).astype(np.float32)


def skeleton_ends(t):
    sk = skeletonize(t)
    n = ndi.convolve(sk.astype(int), np.ones((3, 3, 3), int), mode='constant') * sk
    return int((n == 2).sum())


def spurs(smooth):
    """side branches (skeleton ends beyond the tube's own two) over six bumpy tubes"""
    out = []
    for seed in range(6):
        t, parts = tube(bumpy_tube(seed), smooth=smooth)
        assert parts == 1
        out.append(skeleton_ends(t) - 2)
    return out


def test_one_micron_leaves_almost_no_bump_branches():
    assert sum(spurs(1.0)) <= 1


def test_less_smoothing_leaves_bump_branches():
    """the reason for the change: at 0.7 um the same tubes grow many more side branches"""
    s07, s10 = sum(spurs(0.7)), sum(spurs(1.0))
    assert s07 >= 6 and s07 >= 4 * max(s10, 1), (s07, s10)


def test_smoothing_keeps_a_thin_capillary():
    """a 4 um capillary (r 2, slightly oblique: thinning can delete a perfectly axis-aligned tube) survives the
    1 um smoothing as one piece with one centreline"""
    z, y, x = np.mgrid[:20, :20, :60].astype(float)
    soft = np.clip(2.0 - np.hypot(y - 7 - x / 12, z - 8 - x / 20) + .5, 0, 1).astype(np.float32)
    t, parts = tube(soft, smooth=1.0)
    assert parts == 1 and skeleton_ends(t) == 2
