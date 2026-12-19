"""Exercise update failure paths without network access or changing the deliverable."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class UpdateFailures(unittest.TestCase):
    def setUp(self):
        # System temp, removed after each test whether it passes or fails.
        # Fixture layout mirrors <project>/ring-fork/.
        self.project = Path(tempfile.mkdtemp(prefix="ring-maintenance-"))
        self.addCleanup(shutil.rmtree, self.project, ignore_errors=True)
        self.root = self.project / "ring-fork"
        self.root.mkdir()
        self.output = Path(tempfile.mkdtemp(prefix="ring-maintenance-out-")) / "result"
        self.addCleanup(shutil.rmtree, self.output.parent, ignore_errors=True)
        (self.root / "scripts").mkdir()
        for name in ("check.py", "update.py"):
            shutil.copyfile(ROOT / "scripts" / name, self.root / "scripts" / name)
        self.source = self.root / "source"
        component = self.source / "homeassistant/components/ring"
        component.mkdir(parents=True)
        self.const = component / "const.py"
        self.const.write_bytes(b"hello\n")
        # Git's known blob hash for b"hello\n"; this fixture is independent of Core.
        (self.root / "upstream.lock.json").write_text(
            json.dumps(
                {
                    "tag": "fixture",
                    "commit": "a" * 40,
                    "files": {"const.py": "ce013625030ba8dba906f756967f9e9ca394464a"},
                }
            ),
            encoding="utf-8",
        )
        self.marker = self.root / "custom_components/ring/keep.txt"
        self.marker.parent.mkdir(parents=True)
        self.marker.write_text("deliverable remains unchanged", encoding="utf-8")

    def run_update(self, *extra):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(self.root / "scripts/update.py"),
                "--source-dir",
                str(self.source),
                "--output",
                str(self.output),
                *extra,
            ],
            cwd=self.root,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(self.marker.read_text(), "deliverable remains unchanged")
        return result

    def test_tampered_snapshot_is_rejected_with_report_before_patch(self):
        self.const.write_bytes(b"tampered\n")
        result = self.run_update()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        report = json.loads((self.output / "report.json").read_bytes())
        self.assertEqual(report["status"], "failed")
        self.assertIn("Pinned upstream files differ", report["error"])
        self.assertFalse((self.output / "candidate").exists())

    def test_patch_conflict_fails_and_preserves_diagnostics(self):
        patches = self.root / "patches"
        patches.mkdir()
        (patches / "restore-binary-sensors.patch").write_text(
            "--- a/custom_components/ring/const.py\n"
            "+++ b/custom_components/ring/const.py\n"
            "@@ -1 +1 @@\n-no longer present\n+restored\n",
            encoding="utf-8",
            newline="\n",
        )
        result = self.run_update()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(
            json.loads((self.output / "report.json").read_bytes())["status"], "failed"
        )
        diagnostics = (self.output / "patch-check.txt").read_text()
        self.assertIn("const.py", diagnostics)
        self.assertIn("patch does not apply", diagnostics)
        self.assertFalse((self.output / "checks.txt").exists())

    def test_output_cannot_overwrite_the_component(self):
        self.output = self.root / "custom_components/ring"
        result = self.run_update()
        self.assertEqual(result.returncode, 2)
        self.assertIn("--output must be outside the project folder", result.stderr)

    def test_output_in_project_root_is_rejected_and_not_created(self):
        self.output = Path("../pruefausgabe")
        result = self.run_update()
        self.assertEqual(result.returncode, 2)
        self.assertIn("--output must be outside the project folder", result.stderr)
        self.assertFalse((self.project / "pruefausgabe").exists())


if __name__ == "__main__":
    unittest.main()
