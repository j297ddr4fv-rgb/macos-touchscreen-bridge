# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Metadata and stream tests without a real event tap, USB device or remote computer."""
import ctypes as ct
import io
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import input_guard as g  # noqa: E402
import bridge as b  # noqa: E402
from Linux.touch import EMPTY, snapshot  # noqa: E402


def entry(mask, *, enabled=True, listen=False, target=2345, owner=123):
    return g._Tap(3, 3, int(listen), mask, owner, target, enabled, 0, 0, 0)


class Guard(unittest.TestCase):
    def test_metadata_layout(self):
        self.assertEqual((ct.sizeof(g._Tap),g._Tap.mask.offset,g._Tap.enabled.offset),(48,16,32))

    def test_filter_classification(self):
        for item in [entry(0x182000), entry(1<<18),entry(1<<18,target=0),entry(1<<1,target=0)]:
            self.assertTrue(g.intercepts(item))
        for item in [entry(0x240040a,listen=True,target=0),entry(0x1c00),
                     entry(0x200000,target=0),entry(1<<18,enabled=False),entry(0)]:
            self.assertFalse(g.intercepts(item))

    def test_helper_only(self):
        self.assertTrue(g.computer_use("/tmp/Codex Computer Use.app/Contents/MacOS/SkyComputerUseService"))
        self.assertFalse(g.computer_use("/tmp/ChatGPT.app/Contents/MacOS/ChatGPT"))
        self.assertFalse(g.computer_use("/unrelated/SkyComputerUseService"))
        q=g.QuartzFilters()
        def taplist(n,buf,ptr):
            ct.cast(ptr,ct.POINTER(ct.c_uint32))[0]=2
            buf[0]=entry(0x1c00)
            buf[1]=entry(0x182000)
            return 0
        q.get_taps=taplist
        q.path=lambda pid:'/test/Other.app/Contents/MacOS/Other'
        self.assertFalse(q())
        q.path=lambda pid:'/test/ChatGPT Computer Use.app/Contents/MacOS/SkyComputerUseService'
        self.assertTrue(q())

    def test_quiet_time_and_error(self):
        now=1.
        sample=mock.Mock(side_effect=[False,True,False,False,OSError(),False])
        guard=g.InputGuard(sample,clock=lambda:now)
        self.assertFalse(guard.blocked())
        self.assertTrue(guard.blocked(force=True))
        now=1.5
        self.assertTrue(guard.blocked())
        now=2.1
        self.assertFalse(guard.blocked())
        now=2.31
        self.assertTrue(guard.blocked())
        self.assertEqual(guard.reason,"unavailable")
        now=4.
        self.assertFalse(guard.blocked())

    def test_new_down_guarded_before_forwarding(self):
        # A filter can appear after select() and before the first finger.
        src=mock.Mock(stdin=io.BytesIO())
        helper=mock.Mock()
        helper.poll.return_value=None
        stop=g.InputGuard(sample=mock.Mock(side_effect=[False,True]),clock=lambda:1.)
        raw=snapshot(0,[(1,5,6,1,1)]+[EMPTY]*9)
        with mock.patch.object(b.select, "select",return_value=([1],[1],[])),mock.patch.object(b.os,"read",return_value=raw):
            result,_=b.relay(src,'live',0,helper,guard=stop)
        helper.stdin.write.assert_not_called()
        self.assertEqual((result['reason'],result['downs']),('guard',0))

    def test_during_gesture_sends_no_extra_frame(self):
        raw=snapshot(0,[(7,1,1,1,1)]+[EMPTY]*9)+snapshot(1,[(7,2,2,1,1)]+[EMPTY]*9)
        guard=mock.Mock()
        guard.blocked.side_effect=[False,False,True]
        helper=mock.Mock()
        helper.poll.return_value=None
        helper.stdin=io.BytesIO()
        with mock.patch.object(b.select,'select',return_value=([1],[1],[])),mock.patch.object(b.os,'read',return_value=raw):
            r,_=b.relay(mock.Mock(stdin=io.BytesIO()),'live',0,helper,guard=guard)
        self.assertEqual(r['reason'],'guard')
        self.assertEqual(helper.stdin.getvalue(),raw[:128])
