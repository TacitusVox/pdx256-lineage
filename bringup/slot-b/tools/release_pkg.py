#!/usr/bin/env python3
"""Pack what was tested on the phone into zip files for other people. PC only.

It builds nothing, signs nothing, needs no passphrase and sends no phone command.
It only reads images that already lie on the PC, checks them, and writes zips.

    python3 -I release_pkg.py recovery IMAGE --name twrp
    python3 -I release_pkg.py recovery IMAGE --name orangefox
    python3 -I release_pkg.py lineage --recovery IMAGE

"recovery" packs one recovery image with a flash script for Linux and for Windows.

"lineage" packs the images of slot B: the newest ~/xperia-265/pdx256-gapps-b-*
folder (or --base), with the images of the pdx256-signed-b-* folder that was
built from it laid over them (or --over). The flash script is the one of the
base folder with the sizes of the images that are packed. A zip larger than
--limit-mib is written in parts that unpack into one folder.

The zips go to ~/xperia-265/release (or --out). Publishing them is a separate
decision: the LineageOS zip holds Sony's firmware images and, if the base is a
Google apps folder, Google's apps. The README inside says which files those are.
"""
import argparse
import datetime
import hashlib
import json
import re
import struct
import sys
import zipfile
from pathlib import Path

HOME = Path.home()
ROOT = HOME / 'xperia-265'
RECOVERY_BYTES = 104857600
SAFE = re.compile(r'[a-z][a-z0-9_]*')
SONY = ('odm', 'vendor', 'vendor_dlkm', 'system_dlkm')
CHUNK = 1 << 20


class Stop(Exception):
    pass


def need(ok, text):
    if not ok:
        raise Stop(text)


def say(text):
    print(text, flush=True)


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
    return h.hexdigest()


def plain_file(path, what):
    path = Path(path).expanduser()
    need(path.is_file() and not path.is_symlink(), '%s is not a plain file: %s' % (what, path))
    return path


def recovery_facts(path):
    """Size and header of a recovery image. It must be a version 4 image without a kernel."""
    path = plain_file(path, 'the recovery image')
    size = path.stat().st_size
    need(4096 < size <= RECOVERY_BYTES, 'the recovery image has %d bytes. The partition holds %d.' % (size, RECOVERY_BYTES))
    with open(path, 'rb') as f:
        head = f.read(4096)
    need(head[:8] == b'ANDROID!', 'this is not a boot image: %s' % path)
    kernel, ramdisk = struct.unpack_from('<II', head, 8)
    version = struct.unpack_from('<I', head, 40)[0]
    need(version == 4 and kernel == 0 and ramdisk > 0,
         'expected a version 4 image without a kernel, found version %d, kernel %d bytes' % (version, kernel))
    return dict(bytes=size, ramdisk_bytes=ramdisk)


TESTED = {
    'twrp': ('TeamWin Recovery Project 3.7.1 (Android 14 tree)', '''\
Tested on one phone:
  - starts; screen and touch work; the screen switches off and on
  - ADB
  - the SD card (exFAT)
  - fastboot mode (Reboot > Fastboot): reads, writes, logical partitions
  - installing a zip from the menu and by ADB sideload
  - Wipe > Format Data, and LineageOS started on the result
Not working or not tested:
  - the internal storage is encrypted and is NOT decrypted: no backup or
    restore of /data, no files from internal storage. Use the SD card or ADB
  - no battery level; the clock is wrong
  - no slot switching (fastboot set_active) and no A/B ROM zips from recovery
  - no MTP, no USB storage
  - flashing an image from the menu: not tested
'''),
    'orangefox': ('OrangeFox Recovery R12.0 (fox_14.1 tree), unofficial', '''\
Tested on one phone:
  - starts; screen and touch work
  - ADB
  - the SD card (exFAT)
  - fastboot mode: reads and writes
Not working or not tested:
  - the internal storage is encrypted and is NOT decrypted ("Storage is not
    encrypted" on its screen is wrong). Use the SD card or ADB
  - the battery level shows -1 % or nothing; the clock is wrong
  - screen off and on, installing a zip, sideload, Format Data: not tested
  - no slot switching and no A/B ROM zips from recovery
'''),
}

