# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
import json
import random
import struct
import subprocess as sp
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bridge  # noqa: E402
from Linux import touch as t  # noqa: E402

EXE = ROOT / "build/XPSTouch.app/Contents/MacOS/XPSTouch"


def packet(n, contacts):
    return t.snapshot(n, [contacts.get(i, t.EMPTY) for i in range(t.COUNT)])


def pack(data, rc=0):
    p = sp.run([EXE, "--pack"], input=data, capture_output=True, timeout=8)
    if p.returncode != rc or len(p.stdout) % 102:
        raise AssertionError((p.returncode, len(p.stdout), p.stderr))
    result = []
    for i in range(0, len(p.stdout), 102):
        r = p.stdout[i : i + 102]
        assert r[0] == 1 and 0 <= r[101] <= 10
        contacts = list(struct.iter_unpack("<BBHHHH", r[1:101]))
        assert all(not any(c) for c in contacts[r[101] :])
        result.append(contacts[: r[101]])
    return result


class Pipeline(unittest.TestCase):
    def test_motion(self):
        frames = [
            {},
            {3: (115, 10, 20, 30, 40)},
            {3: (115, 30, 40, 30, 40)},
            {3: (115, 30, 40, 30, 40)},
            {},
        ]
        r = pack(b"".join(packet(i, c) for i, c in enumerate(frames)))
        self.assertEqual(
            r, [[(7, 1, 5, 10, 30, 40)], [(7, 1, 15, 20, 30, 40)], [(4, 1, 15, 20, 30, 40)], []]
        )

    def test_disconnect(self):
        r = pack(packet(0, {0: (0, 0, 0, 10, 20), 9: (123, 32767, 32767, 80, 90)}))
        self.assertEqual(len(r), 3)
        self.assertEqual([f[0] for f in r[1]], [4, 4])
        self.assertEqual(r[-1], [])

    def test_ten_slot_replacement(self):
        a = {j: (60000 + j, 3000 * j, 123, 4, 5) for j in range(10)}
        b = {j: (61000 + j, 3000 * j, 123, 4, 5) for j in range(10)}
        rs = pack(packet(0, a) + packet(1, b) + packet(2, {}))
        self.assertEqual([len(r) for r in rs], [10, 10, 10, 10, 0])
        self.assertEqual([r[0][0] for r in rs[:-1]], [7, 4, 7, 4])
        self.assertEqual([c[1] for c in rs[0]], [c[1] for c in rs[1]])
        self.assertTrue(set(c[1] for c in rs[0]).isdisjoint(c[1] for c in rs[2]))

    def test_bad_frame(self):
        held = packet(0, {0: (440, 19, 20, 21, 22)})
        for data, rc in [
            (b"bad", 6),
            (packet(2, {}), 7),
            (packet(1, {0: (-2, 0, 0, 0, 0)}), 7),
            (packet(1, {0: (5, 0, 0, 10, 10), 8: (5, 1, 1, 10, 10)}), 7),
            (packet(1, {1: (11, 40000, 123, 12, 3)}), 7),
            (bytes(128), 7),
        ]:
            r = pack(held + data, rc)
            self.assertEqual(r[-1], [])
            self.assertEqual(r[-2][0][0], 4)

    def test_contact_churn(self):
        rng = random.Random(8273)
        live = {}
        n = 0
        stream = bytearray()
        expected = []
        for i in range(4000):
            for slot in range(10):
                if rng.random() < 0.12:
                    live.pop(slot, None)
                if slot not in live and rng.random() < 0.22:
                    n += 1
                    live[slot] = (n, slot * 100, 1, 2, 3)
                if slot in live:
                    live[slot] = (live[slot][0], slot * 200, 2 * (1 + i), 3, 4)
            stream.extend(packet(i, live))
            expected.append({(v[1] // 2, v[2] // 2) for v in live.values()})
        active = {}
        for contacts in pack(stream):
            ids = {v[1] for v in contacts}
            self.assertEqual(len(ids), len(contacts))
            self.assertTrue(all(1 <= i < 30 for i in ids))
            self.assertTrue(set(active) <= ids)
            for state, ident, x, y, w, h in contacts:
                if state == 4:
                    self.assertEqual(active.pop(ident), (x, y))
                else:
                    self.assertEqual(state, 7)
                    if ident in active:
                        self.assertEqual(active[ident][0], x)
                    active[ident] = (x, y)
            if contacts and not any(c[0] == 4 for c in contacts):
                self.assertEqual(set(active.values()), expected[contacts[0][3] - 1])
        self.assertEqual(active, {})

    def test_decode(self):
        d = t.Touch({47: (0, 0, 9), 53: (0, 0, 3408), 54: (0, 0, 2016)})
        for code, val in [
            (47, 4),
            (57, 555),
            (53, 1704),
            (54, 1008),
            (47, 9),
            (57, 1234),
            (53, 3408),
            (54, 2016),
        ]:
            d.apply(3, code, val)
        r = d.apply(0, 0, 0)
        self.assertEqual(r[4][:3], (555, 16384, 16384))
        self.assertEqual(r[9][:3], (1234, 2 * (1439 * 32767 // 2880), 2 * (899 * 32767 // 1800)))
        d.apply(3, 57, -1)
        self.assertEqual(d.apply(0, 0, 0)[9], t.EMPTY)
        d.apply(0, 3, 0)
        with self.assertRaises(OSError):
            d.apply(0, 0, 0)

    def test_descriptor(self):
        # Independent HID short-item decoder, with collection/usage and bit layout checks.
        d = sp.check_output([EXE, "--descriptor"])
        sizes = {}
        stack = []
        page = usage = bits = num = rid = 0
        items = []
        i = 0
        while i < len(d):
            tag = d[i]
            i += 1
            length = (0, 1, 2, 4)[tag & 3]
            value = int.from_bytes(d[i : i + length], "little")
            i += length
            k = tag & 252
            if k == 4:
                page = value
            if k == 8:
                usage = value
            if k == 0xA0:
                stack.append((page, usage, value))
            if k == 0xC0:
                stack.pop()
            if k == 0x74:
                bits = value
            if k == 0x94:
                num = value
            if k == 0x84:
                rid = value
            if k in (0x80, 0xB0):
                self.assertEqual(stack[0], (13, 4, 1))
                sizes[rid, k] = sizes.get((rid, k), 0) + bits * num
                if len(stack) > 1:
                    self.assertEqual(stack[-1], (13, 34, 2))
                    if not value & 1:
                        items.append((page, usage, bits * num))
                else:
                    self.assertEqual((page, usage), (13, 84 if rid == 1 else 85))
            if k in (0x80, 0x90, 0xB0, 0xA0, 0xC0):
                usage = 0
        self.assertEqual(sizes, {(1, 128): 808, (2, 176): 8})
        self.assertEqual(
            items,
            [
                (13, 66, 1),
                (13, 50, 1),
                (13, 71, 1),
                (13, 81, 8),
                (1, 48, 16),
                (1, 49, 16),
                (13, 72, 16),
                (13, 73, 16),
            ]
            * 10,
        )
        self.assertFalse(stack)

    def test_match(self):
        screen = dict(
            active=True,
            name=bridge.PANEL,
            id=26,
            width=1440,
            height=900,
            scale=2,
            uuid="A" * 36,
            caps=0,
            main=False,
            mirrored=False,
        )
        a = {"screens": [screen, dict(screen, name="DELL", uuid="B" * 36)], "services": []}
        b = json.loads(json.dumps(a))
        b["services"] = [dict(page=13, usage=4, uuid="", registry=27)]
        log = (
            "digitizer attached (sender 1B) service:<BKIOHIDService: senderID: 0x1B; name: XPS Direct Touch; transport: USB; displayUUID: "
            + "A" * 36
            + "; serviceStatus: matched>"
        )
        self.assertFalse(bridge.safe_match(a, b, 27, log))
        b["screens"][0]["caps"] = 1
        # The main display's capabilities bit changes too. It proves no binding.
        b["screens"][1]["caps"] = 1
        self.assertTrue(bridge.safe_match(a, b, 27, log))
        self.assertFalse(bridge.safe_match(a, b, 27, ""))
        self.assertFalse(bridge.safe_match(a, b, 27, log.replace("A" * 36, "B" * 36)))
        self.assertFalse(bridge.safe_match(a, b, 27, log.replace("0x1B", "0xA1B")))
        b["services"][0]["uuid"] = "B" * 36
        self.assertFalse(bridge.safe_match(a, b, 27, log))
        b["screens"][0]["main"] = 1
        with self.assertRaises(RuntimeError):
            bridge.target(b)

    def test_scale(self):
        points = [(0, 0), (16384, 16384), (32767, 32767), (32767, 0), (0, 32767)]
        r = pack(packet(0, {i: (i, x, y, 10, 10) for i, (x, y) in enumerate(points)}))
        self.assertEqual(
            [c[2:4] for c in r[0]], [(0, 0), (8192, 8192), (16383, 16383), (16383, 0), (0, 16383)]
        )
        self.assertTrue(
            all(0 <= c[2] * 2880 / 32767 < 1440 and 0 <= c[3] * 1800 / 32767 < 900 for c in r[0])
        )
        self.assertEqual([c[2:4] for c in r[1]], [c[2:4] for c in r[0]])

    def test_no_hover_path(self):
        # Reproduce 31 downs from the third physical test. Check 20000 to
        # cover wraparound of contact IDs, intermittent empty reports and EOF.
        data = bytearray()
        for i in range(20000):
            data.extend(packet(2 * i, {i % 10: (i, 123, 456, 100, 200)}))
            data.extend(packet(2 * i + 1, {}))
        active = set()
        down = up = 0
        for row in pack(data):
            for state, ident, *_ in row:
                self.assertEqual(bool(state & 1), bool(state & 2))
                if state & 1:
                    self.assertNotIn(ident, active)
                    active.add(ident)
                    down += 1
                else:
                    self.assertIn(ident, active)
                    active.remove(ident)
                    up += 1
            if not row:
                self.assertEqual(active, set())
        self.assertEqual((down, up, len(active)), (20000, 20000, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
