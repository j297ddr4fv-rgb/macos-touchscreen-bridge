# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Short, opt-in, full-screen test on the XPS. It never captures the Linux input device."""

import argparse
import subprocess as sp
import sys
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import bridge as b  # noqa: E402
from Linux.touch import EMPTY, snapshot  # noqa: E402


def test():
    app = BASE / "build/XPSTouch.app"
    probe = BASE / "build/TouchPadProbe.app/Contents/MacOS/TouchPadProbe"
    screen = b.target(b.status(app))
    if screen["caps"]:
        raise RuntimeError("Disconnect other touch devices first")
    pad = sp.Popen([probe, "gestures"], stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)
    out = []
    failed = threading.Event()

    def reader():
        for raw in pad.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("GUARD"):
                failed.set()
            out.append(line)
        failed.set()

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        start = time.monotonic()
        while not any(row.startswith("READY ") for row in out):
            if time.monotonic() - start > 3 or failed.is_set():
                raise RuntimeError("Pad did not take focus")
            time.sleep(0.03)
        print("Guarded XPS window ready.", flush=True)
        with b.device(app, True) as h:
            serial = 0

            def frame(points):
                nonlocal serial
                if failed.is_set() or pad.poll() is not None or h.poll() is not None:
                    raise RuntimeError("Guard closed")
                slots = [EMPTY] * 10
                for i, (x, y) in enumerate(points):
                    if abs(x) > 110 or abs(y) > 45:
                        raise ValueError("out of test area")
                    slots[i] = (
                        i + 50,
                        round((720 + x) * 32767 / 1440),
                        round((450 + y) * 32767 / 900),
                        490,
                        650,
                    )
                b.send_all(h.stdin, snapshot(serial, slots))
                serial += 1

            frame([])
            time.sleep(0.16)
            frame([(0, 0)])
            time.sleep(0.105)
            frame([])
            time.sleep(0.23)
            for i in range(14):
                frame([(-65 + 10 * i, 0)])
                time.sleep(0.025)
            frame([])
            time.sleep(0.22)
            for i in range(16):
                frame([(-35 - 4 * i, 0), (35 + 4 * i, 0)])
                time.sleep(0.024)
            frame([])
            time.sleep(0.27)
            h.stdin.close()
            if h.wait(timeout=4) != 0:
                raise RuntimeError("USB did not shut down normally")
    finally:
        if pad.poll() is None:
            try:
                b.send_all(pad.stdin, b"x")
            except BrokenPipeError:
                pass
        pad.stdin.close()
        try:
            pad.wait(timeout=2)
        except sp.TimeoutExpired:
            pad.terminate()
            pad.wait(timeout=2)
        thread.join(1)
        pad.stdout.close()
        print("\n".join(out))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cover-xps", action="store_true")
    if not parser.parse_args().cover_xps:
        parser.error("requires explicit --cover-xps")
    lines = test()
    required = [
        "NSClickGestureRecognizer",
        "NSPanGestureRecognizer",
        "NSMagnificationGestureRecognizer",
    ]
    ok = all(any("GESTURE " + name + " state=3" in row for row in lines) for name in required)
    center = any("NSClickGestureRecognizer state=3 location=720.0,450.0" in row for row in lines)
    direct = any(
        "APPKIT direct=1" in row or row.startswith("DIRECT type=37 contacts=1") for row in lines
    )
    print("RESULT gestures=%s center=%s direct=%s" % (ok, center, direct))
    sys.exit(0 if ok and center and direct else 1)
