# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read only the Dell's internal ELAN touchscreen. Uses the desktop’s existing PyGObject for two read-only GNOME queries."""

import array
import fcntl
import json
import math
import os
import pwd
import select
import struct
import sys
import time
from pathlib import Path

EV = struct.Struct("@llHHi")
SLOT = struct.Struct("<iHHHH")
EMPTY = (-1, 0, 0, 0, 0)
AXES = (0x2F, 0x35, 0x36, 0x39, 0x30, 0x31)
MAX = 32767
COUNT = 10
MONO = time.monotonic
PROFILE = globals().get("XPS_PROFILE", {})


def snapshot(seq, slots):
    if len(slots) != COUNT:
        raise ValueError("wrong slot count")
    return struct.pack("<4sI", b"XT01", seq & 0xFFFFFFFF) + b"".join(SLOT.pack(*s) for s in slots)


def scaled(v, lo, hi):
    if hi <= lo:
        raise ValueError("invalid axis")
    return min(MAX, max(0, ((v - lo) * MAX + (hi - lo) // 2) // (hi - lo)))


def panel_axis(value, lo, hi, points):
    """Quantize once at the target’s 2x scale and keep both edges on the panel."""
    span = hi - lo
    if span <= 0:
        raise ValueError("invalid panel axis")
    # Mac applies a factor of 1/2. Even wire codes avoid a second tie rounding.
    nearest = ((value - lo) * MAX + span) // (2 * span)
    edge = (points - 1) * MAX // (2 * points)
    return min(edge, max(0, nearest)) * 2


class Touch:
    def __init__(self, axes):
        self.axes = axes
        self.slots = [{} for _ in range(COUNT)]
        self.slot = axes[47][0]
        self.dropped = False

    def apply(self, typ, code, value):
        if (typ, code) == (0, 3):  # SYN_DROPPED: never continue from partial state
            self.dropped = True
            self.slots = [{} for _ in range(COUNT)]
            return None
        if (typ, code) == (0, 0):
            if self.dropped:
                raise IOError("SYN_DROPPED: end session to avoid stale contacts")
            return [self.normalized(s) for s in self.slots]
        if typ != 3 or self.dropped:
            return None
        if code == 47:
            if not 0 <= value < COUNT:
                raise ValueError("invalid slot")
            self.slot = value
        elif code in AXES:
            # Linux may elide an unchanged axis even on a new tracking ID.
            self.slots[self.slot][code] = value
        return None

    def normalized(self, s):
        track = s.get(57, -1)
        if track < 0:
            return EMPTY
        x = panel_axis(s[53], *self.axes[53][1:3], 1440)
        y = panel_axis(s[54], *self.axes[54][1:3], 900)
        # Contact width and height are approximated from MT_MAJOR/MINOR.
        # Do not invent pressure or pretend this is a stylus.
        w = max(1, min(4096, scaled(s.get(48, 0), 0, self.axes[53][2]) or 300))
        h = max(1, min(4096, scaled(s.get(49, 0), 0, self.axes[54][2]) or 300))
        return track, x, y, w, h


def mt_values(fd, code):
    v = array.array("i", [code] + [0] * COUNT)
    fcntl.ioctl(fd, 0x8000450A | (len(v) * v.itemsize << 16), v, True)
    return v[1:]


def open_panel():
    candidates = []
    for path in Path("/sys/class/input").glob("event*/device"):
        if (path / "name").read_text().strip() != "ELAN900C:00 04F3:4216":
            continue
        if not int((path / "properties").read_text().split()[-1], 16) & 2:
            continue
        candidates.append("/dev/input/" + path.parent.name)
    if len(candidates) != 1:
        raise OSError("expected exactly one direct ELAN900C touchscreen")
    fd = os.open(candidates[0], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    ids = struct.unpack("HHHH", fcntl.ioctl(fd, 0x80084502, bytes(8)))
    if ids[:3] != (0x18, 0x04F3, 0x4216):
        raise OSError("input device changed")
    axes = {a: struct.unpack("iiiiii", fcntl.ioctl(fd, 0x80184540 + a, bytes(24))) for a in AXES}
    if axes[47][1:3] != (0, 9) or not 0 <= axes[47][0] < COUNT:
        raise OSError("unexpected slot range")
    if any(axes[a][1] >= axes[a][2] for a in (53, 54)):
        raise OSError("unexpected digitizer bounds")
    return fd, axes, candidates[0]


def drop_privileges():
    try:
        user = pwd.getpwnam(PROFILE["desktop_user"])
    except KeyError as exc:
        raise PermissionError("Configured desktop user not found") from exc
    if user.pw_uid == 0:
        raise PermissionError("A non-root desktop account is required")
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
    if os.getuid() != user.pw_uid or os.geteuid() != user.pw_uid:
        raise PermissionError("cannot run as desktop user")
    runtime = f"/run/user/{user.pw_uid}"
    os.environ.update(
        HOME=user.pw_dir,
        USER=user.pw_name,
        XDG_RUNTIME_DIR=runtime,
        DBUS_SESSION_BUS_ADDRESS=f"unix:path={runtime}/bus",
    )


class Focus:
    def __init__(self):
        from gi.repository import Gio, GLib

        self.Gio = Gio
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.context = GLib.MainContext.new()

    def _query(self):
        # GNOME Shell serves both read-only methods. Issue them concurrently
        # on one connection, with a private loop, and wait for both replies.
        # An error, timeout or missing reply is never treated as an unlocked screen.
        calls = (
            ("/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", "GetActive"),
            ("/org/gnome/Shell/Extensions/XPSTouch", "org.gnome.Shell.Extensions.XPSTouch", "GetFocus"),
        )
        pending = object()
        values = [pending, pending]

        def receive(connection, result, i):
            try:
                values[i] = connection.call_finish(result).unpack()[0]
            except Exception:
                values[i] = "unavailable"

        self.context.push_thread_default()
        try:
            for i, (path, interface, name) in enumerate(calls):
                self.bus.call(
                    "org.gnome.Shell",
                    path,
                    interface,
                    name,
                    None,
                    None,
                    self.Gio.DBusCallFlags.NO_AUTO_START,
                    120,
                    None,
                    receive,
                    i,
                )
            while pending in values:
                self.context.iteration(True)
        finally:
            self.context.pop_thread_default()
        return values

    def current(self):
        try:
            locked, data = self._query()
            if locked is not False:
                return None
            if not data:
                return None
            state = json.loads(data)
            if state.get("wm_class") != "com.moonlight_stream.Moonlight":
                return None
            pid = state["pid"]
            if (type(pid) is not int or pid <= 1 or state.get("fullscreen") is not True
                    or not isinstance(state.get("window_id"), str) or not state["window_id"]):
                return None
            proc = Path("/proc") / str(pid)
            if proc.stat().st_uid != os.geteuid():
                return None
            exe = str((proc / "exe").readlink())
            args = (proc / "cmdline").read_bytes().split(b"\0")
            if (
                exe != PROFILE["moonlight_executable"]
                or args[1:4] != [b"stream", PROFILE["stream_address"].encode("ascii"), b"Desktop"]
                or args.count(b"--resolution") != 1 or args.count(b"--display-mode") != 1
                or args[args.index(b"--resolution") + 1] != b"2880x1800"
                or args[args.index(b"--display-mode") + 1] != b"fullscreen"
            ):
                return None
            return pid, state["window_id"]
        except Exception:
            return None


def seed(fd, axes):
    obj = Touch(axes)
    for code in AXES[1:]:
        for slot, val in zip(obj.slots, mt_values(fd, code)):
            slot[code] = val
    return obj


def write(data):
    if os.write(1, data) != len(data):
        raise IOError("short write")


def simulate(n):
    # Replay through the same event decoder without ever grabbing or writing input devices.
    axes = {47: (0, 0, 9), 53: (0, 0, 3408), 54: (0, 0, 2016)}
    dev = Touch(axes)
    start = MONO()
    for i in range(n):
        points = 1 if i < n // 4 else 2 if i < n // 2 else 10
        if i in (n // 4 - 1, n // 2 - 1, n - 1):
            points = 0
        for j in range(COUNT):
            dev.apply(3, 47, j)
            dev.apply(3, 57, 32000 + j if j < points else -1)
            dev.apply(3, 53, round(1704 + 1500 * math.cos(i * 0.024 + j * 0.57)))
            dev.apply(3, 54, round(1008 + 920 * math.sin(i * 0.024 + j * 0.57)))
            dev.apply(3, 48, 37)
            dev.apply(3, 49, 28)
        write(snapshot(i, dev.apply(0, 0, 0)))
        time.sleep(max(0, start + (i + 1) / 120 - MONO()))


# The Mac supervisor treats these as clean, retryable pauses even if no
# snapshot has been written. All transport and device errors stay distinct.
FOCUS_LOST = 42
FINGERS_DOWN = 43


def main(mode, seconds, expected_client=0):
    if mode == "simulate":
        drop_privileges()
        simulate(int(seconds * 120))
        return
    if mode == "wait":
        # No input fd while Linux is foreground. Resume only this same
        # streaming client, never a different program or a restarted stream.
        drop_privileges()
        focus = Focus()
        pid = int(seconds)
        token = f"/proc/{pid}/exe"
        candidate = None
        while pid > 1:
            try:
                if os.readlink(token) != PROFILE["moonlight_executable"]:
                    break
            except OSError:
                break
            current = focus.current()
            if current and current[0] == pid:
                if current == candidate:
                    print("ready")
                    return
                candidate = current
            else:
                candidate = None
            # Avoid repeatedly publishing USB devices on brief focus changes.
            delay = 0.2 if candidate else 0.45
            if select.select([0], [], [], delay)[0] and not os.read(0, 128):
                return
        print("ended")
        return
    if mode == "echo":
        drop_privileges()
        while True:
            v = os.read(0, 1)
            if not v:
                break
            write(v)
        return
    if mode not in ("probe", "observe", "live"):
        raise ValueError("invalid mode")
    fd, axes, node = open_panel()
    drop_privileges()
    focus = Focus()
    initial = focus.current()
    if mode == "probe":
        dev = seed(fd, axes)
        print(
            json.dumps(
                dict(
                    node=node,
                    uid=os.geteuid(),
                    focused=bool(initial),
                    bounds=[axes[a][1:3] for a in (53, 54)],
                    slots=COUNT,
                    contacts=sum(s[57] >= 0 for s in dev.slots),
                    exclusive=False,
                    client=initial[0] if initial else 0,
                )
            )
        )
        return
    live = mode == "live"
    grabbed = False
    try:
        if live and (initial is None or (expected_client and initial[0] != expected_client)):
            raise SystemExit(FOCUS_LOST)
        os.set_blocking(1, False)
        if live:
            if not select.select([0], [], [], 1)[0] or not os.read(0, 128):
                raise RuntimeError("no link heartbeat")
            if focus.current() != initial:
                raise SystemExit(FOCUS_LOST)
            if any(v >= 0 for v in mt_values(fd, 57)):
                raise SystemExit(FINGERS_DOWN)
            fcntl.ioctl(fd, 0x40044590, 1)  # EVIOCGRAB, touchscreen fd only
            grabbed = True
        dev = seed(fd, axes)
        if live and any(s[57] >= 0 for s in dev.slots):
            raise SystemExit(FINGERS_DOWN)
        seq = 0
        started = last_ping = last_focus = MONO()
        last_write = 0
        was_down = False
        while (live and seconds == 0) or MONO() - started < seconds:
            now = MONO()
            if now - last_ping > 0.65:
                raise TimeoutError("Mac stopped responding")
            if live and now - last_focus >= 0.07:
                if focus.current() != initial:
                    raise SystemExit(FOCUS_LOST)
                last_focus = now
            ready = select.select([fd, 0], [], [], 0.02)[0]
            if 0 in ready:
                if not os.read(0, 128):
                    break
                last_ping = MONO()
            if fd in ready:
                try:
                    data = os.read(fd, EV.size * 256)
                except BlockingIOError:
                    continue
                if not data:
                    raise OSError("touchscreen detached")
                for _, _, typ, code, val in EV.iter_unpack(data):
                    frame = dev.apply(typ, code, val)
                    if frame is not None:
                        down = any(s[0] >= 0 for s in frame)
                        if live and down and not was_down and focus.current() != initial:
                            raise SystemExit(FOCUS_LOST)
                        was_down = down
                        write(snapshot(seq, frame))
                        seq += 1
                        last_write = MONO()
            if MONO() - last_write > 0.1:
                write(snapshot(seq, [dev.normalized(s) for s in dev.slots]))
                seq += 1
                last_write = MONO()
    finally:
        if grabbed:
            fcntl.ioctl(fd, 0x40044590, 0)
        os.close(fd)


if __name__ == "__main__":
    try:
        main(sys.argv[1], float(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 0)
    except (OSError, RuntimeError, ValueError) as e:
        print("XPS:", e, file=sys.stderr)
        raise SystemExit(1)
