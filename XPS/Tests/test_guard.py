# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""No real HID input, GUI calls, network access, or root required."""

import contextlib
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bridge as b  # noqa: E402
from Linux import touch as t  # noqa: E402


class Guard(unittest.TestCase):
    def environment(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        fd = 45
        axes = {47: (0, 0, 9), 53: (0, 0, 3408), 54: (0, 0, 2016)}
        self.nodes = []

        def patch(obj, k, **args):
            return stack.enter_context(mock.patch.object(obj, k, **args))

        patch(t, "open_panel", return_value=(fd, axes, "/dev/input/mock"))
        patch(t, "drop_privileges")
        sample = t.Touch(axes)
        for s in sample.slots:
            s.update({57: -1, 53: 0, 54: 0})
        self.seed = patch(t, "seed", return_value=sample)
        self.focus = patch(t, "Focus").return_value
        self.focus.current.return_value = (122, "x")
        self.mt = patch(t, "mt_values", return_value=[-1] * 10)
        self.ioctl = patch(
            t.fcntl, "ioctl", side_effect=lambda fd, op, v: self.nodes.append((fd, op, v))
        )
        patch(t.os, "set_blocking")
        self.closed = patch(t.os, "close")
        self.read = patch(t.os, "read", return_value=b".")
        self.select = patch(t.select, "select", return_value=([0], [], []))
        self.write = patch(t, "write")
        self.clock = patch(t, "MONO", return_value=1.0)

    def test_inactive_window(self):
        self.environment()
        self.focus.current.return_value = None
        with self.assertRaises(SystemExit) as error:
            t.main("live", 1)
        self.assertEqual(error.exception.code, 42)
        self.assertEqual(self.nodes, [])
        self.closed.assert_called_once_with(45)

    def test_focus_lost_during_setup(self):
        self.environment()
        self.focus.current.side_effect = [(122, "x"), None]
        with self.assertRaises(SystemExit) as error:
            t.main("live", 1, 122)
        self.assertEqual(error.exception.code, 42)
        self.assertFalse(self.nodes)
        self.closed.assert_called_once_with(45)
        self.write.assert_not_called()

    def test_different_client_never_grabbed(self):
        self.environment()
        with self.assertRaises(SystemExit) as error:
            t.main("live", 0, 777)
        self.assertEqual(error.exception.code, 42)
        self.assertFalse(self.nodes)
        self.write.assert_not_called()
        self.closed.assert_called_once_with(45)

    def test_wait_for_stable_foreground(self):
        self.environment()
        self.focus.current.side_effect=[(122, "x"), None, (122, "x"), (122, "y"), (122, "y")]
        self.select.return_value = ([], [], [])
        with mock.patch.dict(t.PROFILE, moonlight_executable="/usr/bin/moonlight"), \
                mock.patch.object(t.os, "readlink", return_value="/usr/bin/moonlight"), \
                mock.patch("builtins.print") as answer:
            t.main("wait",122)
        answer.assert_called_once_with("ready")
        self.assertEqual(self.focus.current.call_count,5)
        self.assertFalse(self.nodes)
        self.assertFalse(self.closed.called)


    def test_finger_down_before_grab(self):
        self.environment()
        self.mt.return_value = [2] + [-1] * 9
        with self.assertRaises(SystemExit) as e:
            t.main("live", 1)
        self.assertEqual(e.exception.code, 43)
        self.assertFalse(self.nodes)
        self.closed.assert_called_once_with(45)

    def test_finger_down_during_grab(self):
        self.environment()
        self.seed.return_value.slots[0][57] = 8
        with self.assertRaises(SystemExit) as e:
            t.main("live", 1)
        self.assertEqual(e.exception.code, 43)
        self.assertEqual(self.nodes, [(45, 0x40044590, 1), (45, 0x40044590, 0)])
        self.write.assert_not_called()

    def test_watchdog(self):
        self.environment()
        self.clock.side_effect = [0, 0.90]
        with self.assertRaises(TimeoutError):
            t.main("live", 0)
        self.assertEqual([n[-1] for n in self.nodes], [1, 0])
        self.closed.assert_called_once_with(45)

    def test_eof(self):
        self.environment()
        self.read.side_effect = [b".", b""]
        t.main("live", 0)
        self.assertEqual([n[-1] for n in self.nodes], [1, 0])
        self.write.assert_not_called()

    def test_focus_lost(self):
        self.environment()
        self.clock.side_effect = [0, 0.09]
        self.focus.current.side_effect = [(1, "x"), (1, "x"), (1, "y")]
        with self.assertRaises(SystemExit) as e:
            t.main("live", 0)
        self.assertEqual(e.exception.code, 42)
        self.assertEqual([n[-1] for n in self.nodes], [1, 0])
        self.write.assert_not_called()

    def test_no_forward_after_focus_loss_on_contact(self):
        self.environment()
        self.clock.side_effect = [0, 0.015]
        self.focus.current.side_effect = [(1, "x"), (1, "x"), None]
        self.select.side_effect = [([0], [], []), ([45], [], [])]
        data = t.EV.pack(0, 0, 3, 57, 123) + t.EV.pack(0, 0, 0, 0, 0)
        self.read.side_effect = [b".", data]
        with self.assertRaises(SystemExit) as e:
            t.main("live", 0)
        self.assertEqual(e.exception.code, 42)
        self.assertEqual([n[-1] for n in self.nodes], [1, 0])
        self.write.assert_not_called()


class GNOME(unittest.TestCase):
    def test_lock_or_bad_reply(self):
        obj = object.__new__(t.Focus)
        for answer in [
            (True, "{}"),
            (None, "{}"),
            ("unavailable", "{}"),
            (False, ""),
            (False, "unavailable"),
            (False, '{"wm_class":"other"}'),
        ]:
            with mock.patch.object(obj, "_query", return_value=answer):
                self.assertIsNone(obj.current())

    def test_both_replies_mandatory(self):
        obj = object.__new__(t.Focus)
        obj.Gio = mock.MagicMock()
        obj.bus = mock.MagicMock()
        obj.context = mock.MagicMock()
        callbacks = []
        obj.bus.call.side_effect = lambda *args: callbacks.append((args[-2], args[-1]))

        def dispatch(_blocking):
            cb, i = callbacks.pop()
            conn = mock.Mock()
            if i:
                conn.call_finish.return_value.unpack.return_value = ("focus",)
            else:
                conn.call_finish.side_effect = TimeoutError()
            cb(conn, None, i)

        obj.context.iteration.side_effect = dispatch
        self.assertEqual(obj._query(), ["unavailable", "focus"])
        self.assertEqual(obj.bus.call.call_count, 2)
        self.assertEqual(obj.context.iteration.call_count, 2)
        obj.context.pop_thread_default.assert_called_once()


class Frames(unittest.TestCase):
    def relay(self, payload, mode="simulate"):
        code = "import sys,time; b=bytes.fromhex(sys.argv[1]); sys.stdout.buffer.write(b[:17]);sys.stdout.flush();time.sleep(.02);sys.stdout.buffer.write(b[17:])"
        p = subprocess.Popen(
            [sys.executable, "-IBc", code, payload.hex()],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        try:
            return b.relay(p, mode, 1)
        finally:
            b.clean(p)

    def end_stream(self, rc, payload=b"", mode="live"):
        process = subprocess.Popen(
            [sys.executable, "-IBc", "import sys;sys.stdout.buffer.write(bytes.fromhex(sys.argv[1]));sys.exit(int(sys.argv[2]))", payload.hex(), str(rc)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
        )
        try:
            return b.relay(process,mode,0)
        finally:
            b.clean(process)

    def test_zero_frame_transient_pauses(self):
        for code,reason in ((42,"focus"), (43,"fingers")):
            result,data=self.end_stream(code)
            self.assertEqual(result["reason"],reason)
            self.assertEqual(result["frames"],0)
            self.assertFalse(data)

    def test_pauses_cannot_mask_stream_errors(self):
        for rc,payload,mode in [(0,b"","live"),(1,b"","live"),(255,b"","live"),
                                (42,b"XT0","live"),(42,b"","simulate"),
                                (43,t.snapshot(0,[t.EMPTY]*10),"live")]:
            with self.assertRaisesRegex(RuntimeError,"incomplete stream"):
                self.end_stream(rc,payload,mode)

    def test_closed_pipe_before_heartbeat(self):
        p=mock.Mock()
        p.stdin.write.side_effect=BrokenPipeError
        with mock.patch.object(b.select,"select",return_value=([],[1],[])):
            p.wait.return_value=42
            self.assertEqual(b.relay(p,"live",0)[0]['reason'],"focus")
            p.wait.return_value=1
            with self.assertRaisesRegex(RuntimeError,"incomplete stream"):
                b.relay(p,"live",0)

    def test_split_frame(self):
        raw = t.snapshot(0, [t.EMPTY] * 10) + t.snapshot(1, [(101, 64, 55, 4, 4)] + [t.EMPTY] * 9)
        info, content = self.relay(raw)
        self.assertEqual((info["frames"], info["peak_contacts"], info["downs"]), (2, 1, 1))
        self.assertEqual(content, raw)

    def test_truncated(self):
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            self.relay(bytes(90))

    def test_wrong_order(self):
        with self.assertRaisesRegex(RuntimeError, "sequence"):
            self.relay(t.snapshot(1, [t.EMPTY] * 10))

    def test_stale_guard(self):
        with self.assertRaisesRegex(RuntimeError, "stale"):
            self.relay(b"".join(t.snapshot(i, [t.EMPTY] * 10) for i in range(15)), "live")


if __name__ == "__main__":
    unittest.main(verbosity=2)
