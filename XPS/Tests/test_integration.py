#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Local tests. Use private directories, a dummy transport, and a stub display command."""

import os
import shutil
import subprocess as sp
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "/usr/bin/python3"
FAKE = """import time,os
from contextlib import contextmanager
from pathlib import Path
PANEL='XPS-HEVC-60'
def check_route():pass
def status(app):return {}
def target(s):return True
def probe():return dict(focused=True,contacts=0,client=109)
def tick(text):
    with Path('calls').open('a') as fp:fp.write(text+'\\n')
class Service:
    stdin=None
    returncode=0
    def __init__(self):self.stdin=open(os.devnull,'w')
    def wait(self,timeout):return self.returncode
@contextmanager
def device(app,live):
    tick('attach')
    h=Service()
    try:yield h
    finally:h.stdin.close();tick('detach')
@contextmanager
def remote(mode,seconds,*,expected_client=0):
    if mode=='live':
        assert expected_client==109
        yield object()
        return
    tick('pause')
    import subprocess as sp
    p=sp.Popen(['/bin/sh','-c','sleep 0.5; echo ready'],stdout=sp.PIPE)
    try:yield p
    finally:p.wait()
def relay(src,mode,seconds,h,cancelled,on_report,guard=None):
    assert Path('calls').read_text().endswith("attach\\n")
    for name in ["focus","fingers"]:
        marker=Path(name+"-before-first")
        if marker.exists() and int(marker.read_text())>0:
            marker.write_text(str(int(marker.read_text())-1))
            return dict(reason=name,downs=0,peak_contacts=0),b""
    on_report(0,0,1,1)
    while not cancelled():
        if guard and guard.blocked():
            return dict(reason="guard",downs=1,peak_contacts=1),b""
        if Path('focuslost').exists():
            Path('focuslost').unlink()
            return dict(reason="focus",downs=1,peak_contacts=1),b""
        if Path('emergency').exists():
            raise RuntimeError("Control + Option emergency stop")
        time.sleep(.025)
    return dict(reason="stopped",downs=1,peak_contacts=1),b""
"""


