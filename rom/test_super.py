#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""super.c against a second implementation of the table format, written here after Android's
metadata_format.h. Files stand in for the phone's storage, so nothing is mapped.

    python3 -I rom/test_super.py        needs gcc and the zlib headers
"""
import hashlib
import io
import os
import random
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIB, SECTOR, ROOM = 1 << 20, 512, 65536
NAMES = ('odm', 'product', 'system', 'system_dlkm', 'system_ext', 'vendor', 'vendor_dlkm')
GROUPS = ('default', 'somc_dynamic_partitions_a', 'somc_dynamic_partitions_b')


def with_sum(form, before, *after):
    """A struct whose third field is the SHA-256 of itself with zeros there."""
    zero = struct.pack(form, *before, bytes(32), *after)
    return struct.pack(form, *before, hashlib.sha256(zero).digest(), *after)


def resealed(blob, tables=None):
    """A table that was changed, with right checksums, so that the values themselves are looked at."""
    size = tables or struct.unpack_from('<I', blob, 44)[0]
    struct.pack_into('<I', blob, 44, size)
    blob[48:80] = hashlib.sha256(blob[256:256 + size]).digest()
    blob[12:44] = bytes(32)
    blob[12:44] = hashlib.sha256(blob[:256]).digest()
    return blob


class Table:
    """parts: name -> [group, attributes, [(start, sectors), ...]] in sectors of 512 bytes"""

    def __init__(self, size, parts, slots=3, minor=2, flags=1, limit=0, groups=GROUPS):
        self.size, self.parts, self.slots, self.minor, self.flags, self.limit, self.groups = size, parts, slots, minor, flags, limit, groups

    def blob(self):
        rows = extents = b''
        count = 0
        for name, (group, attributes, pieces) in self.parts.items():
            rows += struct.pack('<36s4I', name.encode(), attributes, count, len(pieces), group)
            for start, sectors in pieces:
                extents += struct.pack('<QIQI', sectors, 0, start, 0)
            count += len(pieces)
        groups = b''.join(struct.pack('<36sIQ', g.encode(), 0, self.limit if n else 0) for n, g in enumerate(self.groups))
        device = struct.pack('<QIIQ36sI', 2048, MIB, 0, self.size, b'super', 0)
        body, lists = b'', []
        for data, each in ((rows, 52), (extents, 24), (groups, 48), (device, 64)):
            lists += [len(body), len(data) // each, each]
            body += data
        length = 256 if self.minor == 2 else 128
        tail = struct.pack('<I32s12I', len(body), hashlib.sha256(body).digest(), *lists)
        if self.minor == 2:
            tail += struct.pack('<I124s', self.flags, b'')
        return with_sum('<IHHI32s%ds' % len(tail), (0x414C5030, 10, self.minor, length), tail) + body

    def geometry(self):
        return with_sum('<II32sIII', (0x616C4467, 52), ROOM, self.slots, 4096).ljust(4096, b'\0')

    def write(self, path, tables=None):
        """tables: another table for one slot, by its number"""
        with open(path, 'wb') as f:
            f.truncate(self.size)
            f.seek(4096)
            f.write(self.geometry() * 2)
            for n in range(2 * self.slots):
                f.seek(12288 + n * ROOM)
                f.write((tables or {}).get(n % self.slots, self).blob())
        return path


def read(path, slots=3):
    """Every copy of the table as the phone would see it: [(parts, minor, flags), ...]"""
    data = Path(path).read_bytes()[:12288 + 2 * slots * ROOM]
    out = []
    for n in range(2 * slots):
        b = data[12288 + n * ROOM:][:ROOM]
        magic, major, minor, length = struct.unpack_from('<IHHI', b)
        assert (magic, major, length) == (0x414C5030, 10, 256 if minor == 2 else 128)
        assert hashlib.sha256(b[:12] + bytes(32) + b[44:length]).digest() == b[12:44]
        size, sum_, *lists = struct.unpack_from('<I32s12I', b, 44)
        body = b[length:length + size]
        assert hashlib.sha256(body).digest() == sum_
        po, pn, ps, eo, en, es, go, gn, gs, bo, bn, bs = lists
        assert (ps, es, gs, bs) == (52, 24, 48, 64) and bn == 1
        assert (po, eo, go, bo) == (0, pn * ps, pn * ps + en * es, pn * ps + en * es + gn * gs) and size == bo + bs
        extents = [struct.unpack_from('<QIQI', body, eo + i * es) for i in range(en)]
        parts = {}
        for i in range(pn):
            name, attributes, first, count, group = struct.unpack_from('<36s4I', body, po + i * ps)
            pieces = [(start, sectors) for sectors, kind, start, source in extents[first:first + count] if (kind, source) == (0, 0)]
            assert len(pieces) == count
            parts[name.split(b'\0')[0].decode()] = [group, attributes, pieces]
        out.append((parts, minor, struct.unpack_from('<I', b, 128)[0] if minor == 2 else 0))
    return out


# Stands in for the C library's functions in a second build: the power goes in the middle of write number
# TORN, or the first read after a write gives something else than what was written.
FAULTS = '''#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
static int writes;
ssize_t test_pwrite(int fd, const void *data, size_t bytes, off_t at)
{
	int number, kept;

	if (getenv("TORN") && sscanf(getenv("TORN"), "%d:%d", &number, &kept) == 2 && writes == number)
		_exit(pwrite(fd, data, kept, at) == kept ? 9 : 8);
	writes++;
	return pwrite(fd, data, bytes, at);
}
ssize_t test_pread(int fd, void *data, size_t bytes, off_t at)
{
	ssize_t n = pread(fd, data, bytes, at);

	if (getenv("SPOILED") && writes && n > 0)
		*(char *)data ^= 1;
	return n;
}
'''


def total(pieces):
    return sum(sectors for _, sectors in pieces) * SECTOR


class Case(unittest.TestCase):
    flags = '-O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all'

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='test-super-')
        cls.top = Path(cls.temp.name)
        cls.tool = os.environ.get('SUPER_TOOL')
        if not cls.tool:
            cls.tool = str(cls.top / 'super')
            cls.compile(cls.tool)

    @classmethod
    def source(cls):
        return HERE / 'super.c'

    @classmethod
    def compile(cls, out, *more):
        subprocess.run(['gcc', '-std=c11', *cls.flags.split(), '-Wall', '-Wextra', '-Werror', '-o', str(out), str(cls.source()), *more, '-lz'],
                       check=True)

    @classmethod
    def faulty(cls):
        """The program with a storage that fails when TORN or SPOILED say so."""
        out = cls.top / 'faulty'
        if not out.exists():
            (cls.top / 'faults.c').write_text(FAULTS)
            subprocess.run(['gcc', '-c', '-o', str(cls.top / 'faults.o'), str(cls.top / 'faults.c')], check=True)
            # Without the checks that some compilers put in front of pread(), which would go past the stand-in.
            cls.compile(out, '-U_FORTIFY_SOURCE', '-Dpwrite=test_pwrite', '-Dpread=test_pread', str(cls.top / 'faults.o'))
        return out

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_tool(self, *args, disk=None):
        env = dict(os.environ, ASAN_OPTIONS='detect_leaks=0')
        r = subprocess.run([*self.tool.split(), *(('-s', str(disk)) if disk else ()), *map(str, args)], capture_output=True, text=True, env=env)
        self.assertNotIn('Sanitizer', r.stderr)
        self.assertNotIn('runtime error', r.stderr)
        self.assertIn(r.returncode, (0, 1, 2), r.stderr)
        return r

    def good(self, *args, **kw):
        r = self.run_tool(*args, **kw)
        self.assertEqual((r.returncode, r.stderr), (0, ''), r.stdout + r.stderr)
        return r.stdout

    def refused(self, text, *args, disk=None):
        before = Path(disk).read_bytes() if disk else None
        r = self.run_tool(*args, disk=disk)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stderr, r'\ASTOP: .*\n\Z')
        self.assertIn(text, r.stderr)
        if disk:
            self.assertEqual(Path(disk).read_bytes(), before)

    def phone(self, size=64 * MIB, a=(1, 3, 5, 1, 2, 6, 1), b=(1, 2, 4, 1, 2, 5, 1), **kw):
        """Both slots one after the other, in MiB, as the factory and fastboot leave them."""
        parts, at = {}, 2048
        for n, name in enumerate(NAMES):
            for group, (suffix, sizes) in enumerate((('_a', a), ('_b', b)), 1):
                parts[name + suffix] = [group, 1, []]
        for group, (suffix, sizes) in enumerate((('_a', a), ('_b', b)), 1):
            for name, mib in zip(NAMES, sizes):
                if mib:
                    parts[name + suffix][2] = [(at, mib * 2048)]
                    at += mib * 2048
        return Table(size, parts, **kw)


class TableTest(Case):
    def check(self, path, old, slot, sizes, slots=3):
        """What has to be true after every change."""
        copies = read(path, slots)
        self.assertTrue(all(c == copies[0] for c in copies))
        parts, minor, flags = copies[0]
        self.assertEqual((minor, flags), (old.minor, old.flags if old.minor == 2 else 0))
        self.assertEqual(list(parts), list(old.parts))
        taken = []
        for name, (group, attributes, pieces) in parts.items():
            was = old.parts[name]
            self.assertEqual(group, was[0])
            if name.endswith(slot) and name[:-2] in sizes:
                self.assertEqual(total(pieces), sizes[name[:-2]])
                self.assertEqual(attributes, was[1] & ~4)
                self.assertTrue(all(start % 2048 == 0 and sectors % 8 == 0 for start, sectors in pieces))
            else:
                self.assertEqual((attributes, pieces), (was[1], was[2]))
            taken += pieces
        taken.sort()
        self.assertGreaterEqual(taken[0][0], 2048)
        self.assertLessEqual(sum(taken[-1]) * SECTOR, old.size)
        for (start, sectors), (after, _) in zip(taken, taken[1:]):
            self.assertLessEqual(start + sectors, after)
        return parts

    def test_the_real_sizes(self):
        """The set of 24 December on slot B, beside a slot A of the size Sony's Android has."""
        a = dict(zip(NAMES, (2371584, 2000683008, 965726208, 12374016, 1300000768, 1650360320, 93687808)))
        b = dict(odm=2371584, product=1223532544, system=861941760, system_dlkm=12374016, system_ext=455389184, vendor=1650360320, vendor_dlkm=93687808)
        parts, at = {n + s: [g, 1, []] for n in NAMES for g, s in ((1, '_a'), (2, '_b'))}, 2048
        for suffix, sizes in (('_a', a), ('_b', b)):
            for name in NAMES:
                parts[name + suffix][2] = [(at, sizes[name] // SECTOR)]
                at = (at + sizes[name] // SECTOR + 2047) // 2048 * 2048
        old = Table(19327352832, parts, limit=19323158528)
        path = old.write(self.top / 'real.img')
        new = dict(b, product=2497208320, system=1235640320, system_ext=690257920)
        out = self.good('resize', '_b', *('%s=%d' % row for row in new.items()), disk=path)
        self.assertIn('product_b        1223532544 ->  2497208320', out)
        with open(path, 'rb') as f:
            (self.top / 'head.img').write_bytes(f.read(MIB))
        self.check(self.top / 'head.img', old, '_b', new)
        text = self.good('list', disk=path)
        self.assertEqual(text.count('product_b              2497208320'), 2)
        path.unlink()

    def test_only_reads_unless_told(self):
        old = self.phone()
        path = old.write(self.top / 'fit.img')
        before = path.read_bytes()
        self.assertIn('system_b            4194304 ->     8388608', self.good('fit', '_b', 'system=8388608', disk=path))
        self.good('list', disk=path)
        self.assertEqual(path.read_bytes(), before)

    def test_the_rest_of_super_stays(self):
        old = self.phone()
        path = old.write(self.top / 'rest.img')
        with open(path, 'r+b') as f:
            f.seek(MIB)
            f.write(os.urandom(4 * MIB))
        before = path.read_bytes()
        self.good('resize', '_b', 'system=8388608', 'vendor=4096', disk=path)
        after = path.read_bytes()
        self.assertEqual(before[:12288], after[:12288])
        self.assertEqual(before[12288 + 6 * ROOM:], after[12288 + 6 * ROOM:])
        self.check(path, old, '_b', dict(system=8388608, vendor=4096))

    def test_random_layouts(self):
        for seed in range(int(os.environ.get('ROUNDS', 60))):
            r = random.Random(seed)
            slots, size = r.choice((2, 3)), r.choice((32, 48, 64)) * MIB
            free, parts = list(range(1, size // MIB)), {n + s: [g, r.choice((0, 1, 5, 9)), []] for n in NAMES for g, s in ((1, '_a'), (2, '_b'))}
            r.shuffle(free)
            for part in parts.values():
                for _ in range(r.choice((0, 1, 1, 2, 3))):
                    if len(free) > 8:
                        sectors = r.choice((8, 1000, 1001, 2040, 2048))
                        part[2].append((free.pop() * 2048 + r.choice((0, 0, 2048 - sectors)), sectors))
            minor = r.choice((0, 1, 2))
            if not minor:
                for part in parts.values():
                    part[1] &= 1
            old = Table(size, parts, slots, minor, r.choice((0, 1, 3)))
            other = Table(size, {n: [g, 1, []] for n, (g, _, _) in parts.items()}, slots, minor, 1)
            slot = r.choice(('_a', '_b'))
            path = old.write(self.top / 'random.img', {'_ab'.index(slot[1]) % 2 ^ 1 ^ 1: old, ('_a', '_b').index(slot) ^ 1: other})
            names = r.sample(NAMES, r.randint(1, 7))
            gone = [p for n, part in parts.items() if not (n[-2:] == slot and n[:-2] in names) for p in part[2]]
            used = {start // 2048 for start, _ in gone}
            room = (size // MIB - 1 - len(used)) * 256
            sizes = {}
            for n in names:
                sizes[n] = r.randint(1, max(1, room // len(names) - 256)) * 4096
            with self.subTest(seed=seed):
                self.good('resize', slot, *('%s=%d' % row for row in sizes.items()), disk=path)
                self.check(path, old, slot, sizes, slots)

    def test_the_last_block_of_room_can_be_used(self):
        old = self.phone(16 * MIB, (1, 1, 1, 1, 1, 1, 1), (1, 1, 1, 1, 1, 1, 1))
        path = old.write(self.top / 'full.img')
        self.good('resize', '_b', 'system=%d' % (2 * MIB), disk=path)
        # The room was there, but not in one piece.
        self.assertEqual(len(self.check(path, old, '_b', dict(system=2 * MIB))['system_b'][2]), 2)
        old.parts = read(path)[0][0]
        self.refused('5 MB are needed and 3 MB are free beside the other slot', 'resize', '_b', 'system=%d' % (2 * MIB + 4096), 'odm=%d' % (2 * MIB), disk=path)

    def test_a_damaged_copy(self):
        old = self.phone()
        for copies, text in (((1,), 'first table of slot b'), ((4,), '')):
            path = old.write(self.top / 'damaged.img')
            with open(path, 'r+b') as f:
                for n in copies:
                    f.seek(12288 + n * ROOM + 280)       # behind the end of a name, where only the checksum notices it
                    f.write(b'damage')
            self.assertIn(text, self.good('resize', '_b', 'system=8192', disk=path))
            self.check(path, old, '_b', dict(system=8192))
        # One geometry block is enough as well.
        path = old.write(self.top / 'damaged.img')
        with open(path, 'r+b') as f:
            f.seek(4100)
            f.write(b'damage')
        self.good('fit', '_b', 'system=8192', disk=path)
        with open(path, 'r+b') as f:
            f.seek(8200)
            f.write(b'damage')
        self.refused("holds no partition table. Flash Sony's firmware from a PC, then install the zip again\n", 'resize', '_b', 'system=8192', disk=path)
        path = old.write(self.top / 'damaged.img')
        with open(path, 'r+b') as f:
            for n in (1, 4):
                f.seek(12288 + n * ROOM + 20)
                f.write(b'damage')
        self.refused("slot b has no usable partition table: its header is damaged. Flash Sony's firmware from a PC, then install the zip again\n",
                     'resize', '_b', 'system=8192', disk=path)
        self.good('resize', '_a', 'system=8192', disk=path)

    def test_a_first_copy_of_an_unknown_kind(self):
        """Whole, but not known here. It can be newer than its backup, so the backup is no way out."""
        path = self.phone().write(self.top / 'newer.img')
        newer = self.phone(groups=(*GROUPS[:2], 'group.of.tomorrow'))
        for copy, first in ((1, True), (4, False)):
            whole = bytearray(self.phone().write(path).read_bytes())
            whole[12288 + copy * ROOM:12288 + (copy + 1) * ROOM] = newer.blob().ljust(ROOM, b'\0')
            path.write_bytes(whole)
            if first:
                self.refused('slot b has no usable partition table: it has a group of an unknown kind', 'fit', '_b', 'system=8192', disk=path)
                self.refused('slot b has no usable partition table: it has a group of an unknown kind', 'resize', '_b', 'system=8192', disk=path)
            else:
                self.good('resize', '_b', 'system=8192', disk=path)

    def test_power_lost_while_the_table_is_written(self):
        """One valid copy for each slot at any time, also where the first copy was damaged before."""
        old = self.phone(32 * MIB, (1,) * 7, (1, 2, 4, 1, 2, 5, 1))
        path = old.write(self.top / 'cut.img')
        whole, sizes = path.read_bytes(), dict(system=3 * MIB, vendor=8 * MIB, product=4096)
        words = ['%s=%d' % row for row in sizes.items()]
        for damaged in ((), (1,), (0, 1, 2)):
            before = bytearray(whole)
            for n in damaged:
                before[12288 + n * ROOM + 300] ^= 1
            for done in range(6):
                for cut in 0, 512, 1024, 1536:
                    path.write_bytes(before)
                    r = subprocess.run([self.faulty(), '-s', path, 'resize', '_b', *words], capture_output=True, text=True,
                                       env=dict(os.environ, ASAN_OPTIONS='detect_leaks=0', TORN='%d:%d' % (done, cut)))
                    self.assertEqual(r.returncode, 9, r.stderr)
                    self.assertNotEqual((done, cut) == (0, 0), path.read_bytes() != before)
                    self.good('fit', '_a', 'system=4096', disk=path)
                    self.good('resize', '_b', *words, disk=path)
                    self.check(path, old, '_b', sizes)

    def test_storage_that_does_not_keep_the_table(self):
        path = self.phone().write(self.top / 'spoiled.img')
        r = subprocess.run([self.faulty(), '-s', path, 'resize', '_b', 'system=4096'], capture_output=True, text=True,
                           env=dict(os.environ, ASAN_OPTIONS='detect_leaks=0', SPOILED='1'))
        self.assertEqual((r.returncode, r.stderr), (1, 'STOP: the partition table does not read back as written\n'))

    def test_tables_that_are_refused(self):
        path = self.top / 'odd.img'

        def odd(text, change):
            table = self.phone()
            change(table)
            table.write(path)
            r = self.run_tool('resize', '_b', 'system=8192', disk=path)
            self.assertEqual(r.returncode, 1)
            self.assertIn(text, r.stdout + r.stderr)

        def outside(t): t.parts['odm_a'][2] = [(t.size // 512 - 8, 16)]
        def in_front(t): t.parts['odm_a'][2] = [(1024, 8)]
        def overlap(t): t.parts['odm_a'][2] = [(t.parts['system_a'][2][0][0] + 8, 8)]
        def suffixed(t): t.parts['odm_a'][1] = 3
        def unknown(t): t.parts['odm_a'][1] = 17
        def no_group(t): t.parts['odm_a'][0] = 7
        def nothing(t): t.parts['odm_a'][2] = [(4096, 0)]
        def odd_name(t): t.parts['odm a'] = [1, 1, []]
        odd('points outside of super', outside)
        odd('points outside of super', in_front)
        odd('points outside of super', nothing)
        odd('overlap', overlap)
        for change in (suffixed, unknown, no_group, odd_name):
            odd('a partition of an unknown kind', change)
        table = self.phone()
        table.write(path)
        with open(path, 'ab') as f:
            f.write(bytes(4096))
        self.refused('no usable partition table', 'resize', '_b', 'system=8192', disk=path)
        # What a wrong value in one field of a valid table does. The lists follow the header in this order:
        # partitions of 52 bytes, extents of 24, groups of 48, the device of 64.
        table = self.phone()
        parts, extents = len(table.parts), sum(len(p[2]) for p in table.parts.values())
        groups = 256 + parts * 52 + extents * 24
        device = groups + 3 * 48

        def field(text, at, form, value, tables=None, more=b''):
            table.write(path)
            blob = bytearray(table.blob() + more)
            struct.pack_into(form, blob, at, value)
            resealed(blob, tables or len(blob) - 256)
            with open(path, 'r+b') as f:
                for n in (1, 4):
                    f.seek(12288 + n * ROOM)
                    f.write(blob)
            self.refused('slot b has no usable partition table: it ' + text, 'resize', '_b', 'system=8192', disk=path)
        field('is too long', 44, '<I', ROOM, tables=ROOM)
        field('uses more than one device', 80 + 3 * 12 + 4, '<I', 2, more=bytes(64))
        field("does not belong to this phone's super", device + 24 + 36, '<I', 1)
        field("does not belong to this phone's super", device + 24, '<8s', b'other')
        field("does not belong to this phone's super", device, '<Q', 512)
        field('has a group of an unknown kind', groups + 48 + 36, '<I', 1)
        field('has a group twice', groups + 48, '<36s', GROUPS[2].encode())
        field('has a partition twice', 256 + 52, '<36s', b'odm_a')
        # The group is smaller than super.
        self.phone(limit=20 * MIB).write(path)
        self.refused('somc_dynamic_partitions_b may hold 20971520 bytes and would hold 25165824', 'resize', '_b', 'system=%d' % (12 * MIB), disk=path)

    def test_sectors_of_zeros_take_no_room(self):
        old = self.phone()
        old.parts['odm_a'][2] = [(0, 4096)]
        blob = bytearray(old.blob())
        at = 256 + len(old.parts) * 52 + 24 * [p for part in old.parts.values() for p in part[2]].index((0, 4096))
        self.assertEqual(struct.unpack_from('<QIQI', blob, at), (4096, 0, 0, 0))
        struct.pack_into('<I', blob, at + 8, 1)
        old.blob = lambda: bytes(resealed(blob))
        path = old.write(self.top / 'zeros.img')
        self.good('resize', '_b', 'system=8192', disk=path)
        with open(path, 'rb') as f:
            f.seek(12288 + 256)
            self.assertIn(struct.pack('<QIQI', 4096, 1, 0, 0), f.read(ROOM))

    def test_a_partition_that_somebody_deleted(self):
        old = self.phone()
        del old.parts['product_b']
        path = old.write(self.top / 'gone.img')
        self.refused('the phone has no partition product_b. In the recovery choose Reboot > Fastboot, then on the PC: '
                     'fastboot create-logical-partition product_b 4096. Then install the zip again\n', 'fit', '_b', 'system=4096', 'product=4096', disk=path)
        # That is how fastboot makes it.
        old.parts['product_b'] = [0, 0, [(40 * 2048, 8)]]
        old.write(path)
        self.good('resize', '_b', 'system=4096', 'product=%d' % MIB, disk=path)
        self.check(path, old, '_b', dict(system=4096, product=MIB))

    def test_room_that_belongs_to_no_slot(self):
        old = self.phone(48 * MIB, (1,) * 7, (1,) * 7)
        old.parts['scratch'] = [0, 0, [(20 * 2048, 20 * 2048)]]
        path = old.write(self.top / 'scratch.img')
        self.good('fit', '_b', 'system=%d' % (4 * MIB), disk=path)
        self.refused('too little room, and 20 MB of it belong to scratch. If you do not need that: in the recovery choose Reboot > Fastboot, then on '
                     'the PC: fastboot delete-logical-partition scratch. Then install the zip again\n', 'fit', '_b', 'system=%d' % (20 * MIB), disk=path)

    def test_leftovers_of_a_finished_update(self):
        """Android keeps the partitions of the last update in a group of their own until the next one."""
        old = self.phone(24 * MIB, (1,) * 7, (1, 2, 3, 1, 1, 1, 1), groups=(*GROUPS, 'cow'))
        end = max(sum(p) for _, _, pieces in old.parts.values() for p in pieces)
        parts = {}
        for name, part in old.parts.items():
            parts[name] = part
            if name in ('system_b', 'vendor_b'):
                parts[name + '-cow'] = [3, 0, [(end, 2048), (end + 4096, 1000)] if name == 'system_b' else [(end + 2048, 2048)]]
        full = Table(old.size, parts, groups=old.groups)
        path = full.write(self.top / 'cow.img')
        out = self.good('fit', '_b', 'system=%d' % (8 * MIB), disk=path)
        self.assertIn('system_b-cow    left from a finished update, goes\nvendor_b-cow ', out)
        self.good('resize', '_b', 'system=%d' % (8 * MIB), disk=path)
        self.check(path, old, '_b', dict(system=8 * MIB))

    def test_a_phone_that_was_updated_has_one_slot(self):
        """An update renames the partitions of the old slot. The table of the new slot has no others."""
        both = self.phone()
        old = Table(both.size, {n: p for n, p in both.parts.items() if n.endswith('_b')})
        path = old.write(self.top / 'one.img', {0: both, 2: both})
        self.good('resize', '_b', 'system=%d' % (30 * MIB), disk=path)
        self.check(path, old, '_b', dict(system=30 * MIB))

    def test_requests_that_are_refused(self):
        path = self.phone().write(self.top / 'ask.img')
        for text, args in {
                'has to be _a or _b': ('_c', 'system=4096'), 'no size for a partition': ('_b', 'system=4097'), 'no size for': ('_b', 'system=0'),
                'not a number': ('_b', 'system=-4096'), 'not NAME=BYTES': ('_b', 'system'), 'no partition cache_b': ('_b', 'cache=4096'),
                'given twice': ('_b', 'odm=4096', 'odm=4096'), 'MB are needed': ('_b', 'odm=1099511627776')}.items():
            with self.subTest(text):
                self.refused(text, 'resize', *args, disk=path)
        # build.sh gives the finished program the SHA-256 of its source, the build for these tests has none.
        source = hashlib.sha256((HERE / 'super.c').read_bytes()).hexdigest() if os.environ.get('SUPER_TOOL') else 'not known'
        for words in (), ('resize',), ('check', '4096', '0' * 64, path, 'system.img'):
            r = self.run_tool(*words)
            self.assertEqual((r.returncode, r.stderr[:7], r.stderr.splitlines()[1:]), (2, 'list | ', ['SHA-256 of super.c: ' + source]))
        self.refused('is not a partition', 'open', '_b', 'system', disk=path)
        self.refused('cannot open', 'list', disk=None) if not os.path.exists('/dev/block/by-name/super') else None

    def test_one_wrong_value_at_a_time(self):
        """In both copies of slot b, with new checksums unless it says otherwise. That value alone is the reason to stop."""
        path = self.top / 'value.img'
        good, at = self.phone().write(path).read_bytes(), 12288 + ROOM
        size, = struct.unpack_from('<I', good, at + 44)
        extents, = struct.unpack_from('<I', good, at + 92)

        def wrong(text, where, form, value, sums=True):
            data = bytearray(good)
            for b in at, at + 3 * ROOM:
                struct.pack_into(form, data, b + where, value)
                if sums:
                    data[b + 48:b + 80] = hashlib.sha256(data[b + 256:b + 256 + size]).digest()
                    data[b + 12:b + 44] = bytes(32)
                    data[b + 12:b + 44] = hashlib.sha256(data[b:b + 256]).digest()
            path.write_bytes(data)
            with self.subTest(text, where=where, value=value):
                r = self.run_tool('resize', '_b', 'system=8192', disk=path)
                self.assertEqual((r.returncode, path.read_bytes() == data), (1, True), r.stdout)
                self.assertIn('first table of slot b: ' + text, r.stdout)
        first = 256 + extents           # the sectors of odm_a: number, type, start, device
        wrong('it is damaged', first + 12, '<Q', 60 * 2048, sums=False)         # a place that looks right
        wrong('its header is damaged', 128, '<I', 3, sums=False)
        wrong('its version is unknown', 4, '<H', 11)
        wrong('its version is unknown', 6, '<H', 3)
        wrong('it points outside of super', first + 8, '<I', 2)
        wrong('it is too long', 44, '<I', ROOM)

    def test_forms_of_super_that_are_not_known(self):
        path = self.top / 'form.img'
        good = self.phone().write(path).read_bytes()
        for where, value in (40, 512), (40, 2 << 20), (40, ROOM + 1), (44, 1), (44, 5), (48, 512):
            data = bytearray(good)
            for block in 4096, 8192:
                struct.pack_into('<I', data, block + where, value)
                data[block + 8:block + 40] = bytes(32)
                data[block + 8:block + 40] = hashlib.sha256(data[block:block + 52]).digest()
            path.write_bytes(data)
            with self.subTest(where=where, value=value):
                self.refused('super has a form this installer does not know', 'resize', '_b', 'system=8192', disk=path)

    def test_more_tables_that_are_refused(self):
        path = self.top / 'odd2.img'
        table = self.phone(minor=0)                     # a flag that this version does not have yet
        table.parts['odm_a'][1] = 4
        table.write(path)
        self.assertIn('a partition of an unknown kind', self.run_tool('resize', '_b', 'system=8192', disk=path).stdout)
        table = self.phone()                            # one of the two is about to get a new place
        table.parts['odm_a'][2] = [(table.parts['system_b'][2][0][0] + 8, 8)]
        table.write(path)
        self.refused('overlap', 'resize', '_b', 'system=8192', disk=path)

    def test_a_group_and_a_table_can_be_full(self):
        old = self.phone(limit=20 * MIB)
        path = old.write(self.top / 'limit.img')
        self.good('resize', '_b', 'system=%d' % (8 * MIB), disk=path)           # 20 MiB now
        self.refused('may hold 20971520 bytes and would hold 20975616', 'resize', '_b', 'system=%d' % (8 * MIB + 4096), disk=path)
        old = self.phone(b=(0, 2, 4, 1, 2, 5, 1))
        pieces = (ROOM - len(old.blob())) // 24 + 1
        old.parts['odm_a'][2] = [(old.size // 512 - 8 * n - 8, 8) for n in range(pieces)]
        path = old.write(self.top / 'long.img')
        self.good('resize', '_b', 'system=4096', disk=path)
        self.refused('the new partition table is too long', 'resize', '_b', 'odm=4096', disk=path)

    def test_random_damage_never_crashes(self):
        good = self.phone(16 * MIB, (1,) * 7, (1,) * 7).write(self.top / 'fuzz.img').read_bytes()
        area = 12288 + ROOM
        r = random.Random(7)
        for _ in range(int(os.environ.get('ROUNDS', 60)) * 3):
            data = bytearray(good)
            blob = bytearray(good[area:area + 256 + 14 * 52 + 14 * 24 + 3 * 48 + 64])
            for _ in range(r.randint(1, 4)):
                at = r.choice((r.randrange(80, 132), r.randrange(256, len(blob))))
                blob[at] = r.randrange(256)
            resealed(blob)
            for n in (1, 4):
                data[12288 + n * ROOM:12288 + n * ROOM + len(blob)] = blob
            path = self.top / 'fuzz.img'
            path.write_bytes(data)
            r2 = self.run_tool('resize', '_b', 'system=%d' % (2 * MIB), disk=path)
            if r2.returncode:
                self.assertEqual(path.read_bytes(), bytes(data))
            else:
                read(path)


class WriteTest(Case):
    whole = True            # an image that is refused leaves its target as it was

    def refused_image(self, text, target, old, data, package, name='system.img'):
        self.refused(text, 'write', target, len(data), hashlib.sha256(data).hexdigest(), package, name)
        if self.whole:
            self.assertEqual(target.read_bytes(), old)
        else:
            target.write_bytes(old)

    def package(self, data, method=zipfile.ZIP_DEFLATED, name='system.img', stream=False):
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', method) as z:
            z.writestr('first.txt', 'something in front')
            if stream:
                with z.open(name, 'w') as f:
                    f.write(data)
            else:
                z.writestr(name, data)
            z.writestr('last.txt', 'and behind')
        path = self.top / 'p.zip'
        path.write_bytes(out.getvalue())
        return path

    def test_hash(self):
        for size in (0, 4096, 4 * MIB, 9 * MIB + 4096):
            data = random.Random(size).randbytes(size)
            (self.top / 'h.img').write_bytes(data + bytes(4096))
            self.assertEqual(self.good('hash', self.top / 'h.img', size).strip(), hashlib.sha256(data).hexdigest())
        self.refused('too small', 'hash', self.top / 'h.img', 1 << 30)
        self.refused('1000 is not a multiple of 4096', 'hash', self.top / 'h.img', 1000)

    def test_write(self):
        for size in (4096, 4 * MIB, 13 * MIB + 8192):
            for data in (bytes(size), random.Random(size).randbytes(size), (b'text ' * 1000 + os.urandom(9)).ljust(8192, b'.') * (size // 8192 + 1)):
                data = data[:size]
                for method in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
                    target = self.top / 't.img'
                    target.write_bytes(b'\xff' * (size + 4096))
                    package = self.package(data, method, stream=size == 4096)
                    self.good('write', target, size, hashlib.sha256(data).hexdigest(), package, 'system.img')
                    self.assertEqual(target.read_bytes(), data + b'\xff' * 4096)

    def test_storage_that_does_not_keep_the_image(self):
        data, target = random.Random(4).randbytes(8192), self.top / 't.img'
        target.write_bytes(bytes(8192))
        r = subprocess.run([self.faulty(), 'write', target, '8192', hashlib.sha256(data).hexdigest(), self.package(data, zipfile.ZIP_STORED), 'system.img'],
                           capture_output=True, text=True, env=dict(os.environ, ASAN_OPTIONS='detect_leaks=0', SPOILED='1'))
        self.assertEqual((r.returncode, r.stderr), (1, 'STOP: %s does not read back as written\n' % target))

    def test_a_package_that_is_not_right(self):
        """Whatever is wrong with it, the partition keeps what it had. A recovery starts with some of them."""
        r = random.Random(1)
        data, old, target = r.randbytes(5 * MIB) + b'pdx256 ' * 400000 + r.randbytes(MIB - 384), r.randbytes(9 * MIB), self.top / 't.img'
        data = data[:len(data) // 4096 * 4096]
        target.write_bytes(old)
        again = '. If this happens twice, download the zip again and compare its SHA-256 with the one on the download page\n'
        for method in zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED:
            package = self.package(data, method)
            whole = package.read_bytes()
            with zipfile.ZipFile(package) as z:
                row = z.getinfo('system.img')
            first, size = row.header_offset + 30 + len(row.filename), row.compress_size
            # One wrong bit: in the mark of the entry, at the front, in the middle, in the last piece, and close to the end
            for at in row.header_offset - first, 0, size // 2, size - 300000, size - 9:
                blob = bytearray(whole)
                blob[first + at] ^= 1
                package.write_bytes(blob)
                with self.subTest(method=method, at=at):
                    self.refused_image('system.img in the zip is ', target, old, data, package)
            # The whole zip ends too early.
            for cut in 0, 100, first + 6 * MIB, len(whole) - 30:
                package.write_bytes(whole[:cut])
                self.refused_image('p.zip is not a whole zip' + again, target, old, data, package)
            # A piece is missing in the middle, and the list at the end does not know.
            hole = bytearray(whole[:first + 6 * MIB] + whole[first + 6 * MIB + 5000:])
            end = hole.rindex(b'PK\5\6')
            struct.pack_into('<I', hole, end + 16, struct.unpack_from('<I', hole, end + 16)[0] - 5000)
            package.write_bytes(hole)
            self.refused_image('system.img in the zip is ', target, old, data, package)
            # Another image than the installer's list names, in a zip that is right in itself
            other = bytearray(data)
            other[-1] ^= 1
            self.refused_image('system.img in the zip is not what its list says' + again, target, old, data, self.package(bytes(other), method))
            # One wrong field in the list of files: encrypted, another method, longer than the zip, or shorter than it is
            row = whole.index(b'PK\1\2', whole.index(b'PK\1\2') + 4)
            for at, form, wrong, text in ((8, '<H', 1, 'is packed in an unknown way'), (10, '<H', 12, 'is packed in an unknown way'),
                                          (20, '<I', len(whole), 'is cut off'),
                                          (20, '<I', size // 2, 'is cut off') if method else (10, '<H', 8, 'is ')):
                blob = bytearray(whole)
                struct.pack_into(form, blob, row + at, wrong)
                package.write_bytes(blob)
                self.refused_image('system.img in the zip ' + text, target, old, data, package)
            package.write_bytes(whole)
            self.refused_image('the zip has no other.img', target, old, data, package, 'other.img')
            self.refused_image('system.img in the zip has %d bytes and should have 4096' % len(data), target, old, data[:4096], package)
            small = self.top / 'small.img'
            small.write_bytes(old[:len(data) - 4096])
            self.refused_image('small.img is too small for system.img', small, old[:len(data) - 4096], data, package)
            self.refused('nothing: No such file or directory', 'write', self.top / 'nothing', len(data), hashlib.sha256(data).hexdigest(), package, 'system.img')
            self.good('write', target, len(data), hashlib.sha256(data).hexdigest(), package, 'system.img')
            self.assertEqual(target.read_bytes(), data + old[len(data):])
            target.write_bytes(old)

    def test_zips_of_other_programs(self):
        """An extra field and a comment, and a name that only begins alike"""
        data, path = random.Random(2).randbytes(8192), self.top / 'other.zip'
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('system.img.old', bytes(8192))
            row = zipfile.ZipInfo('system.img')
            row.compress_type, row.extra = zipfile.ZIP_DEFLATED, b'UT\5\0\3abcd'
            z.writestr(row, data)
            z.comment = b'signed by somebody'
        target = self.top / 'o.img'
        target.write_bytes(bytes(8192))
        self.good('write', target, 8192, hashlib.sha256(data).hexdigest(), path, 'system.img')
        self.assertEqual(target.read_bytes(), data)

    def test_an_entry_longer_than_its_list_says(self):
        data, path = random.Random(4).randbytes(12288), self.top / 'long.zip'
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('system.img', data)
        blob = bytearray(path.read_bytes())
        struct.pack_into('<I', blob, blob.rindex(b'PK\1\2') + 24, 8192)
        path.write_bytes(blob)
        target = self.top / 'l.img'
        target.write_bytes(b'\xff' * 16384)
        self.refused_image('system.img in the zip is damaged', target, b'\xff' * 16384, data[:8192], path)

    def test_random_damage_never_crashes(self):
        data = (b'some text that packs well ' * 500)[:8192]
        value, target = hashlib.sha256(data).hexdigest(), self.top / 't.img'
        target.write_bytes(bytes(len(data)))
        whole = self.package(data).read_bytes()
        r = random.Random(3)
        for _ in range(int(os.environ.get('ROUNDS', 60)) * 2):
            blob = bytearray(whole)
            for _ in range(r.randint(1, 3)):
                blob[r.randrange(len(blob))] = r.randrange(256)
            (self.top / 'p.zip').write_bytes(blob)
            if self.run_tool('write', target, len(data), value, self.top / 'p.zip', 'system.img').returncode == 0:
                self.assertEqual(target.read_bytes(), data)


class PiecesTest(WriteTest):
    """The same for an image that is too large to be compared first, as system and vendor are."""
    whole = False

    @classmethod
    def setUpClass(cls):
        if os.environ.get('SUPER_TOOL'):
            raise unittest.SkipTest('needs a program of its own')
        super().setUpClass()

    @classmethod
    def source(cls):
        text, limit = (HERE / 'super.c').read_text(), '#define WHOLE (256u << 20)'
        assert text.count(limit) == 1
        (cls.top / 'pieces.c').write_text(text.replace(limit, '#define WHOLE 0u'))
        return cls.top / 'pieces.c'


class LimitTest(Case):
    flags = '-O2'           # the sanitizers would take a quarter of a minute here

    def test_the_largest_image_that_is_compared_first(self):
        """One block more, and the image is written in pieces: memory shall not be the limit for Android's own."""
        target = self.top / 'large.img'
        for size, first in ((256 * MIB, b'old'), (256 * MIB + 4096, bytes(3))):
            with zipfile.ZipFile(self.top / 'large.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as z, z.open('system.img', 'w') as f:
                for _ in range(size // MIB):
                    f.write(bytes(MIB))
                f.write(bytes(size % MIB))
            with open(target, 'wb') as f:
                f.write(b'old')
                f.truncate(size)
            self.refused('is not what its list says', 'write', target, size, '0' * 64, self.top / 'large.zip', 'system.img')
            with open(target, 'rb') as f:
                self.assertEqual(f.read(3), first)


@unittest.skipUnless((HERE / 'pdx256-super').is_file(), 'rom/pdx256-super is not here. rom/build.sh makes it')
class ProgramTest(unittest.TestCase):
    def test_the_program_belongs_to_this_source(self):
        """build.sh puts the SHA-256 of super.c into rom/pdx256-super."""
        value = hashlib.sha256((HERE / 'super.c').read_bytes()).hexdigest()
        self.assertTrue(b'SHA-256 of super.c: %s\n' % value.encode() in (HERE / 'pdx256-super').read_bytes(), 'run rom/build.sh again')


if __name__ == '__main__':
    unittest.main()
