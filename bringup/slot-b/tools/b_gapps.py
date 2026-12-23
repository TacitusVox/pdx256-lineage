#!/usr/bin/env python3
"""Put a Google apps package into the images that slot B runs, on the PC.

The images of this build are sealed and exactly full, so a recovery cannot install
MindTheGapps into them. This tool does on the PC what the package's own installer
would do on the phone: it copies the package's files into product and system_ext
with the owners, modes and labels a build would give them. The two filesystems grow
to hold them. It then seals both images again and signs a vbmeta_system_b that
describes them. Nothing else in the set changes.

Before it writes anything it runs, on the PC, the check that stopped the first start
of this build: every privileged permission a Google app asks for must be on a list
in its own partition. What the package's lists leave out goes into one extra list.

    python3 -I b_gapps.py --dry-run     everything except signing. Saves nothing
    python3 -I b_gapps.py               asks for the signing passphrase once

Output: ~/xperia-265/pdx256-gapps-b-<id>/ with all images of slot B, SHA256SUMS,
flash-b.sh (check | flash, for fastbootd), README.txt and manifest.json.

It sends no phone command. b_fastboot_pkg.py, b_policy_fix.py and policy_gate.py must
lie beside this file. It needs e2fsck, resize2fs and debugfs (e2fsprogs).
"""
import argparse
import hashlib
import io
import json
import os
import re
import resource
import secrets
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import b_fastboot_pkg as pkg
    import b_policy_fix as fix
except ImportError as exc:
    sys.exit('STOP | b_fastboot_pkg.py, b_policy_fix.py and policy_gate.py must lie beside this file: %s' % exc)

Stop, need, sha, say = fix.Stop, fix.need, fix.sha, fix.say
BLOCK = fix.BLOCK
OUT_PREFIX = 'pdx256-gapps-b-'
ZIP_GLOB = 'MindTheGapps-*arm64*.zip'
# Where the package's installer copies its folders on a phone with separate partitions.
PLACES = (('system/product/', 'product'), ('system/system_ext/', 'system_ext'))
MOUNT = dict(product='/product', system_ext='/system_ext')
# Not copied: the installer itself, and its hooks for surviving an update through recovery.
LEFT_OUT = ('META-INF/', 'system/addon.d/')
LEFT_OUT_FILES = ('toybox', 'build.prop')
# The installer deletes the tablet build of the search app on every other device.
DROPPED = ('system/product/priv-app/VelvetTitan/',)
# The installer deletes this when it installs Google's setup wizard.
REPLACES = (('system_ext', '/priv-app/SetupWizard/', '/priv-app/Provision'),)
EXTRA_LIST = '/etc/permissions/pdx256-gapps-privapp.xml'
LIST_DIRS = ('/etc/permissions/', '/etc/sysconfig/')
COMPONENT = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._+@-]*')
HOST_PATH = re.compile(r'/[A-Za-z0-9._+@/-]+')
SPARE_BLOCKS = 256
TOOL_DIRS = '/usr/bin:/usr/sbin:/bin:/sbin'
SELINUX = (6, b'selinux')
ATTR_NAME, ATTR_LEVEL, ATTR_SHARED = 0x01010003, 0x01010009, 0x0101000b


# ---- 1. the package -----------------------------------------------------------------

def zip_plan(z):
    """What the package's installer would copy, as {partition: {path: ZipInfo}}."""
    try:
        props = dict(line.split('=', 1) for line in z.read('build.prop').decode('utf8').splitlines() if '=' in line)
    except (KeyError, UnicodeDecodeError) as exc:
        raise Stop('the package has no readable build.prop: %s' % exc) from exc
    plan = {part: {} for _, part in PLACES}
    total = 0
    for info in z.infolist():
        name = info.filename
        if info.is_dir():
            continue
        need(not name.startswith('/') and '\\' not in name and '..' not in name.split('/'),
             'unsafe file name in the package')
        if name in LEFT_OUT_FILES or name.startswith(LEFT_OUT) or name.startswith(DROPPED):
            continue
        for prefix, part in PLACES:
            if name.startswith(prefix):
                inner = '/' + name[len(prefix):]
                need(all(COMPONENT.fullmatch(c) for c in inner[1:].split('/')),
                     'a file name in the package has characters this tool does not handle: ' + name)
                need(stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG), 'not a regular file: ' + name)
                need(inner not in plan[part], 'the package holds %s twice' % name)
                plan[part][inner] = info
                total += info.file_size
                break
        else:
            raise Stop('the package holds a file this tool has no place for: ' + name)
    need(any(plan.values()) and total <= 6 << 30, 'the package is empty or implausibly large')
    return props, plan