RECOVERY_README = '''@TITLE@ for the Sony Xperia 1 VII XQ-FS72 (pdx256)
EXPERIMENTAL. @DATE@

This is a test build from one person with one phone. It can leave your phone
without a working recovery. Keep the recovery image of your own firmware so
that you can write it back.

What it needs
  - an unlocked bootloader
  - It was only run on a slot that holds the LineageOS build from the same
    project (its kernel 6.6.127 and vendor_boot). The image has no kernel of
    its own: it runs on the boot images of the slot. It was NOT run on Sony's
    boot images.

@TESTED@
The phone gets warm in recovery, so this build limits the processor to 1.5 GHz.

Install
  1. Put the phone into the bootloader's fastboot mode: switch it off, hold
     volume up and plug in the USB cable. The LED turns blue.
  2. Linux/macOS:   bash flash-recovery.sh       (the current slot)
                    bash flash-recovery.sh b     (slot a, b or both)
     Windows:       flash-recovery.bat b
     By hand:       fastboot flash recovery_b recovery.img
  3. fastboot reboot recovery, or "adb reboot recovery" from Android.

Go back
  fastboot flash recovery_b <the recovery image of your firmware>

Files
  recovery.img   @BYTES@ bytes   sha256 @SHA@

Sources
  https://github.com/TacitusVox/pdx256-twrp
'''

RECOVERY_SH = r'''#!/usr/bin/env bash
# Writes recovery.img to the recovery partition of one slot or of both.
# Phone in the bootloader's fastboot mode (blue LED) or in a recovery's fastboot mode.
set -u
cd "$(dirname "$0")" || exit 1
FB=${FASTBOOT:-fastboot}
stop() { echo "STOP | $1"; exit 1; }
sha256sum -c SHA256SUMS >/dev/null 2>&1 || stop "recovery.img does not match SHA256SUMS."
slot=${1:-}
if [ -z "$slot" ]; then
 slot=$("$FB" getvar current-slot 2>&1 | sed -n 's/^\((bootloader) \)\{0,1\}current-slot: *_\{0,1\}//p' | head -n 1)
 [ -n "$slot" ] || stop "could not read the current slot. Name one: a, b or both."
fi
case "$slot" in
 a|b) list=$slot ;;
 both) list="a b" ;;
 *) stop "use: ./flash-recovery.sh [a|b|both]" ;;
esac
for s in $list; do
 echo "writing  | recovery_$s"
 "$FB" flash "recovery_$s" recovery.img || stop "writing recovery_$s failed."
done
echo "DONE     | start it with: $FB reboot recovery"
'''

RECOVERY_BAT = '''@echo off
rem Writes recovery.img to the recovery partition of one slot: flash-recovery.bat a  or  b
rem Compare the file with SHA256SUMS first:  certutil -hashfile recovery.img SHA256
if "%1"=="" (
  echo use: flash-recovery.bat a   or   flash-recovery.bat b
  exit /b 2
)
if not "%1"=="a" if not "%1"=="b" (
  echo use: flash-recovery.bat a   or   flash-recovery.bat b
  exit /b 2
)
fastboot flash recovery_%1 "%~dp0recovery.img"
if errorlevel 1 (
  echo STOP: writing recovery_%1 failed.
  exit /b 1
)
echo DONE. Start it with: fastboot reboot recovery
'''

