# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Round-trip raw touch coordinates from the Linux encoder through the actual Mac packer."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Linux import touch as t  # noqa: E402


def sample():
    dev = t.Touch({47: (0, 0, 9), 53: (0, 0, 3408), 54: (0, 0, 2016)})
    targets = [(720,450), (0,0), (1439,899), (0,899), (1439,0),
               (72,54), (392,258), (1048,642), (1368,846), (1368,54)]
    for i, (x, y) in enumerate(targets):
        for code, val in [(47, i), (57, 48000+i), (53, round(x*3408/1440)), (54, round(y*2016/900))]:
            dev.apply(3, code, val)
    stream = t.snapshot(0, dev.apply(0, 0, 0))
    for i in range(5):
        dev.apply(3, 47, i)
        dev.apply(3, 57, -1)
    stream += t.snapshot(1, dev.apply(0, 0, 0))
    stream += t.snapshot(2, [t.EMPTY]*10)
    return sp.check_output([ROOT/'build/XPSTouch.app/Contents/MacOS/XPSTouch', '--pack'],
                           input=stream, timeout=5)


class SDK(unittest.TestCase):
    def test_sdk(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / 'coordinate-test'
            cache = os.environ.get('SWIFT_MODULE_CACHE_PATH', str(Path(temp)/'swift'))
            sp.run(['xcrun','swiftc','-swift-version','6','-parse-as-library','-module-cache-path',cache,
                    ROOT/'SDK/XPSTouch.swift',ROOT/'Tests/Coordinates.swift','-o',dest],
                   check=True,timeout=90)
            args = [dest]
            if os.environ.get('XPS_TEST_VIEW') == '1':
                args.append('--view')
            result = sp.check_output(args,input=sample(),timeout=10,text=False)
            self.assertIn(b'PASS 10 contacts',result)
            if '--view' in args:
                self.assertIn(b'PASS real XPS geometry',result)

    def test_mapping(self):
        spec = json.loads((ROOT / 'SDK/mapping.json').read_text())
        h = spec['inputReport']
        self.assertEqual((h['id'],h['bytes'],h['slots']), (1,102,10))
        first = sample()[:h['bytes']]
        self.assertEqual(first[h['contactCountOffset']],10)
        self.assertEqual(spec['appKit']['xyMultiplier'],1)
        for name, target in [('x',720),('y',450)]:
            i = h['firstSlot'] + h['fields'][name]
            v = int.from_bytes(first[i:i+2],'little')
            dim = spec['display']['widthPoints' if name=='x' else 'heightPoints']
            self.assertAlmostEqual(v * h['xyMultiplier'] * dim / h['logicalMax'],target,delta=.05)


if __name__=='__main__':
    unittest.main(verbosity=2)
