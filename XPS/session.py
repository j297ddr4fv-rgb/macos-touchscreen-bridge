#!/usr/bin/python3
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""A user session owned by ms. No login agent and no listening sockets."""

import fcntl
import json
import os
import select
import signal
import subprocess as sp
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bridge as b  # noqa: E402
from input_guard import InputGuard  # noqa: E402

APP = HERE / "build/XPSTouch.app"
STATE = HERE / "run"
ACTIVE = STATE / "requested"
LOCK = STATE / "session.lock"
STATUS = STATE / "state.json"
LOG = STATE / "last.log"
stop_signal = False


class Stopped(Exception):
    pass


def write(path, value):
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(value, encoding="utf-8")
    tmp.replace(path)


def note(phase, detail="", **extra):
    write(
        STATUS,
        json.dumps(dict(phase=phase, detail=detail, time=time.time(), **extra), ensure_ascii=False),
    )


def state():
    try:
        return json.loads(STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def take():
    # The worker inherits this open file description. A stale lock file
    # never identifies a running process by itself.
    fd = LOCK.open("a")
    try:
        fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fd.close()
        return None
    return fd


def running():
    handle = take()
    if handle is None:
        return True
    handle.close()
    return False


def summary():
    obj = state()
    phase = obj.get("phase")
    if not running():
        if phase == "error":
            return "原生触摸已停止，" + obj.get("detail", "请检查连接")
        if phase == "emergency":
            return "原生触摸已紧急停用"
        return "原生触摸已关闭"
    if phase == "active":
        return f"原生触摸已开启，{b.PANEL}，累计 {obj.get('downs', 0)} 次按下，最多 {obj.get('peak', 0)} 指"
    if phase == "guard":
        if obj.get("detail") == "unavailable":
            return "暂时无法检查输入过滤器，已暂停原生触摸，等待检查恢复"
        return "Computer Use 保护中，原生触摸已暂停，输入交还 Moonlight，操作结束后自动恢复"
    if phase == "waiting":
        return "原生触摸等待全屏 Moonlight 就绪，请先抬起所有手指"
    if phase == "paused":
        return "已释放触摸屏，等待回到同一 Moonlight 窗口"
    if phase == "stopping":
        return "正在释放原生触摸"
    return "正在连接 XPS 触摸屏"


def cancelled(token):
    if stop_signal:
        return True
    try:
        return ACTIVE.read_text() != token
    except OSError:
        return True


def check(token):
    if cancelled(token):
        raise Stopped()


def signal_stop(*_):
    global stop_signal
    stop_signal = True


def wait_for_focus(token, client):
    note("paused")
    with b.remote("wait", client) as process:
        while True:
            check(token)
            if select.select([process.stdout], [], [], 0.20)[0]:
                s = process.stdout.readline(64)
                if s == b"ready\n":
                    return
                if s == b"ended\n":
                    raise Stopped()
                raise RuntimeError("等待串流窗口时雷电连接中断")


def wait_for_guard(token, guard):
    previous = None
    while guard.blocked(force=True):
        check(token)
        if guard.reason != previous:
            note("guard", guard.reason)
            print("native touch paused:", guard.reason, flush=True)
            previous = guard.reason
        time.sleep(0.18)
    if previous is not None:
        print("input filters clear; checking stream and fingers", flush=True)
    check(token)


def await_client(token, client):
    # The initial launch may take a few seconds. Once tied to a Moonlight
    # process, a switch to Linux is a pause, regardless of its duration.
    until = time.monotonic() + 25
    last_phase = None
    while True:
        check(token)
        q = b.probe()
        if q["focused"]:
            if client and client != q["client"]:
                raise Stopped()
            client = q["client"]
            if not q["contacts"]:
                return client
        elif client:
            wait_for_focus(token, client)
            last_phase = "paused"
            continue
        elif time.monotonic() > until:
            raise RuntimeError("未检测到前台全屏串流")
        if last_phase != "waiting":
            note("waiting")
            last_phase = "waiting"
        time.sleep(0.35)


def worker(token, fd):
    os.fstat(fd)
    signal.signal(signal.SIGTERM, signal_stop)
    signal.signal(signal.SIGINT, signal_stop)
    signal.signal(signal.SIGHUP, signal_stop)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    client = 0
    prior_down = prior_peak = 0
    try:
        check(token)
        b.target(b.status(APP))
        guard = InputGuard()
        while True:
            wait_for_guard(token, guard)
            client = await_client(token, client)
            check(token)
            if guard.blocked(force=True):
                continue
            note("binding")
            last_write = 0.0
            published = None

            def progress(n, active, peak, downs):
                nonlocal last_write, published
                counters = (prior_down + downs, max(peak, prior_peak))
                if counters == published:
                    return
                # Defer state-file writes until all fingers have lifted. A later
                # heartbeat publishes the final count even for very quick taps.
                if n == 0 or (not active and time.monotonic() - last_write > 0.25):
                    note("active", downs=counters[0], peak=counters[1])
                    last_write = time.monotonic()
                    published = counters

            with b.device(APP, True) as helper:
                check(token)
                if guard.blocked(force=True):
                    continue
                with b.remote("live", 0, expected_client=client) as source:
                    info, _ = b.relay(
                        source,
                        "live",
                        0,
                        helper,
                        cancelled=lambda: cancelled(token),
                        on_report=progress,
                        guard=guard,
                    )
                note("stopping")
                helper.stdin.close()
                code = helper.wait(timeout=3)
                if code == 11:
                    raise RuntimeError("Control + Option emergency stop")
                if code != 0:
                    raise RuntimeError(f"USB 触摸服务退出 ({code})")
                print(json.dumps(info), flush=True)
            prior_down += info["downs"]
            prior_peak = max(prior_peak, info["peak_contacts"])
            if info["reason"] in ("guard", "fingers"):
                continue
            if info["reason"] != "focus":
                break
            check(token)
            wait_for_focus(token, client)
    except Stopped:
        pass
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr, flush=True)
        if not cancelled(token):
            if "emergency stop" in str(e):
                note("emergency")
                return 0
            note("error", str(e)[:210])
            return 1
    finally:
        try:
            if ACTIVE.read_text() == token:
                ACTIVE.unlink()
        except OSError:
            pass
    note("off")
    return 0


def enable(auto):
    with (STATE / "command.lock").open("a") as command:
        fcntl.flock(command.fileno(), fcntl.LOCK_EX)
        handle = take()
        if handle is None:
            print(summary())
            return 0
        with handle:
            try:
                if not auto:
                    b.target(b.status(APP))
                b.check_route()
            except (RuntimeError, sp.SubprocessError, OSError) as e:
                print(f"扩展屏未就绪，未开启触摸。{e}", file=sys.stderr)
                return 1
            token = uuid.uuid4().hex
            note("starting")
            write(ACTIVE, token)
            with LOG.open("wb") as log:
                proc = sp.Popen(
                    [
                        "/usr/bin/python3",
                        "-IBu",
                        str(Path(__file__).resolve()),
                        "_session",
                        token,
                        str(handle.fileno()),
                    ],
                    stdin=sp.DEVNULL,
                    stdout=log,
                    stderr=sp.STDOUT,
                    pass_fds=(handle.fileno(),),
                    close_fds=True,
                    start_new_session=True,
                    cwd=HERE,
                )
    limit = time.monotonic() + (4.0 if auto else 30.0)
    while time.monotonic() < limit:
        if proc.poll() is not None or state().get("phase") in ("active", "paused", "guard"):
            break
        time.sleep(0.08)
    print(summary())
    return 0 if running() or state().get("phase") == "off" else 1


def disable(quiet=False):
    with (STATE / "command.lock").open("a") as command:
        fcntl.flock(command.fileno(), fcntl.LOCK_EX)
        try:
            ACTIVE.unlink()
        except FileNotFoundError:
            pass
        deadline = time.monotonic() + 9.5
        while running() and time.monotonic() < deadline:
            time.sleep(0.055)
        if running():
            print("已请求停止，仍在释放触摸设备。", file=sys.stderr)
            return 2
        note("off")
    if not quiet:
        print("原生触摸已关闭，视频串流保持原样")
    return 0


def main():
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    op = sys.argv[1] if len(sys.argv) > 1 else "status"
    if op == "_session" and len(sys.argv) == 4:
        return worker(sys.argv[2], int(sys.argv[3]))
    if op == "status":
        print(summary())
        return 0
    if op in ("off", "stop-quiet"):
        return disable(op == "stop-quiet")
    if op in ("on", "auto"):
        return enable(op == "auto")
    return 2


if __name__ == "__main__":
    sys.exit(main())
