#!/usr/bin/env python3
"""Tests for b_gapps.py on stand-in images, a stand-in Google apps package and a stand-in phone.

    python3 -I tools/test_b_gapps.py

Needs what test_b_policy_fix.py needs, plus debugfs and resize2fs.
"""
import hashlib
import io
import os
import shutil
import stat
import struct
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import b_fastboot_pkg as pkg
import b_gapps as gapps
import b_policy_fix as fix
import test_b_fastboot_pkg as phone
import test_b_policy_fix as base

NAME, LEVEL, SHARED = gapps.ATTR_NAME, gapps.ATTR_LEVEL, gapps.ATTR_SHARED
ONE, TWO, PLAIN = 'android.permission.PRIV_ONE', 'android.permission.PRIV_TWO', 'android.permission.PLAIN'
RULES = b'''# stand-in for plat_file_contexts
/system(/.*)?                              u:object_r:system_file:s0
/(product|system/product)(/.*)?            u:object_r:system_file:s0
/(product|system/product)/overlay(/.*)?    u:object_r:vendor_overlay_file:s0
/(product|system/product)/lib64(/.*)?      u:object_r:system_lib_file:s0
/(system_ext|system/system_ext)(/.*)?      u:object_r:system_file:s0
/(system_ext|system/system_ext)/etc/only-folders(/.*)?   -d   u:object_r:folder_file:s0
'''
OWN_RULES = b'/product/etc/exact\\.conf   u:object_r:exact_file:s0\n'


def compiled(elements, utf8=False):
    """A minimal compiled manifest. elements: [(tag, [(resource id or None, name, value)])]."""
    strings, ids = [], []
    for _, attrs in elements:
        for rid, name, _ in attrs:
            if rid and name not in strings:
                strings.append(name)
                ids.append(rid)

    def index(text):
        if text not in strings:
            strings.append(text)
        return strings.index(text)
    body = b''
    for tag, attrs in elements:
        rows = b''
        for _, name, value in attrs:
            if isinstance(value, int):
                rows += struct.pack('<IIIHBBI', 0xffffffff, index(name), 0xffffffff, 8, 0, 0x11, value)
            else:
                rows += struct.pack('<IIIHBBI', 0xffffffff, index(name), index(value), 8, 0, 3, index(value))
        ext = struct.pack('<IIHHHHHH', 0xffffffff, index(tag), 20, 20, len(attrs), 0, 0, 0) + rows
        body += struct.pack('<HHIII', 0x0102, 16, 16 + len(ext), 1, 0xffffffff) + ext
        body += struct.pack('<HHIIIII', 0x0103, 16, 24, 1, 0xffffffff, 0xffffffff, index(tag))
    data, offsets = b'', []
    for text in strings:
        offsets.append(len(data))
        if utf8:
            raw = text.encode()
            data += bytes([len(text), len(raw)]) + raw + b'\0'
        else:
            data += struct.pack('<H', len(text)) + text.encode('utf-16-le') + b'\0\0'
    data += b'\0' * (-len(data) % 4)
    table = struct.pack('<%dI' % len(offsets), *offsets)
    pool = struct.pack('<HHIIIIII', 1, 28, 28 + len(table) + len(data), len(strings), 0, 0x100 if utf8 else 0,
                       28 + len(table), 0) + table + data
    resmap = struct.pack('<HHI', 0x0180, 8, 8 + 4 * len(ids)) + struct.pack('<%dI' % len(ids), *ids)
    return struct.pack('<HHI', 3, 8, 8 + len(pool) + len(resmap) + len(body)) + pool + resmap + body


def apk(package, uses=(), shared=None, declares=(), padding=0, utf8=False):
    top = [(None, 'package', package)] + ([(SHARED, 'sharedUserId', shared)] if shared else [])
    rows = [('manifest', top)] + [('uses-permission', [(NAME, 'name', u)]) for u in uses]
    rows += [('permission', [(NAME, 'name', n), (LEVEL, 'protectionLevel', level)]) for n, level in declares]
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_STORED) as z:
        z.writestr('AndroidManifest.xml', compiled(rows, utf8))
        if padding:
            z.writestr('classes.dex', os.urandom(padding))
    return out.getvalue()


def allow(package, *names):
    return ('<permissions><privapp-permissions package="%s">%s</privapp-permissions></permissions>' % (
        package, ''.join('<permission name="%s"/>' % n for n in names))).encode()


