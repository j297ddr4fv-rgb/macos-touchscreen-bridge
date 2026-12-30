# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Detect Computer Use filters via Quartz metadata. Does not install an event tap."""
import ctypes as ct
import time


def intercepts(item):
    # The helper leaves a keyboard-only ViewBridge filter and a global
    # single-bit (21) hook after its target closes. Neither alone identified
    # an active control session in the A/B test. Do not block on observers.
    if not item.enabled or item.options & 1 or not item.mask:
        return False
    keyboard = (1 << 10) | (1 << 11) | (1 << 12)
    if not item.mask & ~keyboard:
        return False
    return item.target != 0 or item.mask != 1 << 21


# Definitions from CGEventTypes.h. Quartz returns tap metadata, not event contents.
class _Tap(ct.Structure):
    _fields_ = [
        ("tap_id", ct.c_uint32),
        ("stage", ct.c_uint32),
        ("options", ct.c_uint32),
        ("mask", ct.c_uint64),
        ("owner", ct.c_int32),
        ("target", ct.c_int32),
        ("enabled", ct.c_bool),
        ("min_latency", ct.c_float),
        ("average_latency", ct.c_float),
        ("max_latency", ct.c_float),
    ]


def computer_use(path):
    # Match the executable in the Computer Use helper, not the ChatGPT UI.
    return path.endswith(
        (
            "/Codex Computer Use.app/Contents/MacOS/SkyComputerUseService",
            "/ChatGPT Computer Use.app/Contents/MacOS/SkyComputerUseService",
        )
    )


class QuartzFilters:
    def __init__(self):
        self.cg = ct.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        self.proc = ct.CDLL("/usr/lib/libproc.dylib")
        self.entries = (_Tap * 128)()
        self.get_taps = self.cg.CGGetEventTapList
        self.get_taps.argtypes = (ct.c_uint32, ct.POINTER(_Tap), ct.POINTER(ct.c_uint32))
        self.get_taps.restype = ct.c_int32
        self.get_path = self.proc.proc_pidpath
        self.get_path.argtypes = (ct.c_int32, ct.c_void_p, ct.c_uint32)
        self.get_path.restype = ct.c_int
        self.buf = ct.create_string_buffer(4096)

    def path(self, pid):
        if pid <= 1 or self.get_path(pid, self.buf, len(self.buf)) <= 0:
            return ""
        return self.buf.value.decode("utf-8", errors="replace")

    def __call__(self):
        n = ct.c_uint32()
        while True:
            status = self.get_taps(len(self.entries), self.entries, ct.byref(n))
            if status:
                raise OSError(f"Quartz could not read event tap metadata ({status})")
            if n.value < len(self.entries):
                break
            if len(self.entries) >= 4096:
                raise OSError("Unexpected number of event filters")
            self.entries = (_Tap * (2 * len(self.entries)))()
        owners = set()
        for i in range(n.value):
            item = self.entries[i]
            # kCGEventTapOptionListenOnly=1; mere observers cannot filter.
            if not intercepts(item) or item.owner in owners:
                continue
            owners.add(item.owner)
            if computer_use(self.path(item.owner)):
                return True
        return False


class InputGuard:
    """Block immediately on a filter, release only after a quiet interval."""

    def __init__(self, sample=None, clock=time.monotonic):
        self.sample = QuartzFilters() if sample is None else sample
        self.clock = clock
        self.next_check = 0.0
        self.until = 0.0
        self.reason = ""

    def blocked(self, force=False):
        now = self.clock()
        if not force and now < self.next_check:
            return bool(self.reason)
        self.next_check = now + (0.15 if self.reason else 0.075)
        try:
            active = self.sample()
        except OSError:
            self.reason = "unavailable"
            self.until = now + 1
            return True
        if active:
            self.reason = "computer-use"
            self.until = now + 1
        elif now >= self.until:
            self.reason = ""
        return bool(self.reason)


if __name__ == "__main__":
    guard = InputGuard()
    print("paused" if guard.blocked(force=True) else "available", guard.reason)
