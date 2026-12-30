#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""XPS -> macOS native touch. Explicit modes, no network listeners or background install."""

import argparse
import fcntl
import ipaddress
import json
import os
import re
import select
import shlex
import signal
import statistics
import struct
import subprocess as sp
import sys
import time
from contextlib import contextmanager
from pathlib import Path

BASE = Path(__file__).resolve().parent
PANEL = "XPS-HEVC-60"
PROFILE = Path.home() / ".config/xps-touch/profile.json"
clock = time.monotonic


def read_profile(path=None):
    """Validate the local endpoint before contacting either machine."""
    if path is None:
        path = Path(os.environ.get("XPS_TOUCH_CONFIG", PROFILE)).expanduser()
    if not path.is_absolute():
        raise RuntimeError("XPS_TOUCH_CONFIG must be an absolute path")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RuntimeError(f"No profile at {path}. See profile.example.json.") from exc
    except ValueError as exc:
        raise RuntimeError("Invalid JSON in the XPS profile") from exc
    keys = {"ssh_host", "linux_address", "stream_address", "interface",
            "desktop_user", "moonlight_executable"}
    if (not isinstance(data, dict) or set(data) != keys or
            not all(isinstance(v, str) and v and v.isprintable() for v in data.values())):
        raise RuntimeError("Expected exactly the six string fields from profile.example.json")
    for key in ("linux_address", "stream_address"):
        try:
            addr = ipaddress.IPv4Address(data[key])
        except ValueError as exc:
            raise RuntimeError(f"Expected a numeric IPv4 address for {key}") from exc
        if (addr.is_loopback or addr.is_multicast or addr.is_unspecified or
                addr.is_reserved or str(addr) != data[key]):
            raise RuntimeError(f"Unexpected {key}")
    if data["linux_address"] == data["stream_address"]:
        raise RuntimeError("Use distinct Linux and Mac addresses")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", data["ssh_host"]):
        raise RuntimeError("Set ssh_host to one SSH config alias, without a username or options")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,14}", data["interface"]):
        raise RuntimeError("Invalid route interface")
    if (not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", data["desktop_user"])
            or data["desktop_user"] == "root"):
        raise RuntimeError("Configure a non-root Linux desktop user")
    program = Path(data["moonlight_executable"])
    if not program.is_absolute() or not program.name or ".." in program.parts:
        raise RuntimeError("Set moonlight_executable to the absolute executable path from /proc")
    return data


def check_route():
    cfg = read_profile()
    raw = sp.check_output(
        ["/sbin/route", "-n", "get", cfg["linux_address"]], text=True, timeout=3
    )
    interfaces = [line.partition(":")[2].strip() for line in raw.splitlines()
                  if line.strip().startswith("interface:")]
    if interfaces != [cfg["interface"]]:
        raise RuntimeError("Linux endpoint does not use the configured Thunderbolt interface")
    return cfg


def ssh_command(cfg):
    opts = [
        "Hostname=" + cfg["linux_address"], "BatchMode=yes", "StrictHostKeyChecking=yes",
        "IdentitiesOnly=yes", "ConnectTimeout=4", "ServerAliveInterval=2",
        "ServerAliveCountMax=1", "ClearAllForwardings=yes", "ForwardAgent=no",
        "ControlMaster=no", "ControlPath=none", "ProxyCommand=none", "ProxyJump=none",
    ]
    return ["/usr/bin/ssh", "-T", "-4", *["-o" + v for v in opts], cfg["ssh_host"]]


def executable(app):
    return str(app / "Contents/MacOS/XPSTouch")


def status(app):
    raw = sp.check_output([executable(app), "--status"], timeout=4)
    s = json.loads(raw)
    if s.get("protocol") != 1:
        raise RuntimeError("Unsupported helper")
    return s


def target(s):
    screens = [x for x in s["screens"] if x["name"] == PANEL]
    if len(screens) != 1:
        raise RuntimeError("Expected exactly one XPS-HEVC-60")
    x = screens[0]
    if (
        not x["active"]
        or x["main"]
        or x["mirrored"]
        or (x["width"], x["height"], x["scale"]) != (1440, 900, 2)
        or len(x["uuid"]) != 36
    ):
        raise RuntimeError("Unexpected XPS display configuration")
    return x


