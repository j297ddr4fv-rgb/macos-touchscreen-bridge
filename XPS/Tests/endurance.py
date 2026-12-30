#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Wall-clock pipeline soak. Uses only local pipes and the HID packer, never a live device."""

import argparse
import json
import os
import resource
import select
import struct
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from Linux.touch import Touch, snapshot  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=45)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 21600:
        parser.error("invalid duration")
    decoder = Touch({47: (0, 0, 9), 53: (0, 0, 3408), 54: (0, 0, 2016)})
    path = BASE / "build/XPSTouch.app/Contents/MacOS/XPSTouch"
    proc = subprocess.Popen(
        [path, "--pack"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
    )
    started = time.monotonic()
    n = packets = began = ended = peak = slow = 0
    active = {}
    reports = b""

    def inspect():
        nonlocal reports, packets, began, ended, peak
        buf = os.read(proc.stdout.fileno(), 8192)
        if not buf:
            return False
        reports += buf
        while len(reports) >= 102:
            segment, reports = reports[:102], reports[102:]
            if segment[0] != 1 or segment[-1] > 10:
                raise ValueError("invalid report header")
            found = set()
            for j, item in enumerate(struct.iter_unpack("<BBHHHH", segment[1:-1])):
                flags, contact, x, y, _, _ = item
                if j >= segment[-1]:
                    if any(item):
                        raise ValueError("unused slot")
                    continue
                if (
                    contact in found
                    or not 1 <= contact < 30
                    or flags not in (4, 7)
                    or max(x, y) > 16383
                ):
                    raise ValueError("contact contract")
                found.add(contact)
                if flags == 7:
                    if contact not in active:
                        began += 1
                    active[contact] = (x, y)
                else:
                    if active.pop(contact, None) != (x, y):
                        raise ValueError("unpaired tip release")
                    ended += 1
            if not set(active).issubset(found):
                raise ValueError("dropped tip")
            peak = max(peak, len(active))
            packets += 1
        return True

    def tick(slot, tracking, x, y):
        for code, val in [(47, slot), (57, tracking), (53, x), (54, y), (48, 22), (49, 12)]:
            decoder.apply(3, code, val)

    def send():
        nonlocal n
        data = snapshot(n, decoder.apply(0, 0, 0))
        if proc.stdin.write(data) != 128:
            raise IOError("short write")
        n += 1
        while select.select([proc.stdout], [], [], 0)[0]:
            if not inspect():
                raise IOError("packer stopped early")

    def show():
        print(
            json.dumps(
                dict(
                    elapsed_s=round(time.monotonic() - started, 2),
                    frames=n,
                    reports=packets,
                    down=began,
                    up=ended,
                    active=len(active),
                    max_fingers=peak,
                    wake_slips=slow,
                    max_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                )
            ),
            flush=True,
        )

    try:
        next_tick = started
        next_report = started + 300
        # 120 Hz finger motion interleaved with idle runs and rapid slot reuse.
        while time.monotonic() - started < args.seconds:
            phase = n % 360
            amount = (
                1
                if phase < 54
                else 2
                if phase < 123
                else 10
                if phase < 210
                else 3
                if phase < 261
                else 0
            )
            for j in range(10):
                if j < amount:
                    k = (n // 360) * 20 + j + (10 if phase > 164 and j % 2 else 0)
                    tick(j, k, (n * 11 + 100 * j) % 3409, (n * 13 + 180 * j) % 2017)
                else:
                    decoder.apply(3, 47, j)
                    decoder.apply(3, 57, -1)
            send()
            next_tick += 1 / 120 if amount else 0.05
            now = time.monotonic()
            if now >= next_report:
                show()
                next_report = now + 300
            if next_tick < now - 0.1:
                next_tick = now
                slow += 1
            time.sleep(max(0, next_tick - now))
        for j in range(10):
            decoder.apply(3, 47, j)
            decoder.apply(3, 57, -1)
        send()
        proc.stdin.close()
        while inspect():
            pass
        if proc.wait(timeout=3) or reports or began != ended or active or not packets:
            raise ValueError("unbalanced termination")
        show()
        print("PASS", flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=3)


if __name__ == "__main__":
    main()
