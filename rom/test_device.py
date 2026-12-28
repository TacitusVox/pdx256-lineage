#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""What super.c does with the phone's storage and device mapper. test_phone.c stands in for both.

    python3 -I rom/test_device.py        needs gcc and the zlib headers
"""
import hashlib
import os
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_super as base
from test_super import GROUPS, MIB, NAMES, ROOM, Table, read, total

WRAPPED = 'open fstat ioctl pread pwrite fsync usleep'
FLAGS = os.environ.get('SUPER_FLAGS', '-O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=all')
START = [12288 + n * ROOM for n in (3, 4, 5, 0, 1, 2)]      # the three backups, then the three first copies


def build(out):
    subprocess.run(['gcc', '-std=c11', *FLAGS.split(), '-U_FORTIFY_SOURCE', '-o', str(out), str(HERE / 'super.c'), str(HERE / 'test_phone.c'), '-lz',
                    '-Wl,' + ','.join('--wrap=' + name for name in WRAPPED.split())], check=True)
    return out


def rows(pieces):
    text, at = '', 0
    for start, sectors in pieces:
        text += '%d %d linear 259:7 %d\n' % (at, sectors, start)
        at += sectors
    return text


class DeviceTest(base.Case):
    @classmethod
    def setUpClass(cls):
        cls.temp = base.tempfile.TemporaryDirectory(prefix='test-device-')
        cls.top = Path(cls.temp.name)
        cls.tool = str(build(cls.top / 'super'))

    def start(self, table, tables=None):
        """The phone with all its partitions mapped, as a recovery does it"""
        self.dir = Path(base.tempfile.mkdtemp(dir=self.top))
        for folder in 'named', 'mapper', 'sideload':
            (self.dir / folder).mkdir()
        self.disk = table.write(self.dir / 'named/super', tables)
        self.old = table
        for name, (_, _, pieces) in table.parts.items():
            if pieces:
                (self.dir / 'mapper' / name).write_text(rows(pieces))
        os.environ['PHONE'] = str(self.dir)

    def steps(self):
        log = self.dir / 'log'
        text = log.read_text().splitlines() if log.exists() else []
        log.unlink(missing_ok=True)
        return [s for s in text if s not in ('open super', 'open super rw')]

    def stopped(self, text, *args, **env):
        os.environ.update(env)
        try:
            r = self.run_tool(*args)
        finally:
            for key in env:
                del os.environ[key]
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(text, r.stderr)

    def small(self):
        return self.phone(24 * MIB, (1,) * 7, (1, 2, 3, 1, 1, 1, 1))

    def test_every_step_of_a_resize(self):
        self.start(self.small())
        (self.dir / 'mapper/odm_b').unlink()        # not mapped, as after Format Data
        self.good('resize', '_b', 'system=%d' % (5 * MIB), 'odm=4096')
        table = [s for at in START for s in ('write super %d' % at, 'fsync super', 'flush super', 'read super %d' % at)]
        steps = self.steps()
        # Reading the old table is of no interest here, only what is read back.
        steps = [s for before, s in zip(['', *steps], steps) if not s.startswith('read super') or before == 'flush super']
        self.assertEqual(steps, [
            'status system_b', *table,
            'create odm_b', 'load odm_b', 'resume odm_b', *('no link odm_b', 'wait') * 2, 'open odm_b rw', 'flush odm_b',
            'status system_b', 'load system_b', 'resume system_b', 'open system_b rw', 'flush system_b'])
        parts = read(self.disk)[0][0]
        for name, (_, _, pieces) in parts.items():
            self.assertEqual((self.dir / 'mapper' / name).read_text(), rows(pieces), name)

    def test_nothing_changes_while_somebody_uses_a_partition(self):
        self.start(self.small())
        before = self.disk.read_bytes()
        (self.dir / 'system_a.busy').touch()        # the other slot does not matter
        (self.dir / 'system_b.busy').touch()
        for word in 'fit', 'resize':
            self.stopped('system_b is in use. Restart the recovery', word, '_b', 'odm=4096', 'system=4096')
        self.assertEqual(self.disk.read_bytes(), before)
        self.good('fit', '_b', 'odm=4096')
        self.good('resize', '_b', 'odm=4096')

    def test_leftovers_of_an_update_are_closed_before_their_room_is_used(self):
        old = self.phone(24 * MIB, (1,) * 7, (1, 2, 3, 1, 1, 1, 1), groups=(*GROUPS, 'cow'))
        end = max(sum(p) for _, _, pieces in old.parts.values() for p in pieces)
        self.start(Table(old.size, dict(old.parts, **{'system_b-cow': [3, 0, [(end, 2048)]]}), groups=old.groups))
        (self.dir / 'system_b-cow.busy').touch()
        self.stopped('system_b-cow is in use', 'fit', '_b', 'system=4096')
        self.stopped('system_b-cow is in use', 'resize', '_b', 'system=4096')
        (self.dir / 'system_b-cow.busy').unlink()
        self.steps()
        self.good('resize', '_b', 'system=%d' % (8 * MIB))
        steps = self.steps()
        self.assertLess(steps.index('remove system_b-cow'), steps.index('write super %d' % START[0]))
        self.assertFalse((self.dir / 'mapper/system_b-cow').exists())
        self.assertNotIn('system_b-cow', read(self.disk)[0][0])

    def test_power_lost_during_every_write(self):
        """The program itself is cut off. Every slot has one whole table at any time."""
        for number in range(1, 7):
            for cut in 0, 512, 1536:
                self.start(self.small())
                os.environ['CUT'] = '%d:%d' % (number, cut)
                try:
                    r = subprocess.run([self.tool, 'resize', '_b', 'system=%d' % (5 * MIB)], capture_output=True, text=True)
                finally:
                    del os.environ['CUT']
                self.assertEqual(r.returncode, 9, r.stderr)
                for slot in '_a', '_b':
                    self.good('fit', slot, 'odm=4096')
                self.good('resize', '_b', 'system=%d' % (5 * MIB))
                self.assertEqual(total(read(self.disk)[5][0]['system_b'][2]), 5 * MIB)

    def test_storage_that_keeps_a_wrong_bit(self):
        for number in range(1, 7):
            self.start(self.small())
            self.stopped('does not read back as written', 'resize', '_b', 'system=4096', FLIP=str(number))

    def test_a_device_that_keeps_its_old_sectors(self):
        self.start(self.small())
        (self.dir / 'system_b.deaf').touch()
        self.stopped('/dev/block/mapper/system_b has 3145728 bytes and should have 4096', 'resize', '_b', 'system=4096')

    def package(self, data, method=base.zipfile.ZIP_DEFLATED, name='p.zip'):
        with base.zipfile.ZipFile(self.dir / name, 'w', method) as z:
            z.writestr('system.img', data)
        return self.dir / name

    def test_links_that_are_old_or_late(self):
        """Another program makes the links in /dev/block/mapper. Without a look at the number of the device behind
        them, the image goes into the other slot, because its partition has the same size here."""
        data = os.urandom(MIB)
        for link, text in ('system_a 1000', 'it leads to another partition'), ('- 1000', 'No such file or directory'):
            self.start(self.phone(24 * MIB, (1,) * 7, (1,) * 7))
            (self.dir / 'system_b.link').write_text(link)
            self.stopped('cannot open /dev/block/mapper/system_b: ' + text, 'resize', '_b', 'system=%d' % MIB)
        for link in 'system_a 5', '- 5':
            self.start(self.phone(24 * MIB, (1,) * 7, (1,) * 7))
            (self.dir / 'system_b.link').write_text(link)
            self.good('resize', '_b', 'system=%d' % MIB)
            self.assertEqual(self.steps().count('wait'), 5)
            before = bytearray(self.disk.read_bytes())
            self.good('write', '/dev/block/mapper/system_b', MIB, hashlib.sha256(data).hexdigest(), self.package(data), 'system.img')
            (start, sectors), = read(self.disk)[0][0]['system_b'][2]
            before[start * 512:(start + sectors) * 512] = data
            self.assertEqual(self.disk.read_bytes(), bytes(before))

    def test_open(self):
        """Only what is not mapped yet, and only with the sectors that the table of this slot gives it. An update of
        the phone changes one table, so the other slot's is older and has other places."""
        old = self.phone(24 * MIB, (1,) * 7, (1, 2, 3, 1, 1, 0, 1))
        self.start(old, {0: self.phone(24 * MIB, (2,) * 7, (1,) * 7)})
        before = self.disk.read_bytes()
        for name in 'system_b', 'product_b', 'system_a':
            (self.dir / 'mapper' / name).unlink()
        self.good('open', '_b', 'system', 'vendor', 'odm', 'nothing')
        self.assertEqual([s for s in self.steps() if not s.startswith('read super')], [
            'create system_b', 'load system_b', 'resume system_b', *('no link system_b', 'wait') * 2, 'open system_b rw', 'flush system_b',
            'status odm_b'])
        self.assertEqual((self.dir / 'mapper/system_b').read_text(), rows(old.parts['system_b'][2]))
        self.assertEqual(self.disk.read_bytes(), before)
        self.stopped('the slot has to be _a or _b', 'open', 'b', 'system')

    def test_a_cable_that_comes_loose(self):
        """During ADB sideload the zip lies on the PC. A recovery starts with boot, so boot keeps what it had."""
        old, new = os.urandom(9 * MIB), os.urandom(9 * MIB)
        self.start(self.small())
        boot = self.dir / 'named/boot_b'
        args = 'write', '/dev/block/by-name/boot_b', len(new), hashlib.sha256(new).hexdigest(), '/sideload/package.zip', 'system.img'
        for method in base.zipfile.ZIP_STORED, base.zipfile.ZIP_DEFLATED:
            boot.write_bytes(old)
            self.package(new, method, 'sideload/package.zip')
            for sent in 1000, MIB, 5 * MIB, 9 * MIB:
                self.stopped('cannot read /sideload/package.zip: Input/output error. Check the cable to the PC\n', *args, CABLE=str(sent))
                self.assertEqual(boot.read_bytes(), old)
            self.good(*args)
            self.assertEqual(boot.read_bytes(), new)
        (self.dir / 'sideload/package.zip').unlink()
        self.stopped('cannot open /sideload/package.zip: No such file or directory. Check the cable to the PC\n', *args)
        self.stopped('cannot open /sdcard/package.zip: No such file or directory\n', *args[:4], '/sdcard/package.zip', 'system.img')

    def test_an_image_lands_in_its_own_sectors(self):
        self.start(self.phone(20 * MIB, (1,) * 7, (1, 1, 1, 1, 1, 1, 1)))
        self.good('resize', '_b', 'system=%d' % (4 * MIB), 'vendor=4096')
        before, data = self.disk.read_bytes(), os.urandom(4 * MIB - 8192) + bytes(8192)
        value, package = hashlib.sha256(data).hexdigest(), self.package(data)
        pieces = read(self.disk)[0][0]['system_b'][2]
        self.assertGreater(len(pieces), 1)
        args = 'write', '/dev/block/mapper/system_b', len(data), value, package, 'system.img'
        for name in 'system_b.busy', 'mounts':
            (self.dir / name).write_text('%s /system ext4 ro 0 0\n' % (self.dir / 'mapper/system_b'))
            self.stopped('cannot open /dev/block/mapper/system_b: it is in use', *args)
            (self.dir / name).unlink()
        self.assertEqual(self.disk.read_bytes(), before)
        (self.dir / 'system_b.ro').touch()
        self.steps()
        self.good(*args)
        steps = self.steps()
        self.assertEqual([s for s in steps if s[:5] in ('open ', 'write', 'fsync', 'flush')], [
            'open system_b rw alone', 'open system_b rw alone', *[s for s in steps if s.startswith('write')], 'fsync system_b', 'flush system_b',
            'open system_b direct'])
        after = bytearray(before)
        at = 0
        for start, sectors in pieces:
            after[start * 512:(start + sectors) * 512] = data[at:at + sectors * 512]
            at += sectors * 512
        self.assertEqual(self.disk.read_bytes(), bytes(after))
        self.stopped('does not read back as written', *args, FLIP='1')

    def test_short_and_interrupted_reads_and_writes(self):
        self.start(self.small())
        os.environ['SHORT'] = '1'
        try:
            self.good('resize', '_b', 'system=%d' % (5 * MIB))
            data = os.urandom(5 * MIB)
            self.good('write', '/dev/block/mapper/system_b', len(data), hashlib.sha256(data).hexdigest(), self.package(data), 'system.img')
        finally:
            del os.environ['SHORT']
        self.assertEqual(self.good('hash', '/dev/block/mapper/system_b', len(data)).strip(), hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    unittest.main()
