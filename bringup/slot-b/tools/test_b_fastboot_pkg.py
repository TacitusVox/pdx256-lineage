#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tests for b_fastboot_pkg.py. Synthetic images, a throwaway key and a stand-in fastboot."""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import b_fastboot_pkg as pkg
import b_policy_fix as fix
import test_b_policy_fix as base

# Answers getvar from a file of "name value" lines and records every flash.
FASTBOOT = r'''#!/bin/sh
D=$(dirname "$0")
case "$1" in
 getvar) if [ "$2" = all ]; then sed 's/ /:/; s/^/(bootloader) /' "$D/vars" >&2
  else v=$(sed -n "s/^$2 //p" "$D/vars"); [ -n "$v" ] && echo "$2: $v" >&2; fi
  echo "Finished. Total time: 0.001s" >&2 ;;
 resize-logical-partition) [ -f "$D/fail-resize-$2" ] && exit 1
  [ -f "$D/deaf-resize-$2" ] || sed -i "s/^partition-size:$2 .*/partition-size:$2 $(printf '0x%X' "$3")/" "$D/vars"
  echo "$2 $3 after $(wc -l < "$D/log" 2>/dev/null || echo 0) writes" >> "$D/resized" ;;
 flash) [ -f "$D/fail-$2" ] && exit 1; echo "$2 $(sha256sum < "$3" | cut -d' ' -f1)" >> "$D/log" ;;
 *) echo "$*" >> "$D/other" ;;
esac
'''