class Integration(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.root = Path(d.name)
        self.addCleanup(d.cleanup)
        self.env = dict(os.environ, HOME=str(self.root))
        self.support = self.root / "Library/Application Support/MacExtendedDisplay"
        self.app = self.support / "XPSTouch"
        self.app.mkdir(parents=True)
        self.ms = self.root / "ms"
        shutil.copy2(ROOT / "Integration/ms", self.ms)
        shutil.copy2(ROOT / "session.py", self.app / "session.py")
        (self.app / "bridge.py").write_text(FAKE)
        native = (ROOT / "input_guard.py").read_text()
        stub = native.replace("QuartzFilters() if sample is None else sample",
                              "(lambda: __import__('os').path.exists('active-cua')) if sample is None else sample")
        self.assertNotEqual(native, stub)
        (self.app / "input_guard.py").write_text(stub)
        control = self.support / "display-control"
        control.write_text(
            '#!/bin/sh\necho "$1" >> "$HOME/operations"\nif test -f "$HOME/fail";then exit 9;fi\n'
        )
        control.chmod(0o700)
        self.addCleanup(self.runms, "touch", "off")

    def runms(self, *args, code=0):
        p = sp.run([self.ms, *args], capture_output=True, text=True, env=self.env, timeout=14)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout

    def calls(self):
        return (self.app / "calls").read_text().splitlines()

    def until(self, fn):
        end = time.monotonic() + 4
        while time.monotonic() < end:
            if fn():
                return
            time.sleep(0.07)
        self.fail("worker timed out")

    def test_start_and_release(self):
        self.assertIn("已开启", self.runms("on"))
        self.assertTrue((self.support / "watch-session").is_file())
        self.assertIn("已开启", self.runms("touch", "on"))
        self.assertEqual(self.calls(), ["attach"])
        self.assertIn("已关闭", self.runms("touch", "off"))
        self.assertEqual(self.calls(), ["attach", "detach"])
        self.assertEqual((self.root / "operations").read_text(), "on\n")
        self.assertIn("已关闭", self.runms("touch", "status"))
        self.runms("touch", "on")
        self.runms("off")
        self.assertEqual(self.calls(), ["attach", "detach", "attach", "detach"])
        self.assertFalse((self.support / "watch-session").exists())
        self.assertEqual((self.root / "operations").read_text(), "on\noff\n")

    def test_automation_pauses_and_recovers(self):
        self.runms("on")
        flag = self.app / "active-cua"
        flag.touch()
        self.until(lambda: "保护中" in self.runms("touch","status"))
        self.assertEqual(self.calls(), ["attach","detach"])
        self.assertEqual((self.root / "operations").read_text(), "on\n")
        flag.unlink()
        time.sleep(.32)
        self.assertEqual(self.calls(), ["attach","detach"])
        self.until(lambda: self.calls().count("attach")==2)
        self.assertIn("已开启", self.runms("touch","status"))
        self.runms("touch","off")
        self.assertEqual(self.calls(), ["attach","detach","attach","detach"])

    def test_automation_active_at_start_and_manual_stop(self):
        flag = self.app / "active-cua"
        flag.touch()
        self.assertIn("保护中", self.runms("on"))
        self.assertFalse((self.app / "calls").exists())
        self.assertIn("已关闭", self.runms("touch","off"))
        flag.unlink()
        time.sleep(1.2)
        self.assertFalse((self.app / "calls").exists())
        self.assertEqual((self.root / "operations").read_text(), "on\n")

    def test_focus(self):
        self.runms("on")
        (self.app / "focuslost").touch()
        self.until(lambda: self.calls().count("attach") == 2)
        self.assertEqual(self.calls(), ["attach", "detach", "pause", "attach"])
        self.runms("touch", "off")
        self.assertEqual(self.calls()[-1], "detach")

    def test_startup_pauses_reconnect(self):
        (self.app/"focus-before-first").write_text("2")
        (self.app/"fingers-before-first").write_text("1")
        self.runms("on")
        self.until(lambda: self.calls().count("attach")==4)
        self.until(lambda: "已开启" in self.runms("touch","status"))
        self.assertEqual(self.calls().count("detach"),3)
        self.assertEqual(self.calls().count("pause"),2)
        self.assertEqual((self.root/"operations").read_text(),"on\n")
        self.runms("touch","off")
        self.assertEqual(self.calls()[-1],"detach")

    def test_manual_stop_during_rebind(self):
        (self.app/"focus-before-first").write_text("3")
        self.runms("on")
        self.runms("touch","off")
        time.sleep(.75)
        self.assertEqual(self.calls().count("attach"),1)
        self.assertIn("已关闭",self.runms("touch","status"))

    def test_emergency(self):
        self.runms("on")
        (self.app / "emergency").touch()
        self.until(lambda: "紧急" in self.runms("touch", "status"))
        self.assertEqual(self.calls(), ["attach", "detach"])
        self.assertEqual((self.root / "operations").read_text(), "on\n")

    def test_no_display(self):
        (self.root / "fail").touch()
        self.runms("on", code=9)
        self.assertFalse((self.app / "calls").exists())

    def test_fail_soft(self):
        (self.app / "bridge.py").write_text(
            FAKE.replace(
                "def check_route():pass", 'def check_route():raise RuntimeError("offline")'
            )
        )
        self.runms("on")
        self.assertTrue((self.support / "watch-session").is_file())
        self.assertEqual((self.root / "operations").read_text(), "on\n")

    def test_status_does_not_start(self):
        self.assertIn("关闭", self.runms("status"))
        self.assertIn("关闭", self.runms("touch"))
        self.assertFalse((self.app / "calls").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
