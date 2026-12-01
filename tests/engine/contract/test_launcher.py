from __future__ import annotations

import subprocess
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


class LauncherContractTests(unittest.TestCase):
    def test_launcher_imports_local_package_from_nested_directory(self) -> None:
        result = subprocess.run(
            [str(ROOT / "bin" / "specromancy"), "--help"],
            cwd=ROOT / "docs" / "reference",
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("request-approval", result.stdout)
        self.assertIn("12  Internal or corrupt-state error", result.stdout)

    def test_module_entry_point_uses_the_same_help(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            outputs = []
            executable = "specromancy.exe" if sys.platform == "win32" else "specromancy"
            for command in (
                [sys.executable, "-m", "specromancy_engine"],
                [str(Path(sysconfig.get_path("scripts")) / executable)],
                [str(ROOT / "bin" / "specromancy")],
            ):
                with self.subTest(command=command):
                    result = subprocess.run(
                        [*command, "--help"], cwd=temporary, check=False,
                        capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("adapters", result.stdout)
                    outputs.append(result.stdout)
            self.assertEqual(outputs[0], outputs[1])
            self.assertEqual(outputs[0], outputs[2])


if __name__ == "__main__":
    unittest.main()
