import shutil
import subprocess
import unittest
from pathlib import Path


class QuantityScannerTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is needed for the actual scanner script checks.')
    def test_repeated_scans_increment_units_for_any_item_type(self):
        result = subprocess.run([shutil.which('node'), str(Path(__file__).parent / 'tests_js' / 'scan.cjs')], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
