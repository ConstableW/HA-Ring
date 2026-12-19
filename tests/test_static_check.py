"""Static check: empty leftover directories pass, temp/cache files fail."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class StaticCheck(unittest.TestCase):
    def setUp(self):
        temporary = Path(tempfile.mkdtemp(prefix="ring-static-test-"))
        self.addCleanup(shutil.rmtree, temporary, ignore_errors=True)
        self.fork = temporary / "ring-fork"
        shutil.copytree(
            ROOT,
            self.fork,
            ignore=shutil.ignore_patterns(".git", ".hasec-tmp", "__pycache__", "*.pyc"),
        )
        leftover = self.fork / ".hasec-tmp/final-online/candidate/custom_components/ring"
        leftover.mkdir(parents=True)
        (self.fork / "custom_components/ring/__pycache__").mkdir()

    def run_check(self):
        return subprocess.run(
            [sys.executable, "-B", str(self.fork / "scripts/static_check.py")],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )

    def test_empty_leftover_directories_are_not_artifacts(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_file_below_hasec_tmp_is_rejected(self):
        (self.fork / ".hasec-tmp/final-online/report.json").write_text("{}")
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn(".hasec-tmp/final-online/report.json", result.stdout)

    def test_bytecode_file_is_rejected(self):
        (self.fork / "custom_components/ring/__pycache__/const.cpython-312.pyc").write_bytes(b"")
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("const.cpython-312.pyc", result.stdout)


if __name__ == "__main__":
    unittest.main()