def extract(z, plan, work):
    """Unpack the planned files. Returns {partition: {path: entry}}."""
    out = {}
    for part, rows in plan.items():
        folder = work / ('add-' + part)
        folder.mkdir(mode=0o700)
        out[part] = {}
        for n, (inner, info) in enumerate(sorted(rows.items())):
            host = folder / ('%04d' % n)
            h, size = hashlib.sha256(), 0
            with z.open(info) as src, open(host, 'xb') as dst:
                for chunk in iter(lambda: src.read(1 << 20), b''):
                    h.update(chunk)
                    dst.write(chunk)
                    size += len(chunk)
            need(size == info.file_size, 'the package is damaged at ' + info.filename)
            # The installer makes shell scripts executable and everything else plain.
            out[part][inner] = dict(host=host, bytes=size, sha256=h.hexdigest(),
                                    mode=0o755 if inner.endswith('.sh') else 0o644, origin=info.filename)
    return out


# ---- 2. compiled manifests ----------------------------------------------------------

def _pool(chunk):
    _, head, _, count, _, flags, start, _ = struct.unpack_from('<HHIIIIII', chunk)
    out = []
    for offset in struct.unpack_from('<%dI' % count, chunk, head):
        p = start + offset
        if flags & 0x100:
            p += 2 if chunk[p] & 0x80 else 1
            n = chunk[p]
            p += 1
            if n & 0x80:
                n = (n & 0x7f) << 8 | chunk[p]
                p += 1
            out.append(chunk[p:p + n].decode('utf8', 'replace'))
        else:
            n, = struct.unpack_from('<H', chunk, p)
            p += 2
            if n & 0x8000:
                n = (n & 0x7fff) << 16 | struct.unpack_from('<H', chunk, p)[0]
                p += 2
            out.append(chunk[p:p + 2 * n].decode('utf-16-le', 'replace'))
    return out