def safe_match(before, after, sid, log):
    a, b = target(before), target(after)
    if a["uuid"] != b["uuid"] or a["id"] != b["id"] or not b["caps"] & 1:
        return False

    # On 27.0 the capability bit can be global. Verify the *specific* sender
    # and display using BackBoard's attachment record, not just NSScreen.
    def other(info):
        return {s["uuid"]: s["id"] for s in info["screens"] if s["name"] != PANEL}

    if other(before) != other(after) or not sid:
        return False
    matches = [
        s for s in after["services"] if (s["page"], s["usage"]) == (13, 4) and s["registry"] == sid
    ]
    if len(matches) != 1 or len(after["services"]) != 1:
        return False
    uuid = b["uuid"].upper()
    if matches[0]["uuid"] and matches[0]["uuid"].upper() != uuid:
        return False
    for record in log.splitlines():
        row = record.upper()
        if (
            "DIGITIZER ATTACHED" in row
            and "NAME: XPS DIRECT TOUCH;" in row
            and "TRANSPORT: USB;" in row
            and "SERVICESTATUS: MATCHED" in row
            and f"SENDERID: 0X{sid:X};" in row
            and f"DISPLAYUUID: {uuid};" in row
        ):
            return True
    return False


def binding_log():
    pred = 'process=="WindowServer" AND eventMessage CONTAINS "XPS Direct Touch" AND eventMessage CONTAINS "digitizer attached"'
    return sp.check_output(
        ["/usr/bin/log", "show", "--last", "15s", "--style", "compact", "--predicate", pred],
        timeout=4,
        text=True,
    )


def clean(p):
    if p.stdin and not p.stdin.closed:
        try:
            p.stdin.close()
        except BrokenPipeError:
            pass
    try:
        p.wait(timeout=1)
    except sp.TimeoutExpired:
        p.terminate()
        try:
            p.wait(timeout=2)
        except sp.TimeoutExpired:
            p.kill()
            p.wait()
    if p.stdout:
        p.stdout.close()


def payload(cfg, source):
    # The source is bundled by the Mac. Profile data is read as JSON, never
    # interpolated into shell commands or Python code. Read exactly this many
    # bytes so the next byte on stdin is the first protocol heartbeat.
    client = {key: cfg[key] for key in ("desktop_user", "stream_address", "moonlight_executable")}
    body = json.dumps(client).encode("ascii") + b"\n" + source
    start = (
        "import json,os\nraw=bytearray()\n"
        f"while len(raw)<{len(body)}:\n block=os.read(0,{len(body)}-len(raw))\n"
        " if not block:raise EOFError()\n raw.extend(block)\n"
        "settings,src=raw.split(b'\\n',1)\n"
        "exec(compile(src,'<xps-touch>','exec'),"
        "{'__name__':'__main__','XPS_PROFILE':json.loads(settings)})"
    )
    return start, body


@contextmanager
def remote(mode, seconds, *, expected_client=0):
    cfg = check_route()
    start, source = payload(cfg, (BASE / "Linux/touch.py").read_bytes())
    command = ["/usr/bin/python3", "-IBu", "-c", start, mode, str(float(seconds)),
               str(int(expected_client))]
    cmd = ssh_command(cfg) + [shlex.join(command)]
    p = sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)
    try:
        send_all(p.stdin, source)
        yield p
    finally:
        clean(p)


def send_all(pipe, data):
    while data:
        count = pipe.write(data)
        if not count:
            raise BrokenPipeError("output stalled")
        data = data[count:]


def read_line(p, seconds=5):
    if not select.select([p.stdout], [], [], seconds)[0]:
        raise TimeoutError("no response")
    raw = p.stdout.readline(16384)
    if not raw:
        raise RuntimeError(f"helper or SSH closed ({p.poll()})")
    return json.loads(raw)


def probe():
    with remote("probe", 1) as p:
        q = read_line(p, 8)
        if p.wait(timeout=2) != 0:
            raise RuntimeError("ELAN probe failed")
        return q


def echo(n):
    with remote("echo", 5) as p:
        samples = []
        for i in range(n + 3):
            start = time.perf_counter_ns()
            send_all(p.stdin, b"t")
            if not select.select([p.stdout], [], [], 5)[0] or p.stdout.read(1) != b"t":
                raise RuntimeError("echo failed")
            if i >= 3:
                samples.append((time.perf_counter_ns() - start) / 1e6)
            time.sleep(0.006)
        samples.sort()
        return dict(
            samples=n,
            median_ms=round(statistics.median(samples), 3),
            p95_ms=round(samples[int(n * 0.95) - 1], 3),
            max_ms=round(samples[-1], 3),
        )


