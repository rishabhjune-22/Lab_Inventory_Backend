import shutil
import subprocess
import unittest
from pathlib import Path
from django.test import SimpleTestCase


class RequesterInteractionTests(SimpleTestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is required to execute the JavaScript regression checks.')
    def test_autosave_and_checkout_ordering(self):
        result = subprocess.run(
            [shutil.which('node'), str(Path(__file__).parent / 'tests_js' / 'interactions.cjs')],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
