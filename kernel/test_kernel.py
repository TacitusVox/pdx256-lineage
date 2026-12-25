#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check that this folder still holds what the kernel of the published images was built from.

Needs Python 3.8 or later and the program patch. It builds nothing and downloads nothing.

    python3 -I kernel/test_kernel.py
"""
import hashlib
import json
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
DRIVER = HERE.parent / 'experiments/mss/src/drivers/remoteproc'
# The four files as they were compiled. Those in this repository have one more line each, which
# says that they were changed (GPL-2.0, section 2a).
BUILT = {
    'remoteproc_cdev.c': '2a061ff96db240d2abd691be4d1b3c8834c2f41350a4bb2dc946b92dd67bbc33',
    'remoteproc_core.c': '47e1c64418c0c918648aee4d2047787a1c2ccc8b58b6c0e6483f4199fb796d4b',
    'remoteproc_internal.h': 'c6b71fad5d514c818ce6761349ad58c22230a58f005cfe306249c5132170b3a9',
    'remoteproc_sysfs.c': '4743edf24da6a905d4b7bdbb30921f98b4257834d01454f24aeed6b67d7e16d9',
}
NOTICE = re.compile(rb'(?m)^.*Modified for the Xperia MSS v1\.5 R2 experiment, 2026-12-19.*\n')
CERTIFICATE = '9c35dd8aa1dada9cfc76b9c34becd64daa2b1e0edb2d30edc3c54b45b40370aa'
# Path, name and commit of the 34 projects, as the build recorded them.
PROJECTS = 'cb9697756cfeccfe98d8962a8bdc700c5725f6ac8e23f759b51b5effb5ccae7e'
COMMON = '41ff9038d2aa956980600d81634432b2571fcf97'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class Kernel(unittest.TestCase):
    def test_the_four_files_are_the_compiled_ones(self):
        self.assertEqual({p.name for p in DRIVER.iterdir()}, set(BUILT))
        for name, digest in BUILT.items():
            with self.subTest(name=name):
                data, notices = NOTICE.subn(b'', (DRIVER / name).read_bytes())
                self.assertEqual(notices, 1)
                self.assertEqual(sha256(data), digest)

    def test_the_certificate_is_googles_and_holds_no_private_key(self):
        text = (HERE / 'xperia_factory_gki.pem').read_text()
        self.assertEqual(re.findall('-----BEGIN (.+)-----', text), ['CERTIFICATE'])
        self.assertEqual(sha256(ssl.PEM_cert_to_DER_cert(text)), CERTIFICATE)

    def test_the_manifest_names_the_recorded_commits(self):
        projects = ET.parse(HERE / 'manifest.xml').getroot().findall('project')
        rows = sorted([p.get('path'), p.get('name'), p.get('revision')] for p in projects)
        self.assertIn(['common', 'kernel/common', COMMON], rows)
        self.assertEqual(sha256(json.dumps(rows, separators=(',', ':')).encode()), PROJECTS)

    def test_the_patch_adds_the_one_line(self):
        patch = HERE / 'trusted-key.patch'
        body = patch.read_text().partition('\n--- ')[2].splitlines()[3:]
        before = [line[1:] for line in body if line[0] != '+']
        after = [line[1:] for line in body]
        with tempfile.TemporaryDirectory() as top:
            rules = Path(top, 'build/kernel/kleaf/common_kernels.bzl')
            rules.parent.mkdir(parents=True)
            rules.write_text('#\n' * 717 + '\n'.join(before) + '\n')
            subprocess.run(['patch', '-p1', '-F0', '-s', '-i', str(patch)], cwd=top, check=True)
            self.assertEqual(rules.read_text().splitlines()[717:], after)
        added = [line for line in after if line not in before]
        self.assertEqual(added, ['        system_trusted_key = "//common:xperia_factory_gki.pem" '
                                 'if name == "kernel_aarch64" else None,'])


if __name__ == '__main__':
    unittest.main()