class PackageTest(base.Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.kit.logical = ('odm', 'system_ext')
        # As on the phone, the top table hands vbmeta_system on by key. Rebuild it that way.
        top, avb = cls.top, [sys.executable, '-I', fix.AVBTOOL]
        base.run(*avb, 'extract_public_key', '--key', cls.key, '--output', top / 'pk.bin')
        base.run(*avb, 'make_vbmeta_image', '--algorithm', 'SHA256_RSA4096', '--key', cls.key, '--flags', '0',
                 '--rollback_index', '1788220800', '--rollback_index_location', '0', '--padding_size', '65536',
                 '--include_descriptors_from_image', top / 'odm_b.img',
                 '--chain_partition', 'vbmeta_system:2:%s' % (top / 'pk.bin'),
                 '--chain_partition', 'recovery:1:%s' % (top / 'pk.bin'), '--output', top / 'chained.img')
        cls.vbmeta = (top / 'chained.img').read_bytes()
        offset = cls.kit.rows['vbmeta'][0]
        with open(cls.root / 'packet.bin', 'r+b') as f:
            f.seek(offset)
            f.write(cls.vbmeta)
        cls.kit.rows = dict(cls.kit.rows, vbmeta=(offset, 0, 65536, fix.sha(cls.vbmeta)),
                            dtbo=(0, 0, 4096, 'ab' * 32))
        cls.kit.top_pin = fix.sha(cls.vbmeta)
        os.environ['PDX_TEST_PASSPHRASE'] = 'correct horse'
        quiet, fix.say = fix.say, lambda *a: None
        try:
            fix.build(cls.kit, cls.root, cls.framework, cls.device, cls.merged, shutil.which('secilc'), str(cls.fec))
            fix.build_allowlist(cls.kit, cls.root, str(cls.fec))
        finally:
            fix.say = quiet

    def setUp(self):
        self.lines = []
        for old in self.root.glob(pkg.OUT_PREFIX + '*'):
            shutil.rmtree(old)

    def make(self, **kw):
        quiet, pkg.say = pkg.say, lambda *a: self.lines.append(' '.join(map(str, a)))
        try:
            return pkg.build(self.kit, self.root, **kw)
        finally:
            pkg.say = quiet

    def phone(self, folder, manifest, **change):
        tool = self.top / 'fb'
        shutil.rmtree(tool, ignore_errors=True)
        tool.mkdir()
        (tool / 'fastboot').write_text(FASTBOOT)
        (tool / 'fastboot').chmod(0o755)
        rows = {'is-userspace': 'yes', 'current-slot': 'b', 'partition-size:super': hex(manifest['super_bytes'])}
        for name, row in manifest['images'].items():
            rows['partition-size:%s_b' % name] = hex(row['bytes'])
            if name in self.kit.logical:
                rows['is-logical:%s_b' % name] = 'yes'
        # Slot A's logical partitions are in the same table, as R5.71 left it.
        rows.update({'partition-size:odm_a': '0x100000', 'is-logical:odm_a': 'yes', 'is-logical:vbmeta_b': 'no',
                     'snapshot-update-status': 'none'})
        rows.update(change)
        (tool / 'vars').write_text(''.join('%s %s\n' % kv for kv in rows.items() if kv[1] is not None))

        def run(mode):
            r = subprocess.run(['bash', str(folder / 'flash-b.sh'), mode], capture_output=True, text=True,
                               env=dict(os.environ, FASTBOOT=str(tool / 'fastboot')))
            log = (tool / 'log').read_text().split('\n')[:-1] if (tool / 'log').exists() else []
            return r.returncode, r.stdout, log
        self.tool = tool
        return run

    def test_dry_run_saves_nothing(self):
        manifest, folder = self.make(dry_run=True)
        self.assertIsNone(folder)
        self.assertEqual(list(self.root.glob(pkg.OUT_PREFIX + '*')), [])
        self.assertEqual(manifest['write_order'], ['odm', 'system_ext', 'vbmeta_system', 'vbmeta'])
        self.assertEqual(manifest['chain']['top'], 'vbmeta')
        self.assertEqual(manifest['chain']['on_the_phone_already'], {'recovery': 'chained from vbmeta by key'})
        self.assertEqual(manifest['not_in_package'], {'dtbo': dict(bytes=4096, sha256='ab' * 32)})

    def test_package_holds_the_repaired_set(self):
        manifest, folder = self.make()
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ['README.txt', 'SHA256SUMS', 'flash-b.sh', 'manifest.json', 'odm_b.img', 'system_ext_b.img',
                          'vbmeta_b.img', 'vbmeta_system_b.img'])
        subprocess.run(['sha256sum', '--status', '-c', 'SHA256SUMS'], cwd=folder, check=True)
        self.assertNotEqual((folder / 'odm_b.img').read_bytes(), self.image)
        self.assertNotEqual((folder / 'system_ext_b.img').read_bytes(), self.image2)
        self.assertEqual(len((folder / 'odm_b.img').read_bytes()), len(self.image))
        self.assertEqual([r['replaces'] for r in manifest['repairs']], [['odm', 'vbmeta'], ['system_ext', 'vbmeta_system']])
        self.assertEqual(json.loads((folder / 'manifest.json').read_text()), manifest)
        self.assertNotIn(str(Path.home()), (folder / 'README.txt').read_text())

    def test_flash_script_checks_then_writes_tables_last(self):
        manifest, folder = self.make()
        run = self.phone(folder, manifest)
        code, out, log = run('check')
        self.assertEqual((code, log), (0, []))
        self.assertIn('every _b partition has the size of its image', out)
        code, out, log = run('flash')
        self.assertEqual(code, 0, out)
        self.assertEqual([line.split()[0] for line in log], ['odm_b', 'system_ext_b', 'vbmeta_system_b', 'vbmeta_b'])
        self.assertEqual({line.split()[0][:-2]: line.split()[1] for line in log},
                         {n: r['sha256'] for n, r in manifest['images'].items()})
        self.assertFalse((self.tool / 'other').exists())      # no wipe, no set_active, no reboot
        self.assertEqual(run('nonsense')[0], 2)

    def test_flash_script_stops_before_writing(self):
        manifest, folder = self.make()
        for change, text in (({'is-userspace': 'no'}, 'not in fastbootd'),
                             ({'partition-size:vbmeta_b': '0x1000'}, 'vbmeta_b has size'),
                             ({'partition-size:system_ext_b': None}, 'system_ext_b is not on this phone'),
                             ({'partition-size:odm_b': '0x1000', 'partition-size:odm_a': hex(manifest['super_bytes'])},
                              'too little free space'),
                             ({'partition-size:odm_b': '0x1000', 'snapshot-update-status': 'merging'},
                              'an update is in progress'),
                             ({'is-logical:odm_b': 'no'}, 'not a logical partition'),
                             ({'partition-size:super': '0x100000'}, 'another layout')):
            code, out, log = self.phone(folder, manifest, **change)('flash')
            self.assertEqual((code, log), (1, []), change)
            self.assertIn(text, out)
        with open(folder / 'odm_b.img', 'r+b') as f:
            f.write(b'X')
        code, out, log = self.phone(folder, manifest)('flash')
        self.assertEqual((code, log), (1, []))
        self.assertIn('Nothing written', out)

    def test_a_partition_of_another_size_is_resized_first(self):
        manifest, folder = self.make()
        sizes = {n: r['bytes'] for n, r in manifest['images'].items()}
        # odm_b is smaller on the phone and grows before any write. system_ext_b is larger
        # and shrinks only when its turn comes, after odm_b was written.
        change = {'partition-size:odm_b': '0x1000', 'partition-size:system_ext_b': hex(sizes['system_ext'] + 8192)}
        run = self.phone(folder, manifest, **change)
        code, out, log = run('check')
        self.assertEqual((code, log), (0, []), out)
        self.assertIn('to be resized: odm_b system_ext_b', out)
        self.assertIn('they grow by %d bytes in all' % (sizes['odm'] - 4096), out)
        self.assertIn('slot A holds 1048576 bytes', out)
        self.assertFalse((self.tool / 'resized').exists())
        code, out, log = run('flash')
        self.assertEqual(code, 0, out)
        self.assertEqual((self.tool / 'resized').read_text().split('\n')[:-1],
                         ['odm_b %d after 0 writes' % sizes['odm'], 'system_ext_b %d after 1 writes' % sizes['system_ext']])
        self.assertEqual([line.split()[0] for line in log], ['odm_b', 'system_ext_b', 'vbmeta_system_b', 'vbmeta_b'])
        self.assertFalse((self.tool / 'other').exists())
        # A phone that refuses to grow a partition gets no image at all.
        for flag, text in (('fail-resize-odm_b', 'refused to resize odm_b'), ('deaf-resize-odm_b', 'did not take the requested size')):
            run = self.phone(folder, manifest, **change)
            (self.tool / flag).write_text('')
            code, out, log = run('flash')
            self.assertEqual((code, log), (1, []), out)
            self.assertIn(text, out)
            self.assertIn('No image was written', out)

    def test_a_failed_write_says_the_set_is_mixed(self):
        manifest, folder = self.make()
        run = self.phone(folder, manifest)
        (self.tool / 'fail-system_ext_b').write_text('')
        code, out, log = run('flash')
        self.assertEqual((code, [line.split()[0] for line in log]), (1, ['odm_b']))
        self.assertIn('mixed set', out)

    def test_a_mixed_set_is_refused(self):
        images = pkg.packet_images(self.kit, self.root)
        pkg.check_chain(self.kit, dict(images))               # the unrepaired set is consistent
        pkg.apply_repairs(self.root, images)
        pkg.check_chain(self.kit, dict(images))               # and so is the repaired one
        with self.assertRaisesRegex(pkg.Stop, 'set is mixed'):
            pkg.check_chain(self.kit, dict(images, odm=self.image))
        with self.assertRaisesRegex(pkg.Stop, 'set is mixed'):
            pkg.check_chain(self.kit, dict(images, vbmeta_system=self.vbmeta2))
        with self.assertRaisesRegex(pkg.Stop, 'not a valid signed table'):
            pkg.check_chain(self.kit, dict(images, vbmeta=b'\0' * 65536))
        other = dict(images)
        del other['vbmeta_system']
        with self.assertRaisesRegex(pkg.Stop, 'no signed table describes system_ext_b'):
            pkg.check_chain(self.kit, other)

    def test_repairs_must_fit_the_packet(self):
        folder = sorted(self.root.glob('pdx256-policyfix-*'))[-1]
        hidden = folder.with_name('hidden-policyfix')
        folder.rename(hidden)
        try:
            with self.assertRaisesRegex(pkg.Stop, 'b_policy_fix.py build'):
                self.make(dry_run=True)
        finally:
            hidden.rename(folder)
        images = pkg.packet_images(self.kit, self.root)
        images['odm'] = images['odm'][:-1] + b'\x01'
        with self.assertRaisesRegex(pkg.Stop, 'was not built from the installed odm_b'):
            pkg.apply_repairs(self.root, images)


if __name__ == '__main__':
    unittest.main()
