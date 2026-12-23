#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the smallest repair for the LineageOS start loop on slot B. PC only.

The installed build stops in second-stage init because /odm/etc/selinux/precompiled_sepolicy
was compiled from trimmed policy sources (docs/lineage-b-bootloop.md). This tool replaces
that one file with the policy init itself would compile from the unedited sources, and
produces the two images that carry the change:

    odm_b       the 2.3 MiB logical partition that holds the file, with a new hash tree
    vbmeta_b    the 64 KiB signed table that holds the root digest of odm_b

Nothing else on the phone changes. The tool never talks to the phone. It writes a
folder with both images, the two originals for an undo, and a script for the phone.

    python3 -I tools/b_policy_fix.py build --dry-run    every step except signing
    python3 -I tools/b_policy_fix.py build              asks for the existing passphrase

A second command, "allowlist", repairs what stopped the first start after that: it adds
one privileged-permission entry to a list in system_ext_b and re-signs vbmeta_system_b.

It also runs outside a checkout. It then needs the current policy_gate.py in its own
folder and takes ext546.py from ~/Downloads/pdx256-lineage-r559.zip.

It reuses the code that built the installed images: ext546.py for the file replacement,
avbtool.py for the hash tree, and R5.76's make576.py for the signature. It creates no key.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import types
import zipfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import policy_gate as gate  # noqa: E402

HOME = Path.home()
ROOT = HOME / 'xperia-265'
FRAMEWORK = ('pdx256-lineage-r558-u9_45or2/android/upper/target/product/pdx256_r42/obj/'
             'PACKAGING/target_files_intermediates/lineage_pdx256_r42-target_files.zip')
DEVICE = 'pdx256-lineage-device-*/pdx256-265-device-target_files.REVIEW.zip'
MERGED = 'pdx256-lineage-r559merge-*/pdx256-lineage-23.2-265-merged-target_files.UNSIGNED.zip'
KIT576 = HOME / 'Downloads/pdx256-lineage-r576.zip'
KIT571 = ROOT / 'pdx256-r571-return/pdx256-lineage-r571.zip'
KIT559 = HOME / 'Downloads/pdx256-lineage-r559.zip'
AVBTOOL = REPO / 'port/installer/r571/avbtool.py'
EXT = REPO / 'port/lineage/r559'
OUT_PREFIX = 'pdx256-policyfix-'

NAME = 'odm'
MEMBER = 'ODM/etc/selinux/precompiled_sepolicy'
INNER = '/etc/selinux/precompiled_sepolicy'
INSTALLED_POLICY = '8e62dfeff8314523b50a42ef2435929e432aaef701f25da4c2200d833e56df09'
TOP_BYTES = 65536
# Second repair. In the release build QtiTelephonyService carries its own signature and
# shares a privileged user id, so Android treats it as privileged and system_server stops
# on the one permission that no list in system_ext names (docs/b-first-start.md).
ALLOW = dict(part='system_ext', top='vbmeta_system', package='com.qualcomm.qti.telephonyservice',
             permission='android.permission.MODIFY_AUDIO_ROUTING',
             files=('/etc/permissions/pdx256-ims-privapp.xml',
                    '/etc/permissions/privapp-permissions-qti-system-ext.xml'))
GATE_NEEDS = ('tool_env', 'working_secilc', 'compile_like_init', 'property_labels', 'check_labels', 'TOOL_HINTS')
BLOCK = 4096
TRIM_MARK = re.compile(rb'pdx256_r[0-9]+_filter_[0-9]+')
CIL_FILES = (('system', 'etc/selinux/plat_sepolicy.cil'), ('system_ext', 'etc/selinux/system_ext_sepolicy.cil'),
             ('product', 'etc/selinux/product_sepolicy.cil'), ('vendor', 'etc/selinux/vendor_sepolicy.cil'),
             ('vendor', 'etc/selinux/plat_pub_versioned.cil'), ('odm', 'etc/selinux/odm_sepolicy.cil'))


class Stop(Exception):
    pass


