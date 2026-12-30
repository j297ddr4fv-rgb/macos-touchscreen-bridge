# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Offline coverage of the public profile, SSH framing and foreground identity."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bridge as b  # noqa: E402
from Linux import touch as t  # noqa: E402


class Profile(unittest.TestCase):
    def setUp(self):
        self.sample = b.read_profile(ROOT / "profile.example.json")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "profile.json"

    def test_no_default_contact(self):
        with mock.patch.dict(os.environ, XPS_TOUCH_CONFIG=str(self.path)), \
                mock.patch.object(b.sp, "check_output") as run:
            with self.assertRaisesRegex(RuntimeError, "No profile"):
                b.check_route()
            run.assert_not_called()

    def test_invalid_profile(self):
        for cfg in [[], {}, {**self.sample, "extra": "unknown"},
                    *({**self.sample, key: value} for key, value in [
                        ("linux_address", "127.0.0.1"), ("linux_address", "host"),
                        ("stream_address", self.sample["linux_address"]),
                        ("interface", "bridge0\n"), ("desktop_user", "root"),
                        ("desktop_user", "a/b"), ("ssh_host", "-V"),
                        ("ssh_host", "u@host"), ("ssh_host", False),
                        ("moonlight_executable", "moonlight"),
                        ("moonlight_executable", "/bin/../bin/moonlight"),
                    ])]:
            with self.subTest(cfg=cfg), self.assertRaises(RuntimeError):
                self.path.write_text(json.dumps(cfg))
                b.read_profile(self.path)

    def test_exact_interface(self):
        with mock.patch.object(b, 'read_profile', return_value=self.sample), \
                mock.patch.object(b.sp, "check_output") as run:
            run.return_value = "     interface: bridge01\n"
            with self.assertRaises(RuntimeError):
                b.check_route()
            run.return_value = "     interface: bridge0\n"
            self.assertEqual(b.check_route(), self.sample)
            self.assertEqual(run.call_args.args[0][-1], self.sample["linux_address"])

    def test_ssh_limits(self):
        argv = b.ssh_command(self.sample)
        self.assertEqual(argv[-1], self.sample["ssh_host"])
        for pair in ["StrictHostKeyChecking=yes", "ClearAllForwardings=yes",
                     "ForwardAgent=no", "BatchMode=yes", "ProxyJump=none",
                     "ControlPath=none", "Hostname=" + self.sample['linux_address']]:
            self.assertIn("-o" + pair, argv)

    def test_payload_is_data_and_preserves_first_heartbeat(self):
        cfg = dict(self.sample, moonlight_executable="/opt/Moonlight's copy/bin/app")
        src = b'import os,json;print(json.dumps([XPS_PROFILE,os.read(0,1).decode()]))'
        code, body = b.payload(cfg, src)
        self.assertNotIn(cfg["moonlight_executable"], code)
        reply = subprocess.check_output([sys.executable, "-IBc", code], input=body + b".")
        profile, ping = json.loads(reply)
        self.assertEqual(ping, ".")
        self.assertEqual(profile, {k: cfg[k] for k in
                                   ("desktop_user", "stream_address", "moonlight_executable")})

    def test_truncated_bootstrap(self):
        code, body = b.payload(self.sample, b"print('unexpected')")
        p = subprocess.run([sys.executable, "-IBc", code], input=body[:-1], capture_output=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b"EOFError", p.stderr)
        self.assertFalse(p.stdout)

    def test_no_root_alias(self):
        with mock.patch.dict(t.PROFILE, self.sample), \
                mock.patch.object(t.pwd, "getpwnam", return_value=mock.Mock(pw_uid=0)):
            with self.assertRaises(PermissionError):
                t.drop_privileges()


class Foreground(unittest.TestCase):
    def setUp(self):
        self.cfg = b.read_profile(ROOT / "profile.example.json")
        self.args = ["moonlight", "stream", self.cfg["stream_address"], "Desktop",
                     "--resolution", "2880x1800", "--display-mode", "fullscreen"]
        self.state = dict(wm_class="com.moonlight_stream.Moonlight", pid=42,
                          window_id="8", fullscreen=True)

    def check(self, state=None, args=None, exe=None, uid=None):
        focus = object.__new__(t.Focus)
        focus._query = lambda: (False, json.dumps(self.state if state is None else state))
        proc = mock.MagicMock()
        proc.stat.return_value.st_uid = os.geteuid() if uid is None else uid
        file = proc.__truediv__.return_value
        file.readlink.return_value = exe or self.cfg["moonlight_executable"]
        file.read_bytes.return_value = ("\0".join(args or self.args) + "\0").encode()
        with mock.patch.dict(t.PROFILE, self.cfg), mock.patch.object(t, "Path") as path:
            path.return_value.__truediv__.return_value = proc
            return focus.current()

    def test_exact_process(self):
        self.assertEqual(self.check(), (42, "8"))

    def test_fullscreen_and_window_identity_required(self):
        for attr in [{"fullscreen": False}, {"fullscreen": 1}, {"window_id": ""},
                     {"window_id": None}, {"pid": -1}, {"pid": "42"}, {"pid": True}]:
            self.assertIsNone(self.check(state={**self.state, **attr}))

    def test_other_binary_owner_or_stream(self):
        self.assertIsNone(self.check(exe="/tmp/unrelated"))
        self.assertIsNone(self.check(uid=os.geteuid() + 1))
        for i, value in [(2, "192.0.2.9"), (3, "Other"), (5, "1280x720"), (7, "windowed")]:
            args = self.args.copy()
            args[i] = value
            self.assertIsNone(self.check(args=args))
        self.assertIsNone(self.check(args=self.args + ["--display-mode", "windowed"]))


if __name__ == "__main__":
    unittest.main()
