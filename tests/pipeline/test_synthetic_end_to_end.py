"""The whole pipeline on the synthetic stack (examples/synthetic): planted crossings, blob, stub and specks
must be handled. About 30 s, so it runs only with MVCAD_SLOW=1 (it also needs the engine for the coarse mesh)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _paths

SCRIPT = _paths.ROOT / 'examples' / 'synthetic' / 'run_synthetic.py'


@unittest.skipUnless(os.environ.get('MVCAD_SLOW') == '1', 'set MVCAD_SLOW=1 to run the end-to-end test')
class SyntheticTest(unittest.TestCase):
    def test_planted_problems(self):
        with tempfile.TemporaryDirectory(prefix='mvcad synthetic ') as t:
            case = Path(t) / 'synthetic case'
            r = subprocess.run([sys.executable, str(SCRIPT), str(case)], capture_output=True, text=True,
                               timeout=900)
            self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
            self.assertTrue((case / 'model').glob('*.mvcad'))


if __name__ == '__main__':
    unittest.main()