LINEAGE_README = '''LineageOS 23.2 (Android 16) for the Sony Xperia 1 VII XQ-FS72 (pdx256)
EXPERIMENTAL fastboot package. @DATE@

This is a test build from one person with one phone. Read all of this first.
It can leave your phone unable to start. Have Sony's firmware for your phone
and a way to flash it before you begin.

What is in it
  LineageOS 23.2 with a kernel built from Sony's published kernel source and
  Sony's vendor firmware of 71.1.A.2.265. @GAPPS@
  No root. init_boot is the plain one.
  These images are Sony's firmware, repacked: @SONY@
@GOOGLE@
What it was tested on
  One XQ-FS72, bootloader unlocked, Sony firmware 71.1.A.2.265, with the
  package written to slot B while Sony's system stayed on slot A. It was never
  installed on a second phone, on another model or over another firmware.
  Slot B's bootloader and modem partitions came from Sony's firmware; whether
  yours are filled is something this package cannot check.

Known problems on the test phone
  - The test phone has a modem fault that restarts it. After the clean
    install it restarted often, and it is not established whether that is the
    phone alone. Treat every start-up or stability problem as possible.
  - Bluetooth: classic pairing needs the property
    bluetooth.device.class_of_device=90,2,12 and the classic profile
    properties, which this build does not set.
  - In the set-up screens after a format, the screen-lock PIN step asks for
    the PIN again without end. Skip it there and set the PIN in Settings >
    Security, where it works.
@GAPPS_NOTE@  - Call audio was not tested. Camera, fingerprint and NFC were not checked
    one by one.

Install
  1. Write the recovery from the same project to recovery_b (bootloader's
     fastboot mode: phone off, hold volume up, plug in USB, blue LED):
         fastboot flash recovery_b <recovery.img>
  2. Start that recovery and choose Reboot > Fastboot.
  3. Unpack @PARTS_NOTE@ into one folder. In it (Linux, macOS, or Git Bash/WSL
     on Windows):
         bash flash-b.sh check   reads only: compares your phone with the package
         bash flash-b.sh flash   writes every image to its _b partition
     The script resizes the logical partitions of slot B inside "super". It
     stops before writing if super is too small beside your slot A.
@STEP4@  5. fastboot reboot recovery, then Wipe > Format Data. This erases the
     internal storage.
  6. Make slot B the active one (bootloader's fastboot mode):
         fastboot set_active b
     then start the phone. The first start takes several minutes.

Go back
  fastboot set_active a, or flash Sony's firmware.

Images, in the order they are written
@TABLE@
Sources
  https://github.com/TacitusVox/pdx256-lineage
'''


NO_GAPPS = '''  - Google apps cannot be added from a recovery: the system images are
    sealed and exactly full, so a Google apps zip has nowhere to write. Use
    the package of this project whose name ends in -gapps, or put a package
    into the images on a PC with b_gapps.py from the project's repository,
    and format the data afterwards.
'''
STEP4 = {True: '  4. The package wrote its own copy of the TeamWin recovery to recovery_b.\n'
                '     To use another recovery, write it again now.\n',
         False: '  4. The package does not touch recovery_b.\n'}


def read_sums(folder):
    text = plain_file(folder / 'SHA256SUMS', 'the list of images').read_text()
    out = {}
    for line in text.splitlines():
        m = re.fullmatch(r'([0-9a-f]{64})  ([a-z][a-z0-9_]*_b\.img)', line)
        need(m, 'unexpected line in %s/SHA256SUMS' % folder.name)
        out[m.group(2)] = m.group(1)
    need(out, '%s/SHA256SUMS names no image' % folder.name)
    return out


def read_parts(script_text):
    """The rows name:bytes:logical of a flash-b.sh, in writing order."""
    found = re.findall(r'^PARTS="([a-z0-9_: ]+)"$', script_text, re.M)
    need(len(found) == 1, 'flash-b.sh of the base folder has no single PARTS line')
    rows = []
    for row in found[0].split():
        m = re.fullmatch(r'([a-z][a-z0-9_]*):([0-9]+):([01])', row)
        need(m, 'unexpected row in flash-b.sh: %s' % row)
        rows.append((m.group(1), int(m.group(2)), int(m.group(3))))
    return found[0], rows


def newest(root, prefix):
    found = sorted((p for p in Path(root).glob(prefix + '*') if p.is_dir()), key=lambda p: p.stat().st_mtime)
    return found[-1] if found else None


