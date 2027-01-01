"""Independent tests for P0.2.4 etalon freeze evidence validation.
Copy to <project>/tests/test_p023d_freeze_review.py and run:
    cd tests && python -B -m unittest -v test_p023d_freeze_review
On p0.2.3d: 2 FAIL, 1 OK. A completed structured review should be validated
before the reference is frozen. No original file is modified by these tests.
"""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
ETALON = ROOT / 'etalon/p0.2.4/etalon_ЭОМ_КЛ_v0.3.json'
FREEZE = ROOT / 'tools/etalon_freeze.py'

class FreezeReviewProof(unittest.TestCase):
    def check_run(self, review_content, dry_run=False):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            source = d / 'etalon_review_probe.json'
            shutil.copyfile(ETALON, source)
            review = d / 'review.txt'
            review.write_text(review_content, encoding='utf-8')
            cmd = [sys.executable, '-I', '-B', str(FREEZE), '--etalon', str(source)]
            if dry_run:
                cmd.append('--dry-run')
            else:
                cmd += ['--approved-by', 'Иванов И.И.', '--date', '04.11.2026', '--review', str(review)]
            p = subprocess.run(cmd, text=True, encoding='utf-8', capture_output=True, timeout=25)
            frozen = d/'frozen'/'measurable_v0.3.json'
            return p.returncode, frozen.exists(), p.stdout[-600:], p.stderr[-600:]

    def test_empty_review_must_not_be_accepted(self):
        code, exists, output, err = self.check_run('')
        self.assertNotEqual(code, 0, 'Empty review file incorrectly accepted as engineering sign-off')
        self.assertFalse(exists, 'Gold reference frozen with no review evidence')

    def test_unstructured_review_text_must_not_be_accepted(self):
        code, exists, output, err = self.check_run('Проверил, всё нормально.')
        self.assertNotEqual(code, 0, 'Arbitrary note accepted instead of completed review A/B')
        self.assertFalse(exists, 'Gold reference frozen without verifiable review positions')

    def test_dry_run_creates_no_frozen_file(self):
        code, exists, output, err = self.check_run('',dry_run=True)
        self.assertEqual(code, 0, err)
        self.assertFalse(exists)

if __name__ == '__main__':
    unittest.main()
