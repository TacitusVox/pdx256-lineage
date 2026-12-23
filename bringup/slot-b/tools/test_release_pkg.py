#!/usr/bin/env python3
"""Tests for release_pkg.py on stand-in folders. No phone, no real images."""
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_pkg as rel
try:
    import b_fastboot_pkg as pkg       # only needed for the LineageOS tests
except (ImportError, SystemExit):
    pkg = None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def recovery_image(size=8192, version=4, kernel=0):
    head = bytearray(4096)
    head[:8] = b'ANDROID!'
    struct.pack_into('<II', head, 8, kernel, 1234)
    struct.pack_into('<I', head, 40, version)
    return bytes(head) + b'r' * (size - 4096)


class Case(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.out = self.root / 'release'
        self.images = {'boot': b'b' * 8192, 'recovery': recovery_image(), 'system': b's' * 12288,
                       'system_ext': b'e' * 8192, 'vendor': b'v' * 16384, 'vbmeta_system': b'm' * 4096,
                       'vbmeta': b't' * 4096}
        self.logical = ('system', 'system_ext', 'vendor')
        self.order = ['boot', 'recovery', 'system', 'system_ext', 'vendor', 'vbmeta_system', 'vbmeta']
        if pkg is None:
            self.base = self.over = None
            self.recovery = self.root / 'twrp.img'
            self.recovery.write_bytes(recovery_image(12288))
            return
        self.base = self.folder('pdx256-gapps-b-00000001', self.images, self.order)
        self.new = {'system_ext': b'E' * 12288, 'vbmeta_system': b'M' * 4096}
        self.over = self.folder('pdx256-signed-b-00000002', self.new, ['system_ext', 'vbmeta_system'])
        (self.over / 'manifest.json').write_text(json.dumps(dict(base=dict(
            folder=self.base.name, images={n: sha(d) for n, d in self.images.items()}))))
        self.recovery = self.root / 'twrp.img'
        self.recovery.write_bytes(recovery_image(12288))

    def tearDown(self):
        self.temp.cleanup()

    def folder(self, name, images, order):
        folder = self.root / name
        folder.mkdir()
        for n in order:
            (folder / (n + '_b.img')).write_bytes(images[n])
        (folder / 'SHA256SUMS').write_text(''.join('%s  %s_b.img\n' % (sha(images[n]), n) for n in order))
        parts = [(n, len(images[n]), n in self.logical) for n in order]
        (folder / 'flash-b.sh').write_text(pkg.script(parts, 0x480000000))
        return folder

    def go(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = rel.main(list(argv))
        return code, buf.getvalue()

    def lineage(self, *more):
        return self.go('lineage', '--base', str(self.base), '--out', str(self.out), *more)

    def unpack(self):
        where = self.root / 'unpacked'
        for z in sorted(self.out.glob('*.zip')):
            with zipfile.ZipFile(z) as f:
                f.extractall(where)
        tops = list(where.iterdir())
        self.assertEqual(len(tops), 1)
        return tops[0]

    def test_recovery_zip(self):
        code, text = self.go('recovery', str(self.recovery), '--name', 'twrp', '--out', str(self.out))
        self.assertEqual(code, 0, text)
        top = self.unpack()
        self.assertTrue(top.name.startswith('pdx256-twrp-experimental-'))
        self.assertEqual((top / 'recovery.img').read_bytes(), self.recovery.read_bytes())
        self.assertEqual(subprocess.run(['sha256sum', '--status', '-c', 'SHA256SUMS'], cwd=top).returncode, 0)
        self.assertEqual(subprocess.run(['bash', '-n', str(top / 'flash-recovery.sh')]).returncode, 0)
        self.assertIn(sha(self.recovery.read_bytes()), (top / 'README.txt').read_text())
        self.assertIn(b'\r\n', (top / 'flash-recovery.bat').read_bytes())

    def test_recovery_script_writes_the_named_slots(self):
        self.go('recovery', str(self.recovery), '--name', 'orangefox', '--out', str(self.out))
        top = self.unpack()
        fake = self.root / 'fastboot'
        fake.write_text('#!/bin/sh\nif [ "$1" = getvar ]; then echo "current-slot: b" >&2; exit 0; fi\n'
                        'echo "$@" >> "%s"\n' % (self.root / 'calls'))
        fake.chmod(0o755)
        env = dict(os.environ, FASTBOOT=str(fake))
        for arg, want in (((), ['flash recovery_b recovery.img']),
                          (('both',), ['flash recovery_a recovery.img', 'flash recovery_b recovery.img'])):
            (self.root / 'calls').write_text('')
            run = subprocess.run(['bash', str(top / 'flash-recovery.sh'), *arg], env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual((self.root / 'calls').read_text().splitlines(), want)
        (top / 'recovery.img').write_bytes(b'x')
        run = subprocess.run(['bash', str(top / 'flash-recovery.sh'), 'a'], env=env, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn('STOP', run.stdout)

    def test_recovery_must_be_version_4_without_a_kernel(self):
        for data in (recovery_image(version=2), recovery_image(kernel=4096), b'x' * 8192):
            self.recovery.write_bytes(data)
            code, text = self.go('recovery', str(self.recovery), '--name', 'twrp', '--out', str(self.out))
            self.assertEqual(code, 2)
            self.assertFalse(list(self.out.glob('*.zip')) if self.out.exists() else [])

    @unittest.skipIf(pkg is None, 'b_fastboot_pkg.py is not beside this file')
    def test_lineage_zip_holds_the_laid_over_set(self):
        code, text = self.lineage('--over', str(self.over), '--recovery', str(self.recovery))
        self.assertEqual(code, 0, text)
        top = self.unpack()
        self.assertTrue(top.name.endswith('-gapps'))
        want = dict(self.images, **self.new)
        want['recovery'] = self.recovery.read_bytes()
        for n in self.order:
            self.assertEqual((top / (n + '_b.img')).read_bytes(), want[n], n)
        self.assertEqual(subprocess.run(['sha256sum', '--status', '-c', 'SHA256SUMS'], cwd=top).returncode, 0)
        script = (top / 'flash-b.sh').read_text()
        _, rows = rel.read_parts(script)
        self.assertEqual(rows, [(n, len(want[n]), int(n in self.logical)) for n in self.order])
        self.assertEqual(subprocess.run(['bash', '-n', str(top / 'flash-b.sh')]).returncode, 0)
        self.assertIn('wrote its own copy', (top / 'README.txt').read_text())
        readme = (top / 'README.txt').read_text()
        self.assertIn('vendor_b', readme)
        self.assertIn('Google', readme)
        self.assertIn('PIN', readme)
        self.assertNotIn('b_gapps.py', readme)
        self.assertNotIn('@', readme.replace('TacitusVox', ''))

    @unittest.skipIf(pkg is None, 'b_fastboot_pkg.py is not beside this file')
    def test_lineage_in_parts_unpacks_into_one_folder(self):
        code, text = self.lineage('--over', str(self.over), '--recovery', str(self.recovery), '--limit-mib', '0')
        self.assertEqual(code, 0, text)
        self.assertEqual(len(list(self.out.glob('*.zip'))), 1)
        for z in self.out.glob('*.zip'):
            z.unlink()
        rows, _ = rel.lineage_set(self.base, self.over, self.recovery)
        groups = rel.split(rows, 20480)
        self.assertGreater(len(groups), 1)
        self.assertEqual([r[0] for g in groups for r in g], self.order)
        self.assertTrue(all(sum(r[3] for r in g) <= 20480 for g in groups))
        rel.pack_lineage(self.base, self.over, self.recovery, self.out, 20480, date='20260101')
        self.assertGreater(len(list(self.out.glob('*-part*.zip'))), 1)
        top = self.unpack()
        self.assertEqual(subprocess.run(['sha256sum', '--status', '-c', 'SHA256SUMS'], cwd=top).returncode, 0)

    @unittest.skipIf(pkg is None, 'b_fastboot_pkg.py is not beside this file')
    def test_stops(self):
        code, text = self.lineage('--over', str(self.over))
        self.assertEqual(code, 2)
        self.assertIn('--recovery', text)
        (self.base / 'vendor_b.img').write_bytes(b'V' * 16384)
        code, text = self.lineage('--over', str(self.over), '--recovery', str(self.recovery))
        self.assertEqual(code, 2)
        self.assertIn('does not match', text)
        (self.base / 'vendor_b.img').write_bytes(self.images['vendor'])
        (self.over / 'manifest.json').write_text(json.dumps(dict(base=dict(folder='pdx256-gapps-b-other', images={}))))
        code, text = self.lineage('--over', str(self.over), '--recovery', str(self.recovery))
        self.assertEqual(code, 2)
        self.assertIn('was built from', text)
        self.assertFalse(list(self.out.glob('*.zip')) if self.out.exists() else [])

    @unittest.skipIf(pkg is None, 'b_fastboot_pkg.py is not beside this file')
    def test_base_alone(self):
        code, text = self.lineage('--no-over', '--recovery', str(self.recovery))
        self.assertEqual(code, 0, text)
        top = self.unpack()
        self.assertEqual((top / 'system_ext_b.img').read_bytes(), self.images['system_ext'])

    @unittest.skipIf(pkg is None, 'b_fastboot_pkg.py is not beside this file')
    def test_the_set_without_google_apps_says_how_to_add_them(self):
        plain = self.base.rename(self.root / 'pdx256-fastboot-b-00000001')
        code, text = self.go('lineage', '--base', str(plain), '--no-over', '--recovery', str(self.recovery),
                             '--out', str(self.out))
        self.assertEqual(code, 0, text)
        top = self.unpack()
        self.assertFalse(top.name.endswith('-gapps'))
        readme = (top / 'README.txt').read_text()
        self.assertIn('b_gapps.py', readme)
        self.assertIn('Without Google apps', readme)
        self.assertNotIn('@', readme.replace('TacitusVox', ''))


if __name__ == '__main__':
    unittest.main()
