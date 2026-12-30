#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Synthetic protocol latency. No real input device access. Four timestamps separate the remote work."""

import contextlib
import ctypes as c
import json
import math
import select
import shlex
import statistics
import struct
import subprocess as sp
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bridge as bridge  # noqa: E402

system = c.CDLL(None)
ticks = system.mach_absolute_time
ticks.restype = c.c_uint64
rate = (c.c_uint32 * 2)()
if system.mach_timebase_info(rate) != 0:
    raise RuntimeError("timebase unavailable")


def clock():
    return ticks() * rate[0] // rate[1]


def stats(values):
    if not values:
        return None
    a = sorted(values)
    return dict(
        n=len(a),
        mean=round(statistics.mean(a), 4),
        median=round(statistics.median(a), 4),
        p95=round(a[math.ceil(0.95 * len(a)) - 1], 4),
        p99=round(a[math.ceil(0.99 * len(a)) - 1], 4),
        maximum=round(a[-1], 4),
    )


# This test only generates events in memory, and runs under the desktop uid.
# Remote clock samples are taken at the start of the packet and before reply.
TEST = r"""
drop_privileges()
focus=Focus()
dev=Touch({47:(0,0,9),53:(0,0,3408),54:(0,0,2016)})
out=0
request=struct.Struct('<iiii')
while True:
    buf=b''
    while len(buf)<request.size:
        part=os.read(0,request.size-len(buf))
        if not part:raise SystemExit(0)
        buf+=part
    a=time.monotonic_ns()
    command,idx,x,y=request.unpack(buf)
    if command==0:
        write(struct.pack('<QQQQ',a,a,a,time.monotonic_ns()))
        continue
    for code,val in [(47,0),(57,idx),(53,x),(54,y),(48,30),(49,20)]:dev.apply(3,code,val)
    slots=dev.apply(0,0,0)
    b=time.monotonic_ns()
    if command==2 and focus.current() is None:
        raise RuntimeError("Moonlight not focused")
    c=time.monotonic_ns()
    packet=snapshot(out,slots)
    out+=1
    write(struct.pack('<QQQQ',a,b,c,time.monotonic_ns())+packet)
"""


@contextlib.contextmanager
def channel(capture=None):
    cfg = bridge.check_route()
    src = (capture or ROOT / "Linux/touch.py").read_text().split('if __name__ == "__main__":')[
        0
    ].encode() + TEST.encode()
    boot, src = bridge.payload(cfg, src)
    p = sp.Popen(
        bridge.ssh_command(cfg) + ["/usr/bin/python3 -IBu -c " + shlex.quote(boot)],
        stdin=sp.PIPE,
        stdout=sp.PIPE,
        bufsize=0,
    )
    try:
        bridge.send_all(p.stdin, src)

        def invoke(mode=0, ident=-1, x=0, y=0):
            raw = struct.pack("<iiii", mode, ident, x, y)
            start = clock()
            p.stdin.write(raw)
            size = 32 if mode == 0 else 160
            data = b""
            while len(data) < size:
                if not select.select([p.stdout], [], [], 3)[0]:
                    raise TimeoutError("No response")
                part = p.stdout.read(size - len(data))
                if not part:
                    raise IOError("channel stopped")
                data += part
            end = clock()
            a, b, c, d = struct.unpack_from("<QQQQ", data)
            result = dict(
                checked=mode == 2,
                start=start,
                mac=end,
                xps=a,
                roundtrip=(end - start) / 1e6,
                rtt=(end - start - d + a) / 1e6,
                offset=((start - a) + (end - d)) / 2,
                decode=(b - a) / 1e6,
                focus=(c - b) / 1e6,
                encode=(d - c) / 1e6,
            )
            if mode:
                return result, data[32:]
            return result

        invoke()
        yield invoke
    finally:
        bridge.clean(p)


def sync(invoke, n=40):
    measurements = [invoke() for _ in range(n)]
    fast = sorted(measurements, key=lambda v: v["rtt"])[:7]
    return statistics.median(r["offset"] for r in fast), max(r["rtt"] for r in fast) * 0.5


def performance(n):
    with channel() as call:
        off1, unc1 = sync(call)
        res = []
        for i in range(n):
            packet, _ = call(2 if not i % 4 else 1, 1, 1136, 1008)
            if i > 4:
                res.append(packet)
            time.sleep(0.008)
        off2, unc2 = sync(call)
    for seq, m in enumerate(res):
        m["upstream"] = (m["mac"] - m["xps"] - (off1 + (off2 - off1) * seq / len(res))) / 1e6
    return dict(
        unit="ms",
        clock_error_estimate_ms=round(max(unc1, unc2), 4),
        echo_network=stats([m["rtt"] for m in res]),
        decode=stats([m["decode"] for m in res]),
        encode=stats([m["encode"] for m in res]),
        check_focus=stats([m["focus"] for m in res if m["checked"]]),
        first_frame_estimate=stats([m["upstream"] for m in res if m["checked"]]),
        movement_estimate=stats([m["upstream"] for m in res if not m["checked"]]),
    )


if __name__ == "__main__":
    print(json.dumps(performance(600), indent=2))