def label_of(mount, path):
    if mount == '/product' and path.startswith('/overlay'):
        return 'u:object_r:vendor_overlay_file:s0'
    if mount + path == '/product/etc/exact.conf':
        return 'u:object_r:exact_file:s0'
    return 'u:object_r:system_file:s0'


class Fixture(base.Fixture):
    @classmethod
    def make_image(cls, name, files, blocks, salt, labelled=True):
        """An ext4 image with labels on every entry, sealed like the installed ones."""
        top = cls.top
        src = top / ('src-' + name)
        for path, data in files.items():
            (src / path[1:]).parent.mkdir(parents=True, exist_ok=True)
            (src / path[1:]).write_bytes(data)
        fs = top / (name + '.fs')
        base.run('mke2fs', '-q', '-t', 'ext4', '-O', '^has_journal', '-b', '4096', '-I', '256', '-N', '96', '-d', src, fs,
                 str(blocks))
        if labelled:
            paths = {'/', '/lost+found'}
            for path in files:
                while path:
                    paths.add(path)
                    path = path.rsplit('/', 1)[0]
            lines = []
            for n, path in enumerate(sorted(paths)):
                blob = top / ('lab-%s-%d' % (name, n))
                blob.write_bytes(label_of('/' + name, '' if path == '/' else path).encode() + b'\0')
                lines.append('ea_set -f %s %s security.selinux' % (blob, path))
            (top / 'lab.txt').write_text('\n'.join(lines) + '\n')
            base.run('debugfs', '-w', '-f', top / 'lab.txt', fs)
        base.run('e2fsck', '-fn', fs)
        (top / ('seal-' + name)).mkdir()
        sealed = top / ('seal-' + name) / (name + '.img')
        shutil.copyfile(fs, sealed)
        base.run(sys.executable, '-I', fix.AVBTOOL, 'add_hashtree_footer', '--partition_name', name, '--partition_size', '0',
                 '--hash_algorithm', 'sha256', '--salt', salt * 32, '--fec_num_roots', '2', '--rollback_index', '0',
                 '--rollback_index_location', '0', '--prop', 'com.android.build.%s.os_version:16' % name,
                 '--image', sealed, path=str(top / 'bin') + ':' + base.PATH)
        return sealed

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        top, avb = cls.top, [sys.executable, '-I', fix.AVBTOOL]
        platform = apk('android', declares=[(ONE, 0x12), (TWO, 3), (PLAIN, 0), ('android.permission.SIGNED', 2)] +
                       [('android.permission.FILL_%d' % i, 0x12) for i in range(60)])
        sealed = dict(
            system=cls.make_image('system', {'/system/build.prop': b'# stand-in\nro.build.version.sdk=36\nro.build.version.release=16\n',
                                        '/system/framework/framework-res.apk': platform,
                                        '/system/etc/selinux/plat_file_contexts': RULES}, 256, 'e1', labelled=False),
            system_ext=cls.make_image('system_ext', {'/etc/permissions/pdx256-ims-privapp.xml': base.LIST,
                                                '/app/Other.apk': os.urandom(50000),
                                                '/priv-app/Provision/Provision.apk': apk('com.android.provision'),
                                                '/priv-app/Provision/oat/x.odex': b'compiled'}, 160, 'cd'),
            product=cls.make_image('product', {'/etc/selinux/product_file_contexts': OWN_RULES,
                                          '/etc/exact.conf': b'exact\n',
                                          '/etc/sysconfig/existing.xml': b'<config/>\n',
                                          '/etc/permissions/base.xml': allow('org.example', ONE),
                                          '/overlay/Old.apk': os.urandom(9000),
                                          '/priv-app/Old/Old.apk': os.urandom(120000)}, 160, 'f2'))
        vbs = top / 'gapps-vbmeta_system.img'
        base.run(*avb, 'make_vbmeta_image', '--algorithm', 'SHA256_RSA4096', '--key', cls.key, '--flags', '0',
                 '--rollback_index', '1788220800', '--rollback_index_location', '0', '--padding_size', '65536',
                 *[x for name in ('product', 'system', 'system_ext') for x in ('--include_descriptors_from_image', sealed[name])],
                 '--output', vbs)
        base.run(*avb, 'extract_public_key', '--key', cls.key, '--output', top / 'pk.bin')
        base.run(*avb, 'make_vbmeta_image', '--algorithm', 'SHA256_RSA4096', '--key', cls.key, '--flags', '0',
                 '--rollback_index', '1788220800', '--rollback_index_location', '0', '--padding_size', '65536',
                 '--include_descriptors_from_image', top / 'odm_b.img',
                 '--chain_partition', 'vbmeta_system:2:%s' % (top / 'pk.bin'), '--output', top / 'gapps-vbmeta.img')
        parts = dict(odm=cls.image, vbmeta=(top / 'gapps-vbmeta.img').read_bytes(), vbmeta_system=vbs.read_bytes(),
                     **{name: path.read_bytes() for name, path in sealed.items()})
        packet, rows = b'\x11' * 409600, {}
        for n, (name, data) in enumerate(parts.items()):
            rows[name] = (len(packet), n * (16 << 20), len(data), fix.sha(data))
            packet += data
        (cls.root / 'packet.bin').write_bytes(packet)
        cls.kit.rows, cls.kit.top_pin, cls.kit.super_bytes = rows, fix.sha(parts['vbmeta']), 256 << 20
        cls.kit.logical = ('odm', 'product', 'system', 'system_ext')
        cls.before = parts
        os.environ['PDX_TEST_PASSPHRASE'] = 'correct horse'
        quiet, fix.say = fix.say, lambda *a: None
        try:
            fix.build(cls.kit, cls.root, cls.framework, cls.device, cls.merged, shutil.which('secilc'), str(cls.fec))
            fix.build_allowlist(cls.kit, cls.root, str(cls.fec))
        finally:
            fix.say = quiet
        cls.files = {
            'META-INF/com/google/android/update-binary': b'#!/sbin/sh\n',
            'toybox': b'\x7fELF',
            'build.prop': b'arch=arm64\nversion=36\nversion_nice=16\n',
            'system/addon.d/addond_head': b'#!/sbin/sh\n',
            'system/product/priv-app/GmsCore/GmsCore.apk': apk('com.google.android.gms', [ONE, TWO, PLAIN], 'com.google.uid.shared',
                                                               padding=3 << 20),
            'system/product/priv-app/VelvetTitan/VelvetTitan.apk': apk('com.google.tablet', [TWO]),
            'system/product/app/Sync/Sync.apk': apk('com.google.sync', [ONE, 'com.google.OWN'], 'com.google.uid.shared', utf8=True),
            'system/product/app/Plain/Plain.apk': apk('com.google.plain', [TWO]),
            'system/product/etc/permissions/privapp-google.xml': allow('com.google.android.gms', ONE),
            'system/product/etc/sysconfig/existing.xml': b'<config><!-- from the package --></config>\n',
            'system/product/etc/init/gapps.sh': b'#!/system/bin/sh\n',
            'system/product/overlay/GmsOverlay.apk': os.urandom(7000),
            'system/product/lib64/libjni.so': os.urandom(30000),
            'system/system_ext/priv-app/SetupWizard/SetupWizard.apk': apk('com.google.android.setupwizard', [ONE, PLAIN]),
            'system/system_ext/etc/permissions/privapp-se.xml': allow('com.google.android.setupwizard', ONE),
        }
        cls.package = cls.zip('MindTheGapps-16.0.0-arm64-test.zip', cls.files)

    @classmethod
    def zip(cls, name, files):
        path = cls.top / name
        path.unlink(missing_ok=True)
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            for member, data in files.items():
                z.writestr(member, data)
        return path

    def make(self, package=None, **kw):
        quiet = fix.say
        gapps.say = pkg.say = fix.say = lambda *a: self.lines.append(' '.join(map(str, a)))
        try:
            return gapps.build(self.kit, self.root, package or self.package, str(self.fec), **kw)
        finally:
            gapps.say = pkg.say = fix.say = quiet

    def setUp(self):
        self.lines = []
        for old in self.root.glob(gapps.OUT_PREFIX + '*'):
            shutil.rmtree(old)

    def contents(self, image, name):
        rec, _ = fix.recipe(self.kit.avb, image, name)
        fs = self.top / 'look.fs'
        fs.write_bytes(image[:rec['data_bytes']])
        subprocess.run(['e2fsck', '-fn', str(fs)], check=True, capture_output=True)
        return gapps.inventory(fix.load_ext(), fs), fs