@contextmanager
def attachment_stream():
    # Some WindowServer records are visible live but absent even from log show --last 15s.
    pred = ('process == "WindowServer" AND subsystem == "com.apple.BackBoard" '
            'AND category == "TouchEvents" AND eventMessage CONTAINS "digitizer attached" '
            'AND eventMessage CONTAINS "XPS Direct Touch"')
    try:
        watcher = sp.Popen(
            ["/usr/bin/log", "stream", "--timeout", "10s", "--style", "compact",
             "--predicate", pred], stdin=sp.DEVNULL, stdout=sp.PIPE, bufsize=0,
        )
    except OSError:
        yield None
        return
    try:
        # Give logd time to subscribe before the USB service is created.
        select.select([watcher.stdout], [], [], 0.4)
        time.sleep(0.15)
        yield watcher.stdout
    finally:
        if watcher.poll() is None:
            watcher.terminate()
        clean(watcher)


def verify_attachment(app, before, sid, stream):
    data = bytearray()
    deadline = clock() + 1.5
    while stream is not None and clock() < deadline and len(data) < 65536:
        if not select.select([stream], [], [], max(0, deadline - clock()))[0]:
            break
        chunk = os.read(stream.fileno(), 8192)
        if not chunk:
            break
        data.extend(chunk)
        lines = data.rpartition(b"\n")[0].decode("utf-8", errors="replace")
        if f"SENDERID: 0X{sid:X};" not in lines.upper():
            continue
        for _ in range(3):
            if safe_match(before, status(app), sid, lines):
                return "live"
            time.sleep(0.1)
    # Preserve the original history check when the subscription is unavailable.
    for _ in range(3):
        records = binding_log()
        if safe_match(before, status(app), sid, records):
            return "history"
        time.sleep(0.1)
    raise RuntimeError("无法从实时或历史日志确认 XPS 触摸屏绑定，已阻止输入。")


@contextmanager
def device(app, live):
    # The USB host is local. Remote data cannot select a target or device type.
    lock = open(BASE / "build/session.lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    s = status(app)
    old = target(s)
    if s["services"] or old["caps"]:
        raise RuntimeError("Touch service already present")
    cmd = ["/usr/bin/sudo", "-n", executable(app), "--serve" if live else "--attach"]
    p = None
    try:
        with attachment_stream() as events:
            p = sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE, bufsize=0)
            ready = read_line(p)
            if not ready.get("ready") or ready["target"]["uuid"] != old["uuid"]:
                raise RuntimeError(f"binding rejected {ready}")
            sid = ready["registry"]
            source = verify_attachment(app, s, sid, events)
        if p.poll() is not None:
            raise RuntimeError("USB helper exited before input could start")
        print(
            f"BackBoard confirmed ({source}): {PANEL}, HID 13/4",
            flush=True,
        )
        yield p
    finally:
        if p is not None:
            clean(p)
        lock.close()
        for _ in range(6):
            time.sleep(0.15)
            restored = status(app)
            if not restored["services"] and all(
                a["caps"] == old["caps"] for a in restored["screens"] if a["name"] == PANEL
            ):
                break
        else:
            print("Warning: incomplete detach", file=sys.stderr)


