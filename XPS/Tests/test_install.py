# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Use an isolated HOME. Never start, stop or modify an actual display."""

import json
import os
import shutil
import subprocess as sp
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Restore(unittest.TestCase):
    def setUp(self):
        base = os.environ.get("XPS_TEST_ORIGINAL", ROOT / "Tests/fixtures/ms.before")
        self.original = Path(base)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.home = Path(self.tmp.name)
        self.env = dict(os.environ, HOME=str(root))
        self.support = root / "Library/Application Support/MacExtendedDisplay"
        self.support.mkdir(parents=True)
        self.ms = root / ".local/bin/ms"
        self.ms.parent.mkdir(parents=True)
        shutil.copy2(self.original, self.ms)
        self.ms.chmod(0o755)
        self.display = self.support / "display-control"
        self.display.write_text("#!/bin/sh\nexit 0\n")
        self.display.chmod(0o700)
        self.app = self.support / "XPSTouch"

    def action(self, op, ok=True):
        home = sp.check_output(
            ["/usr/bin/python3", "-IBc", "from pathlib import Path;print(Path.home())"],
            env=self.env,
            text=True,
        )
        self.assertEqual(home.strip(), str(self.home))
        p = sp.run(
            ["/usr/bin/python3", "-IB", ROOT / "Integration/install.py", op],
            env=self.env,
            text=True,
            capture_output=True,
            timeout=12,
        )
        self.assertEqual(p.returncode == 0, ok, p.stderr + p.stdout)

    def test_roundtrip(self):
        self.action("check")
        self.action("install")
        self.assertEqual(self.ms.read_bytes(), (ROOT / "Integration/ms").read_bytes())
        output = sp.check_output([self.ms, "touch", "status"], env=self.env, text=True, timeout=4)
        self.assertIn("关闭", output)
        self.assertFalse((self.app / "run/requested").exists())
        self.assertTrue((self.app / "Linux/touch.py").is_file())
        self.action("install")
        self.action("restore")
        self.assertEqual(self.ms.read_bytes(), self.original.read_bytes())
        self.assertTrue(os.access(self.ms, os.X_OK))
        self.assertFalse(self.app.exists())
        self.assertEqual(self.display.read_text(), "#!/bin/sh\nexit 0\n")

    def test_sdk_while_active(self):
        self.action("install")
        active = self.app / "run/requested"
        active.parent.mkdir(exist_ok=True)
        active.write_text("current-session")
        binary = self.app / "build/XPSTouch.app/Contents/MacOS/XPSTouch"
        inode = binary.stat().st_ino
        shutil.rmtree(self.app / "SDK")
        self.action("sdk")
        self.action("sdk")
        src = sp.check_output([self.ms, "touch", "sdk"], text=True, env=self.env).strip()
        self.assertEqual(Path(src).read_bytes(), (ROOT / "SDK/XPSTouch.swift").read_bytes())
        info = json.loads(sp.check_output([self.ms, "touch", "mapping"], env=self.env))
        self.assertEqual(info["inputReport"]["xyMultiplier"], 2)
        self.assertEqual(info["appKit"]["xyMultiplier"], 1)
        self.assertEqual(active.read_text(), "current-session")
        self.assertEqual(binary.stat().st_ino, inode)
        Path(src).write_text("private changes")
        self.action("sdk", ok=False)
        self.assertEqual(Path(src).read_text(), "private changes")

    def test_user_edits(self):
        self.ms.write_text("# changed")
        self.action("install", ok=False)
        self.assertEqual(self.ms.read_text(), "# changed")
        self.assertFalse(self.app.exists())

    def test_existing_directory(self):
        self.app.mkdir()
        self.action("install", ok=False)
        self.assertTrue(self.app.is_dir())
        self.assertEqual(self.ms.read_bytes(), self.original.read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
