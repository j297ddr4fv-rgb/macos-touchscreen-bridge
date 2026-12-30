# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""A session already associated with a streaming process must survive refocus."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import session as s  # noqa: E402


class Resume(unittest.TestCase):
    def setUp(self):
        for patch in [
            mock.patch.object(s, "check"),
            mock.patch.object(s, "note"),
            mock.patch.object(s, "wait_for_focus"),
            mock.patch.object(s.time, "sleep"),
            mock.patch.object(s.time, "monotonic", side_effect=[0] + [90] * 10),
            mock.patch.object(s.b, "probe"),
        ]:
            patch.start()
            self.addCleanup(patch.stop)

    def test_long_held_finger_during_resume(self):
        s.b.probe.side_effect = [
            dict(focused=True, client=132, contacts=2),
            dict(focused=True, client=132, contacts=1),
            dict(focused=True, client=132, contacts=0),
        ]
        self.assertEqual(s.await_client("scope", 132), 132)
        self.assertEqual(s.b.probe.call_count, 3)
        s.wait_for_focus.assert_not_called()

    def test_another_focus_change_while_rechecking(self):
        s.b.probe.side_effect = [
            dict(focused=False, client=0, contacts=0),
            dict(focused=False, client=0, contacts=0),
            dict(focused=True, client=132, contacts=0),
        ]
        self.assertEqual(s.await_client("scope", 132), 132)
        self.assertEqual(s.wait_for_focus.call_count, 2)

    def test_replacement_process_stops_old_session(self):
        s.b.probe.return_value = dict(focused=True, client=222, contacts=1)
        with self.assertRaises(s.Stopped):
            s.await_client("scope", 132)

    def test_timeout_retained_before_any_client(self):
        s.b.probe.return_value = dict(focused=False, client=0, contacts=0)
        with self.assertRaisesRegex(RuntimeError, "未检测"):
            s.await_client("scope", 0)
