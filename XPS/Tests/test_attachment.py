# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Test binding without a real device, a log subscription or a display."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge  # noqa: E402


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        screen = dict(name=bridge.PANEL, id=10, width=1440, height=900, scale=2,
                      uuid="A" * 36, caps=0, main=False, mirrored=False, active=True)
        self.before = dict(screens=[screen], services=[])
        self.after = dict(screens=[dict(screen, caps=1)],
                          services=[dict(page=13, usage=4, uuid="", registry=27)])
        self.line = (
            "digitizer attached (sender 1B) service:<BKIOHIDService: senderID: 0x1B; "
            "name: XPS Direct Touch; transport: USB; displayUUID: "
            + screen["uuid"] + "; serviceStatus: matched>\n"
        )

    def verify(self, live, history="", state=None):
        read_fd, write_fd = os.pipe()
        with os.fdopen(write_fd, "wb") as writer:
            writer.write(live.encode())
        with os.fdopen(read_fd, "rb", buffering=0) as pipe, \
             patch.object(bridge, "binding_log", return_value=history) as query, \
             patch.object(bridge, "status", return_value=state or self.after), \
             patch.object(bridge.time, "sleep"):
            result = bridge.verify_attachment(None, self.before, 27, pipe)
            if result == "live":
                query.assert_not_called()
            return result

    def test_live_record_without_history(self):
        self.assertEqual(self.verify("header\n" + self.line), "live")

    def test_history_fallback_after_eof(self):
        self.assertEqual(self.verify("", self.line), "history")

    def test_missing_record(self):
        self.assertRaises(RuntimeError, self.verify, "")

    def test_wrong_sender(self):
        self.assertRaises(RuntimeError, self.verify, self.line.replace("0x1B", "0x1BC"))

    def test_wrong_display(self):
        self.assertRaises(RuntimeError, self.verify, self.line.replace("A" * 36, "B" * 36))

    def test_detached(self):
        self.assertRaises(RuntimeError, self.verify, self.line, "", self.before)

    def test_truncated_record(self):
        self.assertRaises(RuntimeError, self.verify, self.line.rstrip())

    def test_unmatched_status(self):
        self.assertRaises(RuntimeError, self.verify, self.line.replace("matched", "unmatched"))

    def test_additional_service(self):
        extra = dict(self.after["services"][0], registry=28)
        state = dict(self.after, services=self.after["services"] + [extra])
        self.assertRaises(RuntimeError, self.verify, self.line, "", state)

    def test_record_split_across_reads(self):
        line = self.line.encode()
        with patch.object(bridge.os, "read", side_effect=[line[:70], line[70:], b""]):
            self.assertEqual(self.verify(""), "live")

    def test_history_when_stream_cannot_start(self):
        with patch.object(bridge.sp, "Popen", side_effect=OSError), \
             patch.object(bridge, "binding_log", return_value=self.line), \
             patch.object(bridge, "status", return_value=self.after), \
             bridge.attachment_stream() as stream:
            self.assertIsNone(stream)
            self.assertEqual(bridge.verify_attachment(None, self.before, 27, stream), "history")
