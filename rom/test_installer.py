#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The whole installer as a recovery runs it: update-binary with the real super.c and a real zip, on the
stand-in for the phone of test_phone.c. getprop, mount, umount and blockdev are small scripts here.

    python3 -I rom/test_installer.py        needs gcc, the zlib headers, unzip and flock. Uses mksh if it is there
"""
import hashlib
import itertools
import os
import random
import re
import shutil
import subprocess
import sys
import textwrap
import time
import types
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_device
import test_super as base
from test_super import MIB, NAMES, read

SHELL = shutil.which('mksh') or 'sh'        # The recoveries have mksh. It counts with 32 bits
FIRMWARE, OTHER = '71.1.A.2.265', '71.1.A.2.169'
MODEM, OLD_MODEM = 'MODEM-1.1.0-0826', 'MODEM-1.0.9-0401'
LEVEL = '2026-12-01'
FOLDING, YES = 'external_storage.casefold.enabled', ('1', 'true', 'yes', 'y', 'on')   # what "Format Data" of a recovery asks
SIZES = dict(odm=4096, product=3 * MIB, system=5 * MIB, system_dlkm=8192, system_ext=MIB, vendor=2 * MIB, vendor_dlkm=12288,
             boot=300000 // 4096 * 4096, init_boot=8192, vendor_boot=3 * MIB, dtbo=16384, vbmeta_system=4096, vbmeta=4096)
STARTS = [n for n in SIZES if n not in NAMES]
FOOTER = b'AVBf'.ljust(64, b'\0')
# What moves the script from the phone to the folder of the test. Each has to be there once.
PLACES = {'named=/dev/block/by-name': 'named=%s/named', 'mapped=/dev/block/mapper': 'mapped=%s/mapper',
          'work=/tmp/pdx256-lineage\n': 'work=%s/work\n', 'before=/tmp/pdx256-lineage.before\n': 'before=%s/before\n',
          '[ -e /tmp/any-firmware ]': '[ -e %s/any-firmware ]', "'^/dev/block/' /proc/mounts": "'^%s/' %s/mounts",
          'place=/metadata\n': 'place=%s/metadata\n',
          "' /metadata ' /proc/mounts": "' %s/metadata ' %s/mounts", '[ -b ': '[ -f '}
COMMANDS = {
    'getprop': r'''[ $# -gt 0 ] || exec cat "$PHONE/props"
sed -n "s/^\[$1\]: \[\(.*\)\]$/\1/p" "$PHONE/props"
''',
    # The recoveries write some settings past init. It crashes when it has to change one of those: the phone restarts.
    'setprop': r'''echo "setprop $*" >> "$PHONE/log"
grep -q "^\[$1\]" "$PHONE/props" && { echo "RESTART: init cannot change $1" >> "$PHONE/log"; kill -9 $PPID; }
echo "[$1]: [$2]" >> "$PHONE/props"
''',
    'resetprop': r'''echo "resetprop $*" >> "$PHONE/log"
[ $# = 3 ] && [ "$1" = -n ] && sed -i "/^\[$2\]/d" "$PHONE/props" && echo "[$2]: [$3]" >> "$PHONE/props"
''',
    'blockdev': r'''case $1 in
--getsize64) stat -Lc %s "$2" ;;
--setrw) echo "setrw ${2##*/}" >> "$PHONE/log"; rm -f "$PHONE/${2##*/}.ro" ;;
*) exit 1 ;;
esac
''',
    # fs/NAME is what a partition shows when it is mounted, and fs/NAME.type its file system.
    'mount': r'''kind=
while [ $# -gt 2 ]; do case $1 in -o) how=$2 ;; -t) kind=$2 ;; *) exit 1 ;; esac; shift 2; done
name=${1##*/}
real=$(cat "$PHONE/fs/$name.type" 2> /dev/null || echo ext4)
[ -e "$1" ] && [ -d "$PHONE/fs/$name" ] && [ -d "$2" ] && [ "${kind:-$real}" = $real ] ||
    { echo "mount: $1: failed" >&2; exit 1; }
case "$real $how" in
ext4\ ro,noload | erofs\ ro | vfat\ ro | f2fs\ ro) ;;
*) echo "WRITES: mount $real $how" >> "$PHONE/log" ;;
esac
rmdir "$2" && ln -s "$PHONE/fs/$name" "$2"
echo "$1 $2 $real $how 0 0" >> "$PHONE/mounts"
echo "mount $name $how" >> "$PHONE/log"
''',
    'umount': r'''grep -q " $1 " "$PHONE/mounts" || exit 1
grep -q " $1/" "$PHONE/mounts" && { echo "umount: $1: busy" >&2; exit 1; }
row=$(grep -n " $1 " "$PHONE/mounts" | tail -n 1 | cut -d: -f1)
sed -i "${row}d" "$PHONE/mounts"
[ ! -L "$1" ] || { rm "$1"; mkdir "$1"; }
echo "umount $1" >> "$PHONE/log"
'''}
# In place of pdx256-super where only the script counts. It waits before it writes while there is a file "wait".
WORDS = r'''#!/bin/sh
[ $1 != hash ] || { head -c $3 "$2" 2> /dev/null | sha256sum | cut -d' ' -f1; exit; }
echo "$*" >> "$PHONE/log"
while [ $1 = write ] && [ -e "$PHONE/wait" ]; do sleep 0.02; done
'''
LAST = {        # the last words, by a part of each that no other has
    'google': 'Google apps were installed. Install the same package again now.',
    'older': 'This zip is older than the LineageOS that was here',
    'had': 'If you had Google apps, install them now. If Android starts once without them, it deletes their data.',
    'stays': "Your data stays, do not format it. Only if the phone had Sony's or another Android until now: last of all Wipe > Format Data.",
    'bound': 'This phone is bound to a Google account. Install the Google apps now',
    'want': 'If you want Google apps, install them now',
    'another': 'LineageOS does not work with the data of another Android. Last of all: Wipe > Format Data.',
    'unless': 'Unless this LineageOS was on the phone before, last of all: Wipe > Format Data.',
    'after': 'To install anything after that, choose Reboot > Recovery first.'}


class InstallTest(base.Case):
    @classmethod
    def setUpClass(cls):
        cls.temp = base.tempfile.TemporaryDirectory(prefix='test-installer-')
        cls.top = Path(cls.temp.name)
        cls.tool = str(test_device.build(cls.top / 'pdx256-super'))
        r = random.Random(5)
        cls.noise = r.randbytes(40 * MIB)
        cls.images = {n: r.randbytes(size // 2) + bytes(size - size // 2) for n, size in SIZES.items()}
        cls.zip = cls.package('good.zip')
        cls.words = cls.top / 'only-words.zip'
        with zipfile.ZipFile(cls.words, 'w') as z:
            z.writestr('pdx256-super', WORDS)

    @classmethod
    def package(cls, name, leave=(), **change):
        path = cls.top / name
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            if 'pdx256-super' not in leave:
                z.write(cls.tool, 'pdx256-super')
            for n, data in cls.images.items():
                z.writestr(n + '.img', change.get(n, data))
        return path

    # ---- the phone

    def start(self, slot='b', b=(1, 1, 4, 1, 1, 2, 1)):
        """A phone with this LineageOS in both slots, Google apps and the right firmware. slot: the one the recovery runs from"""
        d = self.dir = self.top / 'phone'
        shutil.rmtree(d, ignore_errors=True)
        for folder in 'named', 'mapper', 'bin', 'fs/metadata/ota', 'metadata/ota':
            (d / folder).mkdir(parents=True)
        for name, text in COMMANDS.items():
            (d / 'bin' / name).write_text('#!/bin/sh\n' + text)
            (d / 'bin' / name).chmod(0o755)
        self.table = self.phone(40 * MIB, (1, 1, 3, 1, 1, 2, 1), b)
        self.table.write(d / 'named/super')
        with open(d / 'named/super', 'r+b') as f:
            f.seek(MIB)
            f.write(self.noise[MIB:])
        for name, (_, _, pieces) in self.table.parts.items():
            if pieces:
                (d / 'mapper' / name).write_text(test_device.rows(pieces))
        self.slot = slot
        for n, letter in enumerate('ab'):
            for name in STARTS:
                (d / 'named' / ('%s_%s' % (name, letter))).write_bytes(self.noise[n:n + SIZES[name]])
            (d / ('named/recovery_' + letter)).write_bytes(self.noise[:20480 - 64] + FOOTER)
            (d / ('named/modem_' + letter)).write_bytes(b'modem')
            (d / ('fs/modem_%s.type' % letter)).write_text('vfat\n')
            self.slot = letter
            self.holds()
        self.slot = slot
        (d / 'named/metadata').write_bytes(b'metadata')
        (d / 'fs/metadata.type').write_text('f2fs\n')
        self.props = {'init.svc.zygote': 'stopped', 'ro.product.device': 'pdx256', 'ro.boot.slot_suffix': '_' + slot,
                      FOLDING: '1'}
        (d / 'mounts').write_text('proc /proc proc rw 0 0\n')

    def holds(self, was='lineage', google=True, level=LEVEL, firmware=FIRMWARE, modem=MODEM):
        """What the partitions of the slot show when they are mounted. None: it cannot be mounted"""
        def fs(name, files):
            shutil.rmtree(self.dir / 'fs' / (name + '_' + self.slot), ignore_errors=True)
            for path, text in files.items():
                path = self.dir / 'fs' / (name + '_' + self.slot) / path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        head = '# ro.lineage.device=pdx256\nro.build.version.sdk=36\n'
        rows = {'lineage': 'ro.build.version.security_patch=%s\nro.lineage.device=pdx256_r42\n' % level,
                'another': 'ro.build.version.security_patch=%s\nro.lineage.device=gsi_arm64\n' % level}
        fs('system', {'system/build.prop': head + rows[was]} if was in rows else {'lost+found/x': ''} if was == 'half' else {})
        fs('product', {'priv-app/%s/a.apk' % ('GmsCore' if google else 'Seedvault'): ''} if was in rows else {})
        fs('vendor', {'build.prop': 'ro.vendor.build.version.sdk=36\nro.vendor.build.id=%s\n' % firmware} if firmware else {})
        fs('modem', {'verinfo/build_id.txt': modem + '\n'} if modem else {})

    def frp(self, mark='dac2fccdb91b0988', secret=bytes(32)):
        """Where PersistentDataBlockService keeps its secret: size - 1 - 1000 - 10000 - 32, and the mark in front of it"""
        data = bytearray(self.noise[:1 << 19])
        data[-11041:-11001] = bytes.fromhex(mark) + secret
        (self.dir / 'named/frp').write_bytes(data)

    def without(self, name):
        parts = {n: p for n, p in self.table.parts.items() if n != name}
        with open(self.dir / 'named/super', 'r+b') as f:
            f.write(base.Table(40 * MIB, parts).write(self.top / 'less').read_bytes()[:MIB])

    # ---- the installer

    def begin(self, package=None, sizes=None, screen='screen', **env):
        d, text = self.dir, (HERE / 'update-binary').read_text()
        rows = '\n'.join('%s %d %s' % (n, (sizes or {}).get(n, len(data)), hashlib.sha256(data).hexdigest())
                         for n, data in self.images.items())
        for key, value in dict(IMAGES=rows, LOGICAL=' '.join(NAMES), WORKSON='71.1.A.2.200 ' + FIRMWARE,
                               MODEM='MODEM-1.0.5 ' + MODEM, LEVEL=LEVEL, VERSION='23.2', DATE='2026-12-25').items():
            text = text.replace('@%s@' % key, value)
        self.assertNotRegex(text, '@[A-Z]+@')
        for old, new in PLACES.items():
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new.replace('%s', str(d)))
        self.assertNotIn('/dev/block', text)
        (d / 'update-binary').write_text(text)
        (d / 'props').write_text(''.join('[%s]: [%s]\n' % row for row in self.props.items()))
        (d / screen).write_text('')
        with open(d / screen, 'a') as f, open(d / (screen + '.errors'), 'w') as errors:
            process = subprocess.Popen(
                [SHELL, str(d / 'update-binary'), '3', str(f.fileno()), str(package or self.zip)], cwd=d,
                pass_fds=[f.fileno()], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                env=dict(os.environ, PHONE=str(d), PATH='%s:%s' % (d / 'bin', os.environ['PATH']),
                         ASAN_OPTIONS='detect_leaks=0', **env))
        self.addCleanup(self.let_it_end, process)
        return process

    def let_it_end(self, process):
        """Nothing goes on after a test, also not after one that failed. These files are what the stand-ins wait for."""
        for name in 'slow', 'wait':
            (self.dir / name).unlink(missing_ok=True)
        process.wait(60)

    def ended(self, process, screen='screen'):
        code, d = process.wait(60), self.dir
        lines, errors = (d / screen).read_text().splitlines(), (d / (screen + '.errors')).read_text()
        self.assertNotIn('Sanitizer', errors)
        self.assertFalse([s for s in lines if not re.match(r'ui_print( |$)|set_progress [01]\.\d{3}$', s) or len(s) > 1000])
        return types.SimpleNamespace(
            code=code, text='\n'.join(s[9:] for s in lines if s.startswith('ui_print ')), errors=errors,
            progress=[float(s.split()[1]) for s in lines if s.startswith('set_')], log=(d / 'log').read_text().splitlines())

    def install(self, package=None, sizes=None, **env):
        (self.dir / 'log').write_text('')
        r = self.ended(self.begin(package, sizes, **env))
        self.assertFalse((self.dir / 'work').exists(), 'the work folder is left behind')
        self.assertFalse([s for s in r.log if s.startswith('WRITES')])
        return r

    def state(self):
        d = self.dir
        files = [*d.glob('named/*'), *d.glob('mapper/*'), *d.glob('*.ro'), d / 'mounts']
        return {str(p.relative_to(d)): p.read_bytes() for p in files}

    def content(self, name, state):
        """What a partition of super holds, by the table in super"""
        if name not in self.now:
            return None
        return b''.join(state['named/super'][start * 512:(start + sectors) * 512] for start, sectors in self.now[name][2])

    def installed(self, before, r, last=('google', 'stays')):
        """Every image is in its place, nothing else changed, and the last words are the right ones."""
        self.assertEqual(r.code, 0, r.text + r.errors)
        after, s = self.state(), '_' + self.slot
        self.now = read(self.dir / 'named/super')[0][0]
        for name, data in self.images.items():
            if name in NAMES:
                self.assertEqual(self.content(name + s, after), data, name)
                self.assertEqual(after['mapper/%s%s' % (name, s)].decode(), test_device.rows(self.now[name + s][2]))
            else:
                self.assertEqual(after['named/%s%s' % (name, s)], data, name)
        mine = {'named/super', *('named/%s%s' % (n, s) for n in SIZES), *('mapper/%s%s' % (n, s) for n in SIZES)}
        self.assertEqual({k: v for k, v in after.items() if k not in mine}, {k: v for k, v in before.items() if k not in mine})
        for name, (_, _, pieces) in self.table.parts.items():
            if not name.endswith(s):
                self.assertEqual(self.now[name][2], pieces)
                self.assertEqual(*(b''.join(s['named/super'][start * 512:(start + sectors) * 512] for start, sectors in pieces)
                                   for s in (after, before)))
        self.assertEqual((r.progress, r.progress[-1], len(r.progress)), (sorted(r.progress), 1.0, len(SIZES)))
        self.assertFalse((self.dir / 'before').exists())
        self.assertIn('[%s]: [%s]\n' % (FOLDING, self.props.get(FOLDING) if self.props.get(FOLDING) in YES else '1'),
                      (self.dir / 'props').read_text())
        self.says(r, *last)

    def says(self, r, *last):
        """These last words, in this order and no others, and a screen has room for them: about 60 characters and 20 lines."""
        text = r.text[r.text.index('\nLineageOS is installed on slot %s.\n' % self.slot.upper()):]
        self.assertEqual([k for k in sorted(LAST, key=lambda k: text.find(LAST[k])) if LAST[k] in text], list(last), text)
        self.assertEqual(text.count('\n'), 1 + len(last), text)
        self.assertLessEqual(sum(len(textwrap.wrap(row, 60)) for row in text.splitlines()), 10)

    def refused(self, text, package=None, written=False, **env):
        before = self.state()
        r = self.install(package, **env)
        self.assertEqual(r.code, 1, r.text + r.errors)
        self.assertRegex(r.text, r'\nSTOPPED: .*' + re.escape(text))
        self.assertIn('Install the zip again from this recovery.' if written else 'Nothing on the phone was changed.', r.text)
        self.assertNotIn('LineageOS is installed', r.text)
        self.assertEqual((self.dir / 'before').exists(), written)
        if not written:
            self.assertEqual({k: v for k, v in self.state().items() if k in before}, before)
            self.assertFalse([s for s in r.log if s.startswith(('write', 'resize', 'setrw', 'setprop', 'resetprop'))])
        return r

    # ---- the tests

    def test_the_script_itself(self):
        text = (HERE / 'update-binary').read_text()
        self.assertNotIn('<<', text, 'the shell of the recoveries gives an empty input for a here document')
        self.assertNotIn('Magisk', text)
        self.assertEqual(set(re.findall(r'/tmp/[\w.-]+', text)),
                         {'/tmp/pdx256-lineage', '/tmp/pdx256-lineage.before', '/tmp/any-firmware'})

    def test_a_new_installation(self):
        for slot in 'b', 'a':
            self.start(slot)
            before = self.state()
            r = self.install()
            self.installed(before, r)
            seen = [s.split()[1] for s in r.log if s.startswith('write') and not s.startswith('write super')]
            self.assertEqual(list(dict.fromkeys(seen)), ['%s_%s' % (n, slot) for n in SIZES])
            self.assertEqual([s.replace('_' + slot, '') for s in r.log if s.startswith('mount')],
                             ['mount metadata ro', 'mount vendor ro,noload', 'mount modem ro',
                              'mount system ro,noload', 'mount product ro,noload'])
            self.assertIn('\nSlot %s has Sony firmware %s, modem %s\n' % (slot.upper(), FIRMWARE, MODEM), r.text)
            self.assertNotIn('not readable', r.text)
            self.assertNotIn('already', r.text)

    def test_what_the_phone_has_already(self):
        self.start()
        for name in 'boot', 'vendor_boot':
            (self.dir / ('named/%s_b' % name)).write_bytes(self.images[name])
        before = self.state()
        r = self.install()
        self.installed(before, r)
        self.assertEqual(re.findall(r'(\w+) is on the phone already', r.text), ['boot', 'vendor_boot'])
        self.assertFalse([s for s in r.log if re.match('write (boot|vendor_boot)_b', s)])
        # Once more: only the table of super is written, and somebody has put Google apps into product since then.
        start = self.now['product_b'][2][0][0] * 512
        with open(self.dir / 'named/super', 'r+b') as f:
            f.seek(start + 4096)
            f.write(b'Google apps')
        r = self.install()
        self.installed(before, r)
        self.assertEqual({s.split()[1] for s in r.log if s.startswith('write')}, {'super', 'product_b'})
        self.assertEqual(r.text.count(' is on the phone already'), len(SIZES) - 1)

    def test_partitions_that_the_recovery_has_mounted(self):
        self.start()
        d = self.dir
        (d / 'dm-5').symlink_to(d / 'mapper/system_b')
        rows = ['%s/%s' % (d, row) for row in (
            'dm-5 /system_root ext4 ro 0 0', 'mapper/vendor_b /system_root/vendor ext4 ro 0 0', 'mapper/vendor_b /vendor ext4 ro 0 0',
            'mapper/system_a /other ext4 ro 0 0', 'named/cache /cache ext4 rw 0 0')]
        (d / 'mounts').write_text('\n'.join(rows) + '\n')
        before = self.state()
        r = self.install()
        self.assertEqual((d / 'mounts').read_text().splitlines(), rows[3:])
        before['mounts'] = (d / 'mounts').read_bytes()
        self.installed(before, r)

    def test_partitions_that_the_recovery_has_closed(self):
        """After Format Data nothing of the slot is mapped. The installer opens what it has to look at."""
        for firmware, text in (FIRMWARE, None), (OTHER, "This zip needs Sony's firmware"):
            self.start()
            self.holds('another', firmware=firmware)
            for path in self.dir.glob('mapper/*_b'):
                path.unlink()
            before = self.state()
            if text:
                self.refused(text)
            else:
                self.installed(before, self.install(), ('want', 'another', 'after'))

    def test_phones_it_leaves_alone(self):
        def prop(name, value): self.props[name] = value
        def cut(name, end=b''): p = self.dir / 'named' / name; p.write_bytes(p.read_bytes()[:-64] + end)
        def waiting(place): d = self.dir / place / 'ota/snapshots'; d.mkdir(); (d / 'system_b').touch()
        def mounted(): (self.dir / 'mounts').write_text('named/metadata %s/metadata f2fs rw 0 0\n' % self.dir); waiting('metadata')
        def small(): (self.dir / 'named/vbmeta_b').write_bytes(bytes(8192))
        for text, change in [
                ('Android is running', lambda: prop('init.svc.zygote', 'running')),
                ('not an Xperia 1 VII', lambda: prop('ro.product.device', 'pdx257')),
                ('does not say which slot', lambda: prop('ro.boot.slot_suffix', '')),
                ('The phone has no partition super', lambda: (self.dir / 'named/super').unlink()),
                ('This zip does not fit: the phone has no partition dtbo_b', lambda: (self.dir / 'named/dtbo_b').unlink()),
                ('This zip does not fit: the partition vbmeta_b has another size', small),
                ('The recovery in slot B has no signature', lambda: cut('recovery_b', bytes(64))),
                ('The recovery in slot B has no signature', lambda: cut('recovery_b', b'\nAVBf'.ljust(64, b'\0'))),
                ('An update of the installed Android is not finished. Start Android', lambda: waiting('fs/metadata')),
                ('An update of the installed Android is not finished. Start Android', mounted),
                ('system_b is in use. Restart the recovery', lambda: (self.dir / 'system_b.busy').touch()),
                ('the phone has no partition vendor_dlkm_b', lambda: self.without('vendor_dlkm_b'))]:
            with self.subTest(text):
                self.start()
                (self.dir / 'super.ro').touch()
                change()
                self.refused(text)
        self.start()            # slot a takes 32 of 39 MiB, and the images need 11
        self.phone(40 * MIB, (1, 9, 17, 1, 1, 2, 1), (1, 1, 1, 1, 1, 1, 0)).write(self.dir / 'named/super')
        self.refused('super has too little room')

    def test_the_other_slot_does_not_matter(self):
        self.start()
        self.slot = 'a'
        self.holds('another', firmware=OTHER, modem=OLD_MODEM)
        self.slot = 'b'
        for name in 'recovery_a', 'dtbo_a':
            (self.dir / 'named' / name).write_bytes(b'')
        before = self.state()
        self.installed(before, self.install())

    def test_the_firmware(self):
        """Every case there is: what vendor says, whose Android is there, and what proves the firmware: modem, vendor_boot or nothing"""
        self.start()
        lower, switch = self.dir / 'named/vendor_boot_b', self.dir / 'any-firmware'
        for firmware, was, proof in itertools.product((FIRMWARE, OTHER, None), ('lineage', 'another', 'nothing'),
                                                      ('modem', 'vendor_boot', None)):
            for modem in (MODEM,) if proof == 'modem' else (OLD_MODEM, None):
                with self.subTest(firmware=firmware, was=was, proof=proof, modem=modem):
                    self.holds(was, firmware=firmware, modem=modem)
                    lower.write_bytes(self.images['vendor_boot'] if proof == 'vendor_boot' else self.noise[:SIZES['vendor_boot']])
                    switch.unlink(missing_ok=True)
                    if firmware == FIRMWARE and was == 'lineage':
                        stops = None
                    elif firmware == OTHER and (was != 'lineage' or not proof):
                        stops = "This zip needs Sony's firmware 71.1.A.2.200 %s, and slot B has a different one. " % FIRMWARE
                        stops += 'If your Android is in slot A, start the recovery there. If not, flash that version from a PC first. '
                        stops += 'README.txt tells how. To go on without this check: adb shell'
                    elif proof:
                        stops = None
                    elif firmware == FIRMWARE and was == 'another':
                        stops = 'The modem in slot B does not say that it is from'
                    else:       # Half of an Android: most likely the phone went off during an installation
                        stops = "Slot B holds no whole Android, and the modem there does not say that it is from Sony's firmware "
                        stops += '71.1.A.2.200 %s. If an installation was broken off here, go on without this check: adb shell' % FIRMWARE
                    if stops:
                        r = self.refused(stops, self.words)
                        self.assertIn('adb shell touch /tmp/any-firmware, then', r.text)
                        self.assertIn('your Android is in slot A, start the recovery there. ', r.text)
                        switch.touch()
                    r = self.install(self.words)
                    self.assertEqual((r.code, 'The firmware is not checked, as you asked.' in r.text), (0, bool(stops)), r.text)
                    seen = tuple(x or '(not readable)' for x in (firmware, modem))
                    self.assertEqual(r.text.count('\nSlot B has Sony firmware %s, modem %s\n' % seen), 1)

    def test_a_partition_without_sectors(self):
        """A slot that was never used. Without a proof its firmware is not known."""
        for modem in MODEM, OLD_MODEM:
            self.start(b=(0,) * 7)
            self.holds('nothing', firmware=None, modem=modem)
            before = self.state()
            if modem == MODEM:
                self.installed(before, self.install(), ('want', 'unless', 'after'))
            else:
                self.refused('Slot B holds no whole Android')

    def test_the_last_words(self):
        self.start()
        for was, google, level, last in [
                ('lineage', True, LEVEL, ('google', 'stays')), ('lineage', False, LEVEL, ('had', 'stays')),
                ('lineage', False, '2026-09-05', ('had', 'stays')), ('lineage', False, '', ('had', 'stays')),
                ('lineage', True, '2027-01-05', ('google', 'older')), ('lineage', False, '2026-12-05', ('had', 'older')),
                ('another', True, '2027-01-05', ('want', 'another', 'after')), ('nothing', False, LEVEL, ('want', 'unless', 'after')),
                ('half', False, LEVEL, ('want', 'unless', 'after'))]:       # the phone went off before build.prop was written
            with self.subTest(was=was, google=google, level=level):
                self.holds(was, google, level)
                r = self.install(self.words)
                self.assertEqual(r.code, 0, r.text + r.errors)
                self.says(r, *last)
                if 'older' in last:
                    self.assertIn('security update %s after %s.' % (LEVEL, level), r.text)

    def test_a_system_in_erofs(self):
        self.start()
        self.holds(level='2027-01-05')
        for name in 'system_b', 'product_b', 'vendor_b':
            (self.dir / 'fs' / (name + '.type')).write_text('erofs\n')
        r = self.install(self.words)
        self.says(r, 'google', 'older')
        self.assertIn('Sony firmware ' + FIRMWARE, r.text)

    def test_a_phone_that_is_bound_to_an_account(self):
        self.start()
        first, last = b'\1' + bytes(31), bytes(31) + b'\x10'
        mark = 'dac2fccdb91b0988'
        for frp, bound in [(None, False), ((mark, bytes(32)), False), (('00' * 8, first), False), ((mark[:-1] + '9', first), False),
                           ((mark, first), True), ((mark, last), True)]:
            for was in 'another', 'nothing', 'lineage':
                with self.subTest(frp=frp, was=was):
                    self.holds(was)
                    if frp:
                        self.frp(*frp)
                    account, data = 'bound' if bound else 'want', 'another' if was == 'another' else 'unless'
                    self.says(self.install(self.words), *(('google', 'stays') if was == 'lineage' else (account, data, 'after')))

    def test_metadata_that_is_not_readable(self):
        self.start()
        shutil.rmtree(self.dir / 'fs/metadata')
        before = self.state()
        r = self.install()
        self.installed(before, r)
        self.assertIn('The partition metadata is not readable. An unfinished update', r.text)

    def test_a_write_protected_super(self):
        self.start()
        before = self.state()
        (self.dir / 'super.ro').touch()
        self.installed(before, self.install())

    def test_a_zip_that_is_not_whole(self):
        self.start()
        self.refused('The zip cannot be unpacked', self.package('no-program.zip', leave=('pdx256-super',)))
        for size in len(self.zip.read_bytes()) - 5000, 100000:
            (self.top / 'cut.zip').write_bytes(self.zip.read_bytes()[:size])
            self.refused('The zip is damaged or cannot be read to its end', self.top / 'cut.zip')
        self.refused('The zip is damaged or cannot be read to its end', self.top / 'no-such.zip')
        # One wrong byte in an image: the list of the zip still looks right.
        data, info = bytearray(self.zip.read_bytes()), zipfile.ZipFile(self.zip).getinfo('vbmeta.img')
        data[info.header_offset + 1000] ^= 1
        (self.top / 'damaged.zip').write_bytes(data)
        r = self.refused('The zip is damaged or cannot be read to its end', self.top / 'damaged.zip')
        self.assertRegex(r.text, r'(?m)^STOPPED: .*get the zip again\. \(.*vbmeta\.img.*\)$')

    def test_a_second_try(self):
        """It stops in the middle, says so, and a good zip repairs it. By then the old Android and its firmware cannot be read any more."""
        wrong = self.package('wrong.zip', system_ext=self.images['system_ext'][:-1] + b'\1')
        for restarted, modem in (False, OLD_MODEM), (True, MODEM), (True, OLD_MODEM):
            self.start()
            self.holds('another', modem=MODEM)
            before = self.state()
            r = self.refused('system_ext.img in the zip is not what its list says', wrong, written=True)
            self.assertFalse([s for s in r.log if re.match('write (vendor|boot|vbmeta)', s)])
            self.holds('lineage', False, firmware=None, modem=modem)
            if restarted:           # /tmp of a recovery is in memory
                (self.dir / 'before').unlink()
            blind = restarted and modem != MODEM
            if blind:               # Another zip cannot know that the firmware was checked. The same one sees it in the table of super
                self.refused('If an installation was broken off here, go on without this check: adb shell touch /tmp/any-firmware, then',
                             sizes={'odm': 2 * MIB})
            r = self.install()
            self.assertEqual('\nAn installation of this zip was broken off here. It is done again now.\n' in r.text, blind)
            # After a restart it sees its own unfinished LineageOS. The words have to be right for the other Android of before.
            self.installed(before, r, ('had', 'stays') if restarted else ('want', 'another', 'after'))
            self.assertIn('Sony firmware (not readable), modem ' + modem, r.text)

    def test_the_setting_for_format_data(self):
        """The first version changed it through init in every case. The phone restarted at the end of the installation, before
        the last words, because the recovery had made the setting itself. Seen on the phone and in the virtual one."""
        for value, calls in ((None, ['setprop %s 1']), ('0', ['resetprop -n %s 1']), ('false', ['resetprop -n %s 1']),
                             *((yes, []) for yes in YES)):
            self.start()
            self.props.pop(FOLDING)
            if value is not None:
                self.props[FOLDING] = value
            before = self.state()
            r = self.install()
            self.assertEqual([x for x in r.log if 'prop' in x or 'RESTART' in x], [c % FOLDING for c in calls], value)
            self.installed(before, r)
        # A recovery that has no program for it. The data then get a file system without case folding, and nothing else happens.
        self.start()
        self.props[FOLDING] = '0'
        (self.dir / 'bin/resetprop').unlink()
        r = self.install()
        self.assertEqual((r.code, [x for x in r.log if 'prop' in x or 'RESTART' in x]), (0, []), r.text + r.errors)
        self.says(r, 'google', 'stays')

    def test_a_path_with_characters_of_its_own(self):
        self.start()
        folder = self.top / 'my zips'
        folder.mkdir()
        path = folder / 'ROM [1] * $x\\t (2).zip'
        shutil.copyfile(self.zip, path)
        before = self.state()
        self.installed(before, self.install(path))
        path.write_bytes(path.read_bytes()[:100000])
        r = self.refused('The zip is damaged', path)
        self.assertEqual(r.text.count('\n'), 6, r.text)
        self.assertIn('([%s])' % path, r.text)          # the first line of unzip

    def wait_for(self, text, screen='screen'):
        for _ in range(1500):
            if text in (self.dir / screen).read_text():
                return
            time.sleep(0.02)
        self.fail('no "%s" on the screen: %s' % (text, (self.dir / screen).read_text()))

    def also(self):
        """A second start while the first one is there"""
        r = self.ended(self.begin(self.words, screen='second'), 'second')
        self.assertEqual((r.code, r.text.splitlines()[-1]),
                         (1, 'STOPPED: The zip is being installed already. Wait until that has ended.'), r.text)

    def test_two_at_a_time(self):
        self.start()
        (self.dir / 'log').write_text('')
        # While the first one tests the zip
        (self.dir / 'bin/unzip').write_text('#!/bin/sh\nwhile [ -e "$PHONE/slow" ]; do sleep 0.02; done\nexec %s "$@"\n'
                                            % shutil.which('unzip'))
        (self.dir / 'bin/unzip').chmod(0o755)
        for name in 'slow', 'wait':
            (self.dir / name).touch()
        first = self.begin(self.words)
        self.wait_for('Checking the zip')
        self.also()
        (self.dir / 'slow').unlink()
        # While it writes
        self.wait_for('  odm')
        self.also()
        self.assertTrue((self.dir / 'work/pdx256-super').exists())
        (self.dir / 'wait').unlink()
        r = self.ended(first)
        self.assertEqual(r.code, 0, r.text + r.errors)
        self.says(r, 'google', 'stays')
        self.assertFalse((self.dir / 'work').exists())

    def test_a_killed_installer(self):
        """The program that it started goes on for a while. Until then nobody else may start."""
        self.start()
        self.holds('another')
        (self.dir / 'log').write_text('')
        (self.dir / 'wait').touch()
        first = self.begin(self.words)
        self.wait_for('  odm')
        first.kill()
        first.wait()
        self.also()
        (self.dir / 'wait').unlink()
        for _ in range(500):
            second = self.begin(self.words)
            r = self.ended(second)
            if r.code == 0:
                break
            time.sleep(0.02)
        self.says(r, 'want', 'another', 'after')
        self.assertFalse((self.dir / 'work').exists())

    def test_numbers_of_more_than_31_bits(self):
        """The sizes of the set of 24 December. The shell of the recoveries counts with 32 bits."""
        self.start()
        sizes = dict(odm=2371584, product=2497208320, system=1235640320, system_dlkm=12374016, system_ext=690257920,
                     vendor=1650360320, vendor_dlkm=93687808, boot=100663296, init_boot=8388608, vendor_boot=100663296,
                     dtbo=52428800, vbmeta_system=65536, vbmeta=65536)
        for name in STARTS:
            os.truncate(self.dir / ('named/%s_b' % name), sizes[name])
        r = self.install(self.words, sizes)
        self.assertEqual(r.code, 0, r.text + r.errors)
        words = ' '.join('%s=%d' % (n, sizes[n]) for n in NAMES)
        self.assertEqual([s for s in r.log if s.startswith(('open', 'fit', 'setrw', 'resize'))],
                         ['open _b system product vendor', 'fit _b ' + words, 'setrw super', 'resize _b ' + words])
        done, whole = 0, sum(size // 1000000 for size in sizes.values())
        for shown, size in zip(r.progress, sizes.values()):
            done += size // 1000000
            self.assertAlmostEqual(shown, done / whole, delta=0.0011)
        self.assertEqual(r.progress[-1], 1.0)

    def test_storage_that_keeps_a_wrong_bit(self):
        self.start()
        self.refused('does not read back as written', written=True, FLIP='1')

    def test_the_reason_of_the_program(self):
        """In one line. An asterisk in the path of the zip must not become the names of all files in the current folder."""
        self.start()
        path = self.top / 'short.zip'
        for program, text in [
                ('echo "STOP: cannot read ROM  [1] * (2).zip:\n  it is too short" >&2; exit 1',
                 'cannot read ROM [1] * (2).zip: it is too short.'),
                ('kill -9 $$', 'The program that writes the partitions ended without a reason.')]:
            with zipfile.ZipFile(path, 'w') as z:
                z.writestr('pdx256-super', '#!/bin/sh\n[ $1 = open ] || { %s; }\n' % program)
            self.assertIn('\nSTOPPED: %s\nNothing' % text, self.refused(text, path).text)


if __name__ == '__main__':
    unittest.main()
