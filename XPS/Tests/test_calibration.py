# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Exhaust all raw positions and all integer logical targets, with no contact sent to macOS."""

import json
import math
import statistics
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Linux import touch as t  # noqa: E402


def axis(maximum, points):
    stats = {}
    for name in ["previous", "current"]:
        vals = []
        errors = []
        for raw in range(maximum + 1):
            wire = (
                t.scaled(raw, 0, maximum)
                if name == "previous"
                else t.panel_axis(raw, 0, maximum, points)
            )
            out = min((wire + 1) // 2, 16383) * (points * 2) / 32767
            vals.append(out)
            errors.append(out - min(points - 1, raw * points / maximum))
        stats[name] = dict(
            positions=maximum + 1,
            mean_abs_pt=round(statistics.mean(map(abs, errors)), 6),
            peak_abs_pt=round(max(map(abs, errors)), 6),
            rounded_outside=sum(round(v) >= points for v in vals),
            integer_target_errors=sum(
                round(vals[round(i * maximum / points)]) != i for i in range(points)
            ),
            monotone=all(a <= b for a, b in zip(vals, vals[1:])),
        )
    return stats


class Calibration(unittest.TestCase):
    def test_all_positions(self):
        for hi, length in [(3408, 1440), (2016, 900)]:
            result = axis(hi, length)
            stats = result["current"]
            self.assertTrue(stats["monotone"])
            self.assertEqual(stats["rounded_outside"], 0)
            self.assertEqual(stats["integer_target_errors"], 0)
            self.assertLess(stats["peak_abs_pt"], 0.05)
            self.assertLess(stats["mean_abs_pt"], result["previous"]["mean_abs_pt"])

    def test_hardware_packer(self):
        # Use the real Objective-C++ report encoder; no USB service is created.
        dev = t.Touch({47: (0, 0, 9), 53: (0, 0, 3408), 54: (0, 0, 2016)})
        wire = bytearray()
        expected = []
        for i in range(3409):
            y = i % 2017
            dev.apply(3, 57, 21)
            dev.apply(3, 53, i)
            dev.apply(3, 54, y)
            packet = dev.apply(0, 0, 0)
            wire.extend(t.snapshot(i, packet))
            expected.append((min(1439, i * 1440 / 3408), min(899, y * 900 / 2016)))
        exe = ROOT / "build/XPSTouch.app/Contents/MacOS/XPSTouch"
        output = subprocess.check_output([exe, "--pack"], input=bytes(wire), timeout=5)
        self.assertEqual(len(output), (len(expected) + 2) * 102)
        for i, (x, y) in enumerate(expected):
            flags, identifier, hx, hy, w, h = struct.unpack_from("<BBHHHH", output, i * 102 + 1)
            self.assertEqual(flags, 7)
            self.assertLess(math.hypot(hx * 2880 / 32767 - x, hy * 1800 / 32767 - y), 0.053)
        self.assertEqual(output[-1], 0)

    def test_margins(self):
        self.assertEqual(t.panel_axis(-777, 0, 3408, 1440), 0)
        self.assertEqual(t.panel_axis(7777, 0, 3408, 1440), t.panel_axis(3408, 0, 3408, 1440))
        with self.assertRaises(ValueError):
            t.panel_axis(0, 1, 1, 1440)


if __name__ == "__main__":
    if "--metrics" in sys.argv:
        print(json.dumps(dict(x=axis(3408, 1440), y=axis(2016, 900)), indent=2))
    else:
        unittest.main(verbosity=2)
