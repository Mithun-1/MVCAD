"""The TIFF reference: reading stacks with several channels, and the frame and box tools/stack_setup.py writes."""
import json

import _paths  # noqa: F401
import numpy as np
import pytest
import tifffile

from pipeline.common import Frame
from pipeline.steps.s01_volume import read_stack
from tools import mvcad_case as mc
from tools import stack_setup


@pytest.fixture
def two_channels(tmp_path):
    S = np.zeros((12, 40, 30), np.uint8)
    S[:, 15:22, 10:17] = 255
    both = np.stack([np.full_like(S, 7), S], 1)
    path = tmp_path / 'two channels.tif'
    tifffile.imwrite(path, both, imagej=True, metadata={'axes': 'ZCYX', 'spacing': 1.5, 'unit': 'um'}, resolution=(2, 2))
    return path, S


def test_channel(two_channels, tmp_path):
    path, S = two_channels
    assert np.array_equal(read_stack(path, channel=2)[0], S)
    with pytest.raises(ValueError, match='2 channels.*--channel 1 to 2'):
        read_stack(path)
    with pytest.raises(ValueError, match='counted from 1'):
        read_stack(path, channel=3)
    folder = tmp_path / 'rgb'      # single colour slices, sorted by number
    folder.mkdir()
    for k in range(12):
        tifffile.imwrite(folder / f's{k}.tif', np.stack([S[k], 0 * S[k], 0 * S[k] + k], -1).astype(np.uint8), photometric='rgb')
    assert np.array_equal(read_stack(folder, channel=1)[0], S)
    assert read_stack(folder, channel=3)[0][:, 0, 0].tolist() == list(range(12))
    pages = tmp_path / 'pages.tif'  # channels that take turns page by page
    tifffile.imwrite(pages, np.stack([0 * S, S], 1).reshape(-1, 40, 30), photometric='minisblack')
    assert np.array_equal(read_stack(pages, pages='1::2')[0], S)


def test_setup_writes_frame_and_box_once(two_channels, tmp_path, capsys):
    path, _ = two_channels
    case = tmp_path / 'case'
    mc.init_case(case, name='C')
    assert stack_setup.main([str(path), '--channel', '2', '--case', str(case)]) == 0
    out = capsys.readouterr().out
    assert 'pixel 0.5 um, slice spacing 1.5 um' in out and '--mode mask' in out and '--step 01' in out
    d = mc.read_case(case)
    A = np.array(d['frame']['image_to_model'])
    assert np.linalg.det(A[:, :3]) > 0
    lo, hi = (A @ np.array([[0, 39, 0, 1], [29, 0, 11, 1]]).T).T      # centres of the corner pixels
    side = np.array(d['domain']['max'])
    half = np.array([.25, .75, .25])
    assert ((lo - half >= 10) & (lo - half < 11.01)).all() and np.allclose(lo, side - hi)
    Frame(A, domain=d['domain'])
    # a box the human has set stays, and a size that nobody gave is not guessed
    mc.update_case(case, domain={'min': [0, 0, 0], 'max': [50, 50, 50]})
    stack_setup.main([str(path), '--channel', '2', '--case', str(case), '--pixel', '1'])
    d = mc.read_case(case)
    assert d['domain']['max'] == [50, 50, 50] and d['frame']['image_to_model'][0][0] == 1
    np.save(tmp_path / 's.npy', np.zeros((5, 6, 7), np.uint8))
    before = (case / 'case.json').read_text()
    assert stack_setup.main([str(tmp_path / 's.npy'), '--case', str(case), '--pixel', '1']) == 1
    assert (case / 'case.json').read_text() == before and '--spacing' in capsys.readouterr().out
    json.loads(before)
