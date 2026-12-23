#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Collect the images that slot B runs into one folder that fastboot can write.

PC only. It reads the R5.69 packet and the two repair folders that b_policy_fix.py
built, checks that every image hangs together under the two signed tables, and writes

    ~/xperia-265/pdx256-fastboot-b-<id>/
        <partition>_b.img ...   the images, repairs included
        SHA256SUMS
        flash-b.sh              check | flash, run on the PC with the phone in fastbootd
        README.txt
        manifest.json

It signs nothing, needs no passphrase and sends no phone command. flash-b.sh never
wipes, never selects a slot and never restarts the phone. It only fits a phone whose
super partition already holds the R5.71 layout. A logical partition that has another
size than its image is resized before it is written.

    python3 -I tools/b_fastboot_pkg.py

b_policy_fix.py and policy_gate.py must lie beside this file.
"""
import argparse
import json
import os
import re
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import b_policy_fix as fix
except ImportError as exc:
    sys.exit('STOP | b_policy_fix.py and policy_gate.py must lie beside this file: %s' % exc)

Stop, need, sha, say = fix.Stop, fix.need, fix.sha, fix.say
OUT_PREFIX = 'pdx256-fastboot-b-'
# Folder prefix of each repair and the command that builds it.
REPAIRS = (('pdx256-policyfix-', 'build'), ('pdx256-allowlistfix-', 'allowlist'))
SAFE = re.compile(r'[a-z][a-z0-9_]*')


def packet_images(kit, root):
    """Every image the packet holds, checked against the pins of the R5.71 kit."""
    out = {}
    with open(Path(root) / kit.packet, 'rb') as f:
        for name, (offset, position, length, pin) in kit.rows.items():
            need(SAFE.fullmatch(name), 'unexpected partition name in the kit')
            if not offset:
                continue
            f.seek(offset)
            data = f.read(length)
            need(len(data) == length and sha(data) == pin, 'the packet does not hold the installed %s_b' % name)
            out[name] = data
    return out


def absent(kit):
    """Partitions of the installed set that the packet does not carry. They stay as the phone has them."""
    return {name: dict(bytes=length, sha256=pin) for name, (offset, _, length, pin) in kit.rows.items() if not offset}


def apply_repairs(root, images):
    """Swap in the fixed images. Each repair must have been built from exactly these originals."""
    used = []
    for prefix, command in REPAIRS:
        hits = sorted(Path(root).glob(prefix + '*'), key=lambda p: p.stat().st_mtime)
        hits = [p for p in hits if (p / 'review.json').is_file()]
        need(hits, 'no folder ~/xperia-265/%s* found. Build it with: b_policy_fix.py %s' % (prefix, command))
        folder = hits[-1]
        try:
            review = json.loads((folder / 'review.json').read_text())
            plan = {k[:-2]: v for k, v in review['plan'].items() if k.endswith('_b') and isinstance(v, dict)}
            need(review.get('status') == 'built' and len(plan) == 2, folder.name + ' is not a finished repair')
            for name, row in sorted(plan.items()):
                need(name in images and row['original_sha256'] == sha(images[name]),
                     '%s was not built from the installed %s_b' % (folder.name, name))
                data = (folder / ('fixed-%s_b.img' % name)).read_bytes()
                need(len(data) == len(images[name]) and sha(data) == row['fixed_sha256'],
                     'fixed-%s_b.img in %s is not the image its record names' % (name, folder.name))
                images[name] = data
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise Stop('cannot use %s: %s' % (folder.name, exc)) from exc
        used.append(dict(folder=folder.name, replaces=sorted(plan)))
    return used


def footer_rows(avb, image):
    footer = avb.AvbFooter(image[-64:])
    blob = image[footer.vbmeta_offset:footer.vbmeta_offset + footer.vbmeta_size]
    head = avb.AvbVBMetaHeader(blob[:256])
    aux = blob[256 + head.authentication_data_block_size:]
    return avb.parse_descriptors(aux[head.descriptors_offset:head.descriptors_offset + head.descriptors_size])


def check_chain(kit, images):
    """Each image must be the one a signed table describes. Returns what the tables say."""
    avb, make = kit.avb, kit.make
    tables = sorted(n for n in images if n.startswith('vbmeta'))
    need(tables, 'the packet holds no signed table')
    covered, elsewhere, keys = {}, {}, {}
    parsed = {}
    for table in tables:
        try:
            parsed[table] = make.meta(images[table])
        except Exception as exc:
            raise Stop('%s_b is not a valid signed table: %s' % (table, exc)) from exc
        keys[table] = parsed[table][0]
    for table in tables:
        for d in parsed[table][1]:
            name = getattr(d, 'partition_name', None)
            if name is None:
                continue
            kind = type(d).__name__
            if isinstance(d, avb.AvbChainPartitionDescriptor):
                if name in keys:
                    need(keys[name] == d.public_key, '%s_b is not signed with the key %s_b names' % (name, table))
                    covered[name] = 'chained from %s by key, key matches' % table
                elif name in images:
                    covered[name] = 'chained from %s by key, carries its own signature' % table
                else:
                    elsewhere[name] = 'chained from %s by key' % table
                continue
            if name not in images:
                elsewhere[name] = 'described in ' + table
                continue
            try:
                own = [r for r in footer_rows(avb, images[name])
                       if type(r) is type(d) and getattr(r, 'partition_name', None) == name]
            except Exception as exc:
                raise Stop('%s_b has no readable footer: %s' % (name, exc)) from exc
            need(len(own) == 1 and own[0].encode() == d.encode(),
                 '%s_b is not the image that %s_b describes. The set is mixed' % (name, table))
            covered[name] = 'matches its %s in %s' % (kind, table)
    top = [t for t in tables if t not in covered]
    need(len(top) == 1, 'expected exactly one top table, found %s' % (top or 'none'))
    loose = sorted(n for n in images if n not in covered and n != top[0])
    need(not loose, 'no signed table describes ' + ', '.join(n + '_b' for n in loose))
    return dict(top=top[0], covered=covered, on_the_phone_already=elsewhere)


SCRIPT = r'''#!/usr/bin/env bash
# Generated by tools/@TOOL@. Run on the PC with the phone in fastbootd.
#   ./flash-b.sh check    read only. Compares the phone's layout with this package
#   ./flash-b.sh flash    check, then write every image to its _b partition
# A logical partition whose image has another size is resized first. That changes the
# partition table inside super. It does not move slot A's partitions or the data.
# It never wipes, never selects a slot and never restarts the phone.
set -u
cd "$(dirname "$0")" || exit 1
FB=${FASTBOOT:-fastboot}
SUPER_BYTES=@SUPER@
PARTS="@PARTS@"
MARGIN=@MARGIN@
stop() { echo "STOP | $1"; exit 1; }
var() { "$FB" getvar "$1" 2>&1 | sed -n "s/^\((bootloader) \)\{0,1\}$1: *//p" | head -n 1; }
size() { s=$(var "partition-size:$1"); [ -n "$s" ] || return 1; echo "$((s))"; }
files() {
 sha256sum --status -c SHA256SUMS || stop "a file here is not the one the package was built with. Nothing written."
 echo "files    | all match SHA256SUMS"
}
space() {
 all=$("$FB" getvar all 2>&1 | sed 's/^(bootloader) //')
 used=0
 other=0
 for p in $(printf '%s\n' "$all" | sed -n 's/^is-logical:\([A-Za-z0-9_-]*\): *yes *$/\1/p'); do
  s=$(printf '%s\n' "$all" | sed -n "s/^partition-size:$p: *\(0x[0-9A-Fa-f]*\) *$/\1/p" | head -n 1)
  [ -n "$s" ] || stop "the phone did not report the size of $p. Nothing written."
  used=$((used + s))
  case "$p" in *_a) other=$((other + s)) ;; esac
 done
 [ "$used" -gt 0 ] || stop "the phone did not list its logical partitions. Nothing written."
 free=$((SUPER_BYTES - used))
 st=$(var snapshot-update-status)
 [ -z "$st" ] || [ "$st" = none ] || stop "an update is in progress on the phone (snapshot-update-status: $st). Nothing written."
}
check() {
 [ "$(var is-userspace)" = yes ] || stop "the phone is not in fastbootd. From Android: adb reboot fastboot"
 s=$(var partition-size:super)
 [ -n "$s" ] && [ "$((s))" = "$SUPER_BYTES" ] || stop "super has size '$s'. This package is for another layout."
 grow=0
 resize=""
 for row in $PARTS; do
  IFS=: read -r name bytes logical <<ROW
$row
ROW
  s=$(size "${name}_b") || stop "${name}_b is not on this phone. Nothing written."
  if [ "$logical" = 1 ]; then
   [ "$(var "is-logical:${name}_b")" = yes ] || stop "${name}_b is not a logical partition on this phone. Nothing written."
   if [ "$s" != "$bytes" ]; then
    resize="$resize ${name}_b"
    [ "$bytes" -le "$s" ] || grow=$((grow + bytes - s))
   fi
  else
   [ "$s" = "$bytes" ] || stop "${name}_b has size $s on the phone and $bytes here. Nothing written."
  fi
 done
 if [ -n "$resize" ]; then
  space
  echo "layout   | another size than the image, to be resized:$resize"
  echo "layout   | they grow by $grow bytes in all | $free bytes of super are free | slot A holds $other bytes"
  [ $((grow + MARGIN)) -le "$free" ] || stop "super has too little free space for this package. Nothing written."
 else
  echo "layout   | every _b partition has the size of its image"
 fi
 echo "slot     | current-slot is '$(var current-slot)'"
}
each() {
 for row in $PARTS; do
  IFS=: read -r name bytes logical <<ROW
$row
ROW
  "$1"
 done
}
enlarge() {
 [ "$logical" = 1 ] || return 0
 s=$(size "${name}_b") || stop "${name}_b is not on this phone."
 [ "$bytes" -gt "$s" ] || return 0
 echo "resizing | ${name}_b $s -> $bytes"
 "$FB" resize-logical-partition "${name}_b" "$bytes" || stop "the phone refused to resize ${name}_b. No image was written. The content of B is as it was."
 [ "$(size "${name}_b")" = "$bytes" ] || stop "${name}_b did not take the requested size. No image was written. The content of B is as it was."
}
put() {
 s=$(size "${name}_b") || stop "${name}_b is not on this phone."
 if [ "$s" != "$bytes" ]; then
  echo "resizing | ${name}_b $s -> $bytes"
  "$FB" resize-logical-partition "${name}_b" "$bytes" || stop "the phone refused to resize ${name}_b. B now holds a mixed set. Run flash again before B is started."
 fi
 echo "writing  | ${name}_b"
 "$FB" flash "${name}_b" "${name}_b.img" || stop "writing ${name}_b failed. B now holds a mixed set. Run flash again before B is started."
}
same() {
 [ "$(size "${name}_b")" = "$bytes" ] || stop "${name}_b does not have the size of its image after writing. Run check."
}
case "${1:-}" in
 check) files; check ;;
 flash) files; check
  each enlarge
  each put
  each same
  echo "DONE     | all images written. Nothing was wiped and no slot was selected."
  echo "         | fastboot cannot read partitions back. The proof is that B starts." ;;
 *) echo "use: ./flash-b.sh check | flash"; exit 2 ;;
esac
'''

README = '''LineageOS 23.2 for the XQ-FS72 (pdx256), slot B, as a set of fastboot images
=============================================================================

This folder holds the images slot B runs, both repairs included. It is a way to
put B back with nothing but fastboot. It is NOT a first installation for another
phone: flash-b.sh expects the _b partitions of the R5.71 layout. Where a logical
partition has another size than its image, as after the Google apps images were
written, it resizes that partition first.

Not in this folder, and expected to be on the phone unchanged:
@ABSENT@
Use
---
1. From Android:            adb reboot fastboot      (the screen shows fastbootd)
2. Read only:               ./flash-b.sh check
3. Write, your decision:    ./flash-b.sh flash
4. Start:                   fastboot reboot

The script writes the signed tables last. If a write fails in between, B holds a
mixed set and will not start: run flash again. It does not touch the data
partition, slot A or the slot selection.

Do not publish this folder. vendor, odm and the two dlkm images are Sony's
firmware.
'''


def script(parts, super_bytes, tool='b_fastboot_pkg.py'):
    rows = []
    for name, size, logical in parts:
        need(SAFE.fullmatch(name) and isinstance(size, int) and size > 0 and size % 4096 == 0,
             'unsafe value for the flash script')
        rows.append('%s:%d:%d' % (name, size, 1 if logical else 0))
    need(re.fullmatch(r'[a-z_]+\.py', tool), 'unsafe tool name for the flash script')
    return SCRIPT.replace('@SUPER@', str(int(super_bytes))).replace('@PARTS@', ' '.join(rows)).replace('@TOOL@', tool).replace(
        '@MARGIN@', str(min(64 << 20, int(super_bytes) // 64)))


def order_of(kit, images, chain):
    """Images first, the signed tables last and the top table at the very end."""
    tables = [n for n in images if n.startswith('vbmeta')]
    lower = sorted(t for t in tables if t != chain['top'])
    order = sorted(n for n in images if n not in tables) + lower + [chain['top']]
    return order, [(n, len(images[n]), n in getattr(kit, 'logical', ())) for n in order]


def store(root, prefix, images, order, script_text, readme, manifest):
    folder = Path(root) / (prefix + secrets.token_hex(4))
    folder.mkdir(mode=0o700)
    sums = []
    for name in order:
        fix.save(folder, name + '_b.img', images[name])
        sums.append('%s  %s_b.img\n' % (sha(images[name]), name))
    fix.save(folder, 'SHA256SUMS', ''.join(sums))
    fix.save(folder, 'flash-b.sh', script_text)
    os.chmod(folder / 'flash-b.sh', 0o700)
    fix.save(folder, 'README.txt', readme)
    fix.save(folder, 'manifest.json', json.dumps(manifest, indent=1, sort_keys=True) + '\n')
    return folder


def build(kit, root, dry_run=False):
    root = Path(root)
    say('1/3  Reading the installed images from the R5.69 packet')
    images = packet_images(kit, root)
    missing = absent(kit)
    say('     %d images, %d bytes' % (len(images), sum(map(len, images.values()))))
    say('2/3  Putting in the repairs and checking the set against the signed tables')
    used = apply_repairs(root, images)
    chain = check_chain(kit, images)
    for name in sorted(images):
        say('     %-15s %s' % (name + '_b', chain['covered'].get(name, 'top table, signed with the release key')))
    order, parts = order_of(kit, images, chain)
    manifest = dict(schema='pdx256-fastboot-b-1', phone_access=False, super_bytes=kit.super_bytes, repairs=used,
                    chain=chain, not_in_package=missing,
                    images={n: dict(bytes=len(images[n]), sha256=sha(images[n])) for n in order}, write_order=order)
    if dry_run:
        say('3/3  Dry run. Nothing saved.')
        say('DRY RUN PASSED | %d images would be written in this order: %s' % (len(order), ' '.join(order)))
        return manifest, None
    say('3/3  Saving')
    lines = ''.join('  %s_b  %d bytes  sha256 %s\n' % (n, r['bytes'], r['sha256']) for n, r in sorted(missing.items()))
    folder = store(root, OUT_PREFIX, images, order, script(parts, kit.super_bytes),
                   README.replace('@ABSENT@', lines or '  (none)\n'), manifest)
    say('BUILT | %s' % str(folder).replace(str(fix.HOME), '~'))
    say('      %d images. No phone command was sent.' % len(order))
    return manifest, folder


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--dry-run', action='store_true', help='check everything and save nothing')
    ap.add_argument('--root', default=str(fix.ROOT))
    ap.add_argument('--kit576', default=str(fix.KIT576))
    ap.add_argument('--kit571', default=str(fix.KIT571))
    args = ap.parse_args(argv)
    try:
        need(sys.flags.isolated and os.geteuid() != 0, 'run as your usual user with python3 -I. No sudo')
        need(hasattr(fix, 'build_allowlist'), 'b_policy_fix.py beside this file is an older copy. Download it again')
        os.umask(0o077)
        kit = fix.load_kits(Path(args.kit576).resolve(), Path(args.kit571).resolve())
        import records
        kit.logical = records.LOGICAL
        build(kit, Path(args.root), args.dry_run)
        return 0
    except Stop as exc:
        say('STOP | %s' % exc)
        say('     Nothing was saved and no phone command was sent.')
        return 2


if __name__ == '__main__':
    sys.exit(main())