def axml(data):
    """The elements of a compiled AndroidManifest.xml as (tag, {attribute: value}).
    An attribute is keyed by its resource id where it has one, else by its name."""
    try:
        kind, _, size = struct.unpack_from('<HHI', data)
        need(kind == 3 and size <= len(data), 'not a compiled manifest')
        pos, strings, ids, out = 8, [], (), []
        while pos + 8 <= size:
            kind, head, length = struct.unpack_from('<HHI', data, pos)
            need(length >= 8 and head >= 8 and pos + length <= size, 'manifest chunk out of range')
            if kind == 0x0001:
                strings = _pool(data[pos:pos + length])
            elif kind == 0x0180:
                ids = struct.unpack_from('<%dI' % ((length - head) // 4), data, pos + head)
            elif kind == 0x0102:
                _, name, start, each, count = struct.unpack_from('<IIHHH', data, pos + head)
                attrs = {}
                for i in range(count):
                    _, key, raw, _, _, vtype, value = struct.unpack_from('<IIIHBBI', data, pos + head + start + i * each)
                    key = ids[key] if key < len(ids) and ids[key] else strings[key]
                    if vtype == 3:
                        value = strings[value]
                    elif raw != 0xffffffff and vtype == 0:
                        value = strings[raw]
                    attrs[key] = value
                out.append((strings[name], attrs))
            pos += length
        return out
    except (struct.error, IndexError) as exc:
        raise Stop('a compiled manifest could not be read: %s' % exc) from exc


def apk_summary(source):
    """Package name, shared user, requested and declared permissions of one APK."""
    try:
        with zipfile.ZipFile(source) as z:
            rows = axml(z.read('AndroidManifest.xml'))
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise Stop('not a readable APK: %s' % exc) from exc
    package = shared = None
    uses, declares = [], {}
    for tag, attrs in rows:
        if tag == 'manifest':
            package, shared = attrs.get('package'), attrs.get(ATTR_SHARED)
        elif tag in ('uses-permission', 'uses-permission-sdk-23') and isinstance(attrs.get(ATTR_NAME), str):
            uses.append(attrs[ATTR_NAME])
        elif tag == 'permission' and isinstance(attrs.get(ATTR_NAME), str):
            level = attrs.get(ATTR_LEVEL, 0)
            declares[attrs[ATTR_NAME]] = level if isinstance(level, int) else 0
    need(isinstance(package, str) and package, 'an APK names no package')
    return dict(package=package, shared=shared, uses=uses, declares=declares)


def privileged(levels):
    """Permission names whose protection level carries the privileged flag.
    Level 3 is the old spelling signatureOrSystem, which Android reads the same way."""
    return {name for name, level in levels.items() if level & 0x10 or level & 0xf == 3}


def listed(texts):
    """(package, permission) pairs that permission files allow or deny explicitly."""
    out, broken = set(), 0
    for text in texts:
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            broken += 1
            continue
        for block in root.iter('privapp-permissions'):
            for row in block:
                if row.tag in ('permission', 'deny-permission'):
                    out.add((block.get('package'), row.get('name')))
    return out, broken


def missing_from_lists(entries, lists, platform):
    """Android's start-up check, done here: a privileged app may only ask for a
    privileged platform permission that a list in its own partition names.
    An app outside priv-app counts too when it shares its user with other packages."""
    gaps, apps = {}, 0
    for inner, entry in sorted(entries.items()):
        if not inner.endswith('.apk') or not inner.startswith(('/priv-app/', '/app/')):
            continue
        info = apk_summary(entry['host'])
        if not inner.startswith('/priv-app/') and not info['shared']:
            continue
        apps += 1
        lacks = sorted({p for p in info['uses'] if p in platform and (info['package'], p) not in lists})
        if lacks:
            gaps.setdefault(info['package'], []).extend(p for p in lacks if p not in gaps.get(info['package'], ()))
    return gaps, apps


def extra_list(gaps):
    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<!-- Added by tools/b_gapps.py: privileged permissions that the lists of the', '     Google apps package leave out for this Android version. -->',
             '<permissions>']
    for package, names in sorted(gaps.items()):
        need(re.fullmatch(r'[A-Za-z0-9._]+', package) and all(re.fullmatch(r'[A-Za-z0-9._]+', n) for n in names),
             'unexpected characters in a package or permission name')
        lines.append('    <privapp-permissions package="%s">' % package)
        lines += ['        <permission name="%s"/>' % n for n in sorted(names)]
        lines.append('    </privapp-permissions>')
    data = ('\n'.join(lines) + '\n</permissions>\n').encode()
    again, _ = listed([data])
    need(again == {(p, n) for p, names in gaps.items() for n in names}, 'the extra list does not read back')
    return data


# ---- 3. labels ----------------------------------------------------------------------

KINDS = {'--': 'file', '-d': 'dir', '-l': 'link'}


def _meta(regex):
    """libselinux: a rule is an exact name unless it holds one of these outside an escape."""
    skip = False
    for i, c in enumerate(regex):
        if skip:
            skip = False
        elif c == '\\':
            skip = True
        elif c in '.^$?*+|[({':
            return i
    return -1


class Labels:
    """The label rules of the image set, looked up the way the build and the phone do:
    the last matching rule wins, and an exact name wins over every pattern."""

    def __init__(self, texts):
        self.exact, self.rules, self.unreadable = {}, [], 0
        for text in texts:
            for line in text.decode('utf8', 'replace').splitlines():
                fields = line.split()
                if not fields or fields[0].startswith('#') or len(fields) not in (2, 3):
                    continue
                regex, label = fields[0], fields[-1]
                kind = fields[1] if len(fields) == 3 else None
                if kind is not None:
                    kind = KINDS.get(kind, 'other')
                label = None if label == '<<none>>' else label
                first = _meta(regex)
                if first < 0:
                    self.exact.setdefault(re.sub(r'\\(.)', r'\1', regex), []).append((kind, label))
                    continue
                try:
                    compiled = re.compile(regex, re.S)
                except re.error:
                    self.unreadable += 1
                    continue
                self.rules.append((regex[:first].split('\\')[0], compiled, kind, label))

    def find(self, path, kind):
        for want, label in reversed(self.exact.get(path, ())):
            if want in (None, kind):
                return label
        for prefix, compiled, want, label in reversed(self.rules):
            if want in (None, kind) and path.startswith(prefix) and compiled.fullmatch(path):
                return label
        return None


def label_digest(label, tail):
    return hashlib.sha256(label.encode() + tail).digest()


def explain_labels(labels, part, before):
    """The rules must reproduce the labels the image already carries, or they are not
    the rules it was built with. Returns the byte that ends a stored label."""
    root = dict(before['']['attrs']).get(SELINUX)
    want = labels.find(MOUNT[part], 'dir')
    need(root is not None and want, 'the %s image carries no label on its root folder' % part)
    tails = [t for t in (b'\0', b'') if label_digest(want, t) == root]
    need(tails, 'the label rules do not explain the root folder of %s' % part)
    wrong, seen = [], 0
    for path, row in before.items():
        stored = dict(row['attrs']).get(SELINUX)
        kind = 'dir' if stat.S_ISDIR(row['mode']) else 'link' if stat.S_ISLNK(row['mode']) else 'file'
        if stored is None:
            continue
        seen += 1
        guess = labels.find(MOUNT[part] + path, kind)
        if guess is None or label_digest(guess, tails[0]) != stored:
            wrong.append(path)
    need(len(wrong) * 50 <= seen, 'the label rules explain only %d of the %d entries in %s, for example not %s' % (
        seen - len(wrong), seen, part, ', '.join(wrong[:3])))
    return tails[0], seen, wrong


# ---- 4. the filesystems -------------------------------------------------------------

def superblock(fs):
    with open(fs, 'rb') as f:
        f.seek(1024)
        sb = f.read(1024)

    def u(offset):
        return struct.unpack_from('<I', sb, offset)[0]
    need(len(sb) == 1024 and struct.unpack_from('<H', sb, 56)[0] == 0xEF53 and u(24) == 2,
         'not an ext4 filesystem with 4096-byte blocks')
    wide = bool(u(96) & 0x80)
    return dict(blocks=u(4) | (u(336) << 32 if wide else 0), free_blocks=u(12) | (u(344) << 32 if wide else 0),
                inodes=u(0), free_inodes=u(16), per_group=u(32), inodes_per_group=u(40))


def tool(name, *args, accept=(0,)):
    path = shutil.which(name, path=TOOL_DIRS)
    need(path, 'the program %s is missing. Install e2fsprogs' % name)
    try:
        p = subprocess.run([path, *map(str, args)], stdin=subprocess.DEVNULL, capture_output=True, timeout=3600,
                           check=False, env=dict(PATH=TOOL_DIRS, LC_ALL='C', TZ='UTC'))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop('%s did not run: %s' % (name, exc)) from exc
    text = (p.stdout + p.stderr).decode('utf8', 'replace')
    need(p.returncode in accept, '%s failed (%d): %s' % (name, p.returncode, text.strip()[-400:]))
    return text


def inventory(ext, fs):
    """Every entry of a filesystem: mode, owner, length, content digest, attributes, time."""
    d, out = ext.d, {}
    try:
        with open(fs, 'rb') as f:
            image = d.Image(f)
            for name, node in [('', image.inode(2))] + list(image.walk('')):
                mode, size, digest = d._u16(node, 0), image.length(node), None
                if stat.S_ISLNK(mode) and size <= 60 and not d._u32(node, 32) & 0x80000:
                    digest = sha(node[40:40 + size])
                elif stat.S_ISREG(mode) or stat.S_ISLNK(mode):
                    h = hashlib.sha256()
                    for chunk in image.chunks(node):
                        h.update(chunk)
                    digest = h.hexdigest()
                out[name] = dict(mode=mode, uid=d._u16(node, 2) | d._u16(node, 120) << 16,
                                 gid=d._u16(node, 24) | d._u16(node, 122) << 16, bytes=size, sha256=digest,
                                 attrs=d._attrs(image, node), mtime=d._u32(node, 16))
    except ValueError as exc:
        raise Stop('the filesystem %s could not be read: %s' % (Path(fs).name, exc)) from exc
    return out


def read_files(ext, fs, names):
    out = {}
    try:
        with open(fs, 'rb') as f:
            image = ext.d.Image(f)
            for name, node in image.walk(''):
                if name in names:
                    out[name] = b''.join(image.chunks(node))
    except ValueError as exc:
        raise Stop('the filesystem %s could not be read: %s' % (Path(fs).name, exc)) from exc
    return out


def grow(fs, blocks, inodes):
    """Make room. The filesystem grows by what the new files need beyond what is free."""
    tool('e2fsck', '-fn', fs)
    first = sb = superblock(fs)
    need(sb['blocks'] * BLOCK == Path(fs).stat().st_size, 'the filesystem does not fill its part of the image')
    target = sb['blocks'] + max(0, blocks + SPARE_BLOCKS - sb['free_blocks'])
    for _ in range(8):
        if target > sb['blocks']:
            os.truncate(fs, target * BLOCK)
            tool('resize2fs', '-f', fs, target)
            tool('e2fsck', '-fn', fs)
            sb = superblock(fs)
            need(sb['blocks'] == target == Path(fs).stat().st_size // BLOCK, 'resize2fs did not give the requested size')
        short = blocks + SPARE_BLOCKS - sb['free_blocks']
        short_inodes = inodes + 8 - sb['free_inodes']
        if short <= 0 and short_inodes <= 0:
            return first, sb
        target = sb['blocks'] + max(short, 0) + 64
        if short_inodes > 0:
            # Free inodes come only with further block groups. Reach far enough into the last new one.
            groups = -(-sb['blocks'] // sb['per_group'])
            more = -(-short_inodes // sb['inodes_per_group'])
            target = max(target, (groups + more - 1) * sb['per_group'] + 2048)
    raise Stop('the filesystem could not be grown far enough for the new files')


def edit_script(entries, folders, replaced, removed, before, label_files, when):
    lines = []

    def dress(path, mode, label):
        lines.append('sif %s mode 0%o' % (path, mode))
        lines.extend('sif %s %s 0' % (path, field) for field in ('uid', 'gid'))
        lines.extend('sif %s %s @%d' % (path, field, when) for field in ('atime', 'ctime', 'mtime', 'crtime'))
        lines.append('ea_set -f %s %s security.selinux' % (label_files[label], path))
    for path in sorted(removed, reverse=True):
        lines.append(('rmdir %s' if stat.S_ISDIR(before[path]['mode']) else 'rm %s') % path)
    for path, label in sorted(folders.items()):
        lines.append('mkdir %s' % path)
        dress(path, stat.S_IFDIR | 0o755, label)
    for path, entry in sorted(entries.items()):
        need(HOST_PATH.fullmatch(str(entry['host'])), 'the work folder has a path debugfs cannot take: %s' % entry['host'])
        if path in replaced:
            lines.append('rm %s' % path)
        lines.append('write %s %s' % (entry['host'], path))
        dress(path, stat.S_IFREG | entry['mode'], entry['label'])
    return '\n'.join(lines) + '\n'


def add_files(ext, fs, part, entries, before, labels, tail, work):
    """Copy the new files in, then read the whole filesystem back: every entry that was
    there is unchanged, and every new one has the content, owner, mode and label planned."""
    removed = set()
    for where, marker, victim in REPLACES:
        if where == part and any(p.startswith(marker) for p in entries) and victim in before:
            removed |= {p for p in before if p == victim or p.startswith(victim + '/')}
    folders, replaced = {}, set()
    for path, entry in entries.items():
        entry['label'] = labels.find(MOUNT[part] + path, 'file')
        need(entry['label'], 'no label rule covers ' + MOUNT[part] + path)
        old = before.get(path)
        if old is not None and path not in removed:
            need(stat.S_ISREG(old['mode']), '%s exists in the image and is not a plain file' % path)
            replaced.add(path)
        parent = path.rsplit('/', 1)[0]
        while parent and (parent not in before or parent in removed):
            folders[parent] = labels.find(MOUNT[part] + parent, 'dir')
            need(folders[parent], 'no label rule covers ' + MOUNT[part] + parent)
            parent = parent.rsplit('/', 1)[0]
        need(not parent or stat.S_ISDIR(before[parent]['mode']), '%s is not a folder in the image' % parent)
    times = [row['mtime'] for row in before.values() if stat.S_ISREG(row['mode'])]
    when = max(set(times), key=times.count) if times else before['']['mtime']
    label_files = {}
    for label in sorted({e['label'] for e in entries.values()} | set(folders.values())):
        label_files[label] = work / ('label-%s-%d' % (part, len(label_files)))
        label_files[label].write_bytes(label.encode() + tail)
        need(HOST_PATH.fullmatch(str(label_files[label])), 'the work folder has a path debugfs cannot take')
    blocks = sum(-(-e['bytes'] // BLOCK) + 2 + e['bytes'] // (32 << 20) for e in entries.values()) + 2 * len(folders) + 16
    first, grown = grow(fs, blocks, len(entries) + len(folders))
    script = work / ('edit-%s.txt' % part)
    script.write_text(edit_script(entries, folders, replaced, removed, before, label_files, when))
    said = tool('debugfs', '-w', '-f', script, fs)
    odd = [line for line in said.splitlines() if line.strip() and not line.startswith(('debugfs', 'Allocated inode'))]
    hint = ' debugfs said: %s' % odd[0][:200] if odd else ''
    tool('e2fsck', '-fn', fs)
    after = inventory(ext, fs)
    for path, row in before.items():
        if path in removed or path in replaced:
            continue
        keys = ('mode', 'uid', 'gid', 'attrs') + (() if stat.S_ISDIR(row['mode']) else ('bytes', 'sha256', 'mtime'))
        need(path in after and all(after[path][k] == row[k] for k in keys), 'an entry that was there changed: %s.%s' % (
            path or '/', hint))

    def dressed(row, mode, label):
        return (row['mode'] == mode and row['uid'] == row['gid'] == 0 and row['mtime'] == when and
                row['attrs'] == ((SELINUX, label_digest(label, tail)),))
    for path, label in folders.items():
        need(path in after and dressed(after[path], stat.S_IFDIR | 0o755, label), 'the new folder %s is not as planned.%s' % (
            path, hint))
    for path, entry in entries.items():
        row = after.get(path)
        need(row and dressed(row, stat.S_IFREG | entry['mode'], entry['label']) and row['bytes'] == entry['bytes'] and
             row['sha256'] == entry['sha256'], 'the new file %s is not as planned.%s' % (path, hint))
    need(set(after) == (set(before) - removed) | set(folders) | set(entries), 'the filesystem holds unplanned entries.' + hint)
    left = superblock(fs)
    return dict(entries_before=len(before), entries_after=len(after), files_added=len(entries) - len(replaced),
                files_replaced=sorted(replaced), folders_added=len(folders), removed=sorted(removed),
                blocks_before=first['blocks'], blocks_after=left['blocks'], free_blocks_before=first['free_blocks'],
                free_blocks_after=left['free_blocks'], bytes_added=sum(e['bytes'] for e in entries.values()),
                every_earlier_entry_unchanged=True, e2fsck_clean=True)


# ---- 5. the signed table ------------------------------------------------------------

def same_recipe(avb, old, new):
    """A grown image changes sizes, offsets and the root digest of its descriptor. Nothing else."""
    probe = avb.AvbHashtreeDescriptor(bytearray(new.encode()))
    for field in ('image_size', 'tree_offset', 'tree_size', 'fec_offset', 'fec_size', 'root_digest'):
        setattr(probe, field, getattr(old, field))
    return probe.encode() == old.encode()


def resign(make, top, trees, key):
    """Put the new descriptors into the table and sign with the existing local signer."""
    avb = make.avb
    public, rows = make.meta(top)
    need(public == avb.RSAPublicKey(str(key)).encode(), 'the unlocked key is not the one that signed this table')
    untouched = bytes(make.encode(rows, key)).ljust(fix.TOP_BYTES, b'\0') == top
    before = [d.encode() for d in rows]
    spots = {}
    for name, tree in trees.items():
        hits = [i for i, d in enumerate(rows) if isinstance(d, avb.AvbHashtreeDescriptor) and d.partition_name == name]
        need(len(hits) == 1, 'the signed table does not hold exactly one %s descriptor' % name)
        need(same_recipe(avb, rows[hits[0]], tree) and rows[hits[0]].root_digest != tree.root_digest,
             'the new %s descriptor differs in more than sizes and root digest' % name)
        spots[hits[0]] = tree
        rows[hits[0]] = tree
    new = bytes(make.encode(rows, key)).ljust(fix.TOP_BYTES, b'\0')
    need(len(new) == fix.TOP_BYTES, 'the new signed table is too large')
    again, after = make.meta(new)
    need(again == public and len(after) == len(before) and top[:4] == new[:4], 'signer or descriptor count changed')
    changed = {i for i, (a, b) in enumerate(zip(before, after)) if a != b.encode()}
    need(changed == set(spots) and all(after[i].encode() == t.encode() for i, t in spots.items()),
         'more than the intended descriptors changed')
    return new, untouched


def unlock_and_sign(kit, root, top, trees):
    """R5.76's own unlock sequence, with its image step replaced by resign()."""
    make, result = kit.make, {}

    def step(_first, original_top, _program, key):
        result['pair'] = resign(make, original_top, trees, key)
        return result['pair']
    saved = make.make, make.program
    make.make, make.program = step, (lambda token: None)
    try:
        make.build(root, (b'', top), '0' * 16)
    finally:
        make.make, make.program = saved
    return result['pair']


# ---- 6. the whole run ---------------------------------------------------------------

README = '''LineageOS 23.2 for the XQ-FS72 (pdx256), slot B, with Google apps, as fastboot images
=====================================================================================

This folder holds every image slot B runs. product_b and system_ext_b carry the
files of @ZIP@
and are larger than the partitions on the phone, so flash-b.sh resizes those two
partitions before it writes. That changes the partition table inside super. It does
not touch slot A's partitions or the data.

Not in this folder, and left on the phone as they are:
@ABSENT@
Use
---
1. From Android:            adb reboot fastboot      (the screen shows fastbootd)
2. Read only:               ./flash-b.sh check
3. Write, your decision:    ./flash-b.sh flash
4. Start:                   fastboot reboot

Google apps expect to be present from the first start of a fresh installation.
On data that was set up without them they may misbehave until the data is erased.

To go back to the set without Google apps, build it with the current
b_fastboot_pkg.py and run its flash-b.sh the same way. An older flash-b.sh stops,
because it does not resize.

Do not publish this folder. vendor, odm and the two dlkm images are Sony's
firmware, and the Google apps are Google's.
'''


def table_of(kit, images, name, tree):
    for table in sorted(n for n in images if n.startswith('vbmeta')):
        _, rows = kit.make.meta(images[table])
        if any(isinstance(d, kit.avb.AvbHashtreeDescriptor) and d.partition_name == name for d in rows):
            fix.in_table(kit.make, images[table], tree, name)
            return table
    raise Stop('no signed table describes %s_b' % name)


def find_zip(explicit=None):
    if explicit:
        path = Path(explicit).expanduser()
    else:
        hits = sorted((fix.HOME / 'Downloads').glob(ZIP_GLOB), key=lambda p: p.stat().st_mtime)
        need(hits, 'no ~/Downloads/%s found. Pass --zip with the path of the package' % ZIP_GLOB)
        path = hits[-1]
    need(path.is_file(), 'missing ' + str(path))
    return path


def build(kit, root, package, fec=None, dry_run=False, sign=unlock_and_sign, kit559=None):
    root, package = Path(root), Path(package)
    avb = kit.avb
    say('1/7  Reading the installed images and the repairs, as b_fastboot_pkg.py does')
    images = pkg.packet_images(kit, root)
    used = pkg.apply_repairs(root, images)
    pkg.check_chain(kit, images)
    ext = fix.load_ext(kit559)
    report = dict(schema='pdx256-gapps-b-1', phone_access=False, repairs=used)
    try:
        z = zipfile.ZipFile(package)
    except (zipfile.BadZipFile, OSError) as exc:
        raise Stop('%s is not a readable package: %s' % (package.name, exc)) from exc
    with z, tempfile.TemporaryDirectory(prefix='gapps-', dir=str(root)) as temp:
        work = Path(temp)
        tool_py = None
        if getattr(kit, 'avbtool_source', None):
            tool_py = work / 'avbtool.py'
            tool_py.write_bytes(kit.avbtool_source)
        need(tool_py or fix.AVBTOOL.is_file(), 'avbtool.py not found')
        say('2/7  Reading the package %s' % package.name)
        props, plan = zip_plan(z)
        system_rec, _ = fix.recipe(avb, images['system'], 'system')
        system_fs = work / 'system.ext4'
        system_fs.write_bytes(images['system'][:system_rec['data_bytes']])
        wanted = ('/system/build.prop', '/system/framework/framework-res.apk', '/system/etc/selinux/plat_file_contexts')
        system = read_files(ext, system_fs, wanted)
        need(set(system) == set(wanted), 'the system image lacks ' + ', '.join(sorted(set(wanted) - set(system))))
        system_fs.unlink()
        android = dict(line.split('=', 1) for line in system['/system/build.prop'].decode('utf8', 'replace').splitlines()
                       if '=' in line and not line.startswith('#'))
        need(props.get('arch') == 'arm64', 'the package is built for %s, not arm64' % props.get('arch'))
        need(props.get('version') and props.get('version') == android.get('ro.build.version.sdk'),
             'the package is for Android %s (SDK %s) and the system is Android %s (SDK %s)' % (
                 props.get('version_nice'), props.get('version'), android.get('ro.build.version.release'),
                 android.get('ro.build.version.sdk')))
        entries = extract(z, plan, work)
        report['package'] = dict(name=package.name, bytes=package.stat().st_size, android_sdk=props['version'],
                                 files={part: len(rows) for part, rows in entries.items()})
        say('     for Android %s (SDK %s), as the system is | %s' % (props.get('version_nice'), props['version'], ', '.join(
            '%d files for %s' % (len(rows), part) for part, rows in sorted(entries.items()))))
        parts = [part for part in sorted(entries) if entries[part]]
        recs, old_trees, tables, fss, befores = {}, {}, {}, {}, {}
        for part in parts:
            recs[part], old_trees[part] = fix.recipe(avb, images[part], part)
            tables[part] = table_of(kit, images, part, old_trees[part])
            fss[part] = work / (part + '.ext4')
            fss[part].write_bytes(images[part][:recs[part]['data_bytes']])
            befores[part] = inventory(ext, fss[part])
        fec = fix.find_fec(fec) if any(r['fec_roots'] for r in recs.values()) else None

        say('3/7  Checking the privileged permissions of the Google apps against the lists')
        platform = privileged(apk_summary(io.BytesIO(system['/system/framework/framework-res.apk']))['declares'])
        need(len(platform) > 50, 'the system image declares implausibly few privileged permissions')
        report['permission_check'] = {}
        for part in parts:
            names = {p for p in befores[part] if p.startswith(LIST_DIRS) and p.endswith('.xml')}
            texts = list(read_files(ext, fss[part], names).values())
            texts += [e['host'].read_bytes() for p, e in entries[part].items() if p.startswith(LIST_DIRS) and p.endswith('.xml')]
            lists, broken = listed(texts)
            gaps, apps = missing_from_lists(entries[part], lists, platform)
            count = sum(map(len, gaps.values()))
            report['permission_check'][part] = dict(privileged_apps=apps, list_files=len(texts), unreadable_list_files=broken,
                                                    added_to_extra_list=gaps)
            say('     %-10s %d privileged apps | %d list files | %s' % (part, apps, len(texts), (
                '%d permissions were on no list. Android would stop at start-up' % count) if count else 'every permission is listed'))
            for name, lacks in sorted(gaps.items()):
                say('                %s: %s' % (name, ', '.join(n.rsplit('.', 1)[-1] for n in lacks)))
            if gaps:
                need(EXTRA_LIST not in befores[part] and EXTRA_LIST not in entries[part], EXTRA_LIST + ' exists already')
                data = extra_list(gaps)
                host = work / ('extra-list-' + part)
                host.write_bytes(data)
                entries[part][EXTRA_LIST] = dict(host=host, bytes=len(data), sha256=sha(data), mode=0o644, origin='b_gapps.py')
                say('                added as %s%s' % (MOUNT[part], EXTRA_LIST))

        say('4/7  Checking that the label rules of the images explain the labels they carry')
        own = {'product': '/etc/selinux/product_file_contexts', 'system_ext': '/etc/selinux/system_ext_file_contexts'}
        texts = [system['/system/etc/selinux/plat_file_contexts']]
        for part in ('system_ext', 'product'):
            if part in fss:
                texts += list(read_files(ext, fss[part], {own[part]}).values())
        labels = Labels(texts)
        tails, report['labels'] = {}, {}
        for part in parts:
            tails[part], seen, wrong = explain_labels(labels, part, befores[part])
            report['labels'][part] = dict(entries=seen, explained=seen - len(wrong), not_explained=wrong[:20])
            say('     %-10s %d of %d entries explained' % (part, seen - len(wrong), seen))
        report['labels']['rules'] = dict(exact=len(labels.exact), patterns=len(labels.rules), unreadable=labels.unreadable)
        if labels.unreadable:
            say('     %d rules use a pattern this tool cannot read and were left out' % labels.unreadable)

        fixed, trees = {}, {}
        report['filesystems'], report['images'] = {}, {}
        for n, part in enumerate(parts):
            say('%d/7  %s: sealing check, growing, copying %d files, reading back' % (5 + (n > 0), part, len(entries[part]))
                if n < 2 else '     %s' % part)
            old = images[part]
            rec = recs[part]
            again, tree = fix.seal(avb, fss[part], len(old), rec, work / ('again-' + part), fec, tool_py, part)
            covered = rec['data_bytes'] + rec['tree_bytes'] + rec['fec_bytes']
            need(tree.encode() == old_trees[part].encode() and again[:covered] == old[:covered],
                 'the sealing recipe does not reproduce the installed %s_b' % part)
            del again
            shutil.rmtree(work / ('again-' + part))
            result = add_files(ext, fss[part], part, entries[part], befores[part], labels, tails[part], work)
            report['filesystems'][part] = result
            length = fss[part].stat().st_size
            fixed[part], trees[part] = fix.seal(avb, fss[part], None, dict(rec, data_bytes=length),
                                                work / ('fixed-' + part), fec, tool_py, part)
            shutil.rmtree(work / ('fixed-' + part))
            fss[part].unlink()
            need(len(fixed[part]) % BLOCK == 0 and trees[part].root_digest != old_trees[part].root_digest,
                 'the new %s_b is not as intended' % part)
            report['images'][part] = dict(bytes_before=len(old), bytes_after=len(fixed[part]), sha256_before=sha(old),
                                          sha256_after=sha(fixed[part]), signed_in=tables[part])
            say('     %d entries were there and are unchanged | %d files and %d folders added | %d replaced | %d removed' % (
                result['entries_before'] - len(result['removed']) - len(result['files_replaced']), result['files_added'],
                result['folders_added'], len(result['files_replaced']), len(result['removed'])))
            say('     %s_b %d -> %d bytes' % (part, len(old), len(fixed[part])))
        report['added'] = {part: {p: dict(bytes=e['bytes'], sha256=e['sha256'], mode='%o' % e['mode'], label=e['label'],
                                          origin=e['origin']) for p, e in sorted(entries[part].items())} for part in parts}
        by_table = {}
        for part in parts:
            by_table.setdefault(tables[part], {})[part] = trees[part]
        if dry_run:
            say('7/7  Dry run. Not signing, nothing saved.')
            say('DRY RUN PASSED | ' + ' | '.join('%s_b would be %d bytes' % (p, len(fixed[p])) for p in parts))
            report['status'] = 'dry_run_passed'
            return report, None
        say('7/7  Signing %s with the existing local signer. Never share your passphrase.' % ', '.join(
            t + '_b' for t in sorted(by_table)))
        report['signature'] = {}
        new_tables = {}
        for table, group in sorted(by_table.items()):
            new_tables[table], untouched = sign(kit, root, images[table], group)
            report['signature'][table] = dict(resigning_the_original_reproduces_it=untouched, descriptors_changed=sorted(group))
    images.update(fixed)
    images.update(new_tables)
    chain = pkg.check_chain(kit, images)
    order, rows = pkg.order_of(kit, images, chain)
    report.update(status='built', chain=chain, write_order=order, super_bytes=kit.super_bytes, not_in_package=pkg.absent(kit),
                  all_images={n: dict(bytes=len(images[n]), sha256=sha(images[n])) for n in order})
    lines = ''.join('  %s_b  %d bytes  sha256 %s\n' % (n, r['bytes'], r['sha256']) for n, r in sorted(pkg.absent(kit).items()))
    readme = README.replace('@ZIP@', package.name).replace('@ABSENT@', lines or '  (none)\n')
    folder = pkg.store(root, OUT_PREFIX, images, order, pkg.script(rows, kit.super_bytes, 'b_gapps.py'), readme, report)
    say('BUILT | %s' % str(folder).replace(str(fix.HOME), '~'))
    for part in parts:
        say('      %s_b %s' % (part, sha(images[part])))
    say('      %d images. No phone command was sent.' % len(order))
    return report, folder


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--dry-run', action='store_true', help='stop before signing. Needs no passphrase and saves nothing')
    ap.add_argument('--zip', help='the Google apps package. Default: the newest ~/Downloads/' + ZIP_GLOB)
    ap.add_argument('--root', default=str(fix.ROOT))
    ap.add_argument('--kit576', default=str(fix.KIT576))
    ap.add_argument('--kit571', default=str(fix.KIT571))
    ap.add_argument('--kit559', default=str(fix.KIT559))
    ap.add_argument('--fec')
    args = ap.parse_args(argv)
    try:
        need(sys.flags.isolated and os.geteuid() != 0, 'run as your usual user with python3 -I. No sudo')
        need(hasattr(pkg, 'store') and hasattr(pkg, 'order_of'),
             'b_fastboot_pkg.py beside this file is an older copy. Download it again')
        try:
            fix.seal.__doc__.index('size None')
        except (AttributeError, ValueError):
            raise Stop('b_policy_fix.py beside this file is an older copy. Download it again') from None
        fix.current_gate()
        os.umask(0o077)
        package = find_zip(args.zip)
        kit = fix.load_kits(Path(args.kit576).resolve(), Path(args.kit571).resolve())
        import records
        kit.logical = records.LOGICAL
        if not args.dry_run:
            need(sys.stdin.isatty() and sys.stdout.isatty(), 'signing needs an interactive terminal')
            for key in ('AVB_INVOCATION_LOGFILE', 'OPENSSL_MODULES', 'OPENSSL_ENGINES', 'OPENSSL_CONF',
                        'TMPDIR', 'TMP', 'TEMP'):
                os.environ.pop(key, None)
            os.environ.update(OPENSSL_CONF='/dev/null', LC_ALL='C', PATH='/usr/bin:/bin')
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        build(kit, Path(args.root), package, args.fec, args.dry_run, kit559=args.kit559)
        return 0
    except (Stop, fix.gate.Stop) as exc:
        say('STOP | %s' % exc)
        say('     Nothing was saved and no phone command was sent.')
        return 2


if __name__ == '__main__':
    sys.exit(main())