def need(ok, why):
    if not ok:
        raise Stop(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def say(*parts):
    print(*parts, flush=True)


# ---- 1. the policy -------------------------------------------------------------------

def statements(line):
    """Top-level CIL statements of one line as nested lists. None when the line is not
    a whole number of statements."""
    stack, out = [[]], []
    for token in re.findall(rb'[()]|[^\s()]+', line.split(b';', 1)[0]):
        if token == b'(':
            stack.append([])
        elif token == b')':
            if len(stack) < 2:
                return None
            done = stack.pop()
            (stack[-1] if len(stack) > 1 else out).append(done)
        elif len(stack) < 2:
            return None
        else:
            stack[-1].append(token)
    return out if len(stack) == 1 else None


def render(node):
    return node if isinstance(node, bytes) else b'(' + b' '.join(map(render, node)) + b')'


def grant(statement):
    """(allow S T (class (perms))) as ((S, T, class), {perms}), else None."""
    if (len(statement) == 4 and statement[0] == b'allow' and isinstance(statement[3], list) and
            len(statement[3]) == 2 and isinstance(statement[3][0], bytes) and isinstance(statement[3][1], list) and
            all(isinstance(p, bytes) for p in statement[3][1])):
        return (render(statement[1]), render(statement[2]), statement[3][0]), set(statement[3][1])
    return None


def only_trimming(original, merged):
    """Every statement the merge added must be part of the trimming. Anything else would
    be policy the installed build relies on and the unedited sources lack.

    policy544.py rewrites a grant in three ways. It names the remainder with a generated
    pdx256_r544_filter_ attribute. Where only some permissions were cut and nothing of
    them remains, it writes the same grant with fewer permissions. Where nothing remains
    at all, it leaves a comment. A comment compiles to nothing.
    """
    rows = {}
    for part, rel in CIL_FILES:
        if not (merged.has(part, rel) and original.has(part, rel)):
            need(not merged.has(part, rel) and not original.has(part, rel), 'only one side has /%s/%s' % (part, rel))
            continue
        before = original.read(part, rel).splitlines()
        old = set(before)
        new = merged.read(part, rel).splitlines()
        kept = set(new)
        wider = {}
        for line in before:
            if line not in kept:
                for st in statements(line) or ():
                    found = grant(st)
                    if found:
                        wider.setdefault(found[0], set()).update(found[1])
        foreign, marked, narrowed = [], 0, 0
        for line in dict.fromkeys(new):
            if line in old or not line.split(b';', 1)[0].strip():
                continue
            parsed = statements(line)
            for st in [None] if parsed is None else parsed:
                found = grant(st) if st else None
                if st is not None and TRIM_MARK.search(render(st)):
                    marked += 1
                elif found and found[1] and found[1] < wider.get(found[0], set()):
                    narrowed += 1
                else:
                    foreign.append(line if st is None else render(st))
        if foreign:
            # Show the removed originals that name the same pair, so one run explains itself.
            shown = []
            for line in foreign[:8]:
                shown.append('     ' + line[:200].decode('utf8', 'replace'))
                names = re.findall(rb'[^\s()]+', line)[1:3]
                near = [x for x in before if x not in kept and len(names) == 2 and all(
                    re.search(rb'(?<![\w.-])' + re.escape(n) + rb'(?![\w.-])', x) for n in names)]
                shown += ['       removed original: ' + x[:300].decode('utf8', 'replace') for x in near[:3]]
            raise Stop('the merge added %d statements outside the trimming in /%s/%s:\n%s' % (
                len(foreign), part, rel, '\n'.join(shown)))
        rows['/%s/%s' % (part, rel)] = dict(statements_with_generated_attribute=marked,
                                            grants_with_fewer_permissions=narrowed,
                                            lines_removed=len(old - kept))
    return rows


def new_policy(framework, device, merged, secilc, work):
    """Compile the unedited sources with init's flags and test the result against the
    property contexts that are installed on B."""
    source = gate.Tree.open('system,system_ext,product=' + str(framework), 'vendor,odm=' + str(device))
    installed = gate.Tree.open(str(merged))
    try:
        old = installed.read('odm', gate.CACHE)
        need(sha(old) == INSTALLED_POLICY, 'the merged archive does not hold the policy installed on B')
        trimming = only_trimming(source, installed)
        tool = gate.working_secilc(secilc, work)
        row, data = gate.compile_like_init(source, tool, work)
        need(data is not None, 'secilc with init\'s flags fails on the unedited sources (exit %s):\n%s' % (
            row.get('exit_code'), row.get('log_tail', '').rstrip()))
        files, labels = gate.property_labels(installed)
        before = gate.check_labels(gate.Policy(old), labels)
        after = gate.check_labels(gate.Policy(data), labels)
        need(before, 'the installed policy passes the check. This repair has nothing to fix')
        need(not after, 'the new policy still denies init: ' + ', '.join(r['label'] for r in after))
    finally:
        source.close()
        installed.close()
    return data, dict(secilc=tool, sources=len(row['sources']), bytes=len(data), sha256=sha(data),
                      property_labels=len(labels), context_files=files,
                      denied_before=[r['label'] for r in before], denied_after=0,
                      replaced=dict(bytes=len(old), sha256=sha(old)), trimming=trimming)


# ---- 2. the file inside the ext4 image ----------------------------------------------

def load_ext(kit559=None):
    """ext546.py from this repository, or from the R5.59 kit when the tool runs on its own."""
    source = EXT if (EXT / 'ext546.py').is_file() else Path(kit559 or KIT559)
    need(source.exists(), 'ext546.py not found. Keep %s in place' % str(KIT559).replace(str(HOME), '~'))
    if str(source) not in sys.path:
        sys.path.append(str(source))
    try:
        import ext546
    except ImportError as exc:
        raise Stop('could not load ext546.py from %s: %s' % (source, exc)) from exc
    return ext546


def read_inner(ext, fs, inner):
    """One regular file out of an ext4 image, or None. Uses the reader of delta537.py."""
    with open(fs, 'rb') as f:
        image = ext.d.Image(f)
        for name, node in image.walk(''):
            if name == inner:
                return b''.join(image.chunks(node))
    return None


def replace_file(fs, inner, data, work, kit559=None, expect=None):
    """Swap one file with the editor that produced the installed image, then read the
    whole filesystem back. Every other entry, attribute and timestamp must be unchanged."""
    ext = load_ext(kit559)
    work = Path(work)
    member = 'EDIT' + inner
    try:
        old = read_inner(ext, fs, inner)
        need(old is not None, 'the image holds no ' + inner)
        need(expect is None or sha(old) == expect, '%s in the image is not the expected file' % inner)
        need(old != data, 'the replacement for %s equals what is there' % inner)
        tag = secrets.token_hex(4)
        for name, body in (('old', old), ('new', data)):
            with zipfile.ZipFile(work / ('%s-%s.zip' % (name, tag)), 'x', zipfile.ZIP_STORED) as z:
                z.writestr(zipfile.ZipInfo(member), body)
        size = fs.stat().st_size
        with zipfile.ZipFile(work / ('old-%s.zip' % tag)) as original, \
                zipfile.ZipFile(work / ('new-%s.zip' % tag)) as signed:
            ext._fsck(fs)
            edits = ext._edits(original, signed, {inner: member})
            expected, cow, free, shared = ext._inspect(fs, edits)
            split = sum(map(len, cow.values()))
            delta = sum(e['delta'] for e in edits.values())
            need(max(split, delta) <= free, 'the filesystem has %d free blocks and the new file needs %d more' % (
                free, max(split, delta)))
            ext._write(fs, signed, edits, cow)
            ext._fsck(fs)
            observed, _, left, _ = ext._inspect(fs, {})
    except ValueError as exc:
        raise Stop(str(exc)) from exc
    need(observed == expected and fs.stat().st_size == size, 'the edited filesystem is not the predicted one')
    return dict(file=inner, bytes_before=len(old), bytes_after=len(data), sha256_before=sha(old), sha256_after=sha(data),
                entries_checked=len(expected[1]), free_blocks_before=free, free_blocks_after=left,
                block_change=delta, shared_blocks_feature=shared, shared_blocks_split=split,
                e2fsck_before=0, e2fsck_after=0, other_entries_unchanged=True)


# ---- 3. the hash tree ---------------------------------------------------------------

def recipe(avb, image, name=NAME):
    """Read how the installed image was sealed, so the new one is sealed the same way."""
    footer = avb.AvbFooter(image[-64:])
    blob = image[footer.vbmeta_offset:footer.vbmeta_offset + footer.vbmeta_size]
    head = avb.AvbVBMetaHeader(blob[:256])
    need(head.algorithm_type == 0 and head.authentication_data_block_size == 0 and head.flags == 0,
         'the image footer is signed or flagged. Expected a plain descriptor')
    aux = blob[256:]
    rows = avb.parse_descriptors(aux[head.descriptors_offset:head.descriptors_offset + head.descriptors_size])
    trees = [r for r in rows if isinstance(r, avb.AvbHashtreeDescriptor)]
    props = [r for r in rows if isinstance(r, avb.AvbPropertyDescriptor)]
    need(len(trees) == 1 and len(trees) + len(props) == len(rows), 'unexpected descriptors in the image footer')
    t = trees[0]
    need(t.partition_name == name and t.hash_algorithm == 'sha256' and t.dm_verity_version == 1 and
         t.data_block_size == t.hash_block_size == BLOCK and t.flags == 0 and
         t.image_size == footer.original_image_size and t.tree_offset == t.image_size and
         t.image_size % BLOCK == 0 and t.fec_offset in (0, t.tree_offset + t.tree_size) and
         footer.vbmeta_offset == t.tree_offset + t.tree_size + t.fec_size,
         'unexpected hash tree geometry in the image')
    pairs = []
    for p in props:
        value = p.value.decode('ascii') if isinstance(p.value, bytes) else p.value
        need(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9._-]*', p.key) and value.isprintable(), 'unsupported property')
        pairs.append((p.key, value))
    return dict(data_bytes=t.image_size, tree_bytes=t.tree_size, fec_roots=t.fec_num_roots,
                fec_bytes=t.fec_size, salt=t.salt.hex(), rollback_index=head.rollback_index,
                rollback_index_location=head.rollback_index_location, props=pairs), t


def find_fec(explicit=None):
    found = [explicit] if explicit else [shutil.which('fec')] + [
        str(HOME / hint.rsplit('/', 1)[0] / 'fec') for hint in gate.TOOL_HINTS]
    for candidate in found:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            try:
                out = subprocess.run([candidate, '--print-fec-size', '4096', '--roots', '2'], env=gate.tool_env(candidate),
                                     stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False)
            except OSError:
                continue
            if out.returncode == 0 and out.stdout.strip().isdigit():
                return candidate
    raise Stop('no working Android host tool "fec" found. Pass --fec with its path')


def seal(avb, fs, size, rec, out, fec, tool=None, name=NAME):
    """Add tree, parity and footer to a copy of a filesystem, as verity545.py did.
    avbtool verifies a footer against <partition name>.img, so the copy has that name.
    With size None the filesystem has grown: the image takes the smallest size that
    holds it, and tree and parity may be larger than the original's."""
    out.mkdir(mode=0o700)
    out = out / (name + '.img')
    shutil.copyfile(fs, out)
    os.chmod(out, 0o600)
    env = dict(os.environ)
    if fec:
        # avbtool calls "fec" by name. Give it a wrapper, so that the Android library
        # folders reach fec alone and not the Python that runs avbtool.
        folder = out.parent / 'bin'
        folder.mkdir(mode=0o700)
        libs = gate.tool_env(fec).get('LD_LIBRARY_PATH', '')
        (folder / 'fec').write_text('#!/bin/sh\n%sexec %s "$@"\n' % (
            'LD_LIBRARY_PATH=%s\nexport LD_LIBRARY_PATH\n' % shlex.quote(libs) if libs else '', shlex.quote(str(fec))))
        (folder / 'fec').chmod(0o700)
        env['PATH'] = str(folder) + os.pathsep + env.get('PATH', '/usr/bin:/bin')

    def run(*args):
        p = subprocess.run([sys.executable, '-I', str(tool or AVBTOOL), *args], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=600, check=False)
        need(p.returncode == 0, 'avbtool %s failed: %s' % (args[0], p.stderr.decode('utf8', 'replace')[-600:]))
        return p.stdout
    args = ['add_hashtree_footer', '--partition_name', name, '--block_size', str(BLOCK), '--hash_algorithm', 'sha256',
            '--salt', rec['salt'], '--rollback_index', str(rec['rollback_index']),
            '--rollback_index_location', str(rec['rollback_index_location'])]
    args += ['--fec_num_roots', str(rec['fec_roots'])] if rec['fec_roots'] else ['--do_not_generate_fec']
    for key, value in rec['props']:
        args += ['--prop', key + ':' + value]
    length = rec['data_bytes']
    need(out.stat().st_size == length, 'the filesystem does not have the length to seal')
    grown = size is None
    if grown:
        exact = True
    else:
        maximum = run(*args, '--partition_size', str(size), '--calc_max_image_size').strip()
        need(maximum.isdigit() and 0 < int(maximum) < size, 'unexpected size estimate from avbtool')
        exact = length > int(maximum)
    run(*args, '--partition_size', str(0 if exact else size), '--image', str(out))
    first = out.stat().st_size
    if grown:
        size = first
    need(length < first <= size and first % BLOCK == 0, 'the sealed image does not fit the partition')
    if first != size:
        need(exact, 'unexpected missing padding')
        run('resize_image', '--image', str(out), '--partition_size', str(size))
    listing = run('verify_image', '--image', str(out))
    want = ('%s: Successfully verified sha256 hashtree of ' % name).encode()
    need(any(line.startswith(want) and line.endswith(('for image of %d bytes' % length).encode())
             for line in listing.splitlines()), 'avbtool did not confirm the new hash tree')
    data = out.read_bytes()
    need(len(data) == size, 'sealed image length')
    again, tree = recipe(avb, data, name)
    loose = ('tree_bytes', 'fec_bytes') if grown else ()
    need(all(again[k] == rec[k] for k in again if k not in loose) and again.keys() == rec.keys(),
         'the sealed image does not use the original parameters')
    return data, tree


# ---- 4. the signed table ------------------------------------------------------------

def resign(make, top, tree, key, name=NAME):
    """Put the new root digest into vbmeta_b and sign with the existing local signer.
    Every other descriptor, the header fields and the public key stay as they are."""
    avb = make.avb
    public, parent = make.meta(top)
    need(public == avb.RSAPublicKey(str(key)).encode(), 'the unlocked key is not the one that signed vbmeta_b')
    spots = [i for i, d in enumerate(parent) if isinstance(d, avb.AvbHashtreeDescriptor) and d.partition_name == name]
    need(len(spots) == 1, 'the signed table does not hold exactly one %s descriptor' % name)
    old = parent[spots[0]]
    untouched = bytes(make.encode(parent, key)).ljust(TOP_BYTES, b'\0') == top
    need(old.root_digest != tree.root_digest, 'the root digest did not change')
    probe = avb.AvbHashtreeDescriptor(bytearray(tree.encode()))
    probe.root_digest = old.root_digest
    need(probe.encode() == old.encode(), 'the new odm descriptor differs in more than its root digest')
    before = [d.encode() for d in parent]
    parent[spots[0]] = tree
    new = bytes(make.encode(parent, key)).ljust(TOP_BYTES, b'\0')
    need(len(new) == TOP_BYTES, 'the new vbmeta_b is too large')
    check_top(make, top, new, tree, before)
    return new, untouched


def check_top(make, top, new, tree, before=None):
    public, old = make.meta(top)
    again, rows = make.meta(new)
    need(again == public and len(rows) == len(old), 'signer or descriptor count changed')
    changed = [i for i, (a, b) in enumerate(zip(old, rows)) if a.encode() != b.encode()]
    need(len(changed) == 1 and rows[changed[0]].encode() == tree.encode(), 'more than the odm descriptor changed')
    need(top[:4] == new[:4] and len(new) == len(top), 'vbmeta_b layout changed')
    if before is not None:
        need(before == [d.encode() for d in old], 'the original descriptors were altered')


def unlock_and_sign(kit, root, top, tree, name=NAME):
    """R5.76's own unlock sequence, with its image step replaced by resign()."""
    make = kit.make
    result = {}

    def step(_first, original_top, _program, key):
        result['pair'] = resign(make, original_top, tree, key, name)
        return result['pair']
    saved = make.make, make.program
    make.make, make.program = step, (lambda token: None)
    try:
        make.build(root, (b'', top), '0' * 16)
    finally:
        make.make, make.program = saved
    return result['pair']


# ---- 5. inputs and outputs ----------------------------------------------------------

def load_kits(kit576, kit571):
    """Import the owner's two kit archives exactly as R5.76 did. keys546.py exists only there."""
    for path in (kit576, kit571):
        need(path.is_file(), 'missing ' + str(path))
    sys.path.insert(0, str(kit576))
    try:
        import records
        records.load_kit(kit571)
        import make576
    except ImportError as exc:
        raise Stop('could not load the kits: %s' % exc) from exc
    except ValueError as exc:
        raise Stop('the R5.71 return archive is not the original: %s' % exc) from exc
    part, lp = records.part, records.lp
    with zipfile.ZipFile(kit571) as z:
        source = z.read('avbtool.py')
    return types.SimpleNamespace(avbtool_source=source, make=make576, avb=make576.avb, rows=records.rows, packet=records.PACKET,
                                 prefix_bytes=part.PREFIX_SIZE, layout=lp.NEW, super_bytes=part.SUPER_BYTES,
                                 top_pin=make576.ROOT)


def in_table(make, top, tree, name=NAME):
    """Before anything is built: the signed table is valid and holds this image's descriptor."""
    avb = make.avb
    try:
        _, rows = make.meta(top)
    except Exception as exc:
        raise Stop('the signed table for %s is not of the expected kind: %s' % (name, exc)) from exc
    held = [d for d in rows if isinstance(d, avb.AvbHashtreeDescriptor) and d.partition_name == name]
    need(len(held) == 1 and held[0].encode() == tree.encode(),
         'the signed table does not hold the descriptor of the installed %s image' % name)
    return len(rows)


def originals(kit, root, name=NAME, top_name='vbmeta'):
    """Both installed images from the R5.69 packet on the PC, checked against the kit's pins."""
    offset, position, length, pin = kit.rows[name]
    top_offset, _, top_length, top_pin = kit.rows[top_name]
    need(top_length == TOP_BYTES, 'unexpected size of ' + top_name)
    path = Path(root) / kit.packet
    need(path.is_file(), 'missing ' + str(path))
    with open(path, 'rb') as f:
        image = os.pread(f.fileno(), length, offset)
        top = os.pread(f.fileno(), TOP_BYTES, top_offset)
    need(len(image) == length and sha(image) == pin, 'the packet does not hold the installed %s_b' % name)
    need(len(top) == TOP_BYTES and sha(top) == top_pin, 'the packet does not hold the installed %s_b' % top_name)
    need(position % BLOCK == 0 and length % BLOCK == 0 and position + length <= kit.super_bytes, name + '_b range')
    return image, top, position


PHONE = r'''#!/system/bin/sh
# Generated by tools/b_policy_fix.py. Run on the phone as root while Sony runs on slot A.
#   sh phone-fix.sh check    read only. Says what @IMAGE@ and @TOPNAME@ hold now
#   sh phone-fix.sh write    writes the two fixed images, then reads them back
#   sh phone-fix.sh undo     writes the two original images back
# It changes @ODM_BYTES@ bytes inside super (@IMAGE@) and the 65536 bytes of @TOPNAME@. Nothing else.
# It never selects a slot and never restarts the phone.
@GUARD@
SUPER_SECTORS=@SUPER_SECTORS@
PREFIX_BYTES=@PREFIX_BYTES@
LAYOUT=@LAYOUT@
ODM_START=@ODM_START@
ODM_BLOCKS=@ODM_BLOCKS@
TOP_BLOCKS=@TOP_BLOCKS@
ODM_OLD=@ODM_OLD@
ODM_NEW=@ODM_NEW@
TOP_OLD=@TOP_OLD@
TOP_NEW=@TOP_NEW@
HERE=${0%/*}
[ "$HERE" != "$0" ] || HERE=.
stop() { echo "STOP | $1"; exit 1; }
first() { read a b; echo "$a"; }
range() { dd if="$1" bs=4096 skip="$2" count="$3" 2>/dev/null | sha256sum | first; }
whole() { sha256sum < "$1" | first; }
layout() { [ "$(head -c "$PREFIX_BYTES" "$SUPER" | sha256sum | first)" = "$LAYOUT" ]; }
name() { case "$1" in "$2") echo original ;; "$3") echo fixed ;; *) echo unknown ;; esac; }
look() {
 o=$(range "$SUPER" "$ODM_START" "$ODM_BLOCKS") || stop "cannot read @IMAGE@"
 t=$(range "$TOP" 0 "$TOP_BLOCKS") || stop "cannot read @TOPNAME@"
 so=$(name "$o" "$ODM_OLD" "$ODM_NEW")
 st=$(name "$t" "$TOP_OLD" "$TOP_NEW")
 echo "@IMAGE@ | $so | $o"
 echo "@TOPNAME@ | $st | $t"
 if [ "$so" = "$st" ] && [ "$so" != unknown ]; then echo "PAIR | $so"
 else echo "PAIR | MIXED or unknown. Keep B inactive."; fi
}
put() {
 f="$HERE/$1"
 [ -f "$f" ] || stop "missing $1 beside this script"
 [ "$(($(wc -c < "$f")))" = "$(($4 * 4096))" ] && [ "$(whole "$f")" = "$5" ] || stop "$1 is not the expected image. Nothing written from it."
 dd if="$f" of="$2" bs=4096 seek="$3" count="$4" conv=notrunc,fsync 2>/dev/null || stop "writing $1 failed. Run check. Keep B inactive."
 sync
 echo 3 > "$DROP"
 [ "$(range "$2" "$3" "$4")" = "$5" ] || stop "read back after $1 differs. Run check. Keep B inactive."
 echo "written  | $1 | read back matches"
}
known() {
 look
 [ "$so" != unknown ] && [ "$st" != unknown ] || stop "unexpected content on the phone. Nothing written."
}
layout || stop "the partition table inside super is not the one R5.71 installed. Nothing written."
case "$1" in
 check) look ;;
 write) known
  put fixed-@IMAGE@.img "$SUPER" "$ODM_START" "$ODM_BLOCKS" "$ODM_NEW"
  put fixed-@TOPNAME@.img "$TOP" 0 "$TOP_BLOCKS" "$TOP_NEW"
  layout || stop "the partition table changed. Run check. Keep B inactive."
  look ;;
 undo) known
  put original-@TOPNAME@.img "$TOP" 0 "$TOP_BLOCKS" "$TOP_OLD"
  put original-@IMAGE@.img "$SUPER" "$ODM_START" "$ODM_BLOCKS" "$ODM_OLD"
  layout || stop "the partition table changed. Run check. Keep B inactive."
  look ;;
 *) echo "use: sh phone-fix.sh check | write | undo"; exit 2 ;;
esac
'''

GUARD = r'''PATH=/system/bin
export PATH
DROP=/proc/sys/vm/drop_caches
node() {
 dev=$(readlink -f "/dev/block/by-name/$1") && [ -b "$dev" ] || return 1
 case "$dev" in /dev/block/sd[a-z][0-9]*) ;; *) return 1 ;; esac
 base=${dev##*/}
 [ "$(cat "/sys/class/block/$base/size")" = "$2" ] || return 1
 grep -Fxq "PARTNAME=$1" "/sys/class/block/$base/uevent" || return 1
 echo "$dev"
}
[ "$(id -u)" = 0 ] || { echo "STOP | run this through su"; exit 1; }
[ "$(getprop ro.boot.slot_suffix)" = _a ] || { echo "STOP | Sony on slot A must be running"; exit 1; }
SUPER=$(node super @SUPER_SECTORS@) || { echo "STOP | super not found with the expected size"; exit 1; }
TOP=$(node @TOPNAME@ @TOP_SECTORS@) || { echo "STOP | @TOPNAME@ not found with the expected size"; exit 1; }'''


def phone_script(plan, guard=None, image='odm_b', top='vbmeta_b'):
    values = dict(SUPER_SECTORS=plan['super_bytes'] // 512, TOP_SECTORS=TOP_BYTES // 512,
                  PREFIX_BYTES=plan['layout_prefix_bytes'], LAYOUT=plan['layout_sha256'],
                  ODM_START=plan[image]['super_offset'] // BLOCK, ODM_BLOCKS=plan[image]['bytes'] // BLOCK,
                  ODM_BYTES=plan[image]['bytes'],
                  TOP_BLOCKS=TOP_BYTES // BLOCK, ODM_OLD=plan[image]['original_sha256'],
                  ODM_NEW=plan[image]['fixed_sha256'], TOP_OLD=plan[top]['original_sha256'],
                  TOP_NEW=plan[top]['fixed_sha256'])
    text = PHONE.replace('@GUARD@', GUARD if guard is None else guard)
    for key, value in values.items():
        need(re.fullmatch(r'[0-9a-f]+', str(value)), 'unsafe value for the phone script')
        text = text.replace('@%s@' % key, str(value))
    for key, value in (('IMAGE', image), ('TOPNAME', top)):
        need(re.fullmatch(r'[a-z][a-z_]*_b', value), 'unsafe name for the phone script')
        text = text.replace('@%s@' % key, value)
    need('@' not in text, 'unfilled value in the phone script')
    return text


def save(folder, name, data):
    fd = os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(data if isinstance(data, bytes) else data.encode())
        f.flush()
        os.fsync(f.fileno())


def build(kit, root, framework, device, merged, secilc=None, fec=None, dry_run=False, sign=unlock_and_sign,
          kit559=None):
    say('1/5  Reading the two installed images from the R5.69 packet')
    image, top, position = originals(kit, root)
    rec, old_tree = recipe(kit.avb, image)
    in_table(kit.make, top, old_tree)
    say('     odm_b %d bytes | filesystem %d | tree %d | parity %d with %d roots' % (
        len(image), rec['data_bytes'], rec['tree_bytes'], rec['fec_bytes'], rec['fec_roots']))
    fec = find_fec(fec) if rec['fec_roots'] else None
    report = dict(schema='pdx256-policy-fix-1', phone_access=False, install_approved=False)
    with tempfile.TemporaryDirectory(prefix='policyfix-') as temp:
        work = Path(temp)
        tool = None
        if getattr(kit, 'avbtool_source', None):
            # The same avbtool the kits import, as a file, so no checkout is needed.
            tool = work / 'avbtool.py'
            tool.write_bytes(kit.avbtool_source)
        need(tool or AVBTOOL.is_file(), 'avbtool.py not found')
        say('2/5  Compiling the unedited policy sources the way init does')
        policy, report['policy'] = new_policy(framework, device, merged, secilc, work)
        say('     %d bytes | %s | init may set up all %d property areas (the installed one fails on %s)' % (
            len(policy), sha(policy)[:16], report['policy']['property_labels'],
            ' and '.join(report['policy']['denied_before'])))
        say('3/5  Checking that the sealing recipe reproduces the installed odm_b')
        fs = work / 'odm.ext4'
        fs.write_bytes(image[:rec['data_bytes']])
        again, tree = seal(kit.avb, fs, len(image), rec, work / 'again', fec, tool)
        covered = rec['data_bytes'] + rec['tree_bytes'] + rec['fec_bytes']
        need(tree.encode() == old_tree.encode() and again[:covered] == image[:covered],
             'the recipe does not reproduce the installed tree and parity')
        report['recipe'] = dict(rec, props=len(rec['props']), reproduces_tree_and_parity=True,
                                reproduces_whole_image=again == image)
        say('     tree and parity identical | whole image identical: %s' % ('yes' if again == image else 'no'))
        say('4/5  Replacing %s in a copy of the filesystem' % INNER)
        report['filesystem'] = replace_file(fs, INNER, policy, work, kit559, expect=report['policy']['replaced']['sha256'])
        say('     %(entries_checked)d entries read back | free blocks %(free_blocks_before)d -> %(free_blocks_after)d'
            ' | all other entries unchanged' % report['filesystem'])
        fixed, tree = seal(kit.avb, fs, len(image), rec, work / 'fixed', fec, tool)
        need(fixed != image and tree.root_digest != old_tree.root_digest, 'the image did not change')
        plan = dict(super_bytes=kit.super_bytes, layout_prefix_bytes=kit.prefix_bytes, layout_sha256=kit.layout,
                    odm_b=dict(super_offset=position, bytes=len(image), original_sha256=sha(image),
                               fixed_sha256=sha(fixed), root_digest=tree.root_digest.hex()),
                    vbmeta_b=dict(bytes=TOP_BYTES, original_sha256=sha(top)))
        report['plan'] = plan
        if dry_run:
            say('5/5  Dry run. Not signing, nothing saved.')
            say('DRY RUN PASSED | fixed odm_b would be %s' % sha(fixed))
            report['status'] = 'dry_run_passed'
            return report, None
        say('5/5  Signing vbmeta_b with the existing local signer. Never share your passphrase.')
        new_top, untouched = sign(kit, root, top, tree)
        check_top(kit.make, top, new_top, tree)
        plan['vbmeta_b']['fixed_sha256'] = sha(new_top)
        report['signature'] = dict(resigning_the_original_reproduces_it=untouched, only_odm_descriptor_changed=True)
    folder = Path(root) / (OUT_PREFIX + secrets.token_hex(4))
    folder.mkdir(mode=0o700)
    for name, data in (('original-odm_b.img', image), ('original-vbmeta_b.img', top), ('fixed-odm_b.img', fixed),
                       ('fixed-vbmeta_b.img', new_top), ('new-precompiled_sepolicy', policy),
                       ('phone-fix.sh', phone_script(plan))):
        save(folder, name, data)
    report['status'] = 'built'
    save(folder, 'review.json', json.dumps(report, indent=1, sort_keys=True) + '\n')
    say('BUILT | %s' % str(folder).replace(str(HOME), '~'))
    say('      fixed odm_b    %s' % plan['odm_b']['fixed_sha256'])
    say('      fixed vbmeta_b %s' % plan['vbmeta_b']['fixed_sha256'])
    say('      Re-signing the untouched vbmeta_b reproduces it byte for byte: %s' % ('yes' if untouched else 'no'))
    say('      No phone command was sent. B stays inactive.')
    return report, folder


def current_gate():
    need(all(hasattr(gate, n) for n in GATE_NEEDS),
         'the policy_gate.py beside this tool is an older copy. Download the current one into the same folder')


def add_allowlist(old, package=None, permission=None):
    """Append one privapp-permissions block to an existing permission file."""
    import xml.etree.ElementTree as ET
    package, permission = package or ALLOW['package'], permission or ALLOW['permission']

    def listed(root):
        return [b for b in root.iter('privapp-permissions') if b.get('package') == package and
                any(p.get('name') == permission for p in b.findall('permission'))]
    try:
        before = ET.fromstring(old)
    except ET.ParseError as exc:
        raise Stop('the permission file is not well-formed XML: %s' % exc) from exc
    need(before.tag in ('permissions', 'config'), 'unexpected root element <%s>' % before.tag)
    need(not listed(before), 'the file already lists this permission. The crash has another cause')
    close = old.rfind(b'</' + before.tag.encode() + b'>')
    need(close > 0, 'no closing root element')
    block = ('    <privapp-permissions package="%s">\n        <permission name="%s"/>\n'
             '    </privapp-permissions>\n' % (package, permission)).encode()
    new = old[:close] + block + old[close:]
    after = ET.fromstring(new)
    need(len(listed(after)) == 1 and len(list(after.iter())) == len(list(before.iter())) + 2 and
         new.startswith(old[:close]) and new.endswith(old[close:]), 'the edited permission file is not as intended')
    return new


def build_allowlist(kit, root, fec=None, dry_run=False, sign=unlock_and_sign, kit559=None):
    """The second repair: one more list entry in system_ext_b and a re-signed vbmeta_system_b."""
    name, top_name = ALLOW['part'], ALLOW['top']
    image_label, top_label = name + '_b', top_name + '_b'
    say('1/5  Reading %s and %s from the R5.69 packet' % (image_label, top_label))
    image, top, position = originals(kit, root, name, top_name)
    rec, old_tree = recipe(kit.avb, image, name)
    rows = in_table(kit.make, top, old_tree, name)
    say('     %s %d bytes | filesystem %d | tree %d | parity %d with %d roots | table holds %d descriptors' % (
        image_label, len(image), rec['data_bytes'], rec['tree_bytes'], rec['fec_bytes'], rec['fec_roots'], rows))
    fec = find_fec(fec) if rec['fec_roots'] else None
    report = dict(schema='pdx256-allowlist-fix-1', phone_access=False, install_approved=False)
    with tempfile.TemporaryDirectory(prefix='allowlistfix-', dir=str(root)) as temp:
        work = Path(temp)
        tool = None
        if getattr(kit, 'avbtool_source', None):
            tool = work / 'avbtool.py'
            tool.write_bytes(kit.avbtool_source)
        need(tool or AVBTOOL.is_file(), 'avbtool.py not found')
        fs = work / (name + '.ext4')
        fs.write_bytes(image[:rec['data_bytes']])
        say('2/5  Finding a permission file to extend')
        ext = load_ext(kit559)
        try:
            found = [(inner, read_inner(ext, fs, inner)) for inner in ALLOW['files']]
        except ValueError as exc:
            raise Stop(str(exc)) from exc
        found = [(inner, data) for inner, data in found if data is not None]
        need(found, 'none of these files is in the image: ' + ', '.join(ALLOW['files']))
        inner, old = found[0]
        new = add_allowlist(old)
        say('     %s | %d -> %d bytes | adds %s for %s' % (inner, len(old), len(new), ALLOW['permission'], ALLOW['package']))
        say('3/5  Checking that the sealing recipe reproduces the installed %s' % image_label)
        again, tree = seal(kit.avb, fs, len(image), rec, work / 'again', fec, tool, name)
        covered = rec['data_bytes'] + rec['tree_bytes'] + rec['fec_bytes']
        need(tree.encode() == old_tree.encode() and again[:covered] == image[:covered],
             'the recipe does not reproduce the installed tree and parity')
        report['recipe'] = dict(rec, props=len(rec['props']), reproduces_tree_and_parity=True,
                                reproduces_whole_image=again == image)
        say('     tree and parity identical | whole image identical: %s' % ('yes' if again == image else 'no'))
        del again
        shutil.rmtree(work / 'again')
        say('4/5  Replacing %s in a copy of the filesystem' % inner)
        report['filesystem'] = replace_file(fs, inner, new, work, kit559, expect=sha(old))
        say('     %(entries_checked)d entries read back | free blocks %(free_blocks_before)d -> %(free_blocks_after)d'
            ' | all other entries unchanged' % report['filesystem'])
        fixed, tree = seal(kit.avb, fs, len(image), rec, work / 'fixed', fec, tool, name)
        need(fixed != image and tree.root_digest != old_tree.root_digest, 'the image did not change')
        plan = {'super_bytes': kit.super_bytes, 'layout_prefix_bytes': kit.prefix_bytes, 'layout_sha256': kit.layout,
                image_label: dict(super_offset=position, bytes=len(image), original_sha256=sha(image),
                                  fixed_sha256=sha(fixed), root_digest=tree.root_digest.hex()),
                top_label: dict(bytes=TOP_BYTES, original_sha256=sha(top))}
        report['plan'] = plan
        report['edit'] = dict(file=inner, package=ALLOW['package'], permission=ALLOW['permission'])
        if dry_run:
            say('5/5  Dry run. Not signing, nothing saved.')
            say('DRY RUN PASSED | fixed %s would be %s' % (image_label, sha(fixed)))
            report['status'] = 'dry_run_passed'
            return report, None
        say('5/5  Signing %s with the existing local signer. Never share your passphrase.' % top_label)
        new_top, untouched = sign(kit, root, top, tree, name)
        check_top(kit.make, top, new_top, tree)
        plan[top_label]['fixed_sha256'] = sha(new_top)
        report['signature'] = dict(resigning_the_original_reproduces_it=untouched, only_one_descriptor_changed=True)
    folder = Path(root) / ('pdx256-allowlistfix-' + secrets.token_hex(4))
    folder.mkdir(mode=0o700)
    for label, data in (('original-%s.img' % image_label, image), ('original-%s.img' % top_label, top),
                        ('fixed-%s.img' % image_label, fixed), ('fixed-%s.img' % top_label, new_top),
                        ('new-' + inner.rsplit('/', 1)[1], new),
                        ('phone-fix.sh', phone_script(plan, None, image_label, top_label))):
        save(folder, label, data)
    report['status'] = 'built'
    save(folder, 'review.json', json.dumps(report, indent=1, sort_keys=True) + '\n')
    say('BUILT | %s' % str(folder).replace(str(HOME), '~'))
    say('      fixed %s %s' % (image_label, plan[image_label]['fixed_sha256']))
    say('      fixed %s %s' % (top_label, plan[top_label]['fixed_sha256']))
    say('      Re-signing the untouched %s reproduces it byte for byte: %s' % (top_label, 'yes' if untouched else 'no'))
    say('      No phone command was sent.')
    return report, folder


def newest(root, pattern):
    hits = sorted(Path(root).glob(pattern), key=lambda p: p.stat().st_mtime)
    need(hits, 'nothing matches ~/xperia-265/' + pattern)
    return hits[-1]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('command', choices=('build', 'allowlist'),
                    help='build: the policy repair in odm_b. allowlist: the permission entry in system_ext_b')
    ap.add_argument('--dry-run', action='store_true', help='stop before signing. Needs no passphrase and saves nothing')
    ap.add_argument('--root', default=str(ROOT))
    ap.add_argument('--framework')
    ap.add_argument('--device')
    ap.add_argument('--merged')
    ap.add_argument('--kit576', default=str(KIT576))
    ap.add_argument('--kit571', default=str(KIT571))
    ap.add_argument('--kit559', default=str(KIT559))
    ap.add_argument('--secilc')
    ap.add_argument('--fec')
    args = ap.parse_args(argv)
    try:
        need(sys.flags.isolated and os.geteuid() != 0, 'run as your usual user with python3 -I. No sudo')
        current_gate()
        os.umask(0o077)
        root = Path(args.root)
        if args.command == 'build':
            framework = Path(args.framework) if args.framework else root / FRAMEWORK
            device = Path(args.device) if args.device else newest(root, DEVICE)
            merged = Path(args.merged) if args.merged else newest(root, MERGED)
            for path in (framework, device, merged):
                need(path.is_file(), 'missing ' + str(path))
        kit = load_kits(Path(args.kit576).resolve(), Path(args.kit571).resolve())
        if not args.dry_run:
            need(sys.stdin.isatty() and sys.stdout.isatty(), 'signing needs an interactive terminal')
            for key in ('AVB_INVOCATION_LOGFILE', 'OPENSSL_MODULES', 'OPENSSL_ENGINES', 'OPENSSL_CONF',
                        'TMPDIR', 'TMP', 'TEMP'):
                os.environ.pop(key, None)
            os.environ.update(OPENSSL_CONF='/dev/null', LC_ALL='C', PATH='/usr/bin:/bin')
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if args.command == 'allowlist':
            build_allowlist(kit, root, args.fec, args.dry_run, kit559=args.kit559)
        else:
            build(kit, root, framework, device, merged, args.secilc, args.fec, args.dry_run, kit559=args.kit559)
        return 0
    except (Stop, gate.Stop) as exc:
        say('STOP | %s' % exc)
        say('     Nothing was saved and no phone command was sent.')
        return 2


if __name__ == '__main__':
    sys.exit(main())