class BuildTest(Fixture):
    def test_dry_run_saves_nothing_and_needs_no_passphrase(self):
        def no_sign(*a):
            raise AssertionError('a dry run must not sign')
        report, folder = self.make(dry_run=True, sign=no_sign)
        self.assertIsNone(folder)
        self.assertEqual(report['status'], 'dry_run_passed')
        self.assertEqual(list(self.root.glob(gapps.OUT_PREFIX + '*')), [])
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith('gapps-')], [])
        self.assertIn('DRY RUN PASSED', self.lines[-1])

    def test_the_package_is_installed_as_its_installer_would(self):
        report, folder = self.make()
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ['README.txt', 'SHA256SUMS', 'flash-b.sh', 'manifest.json', 'odm_b.img', 'product_b.img',
                          'system_b.img', 'system_ext_b.img', 'vbmeta_b.img', 'vbmeta_system_b.img'])
        subprocess.run(['sha256sum', '--status', '-c', 'SHA256SUMS'], cwd=folder, check=True)
        # system and the top table are the ones that were there. odm carries its earlier repair.
        self.assertEqual((folder / 'system_b.img').read_bytes(), self.before['system'])
        self.assertEqual((folder / 'vbmeta_b.img').read_bytes(), sorted(self.root.glob('pdx256-policyfix-*'))[-1].joinpath(
            'fixed-vbmeta_b.img').read_bytes())
        new = (folder / 'product_b.img').read_bytes()
        self.assertGreater(len(new), len(self.before['product']) + (3 << 20))
        self.assertEqual(len(new) % 4096, 0)
        old, _ = self.contents(self.before['product'], 'product')
        after, fs = self.contents(new, 'product')

        def label(row):
            return dict(row['attrs'])[gapps.SELINUX]

        def digest(text):
            return hashlib.sha256(text.encode() + b'\0').digest()
        for path, row in old.items():
            if path == '/etc/sysconfig/existing.xml':
                continue
            keys = ('mode', 'uid', 'gid', 'attrs') + (() if stat.S_ISDIR(row['mode']) else ('bytes', 'sha256', 'mtime'))
            self.assertEqual({k: after[path][k] for k in keys}, {k: row[k] for k in keys}, path)
        added = set(after) - set(old)
        self.assertEqual(added, {
            '/priv-app/GmsCore', '/priv-app/GmsCore/GmsCore.apk', '/app', '/app/Sync', '/app/Sync/Sync.apk', '/app/Plain',
            '/app/Plain/Plain.apk', '/etc/permissions/privapp-google.xml', '/etc/init', '/etc/init/gapps.sh',
            '/overlay/GmsOverlay.apk', '/lib64', '/lib64/libjni.so', gapps.EXTRA_LIST})
        for path in added:
            row = after[path]
            self.assertEqual((row['uid'], row['gid'], row['mtime']), (0, 0, old['/etc/exact.conf']['mtime']), path)
            want = 0o40755 if path in ('/priv-app/GmsCore', '/app', '/app/Sync', '/app/Plain', '/etc/init', '/lib64') else (
                0o100755 if path.endswith('.sh') else 0o100644)
            self.assertEqual(row['mode'], want, path)
            kind = ('vendor_overlay_file' if path.startswith('/overlay') else
                    'system_lib_file' if path.startswith('/lib64') else 'system_file')
            self.assertEqual(label(row), digest('u:object_r:%s:s0' % kind), path)
        member = self.files['system/product/priv-app/GmsCore/GmsCore.apk']
        self.assertEqual((after['/priv-app/GmsCore/GmsCore.apk']['bytes'], after['/priv-app/GmsCore/GmsCore.apk']['sha256']),
                         (len(member), fix.sha(member)))
        # A file of the same name is replaced, as cp in the installer does.
        self.assertEqual(after['/etc/sysconfig/existing.xml']['sha256'], fix.sha(self.files['system/product/etc/sysconfig/existing.xml']))
        self.assertEqual(report['filesystems']['product']['files_replaced'], ['/etc/sysconfig/existing.xml'])
        # The check Android makes at start-up found two gaps and closed them. An app outside
        # priv-app counts only when it shares its user. A permission that is not the platform's does not count.
        self.assertEqual(report['permission_check']['product']['added_to_extra_list'],
                         {'com.google.android.gms': [TWO], 'com.google.sync': [ONE]})
        self.assertEqual(report['permission_check']['product']['privileged_apps'], 2)
        self.assertEqual(report['permission_check']['system_ext']['added_to_extra_list'], {})
        extra = gapps.read_files(fix.load_ext(), fs, {gapps.EXTRA_LIST})[gapps.EXTRA_LIST]
        self.assertEqual(gapps.listed([extra])[0], {('com.google.android.gms', TWO), ('com.google.sync', ONE)})
        # system_ext: the setup wizard goes in and the one it replaces goes out, with its folder.
        new_ext = (folder / 'system_ext_b.img').read_bytes()
        after, _ = self.contents(new_ext, 'system_ext')
        self.assertIn('/priv-app/SetupWizard/SetupWizard.apk', after)
        self.assertFalse([p for p in after if p.startswith('/priv-app/Provision')])
        self.assertNotIn(gapps.EXTRA_LIST, after)
        self.assertEqual(report['filesystems']['system_ext']['removed'],
                         ['/priv-app/Provision', '/priv-app/Provision/Provision.apk', '/priv-app/Provision/oat',
                          '/priv-app/Provision/oat/x.odex'])
        # The earlier repair of system_ext is still in it.
        self.assertIn(fix.ALLOW['package'].encode(), gapps.read_files(fix.load_ext(), self.top / 'look.fs', {
            '/etc/permissions/pdx256-ims-privapp.xml'})['/etc/permissions/pdx256-ims-privapp.xml'])
        # One table was signed, with the same key, and only two descriptors differ.
        self.assertEqual(report['signature'], {'vbmeta_system': dict(resigning_the_original_reproduces_it=True,
                                                                     descriptors_changed=['product', 'system_ext'])})
        self.assertEqual(report['chain']['covered']['product'], 'matches its AvbHashtreeDescriptor in vbmeta_system')
        for name in ('product', 'system_ext'):
            verify = subprocess.run([sys.executable, '-I', str(fix.AVBTOOL), 'verify_image', '--image',
                                     str(self.rename(folder, name))], capture_output=True, text=True,
                                    env=dict(os.environ, PATH=str(self.top / 'bin') + ':' + base.PATH))
            self.assertEqual(verify.returncode, 0, verify.stderr)
        self.assertNotIn(str(Path.home()), (folder / 'README.txt').read_text())
        self.assertNotIn('VelvetTitan', (folder / 'manifest.json').read_text())
        self.assertNotIn('addon.d', (folder / 'manifest.json').read_text())

    def rename(self, folder, name):
        target = self.top / 'verify' / (name + '.img')
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(folder / (name + '_b.img'), target)
        return target

    def test_the_flash_script_resizes_the_two_partitions_then_writes(self):
        report, folder = self.make()
        manifest = dict(super_bytes=report['super_bytes'], images=report['all_images'])
        sizes = {n: r['bytes'] for n, r in manifest['images'].items()}
        was = {'partition-size:%s_b' % n: hex(len(self.before[n])) for n in ('product', 'system_ext')}
        run = phone.PackageTest.phone(self, folder, manifest, **was)
        code, out, log = run('check')
        self.assertEqual((code, log), (0, []), out)
        self.assertIn('to be resized: product_b system_ext_b', out)
        code, out, log = run('flash')
        self.assertEqual(code, 0, out)
        self.assertEqual((self.tool / 'resized').read_text().split('\n')[:-1],
                         ['product_b %d after 0 writes' % sizes['product'], 'system_ext_b %d after 0 writes' % sizes['system_ext']])
        self.assertEqual([line.split()[0] for line in log],
                         ['odm_b', 'product_b', 'system_b', 'system_ext_b', 'vbmeta_system_b', 'vbmeta_b'])
        self.assertFalse((self.tool / 'other').exists())

    def test_a_package_for_another_android_or_with_unknown_content_is_refused(self):
        for change, text in (({'build.prop': b'arch=arm64\nversion=35\nversion_nice=15\n'}, 'the package is for Android 15'),
                             ({'build.prop': b'arch=x86_64\nversion=36\n'}, 'not arm64'),
                             ({'system/vendor/app/X.apk': b'x'}, 'has no place for: system/vendor/app/X.apk'),
                             ({'system/product/app/A B/x.apk': b'x'}, 'characters this tool does not handle'),
                             ({'system/product/priv-app/Bad/Bad.apk': b'not an apk'}, 'not a readable APK'),
                             ({'system/product/overlay': b'now a file'}, '/overlay exists in the image and is not a plain file')):
            package = self.zip('other.zip', dict(self.files, **change))
            with self.assertRaisesRegex(gapps.Stop, text):
                self.make(package, dry_run=True)
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith('gapps-')], [])

    def test_a_wrong_passphrase_saves_nothing(self):
        os.environ['PDX_TEST_PASSPHRASE'] = 'wrong'
        try:
            with self.assertRaises(Exception):
                self.make()
        finally:
            os.environ['PDX_TEST_PASSPHRASE'] = 'correct horse'
        self.assertEqual(list(self.root.glob(gapps.OUT_PREFIX + '*')), [])