def relay(p, mode, seconds, helper=None, *, cancelled=None, on_report=None, guard=None):
    next_ping = 0
    start = last = clock()
    n = peak = downs = 0
    prev = set()
    pending = b""
    data = bytearray()
    def finish(reason):
        return dict(mode=mode, frames=n, peak_contacts=peak, downs=downs,
                    seconds=round(clock()-start, 3), reason=reason), data

    while True:
        now = clock()
        if cancelled and cancelled():
            return finish("stopped")
        if guard and guard.blocked():
            return finish("guard")
        if (seconds > 0 and now - start > seconds + 6) or now - last > (0.50 if n else 5):
            raise TimeoutError("touch stream stalled")
        if helper and helper.poll() is not None:
            if helper.returncode == 11:
                raise RuntimeError("Control + Option emergency stop")
            raise RuntimeError(f"HID helper closed ({helper.returncode})")
        if mode != "simulate" and now >= next_ping:
            if not select.select([], [p.stdin], [], 0)[1]:
                raise TimeoutError("upstream stalled")
            try:
                send_all(p.stdin, b".")
            except BrokenPipeError:
                # SSH may finish a pre-grab pause before the first heartbeat.
                # Check its exit status below; never replay buffered input.
                break
            next_ping = now + 0.10
        if not select.select([p.stdout], [], [], 0.025)[0]:
            continue
        part = os.read(p.stdout.fileno(), 128 * 64)
        if not part:
            break
        pending += part
        if mode == "live" and len(pending) > 128 * 12:
            raise RuntimeError("stale input backlog")
        while len(pending) >= 128:
            chunk, pending = pending[:128], pending[128:]
            if struct.unpack_from("<4sI", chunk) != (b"XT01", n):
                raise RuntimeError("stream out of sequence")
            current = {
                (i, t)
                for i, (t, x, y, w, h) in enumerate(struct.iter_unpack("<iHHHH", chunk[8:]))
                if t >= 0
            }
            # New fingers need a fresh decision, including when two frames
            # arrive in the same read. Never emit a held frame on resume.
            if guard and guard.blocked(force=bool(current - prev)):
                return finish("guard")
            if helper:
                if not select.select([], [helper.stdin], [], 0.02)[1]:
                    raise TimeoutError("helper stalled")
                send_all(helper.stdin, chunk)
            if mode == "simulate":
                data.extend(chunk)
            downs += len(current - prev)
            if on_report:
                on_report(n, len(current), max(peak, len(current)), downs)
            elif mode == "live" and (n == 0 or (bool(prev) and not current) or len(current) > peak):
                print(
                    f"active: frame={n} contacts={len(current)} peak={max(peak, len(current))} total_down={downs}",
                    flush=True,
                )
            prev = current
            peak = max(peak, len(current))
            n += 1
            last = clock()
    code = p.wait(timeout=2)
    if not pending and mode == "live":
        if code == 42:
            return finish("focus")
        if code == 43 and not n:
            return finish("fingers")
    if pending or not n or code != 0:
        raise RuntimeError(f"incomplete stream ({code})")
    return finish("completed")


def run(args):
    mode = args.mode
    if mode == "check-config":
        read_profile()
        print("Profile format OK. No network or device access.")
        return
    app = (BASE / "build/XPSTouch.app").resolve()
    if mode in ("live", "attach"):
        if mode == "live":
            # Match the supervisor's protection in the standalone smoke test.
            sys.path.insert(0, str(BASE))
            from input_guard import InputGuard
            guard = InputGuard()
            if guard.blocked(force=True):
                raise RuntimeError("Input guard active")
            result = probe()
            if not result["focused"] or result["contacts"]:
                raise RuntimeError(
                    "Focus full-screen Moonlight and lift all fingers before starting"
                )
        with device(app, mode == "live") as h:
            if mode == "attach":
                time.sleep(1)
                return
            with remote(mode, args.seconds, expected_client=result["client"]) as p:
                result, _ = relay(p, mode, args.seconds, h, guard=guard)
                print(json.dumps(result))
            h.stdin.close()
            if h.wait(timeout=3) != 0:
                raise RuntimeError("HID stream stopped")
        return
    if mode == "probe":
        panel = next((s for s in status(app)["screens"] if s["name"] == PANEL), None)
        if panel:
            panel = {k: v for k, v in panel.items() if k not in {"uuid", "id"}}
        linux = probe()
        for field in ("client", "uid"):
            linux.pop(field, None)
        print(json.dumps(dict(screen=panel, linux=linux, ssh_round_trip=echo(100)), indent=2))
        return
    with remote(mode, args.seconds) as p:
        result, data = relay(p, mode, args.seconds)
    if mode == "simulate":
        if len(data) != int(args.seconds * 120) * 128 or result["peak_contacts"] != 10:
            raise RuntimeError("simulated stream incomplete")
        reports = sp.check_output([executable(app), "--pack"], input=bytes(data), timeout=10)
        if len(reports) % 102 or reports[-1] != 0 or max(reports[101::102]) != 10:
            raise RuntimeError("simulated HID report invalid")
        result.update(hid_reports=len(reports) // 102, output="memory only")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["check-config", "probe", "simulate", "observe", "attach", "live"])
    cli.add_argument("--seconds", type=int, default=10)
    args = cli.parse_args()
    if not 1 <= args.seconds <= (14400 if args.mode == "live" else 300):
        cli.error("invalid duration")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        run(args)
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, RuntimeError, ValueError, sp.SubprocessError) as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