def lineage_set(base, over, recovery):
    """name -> (path, sha256, bytes, logical), in writing order, and the script text."""
    base = Path(base)
    sums = read_sums(base)
    script_text = plain_file(base / 'flash-b.sh', 'the flash script').read_text()
    old_line, rows = read_parts(script_text)
    need(sorted(n + '_b.img' for n, _, _ in rows) == sorted(sums),
         'flash-b.sh and SHA256SUMS of %s name different images' % base.name)
    files = {n: (plain_file(base / (n + '_b.img'), n + '_b'), sums[n + '_b.img']) for n, _, _ in rows}
    if over is not None:
        over = Path(over)
        osums = read_sums(over)
        report = json.loads(plain_file(over / 'manifest.json', 'the record of the second folder').read_text())
        started = report.get('base', {})
        need(started.get('folder') == base.name,
             '%s was built from %s, not from %s' % (over.name, started.get('folder'), base.name))
        for name, value in started.get('images', {}).items():
            need(sums.get(name + '_b.img') == value or sums.get(name) == value,
                 '%s was built from another %s than the one in %s' % (over.name, name, base.name))
        for file_name, value in osums.items():
            name = file_name[:-len('_b.img')]
            need(name in files, '%s holds %s, which the base folder does not have' % (over.name, file_name))
            files[name] = (plain_file(over / file_name, file_name), value)
    if 'recovery' in files:
        need(recovery is not None, 'the set holds a recovery image. Name the one to pack with --recovery IMAGE.')
    if recovery is not None and 'recovery' not in files:
        say('     the set has no recovery image, so --recovery is not used')
    elif recovery is not None:
        recovery_facts(recovery)
        files['recovery'] = (plain_file(recovery, 'the recovery image'), None)
    out, new_rows = [], []
    for name, _, logical in rows:
        path, want = files[name]
        got = digest(path)
        need(want is None or got == want, '%s does not match its list. Nothing was written.' % path)
        size = path.stat().st_size
        need(size > 0 and size % 4096 == 0, '%s has a size that is no multiple of 4096' % path)
        out.append((name, path, got, size, logical))
        new_rows.append('%s:%d:%d' % (name, size, logical))
    return out, script_text.replace('PARTS="%s"' % old_line, 'PARTS="%s"' % ' '.join(new_rows))