class PiecesTest(unittest.TestCase):
    def test_manifests_in_both_encodings(self):
        for utf8 in (False, True):
            got = gapps.apk_summary(io.BytesIO(apk('org.example.app', [ONE, PLAIN], 'org.shared', [(TWO, 3)], utf8=utf8)))
            self.assertEqual(got, dict(package='org.example.app', shared='org.shared', uses=[ONE, PLAIN], declares={TWO: 3}))
        self.assertEqual(gapps.privileged({'a': 0x12, 'b': 3, 'c': 2, 'd': 0, 'e': 0x22, 'f': 0x10 | 0x200 | 2}), {'a', 'b', 'f'})
        with self.assertRaisesRegex(gapps.Stop, 'not a compiled manifest'):
            gapps.axml(b'<manifest/>' + bytes(16))

    def test_label_rules_are_read_like_the_phone_reads_them(self):
        labels = gapps.Labels([RULES, OWN_RULES, b'/product/gone(/.*)?  <<none>>\n/product/etc/bad[  x\n'])
        find = labels.find
        self.assertEqual(find('/product', 'dir'), 'u:object_r:system_file:s0')
        self.assertEqual(find('/product/overlay/A.apk', 'file'), 'u:object_r:vendor_overlay_file:s0')     # the later rule wins
        self.assertEqual(find('/product/etc/exact.conf', 'file'), 'u:object_r:exact_file:s0')            # an exact name wins
        self.assertEqual(find('/product/etc/exactXconf', 'file'), 'u:object_r:system_file:s0')           # the dot was escaped
        self.assertEqual(find('/system_ext/etc/only-folders/x', 'dir'), 'u:object_r:folder_file:s0')
        self.assertEqual(find('/system_ext/etc/only-folders/x', 'file'), 'u:object_r:system_file:s0')    # the rule is for folders
        self.assertIsNone(find('/product/gone/x', 'file'))
        self.assertIsNone(find('/vendor/x', 'file'))

    def test_growing_also_makes_room_for_new_entries(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            fs = Path(temp) / 'small.fs'
            base.run('mke2fs', '-q', '-t', 'ext4', '-O', '^has_journal,^resize_inode,^flex_bg,^64bit,^metadata_csum,uninit_bg',
                     '-m', '0', '-b', '4096', '-I', '256', '-N', '16', fs, '256')
            first, grown = gapps.grow(fs, 4, 40)
            self.assertLess(first['free_inodes'], 40)
            self.assertGreaterEqual(grown['free_inodes'], 48)
            self.assertEqual(grown['blocks'] * 4096, fs.stat().st_size)
            again, same = gapps.grow(fs, 4, 40)                # enough room now: nothing changes
            self.assertEqual(again, same)
            first, grown = gapps.grow(fs, 5000, 1)
            self.assertGreaterEqual(grown['free_blocks'], 5000 + gapps.SPARE_BLOCKS)
            self.assertLess(grown['blocks'] - first['blocks'], 5000 + 2 * gapps.SPARE_BLOCKS)

    def test_only_listed_permissions_pass(self):
        lists, broken = gapps.listed([allow('a.b', ONE), b'<permissions><privapp-permissions package="a.b">'
                                      b'<deny-permission name="%s"/></privapp-permissions></permissions>' % TWO.encode(), b'<broken'])
        self.assertEqual((lists, broken), ({('a.b', ONE), ('a.b', TWO)}, 1))
        with self.assertRaisesRegex(gapps.Stop, 'unexpected characters'):
            gapps.extra_list({'a.b"><x': [ONE]})


if __name__ == '__main__':
    unittest.main()
