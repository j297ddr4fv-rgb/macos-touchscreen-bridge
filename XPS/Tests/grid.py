#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Opt-in native touch latency and grid test. Never run alongside the normal touch bridge."""

import argparse
import json
import math
import statistics
import subprocess as sp
import threading
import time
from pathlib import Path

from latency import ROOT, channel, clock, stats, sync
from latency import bridge as b


def points(rounds):
    xs = [72, 392, 720, 1048, 1368]
    ys = [54, 258, 450, 642, 846]
    # Move to a different row and column between adjacent contacts.
    for i in range(rounds):
        for k in range(25):
            z = (k * 7 + i * 3) % 25
            yield xs[z % 5], ys[z // 5]


def grid(app, rounds=2, capture=None):
    before = b.target(b.status(app))
    if before["caps"]:
        raise RuntimeError("Stop ms touch before the guarded test")
    pad = ROOT / "build/TouchPadProbe.app/Contents/MacOS/TouchPadProbe"
    ready = threading.Event()
    lost = threading.Event()
    events = []
    expected = []
    messages = []
    with channel(capture) as call:
        offset1, error1 = sync(call, 30)
        p = sp.Popen([pad, "grid"], stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)

        def read():
            for raw in p.stdout:
                row = raw.decode("utf-8", "replace").strip()
                if row.startswith("READY "):
                    ready.set()
                if row.startswith("GUARD"):
                    lost.set()
                if row.startswith("GRID "):
                    _, stamp, x, y, dev = row.split()
                    events.append((int(stamp), float(x), 900 - float(y), int(dev)))
                if row.startswith("SUMMARY"):
                    messages.append(row)
            lost.set()

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            if not ready.wait(timeout=2):
                raise RuntimeError("XPS guard not ready")
            with b.device(app, True) as h:

                def check():
                    if lost.is_set() or p.poll() is not None or h.poll() is not None:
                        raise RuntimeError("panel not available")

                def frame(index, x, y):
                    check()
                    sx, sy = round(x * 3408 / 1440), round(y * 2016 / 900)
                    rec, packet = call(2 if index >= 0 else 1, index, sx, sy)
                    check()
                    if len(packet) != 128 or not packet.startswith(b"XT01"):
                        raise ValueError("bad USB frame")
                    rec["submit"] = clock()
                    b.send_all(h.stdin, packet)
                    return rec

                frame(-1, 720, 450)
                time.sleep(0.12)
                for index, (x, y) in enumerate(points(rounds)):
                    record = frame(index + 100, x, y)
                    expected.append((x, y, record))
                    time.sleep(0.043 + 0.0008 * (index % 6))
                    frame(-1, x, y)
                    time.sleep(0.04 + 0.0006 * (index % 7))
                    if index > 3 and len(expected) - len(events) > 2:
                        raise RuntimeError("missing direct event")
                time.sleep(0.16)
                h.stdin.close()
                if h.wait(timeout=3) != 0:
                    raise RuntimeError("unexpected USB exit")
            offset2, error2 = sync(call, 30)
        finally:
            if p.poll() is None:
                try:
                    p.stdin.write(b"x")
                except BrokenPipeError:
                    pass
            p.stdin.close()
            try:
                p.wait(timeout=1.3)
            except sp.TimeoutExpired:
                p.terminate()
                p.wait(timeout=2)
            reader.join(1)
            p.stdout.close()
    if len(events) != len(expected):
        raise RuntimeError(f"event count {len(events)} != {len(expected)}")
    rows = []
    for i, ((tx, ty, record), (stamp, x, y, dev)) in enumerate(zip(expected, events)):
        estimated = (
            stamp - record["xps"] - (offset1 + (offset2 - offset1) * i / len(expected))
        ) / 1e6
        local = (stamp - record["mac"]) / 1e6
        if not dev or local < 0 or local > 250:
            raise RuntimeError("unexpected touch timestamp or device")
        rows.append(
            dict(
                x=tx,
                y=ty,
                dx=round(x - tx, 5),
                dy=round(y - ty, 5),
                mac_ms=round(local, 4),
                approx_total_ms=round(estimated, 4),
                focus_ms=round(record["focus"], 4),
            )
        )
    return dict(
        n=len(rows),
        clock_uncertainty_ms=round(max(error1, error2), 4),
        distance_pt=stats([math.hypot(r["dx"], r["dy"]) for r in rows]),
        mac_to_appkit_ms=stats([r["mac_ms"] for r in rows]),
        linux_to_appkit_ms=stats([r["approx_total_ms"] for r in rows]),
        focus_ms=stats([r["focus_ms"] for r in rows]),
        dx_mean=round(statistics.mean(r["dx"] for r in rows), 4),
        dy_mean=round(statistics.mean(r["dy"] for r in rows), 4),
        summary=messages,
        rows=rows,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cover-xps", action="store_true")
    parser.add_argument("--save", type=Path, required=True)
    parser.add_argument("--rounds", type=int, choices=[1, 2], default=2)
    args = parser.parse_args()
    if not args.cover_xps:
        parser.error("Use --cover-xps only when the display can be reserved")
    out = grid(ROOT / "build/XPSTouch.app", args.rounds)
    args.save.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=2))