def write_zip(target, top, texts, files):
    """texts: name -> (text, mode). files: (name in zip, path)."""
    need(not target.exists(), '%s exists already. Move it away first.' % target)
    with zipfile.ZipFile(target, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name, (text, mode) in texts.items():
            info = zipfile.ZipInfo('%s/%s' % (top, name), date_time=datetime.datetime.now().timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100000 | mode) << 16
            z.writestr(info, text)
        for name, path in files:
            say('     packing %s' % name)
            z.write(path, '%s/%s' % (top, name))
    return target


def today():
    return datetime.date.today().strftime('%Y%m%d')


def pack_recovery(image, name, out, date=None):
    date = date or today()
    title, tested = TESTED[name]
    facts = recovery_facts(image)
    image = plain_file(image, 'the recovery image')
    sha = digest(image)
    top = 'pdx256-%s-experimental-%s' % (name, date)
    readme = (RECOVERY_README.replace('@TITLE@', title).replace('@DATE@', date).replace('@TESTED@', tested)
              .replace('@BYTES@', str(facts['bytes'])).replace('@SHA@', sha))
    out = Path(out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    target = write_zip(out / (top + '.zip'), top, {
        'README.txt': (readme, 0o644), 'SHA256SUMS': ('%s  recovery.img\n' % sha, 0o644),
        'flash-recovery.sh': (RECOVERY_SH, 0o755), 'flash-recovery.bat': (RECOVERY_BAT.replace('\n', '\r\n'), 0o644),
    }, [('recovery.img', image)])
    say('PACKED | %s' % target)
    say('       | sha256 %s' % digest(target))
    return target


def split(rows, limit):
    """Groups of rows whose raw sizes stay under the limit. One group if all fit."""
    if not limit or sum(r[3] for r in rows) <= limit:
        return [rows]
    groups, room = [], 0
    for row in rows:
        if not groups or row[3] > room:
            groups.append([])
            room = limit
        groups[-1].append(row)
        room -= row[3]
    return groups


def pack_lineage(base, over, recovery, out, limit, date=None):
    date = date or today()
    base = Path(base).expanduser()
    need(base.is_dir(), 'no base folder: %s' % base)
    gapps = base.name.startswith('pdx256-gapps-b-')
    say('1/2  Checking every image against its list')
    rows, script_text = lineage_set(base, over, recovery)
    for name, path, sha, size, logical in rows:
        say('     %-16s %11d bytes  %s' % (name + '_b', size, path.parent.name))
    top = 'lineage-23.2-pdx256-experimental-%s%s' % (date, '-gapps' if gapps else '')
    groups = split(rows, limit)
    names = [top + ('.zip' if len(groups) == 1 else '-part%d.zip' % (i + 1)) for i in range(len(groups))]
    table = ''.join('  %-20s %11d bytes  sha256 %s\n' % (n + '_b.img', size, sha) for n, _, sha, size, _ in rows)
    sony = ', '.join(n + '_b' for n, _, _, _, _ in rows if n in SONY) or '(none)'
    readme = (LINEAGE_README.replace('@DATE@', date).replace('@TABLE@', table).replace('@SONY@', sony)
              .replace('@GAPPS@', 'With MindTheGapps (Google apps) built in.' if gapps else 'Without Google apps.')
              .replace('@GAPPS_NOTE@', '' if gapps else NO_GAPPS)
              .replace('@GOOGLE@', '  product_b and system_ext_b hold Google\'s apps.\n' if gapps else '')
              .replace('@STEP4@', STEP4[any(r[0] == 'recovery' for r in rows)])
              .replace('@PARTS_NOTE@', 'the zip' if len(groups) == 1 else 'all %d parts' % len(groups)))
    texts = {'README.txt': (readme, 0o644), 'flash-b.sh': (script_text, 0o755),
             'SHA256SUMS': (''.join('%s  %s_b.img\n' % (sha, n) for n, _, sha, _, _ in rows), 0o644)}
    out = Path(out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    for name in names:
        need(not (out / name).exists(), '%s exists already. Move it away first.' % (out / name))
    say('2/2  Writing %d zip file%s' % (len(groups), '' if len(groups) == 1 else 's'))
    done = []
    for i, (name, group) in enumerate(zip(names, groups)):
        done.append(write_zip(out / name, top, texts if i == 0 else {}, [(n + '_b.img', path) for n, path, _, _, _ in group]))
    for target in done:
        say('PACKED | %s  %d bytes' % (target, target.stat().st_size))
        say('       | sha256 %s' % digest(target))
    say('       | Sony firmware inside: %s%s' % (sony, '. Google apps inside.' if gapps else ''))
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='command', required=True)
    r = sub.add_parser('recovery')
    r.add_argument('image')
    r.add_argument('--name', required=True, choices=sorted(TESTED))
    r.add_argument('--out', default=str(ROOT / 'release'))
    l = sub.add_parser('lineage')
    l.add_argument('--base')
    l.add_argument('--over')
    l.add_argument('--no-over', action='store_true', help='pack the base folder alone')
    l.add_argument('--recovery', help='the recovery image to pack in place of the one in the set')
    l.add_argument('--out', default=str(ROOT / 'release'))
    l.add_argument('--limit-mib', type=int, default=1900, help='largest raw content of one zip; 0 for one zip')
    args = ap.parse_args(argv)
    try:
        if args.command == 'recovery':
            pack_recovery(args.image, args.name, args.out)
            return 0
        base = Path(args.base).expanduser() if args.base else newest(ROOT, 'pdx256-gapps-b-')
        need(base is not None, 'no pdx256-gapps-b-* folder under %s. Name one with --base.' % ROOT)
        over = None
        if not args.no_over:
            over = Path(args.over).expanduser() if args.over else newest(ROOT, 'pdx256-signed-b-')
            need(over is not None, 'no pdx256-signed-b-* folder under %s. Name one with --over, or --no-over.' % ROOT)
        pack_lineage(base, over, args.recovery, args.out, args.limit_mib << 20)
        return 0
    except Stop as stop:
        say('STOP | %s' % stop)
        return 2


if __name__ == '__main__':
    sys.exit(main())
