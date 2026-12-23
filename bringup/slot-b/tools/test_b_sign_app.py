#!/usr/bin/env python3
"""Tests for b_sign_app.py on stand-in images, stand-in keys and a stand-in phone.

    python3 -I tools/test_b_sign_app.py

Needs what test_b_gapps.py needs. With APKSIG_JAR set to Android's apksig library and
a Java compiler on the PATH, the signatures are also checked by Android's own verifier.
"""
import hashlib
import hmac
import io
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import b_gapps as gapps
import b_policy_fix as fix
import b_sign_app as tool
import test_b_fastboot_pkg as phone
import test_b_gapps as gt
import test_b_policy_fix as base

REPO = HERE.parent
RULE = b'user=_app seinfo=platform name=com.qti.phone domain=vendor_qtelephony type=app_data_file levelFrom=all\n'
APP_LABEL = 'u:object_r:special_app_file:s0'
MISSING = [t for t in ('openssl', 'mke2fs', 'e2fsck', 'debugfs', 'resize2fs') if not shutil.which(t, path=base.PATH)]

JAVA = '''import com.android.apksig.ApkVerifier;
import java.io.File;
import java.security.MessageDigest;
import java.security.cert.X509Certificate;
public class Check {
  public static void main(String[] a) throws Exception {
    ApkVerifier.Result r = new ApkVerifier.Builder(new File(a[0])).setMinCheckedPlatformVersion(Integer.parseInt(a[1])).build().verify();
    StringBuilder s = new StringBuilder();
    for (X509Certificate c : r.getSignerCertificates())
      for (byte b : MessageDigest.getInstance("SHA-256").digest(c.getEncoded())) s.append(String.format("%02x", b));
    System.out.println(r.isVerified() + " " + r.isVerifiedUsingV2Scheme() + " " + r.isVerifiedUsingV3Scheme() + " " + s);
  }
}
'''


def identity(top, name, bits=2048):
    key, cert = top / (name + '.pem'), top / (name + '.x509.pem')
    base.run('openssl', 'req', '-x509', '-newkey', 'rsa:%d' % bits, '-nodes', '-keyout', key, '-out', cert, '-days', '3',
             '-subj', '/CN=stand-in ' + name)
    return key, tool.der_of(cert.read_bytes())


def signed(data, who):
    return tool.sign_apk(data, who[1], tool.key_signer(who[0]))


def make_image(top, name, files, blocks, salt, labels=None):
    """An ext4 image sealed like the installed ones. labels: {path: label}, others get a default."""
    src = top / ('src-' + name)
    for path, data in files.items():
        (src / path[1:]).parent.mkdir(parents=True, exist_ok=True)
        (src / path[1:]).write_bytes(data)
    fs = top / (name + '.fs')
    base.run('mke2fs', '-q', '-t', 'ext4', '-O', '^has_journal', '-b', '4096', '-I', '256', '-N', '96', '-d', src, fs, str(blocks))
    if labels is not None:
        paths = {'/', '/lost+found'}
        for path in files:
            while path:
                paths.add(path)
                path = path.rsplit('/', 1)[0]
        lines = []
        for n, path in enumerate(sorted(paths)):
            blob = top / ('lab-%s-%d' % (name, n))
            blob.write_bytes(labels.get(path, 'u:object_r:system_file:s0').encode() + b'\0')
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


@unittest.skipIf(MISSING, 'needs ' + ' '.join(MISSING))
class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='test-signapp-')
        top = cls.top = Path(cls.temp.name)
        (top / 'bin').mkdir()
        cls.fec = top / 'bin/fec'
        cls.fec.write_text(base.FEC)
        cls.fec.chmod(0o755)
        cls.avb_key = top / 'avb.pem'
        base.run('openssl', 'genrsa', '-out', cls.avb_key, '4096')
        cls.platform, cls.test, cls.sony = (identity(top, n) for n in ('platform', 'testplatform', 'sony'))
        cls.pin, tool.TEST_PLATFORM = tool.TEST_PLATFORM, fix.sha(cls.test[1])
        cls.plain = gt.apk(tool.PACKAGE, ['android.permission.MODIFY_AUDIO_ROUTING'], 'android.uid.qtiphone', padding=150000)
        cls.app = signed(cls.plain, cls.test)
        mac = ('<?xml version="1.0" encoding="utf-8"?><policy><signer signature="%s"><seinfo value="platform"/></signer>'
               '<signer signature="00ff"><seinfo value="media"/></signer></policy>' % cls.platform[1].hex()).encode()
        cls.system = make_image(top, 'system', {
            '/system/etc/selinux/plat_mac_permissions.xml': mac,
            '/system/framework/framework-res.apk': signed(gt.apk('android'), cls.platform)}, 256, 'e1')
        cls.vendor = make_image(top, 'vendor', {
            '/etc/selinux/vendor_mac_permissions.xml': b'<policy></policy>',
            '/app/CneApp/CneApp.apk': signed(gt.apk('com.qualcomm.qti.cne'), cls.sony)}, 256, 'e2')
        cls.files = {tool.TARGET: cls.app, '/app/Other.apk': os.urandom(50000),
                     '/app/QtiTelephonyService/oat/arm64/QtiTelephonyService.odex': b'compiled',
                     '/etc/selinux/system_ext_seapp_contexts': b'# rules\n' + RULE,
                     '/priv-app/ims/ims.apk': signed(gt.apk('org.codeaurora.ims'), cls.sony)}
        # The PC folder: key folder and the kit stand-ins on sys.path.
        root = cls.root = top / 'xperia-265'
        (root / 'vault').mkdir(parents=True)
        (top / 'fake').mkdir()
        (top / 'fake/keys546.py').write_text(base.KEYS)
        for folder in (REPO / 'port/installer/r571', REPO / 'port/boot/r576', top / 'fake'):
            sys.path.insert(0, str(folder))
        import make576
        files = {'avb.enc.pem': cls.avb_key.read_bytes(), 'avb.x509.pem': b'unused certificate',
                 'platform.enc.pem': cls.platform[0].read_bytes(), 'platform.x509.pem': (top / 'platform.x509.pem').read_bytes()}
        for name, data in files.items():
            (root / 'vault' / name).write_bytes(data)
        body = dict(schema='test-vault', roles=dict(avb=4096, platform=2048),
                    keys=dict(avb=dict(role='avb', bits=4096), platform=dict(role='platform', bits=2048)),
                    files={n: hashlib.sha256(d).hexdigest() for n, d in files.items()})
        mac = hmac.new(b'correct horse', json.dumps(body, sort_keys=True).encode(), hashlib.sha256).hexdigest()
        (root / 'vault/manifest.json').write_text(json.dumps(dict(body=body, hmac_sha256=mac)))
        cls.kit = types.SimpleNamespace(make=make576, avb=make576.avb, super_bytes=64 << 20, logical=('system', 'system_ext', 'vendor'))
        cls.base = cls.image_set('roomy', cls.files, 1024)

    @classmethod
    def image_set(cls, tag, files, blocks, name=None):
        """A finished set as b_gapps.py leaves it: images, SHA256SUMS and manifest.json."""
        top = cls.top / tag
        (top / 'bin').mkdir(parents=True)
        shutil.copy(cls.fec, top / 'bin/fec')
        sealed = make_image(top, 'system_ext', files, blocks, 'cd', {tool.TARGET: APP_LABEL})
        table = top / 'vbmeta_system.img'
        base.run(sys.executable, '-I', fix.AVBTOOL, 'make_vbmeta_image', '--algorithm', 'SHA256_RSA4096', '--key', cls.avb_key,
                 '--flags', '0', '--rollback_index', '1788220800', '--rollback_index_location', '0', '--padding_size', '65536',
                 '--include_descriptors_from_image', cls.system, '--include_descriptors_from_image', sealed, '--output', table)
        folder = cls.root / (name or tool.BASE_PREFIX + tag)
        folder.mkdir()
        sums = ''
        for part, path in (('system', cls.system), ('system_ext', sealed), ('vendor', cls.vendor), ('vbmeta_system', table)):
            shutil.copyfile(path, folder / (part + '_b.img'))
            sums += '%s  %s_b.img\n' % (tool.file_sha(path), part)
        (folder / 'SHA256SUMS').write_text(sums)
        (folder / 'manifest.json').write_text(json.dumps(dict(status='built')))
        return folder

    @classmethod
    def tearDownClass(cls):
        tool.TEST_PLATFORM = cls.pin
        cls.temp.cleanup()

    def make(self, folder=None, passphrase='correct horse', **kw):
        os.environ.pop('PDX_TEST_PASSPHRASE', None)
        if passphrase:
            os.environ['PDX_TEST_PASSPHRASE'] = passphrase
        quiet = fix.say
        tool.say = gapps.say = fix.say = lambda *a: self.lines.append(' '.join(map(str, a)))
        try:
            return tool.build(self.kit, self.root, str(folder or self.base), str(self.fec), **kw)
        finally:
            tool.say = gapps.say = fix.say = quiet

    def setUp(self):
        self.lines = []
        for old in self.root.glob(tool.OUT_PREFIX + '*'):
            shutil.rmtree(old)

    def contents(self, image):
        rec, tree = fix.recipe(self.kit.avb, image, 'system_ext')
        fs = self.top / 'look.fs'
        fs.write_bytes(image[:rec['data_bytes']])
        subprocess.run(['e2fsck', '-fn', str(fs)], check=True, capture_output=True)
        ext = fix.load_ext()
        return gapps.inventory(ext, fs), gapps.read_files(ext, fs, {tool.TARGET})[tool.TARGET], tree

    def refused(self, text, **kw):
        with self.assertRaises(fix.Stop) as caught:
            self.make(**kw)
        self.assertIn(text, str(caught.exception))
        self.assertEqual(list(self.root.glob(tool.OUT_PREFIX + '*')), [])


class SignatureTest(Fixture):
    def test_round_trip_keeps_every_byte_of_the_content(self):
        found = tool.read_signature(self.app)
        self.assertEqual({k: [(r['cert'], r['checked']) for r in v] for k, v in found.items()},
                         {2: [(self.test[1], True)], 3: [(self.test[1], True)]})
        new = signed(self.app, self.platform)
        self.assertEqual(tool.check_signed(self.app, new, self.platform[1]), (2, []))
        a, b = tool.split(self.plain), tool.split(new)
        self.assertEqual((a['entries'], a['directory']), (b['entries'], b['directory']))
        self.assertEqual(len(tool.split(self.plain)['pairs']), 0)
        self.assertEqual([i for i, _ in b['pairs']], [tool.V2, tool.V3, tool.PADDING])
        self.assertEqual((len(new) - len(self.plain)) % 4096, 0)

    def test_signing_twice_gives_the_same_file(self):
        self.assertEqual(signed(self.app, self.platform), signed(signed(self.app, self.platform), self.platform))

    def test_a_changed_byte_anywhere_is_noticed(self):
        new = signed(self.plain, self.platform)
        parts = tool.split(new)
        spots = [10, len(parts['entries']) + 40, len(new) - len(parts['end']) - 5, len(new) - 2]
        for spot in spots:
            bad = bytearray(new)
            bad[spot] ^= 1
            with self.assertRaises(fix.Stop, msg=spot):
                tool.read_signature(bytes(bad))

    def test_a_signature_by_another_key_is_noticed(self):
        other = identity(self.top, 'other')
        forged = tool.sign_apk(self.plain, self.platform[1], tool.key_signer(other[0]))
        with self.assertRaises(fix.Stop):
            tool.read_signature(forged)
        with self.assertRaises(fix.Stop):
            tool.check_signed(self.plain, signed(self.plain, other), self.platform[1])

    def test_a_large_key_signs_with_sha512(self):
        big = identity(self.top, 'big', 4096)
        new = signed(self.plain, big)
        value = dict(tool.split(new)['pairs'])[tool.V3]
        self.assertEqual([a for a, _ in tool.signers(value, 3)[0]['signatures']], [0x0104])
        tool.check_signed(self.plain, new, big[1])

    def test_an_unsigned_or_odd_archive(self):
        self.assertEqual(tool.read_signature(self.plain), {})
        with self.assertRaises(fix.Stop):
            tool.split(b'not a zip')
        with self.assertRaises(fix.Stop):
            tool.split(self.plain + b'trailing')
        commented = io.BytesIO()
        with zipfile.ZipFile(commented, 'w') as z:
            z.writestr('AndroidManifest.xml', b'x' * 10)
            z.comment = b'a comment'
        new = signed(commented.getvalue(), self.platform)
        tool.check_signed(commented.getvalue(), new, self.platform[1])

    def test_a_certificate_may_be_pem_or_der(self):
        pem = (self.top / 'platform.x509.pem').read_bytes()
        self.assertEqual(tool.der_of(pem), self.platform[1])
        self.assertEqual(tool.der_of(self.platform[1]), self.platform[1])
        with self.assertRaises(fix.Stop):
            tool.der_of(b'neither')

    def test_dumpsys_digits_are_javas(self):
        # Arrays.hashCode over signed bytes, as android.content.pm.Signature.hashCode does.
        self.assertEqual(tool.dumpsys(b''), '1')
        self.assertEqual(tool.dumpsys(b'\x01\xff'), '%x' % ((31 * (31 + 1) - 1) & 0xffffffff))

    @unittest.skipUnless(os.environ.get('APKSIG_JAR') and shutil.which('javac'), 'APKSIG_JAR not set')
    def test_androids_own_verifier_agrees(self):
        work = self.top / 'java'
        work.mkdir()
        (work / 'Check.java').write_text(JAVA)
        jar = os.environ['APKSIG_JAR']
        subprocess.run(['javac', '-cp', jar, '-d', str(work), str(work / 'Check.java')], check=True, capture_output=True)
        for who in (self.platform, identity(self.top, 'big2', 4096)):
            path = work / 'signed.apk'
            path.write_bytes(signed(self.app, who))
            for sdk in ('24', '28', '36'):
                out = subprocess.run(['java', '-cp', '%s:%s' % (work, jar), 'Check', str(path), sdk], check=True,
                                     capture_output=True, text=True).stdout.split()
                self.assertEqual(out, ['true', 'true' if sdk == '24' else 'false', 'true', fix.sha(who[1])], sdk)
            bad = bytearray(path.read_bytes())
            bad[20] ^= 1
            path.write_bytes(bad)
            out = subprocess.run(['java', '-cp', '%s:%s' % (work, jar), 'Check', str(path), '28'], check=True,
                                 capture_output=True, text=True).stdout.split()
            self.assertEqual(out[0], 'false')


class BuildTest(Fixture):
    def test_dry_run_saves_nothing_and_needs_no_passphrase(self):
        def no_unlock(*a):
            raise AssertionError('a dry run must not unlock a key')
        report, folder = self.make(dry_run=True, passphrase=None, unlock=no_unlock)
        self.assertIsNone(folder)
        self.assertEqual(report['status'], 'dry_run_passed')
        self.assertIsNone(report['app']['sha256_after'])
        self.assertEqual(list(self.root.glob(tool.OUT_PREFIX + '*')), [])
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith('signapp-')], [])
        text = '\n'.join(self.lines)
        self.assertIn('DRY RUN PASSED', text)
        self.assertIn('key module | _verify(', text)
        self.assertIn('rule | system_ext/etc/selinux/system_ext_seapp_contexts: ' + RULE.decode().strip(), text)
        self.assertRegex(text, r'also \| vendor +com\.qualcomm\.qti\.cne +signer [0-9a-f]{16} \(dumpsys [0-9a-f]+\), another key, seinfo default')
        self.assertRegex(text, r'also \| system_ext +org\.codeaurora\.ims .*seinfo default')

    def test_the_app_gets_the_platform_signature_and_nothing_else_changes(self):
        report, folder = self.make()
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ['README.txt', 'SHA256SUMS', 'flash-b.sh', 'manifest.json', 'system_ext_b.img', 'undo',
                          'vbmeta_system_b.img'])
        self.assertEqual(sorted(p.name for p in (folder / 'undo').iterdir()),
                         ['SHA256SUMS', 'flash-b.sh', 'system_ext_b.img', 'vbmeta_system_b.img'])
        for where in (folder, folder / 'undo'):
            subprocess.run(['sha256sum', '--status', '-c', 'SHA256SUMS'], cwd=where, check=True)
        for name in ('system_ext_b.img', 'vbmeta_system_b.img'):
            self.assertEqual((folder / 'undo' / name).read_bytes(), (self.base / name).read_bytes())
        old_image, new_image = (self.base / 'system_ext_b.img').read_bytes(), (folder / 'system_ext_b.img').read_bytes()
        self.assertEqual(len(new_image), len(old_image))
        before, _, old_tree = self.contents(old_image)
        after, apk, new_tree = self.contents(new_image)
        self.assertEqual(set(after), set(before))
        for path, row in before.items():
            if path == tool.TARGET:
                continue
            keys = ('mode', 'uid', 'gid', 'attrs') + (() if stat.S_ISDIR(row['mode']) else ('bytes', 'sha256', 'mtime'))
            self.assertEqual({k: after[path][k] for k in keys}, {k: row[k] for k in keys}, path)
        old, new = before[tool.TARGET], after[tool.TARGET]
        self.assertEqual({k: new[k] for k in ('mode', 'uid', 'gid', 'attrs')}, {k: old[k] for k in ('mode', 'uid', 'gid', 'attrs')})
        self.assertEqual(dict(new['attrs'])[gapps.SELINUX], hashlib.sha256(APP_LABEL.encode() + b'\0').digest())
        self.assertEqual(new['mtime'], old['mtime'] + 1)
        found = tool.read_signature(apk)
        self.assertEqual({k: [(r['cert'], r['checked']) for r in v] for k, v in found.items()},
                         {2: [(self.platform[1], True)], 3: [(self.platform[1], True)]})
        self.assertEqual(tool.split(apk)['entries'], tool.split(self.app)['entries'])
        self.assertEqual(report['app']['sha256_after'], fix.sha(apk))
        self.assertEqual(report['app']['signer_after'], fix.sha(self.platform[1]))
        # The signed table: same signer, system's descriptor untouched, system_ext's is the new image's.
        make, avb = self.kit.make, self.kit.avb
        old_key, old_rows = make.meta((self.base / 'vbmeta_system_b.img').read_bytes())
        new_key, new_rows = make.meta((folder / 'vbmeta_system_b.img').read_bytes())
        self.assertEqual(new_key, old_key)
        names = lambda rows: {d.partition_name: d.encode() for d in rows if isinstance(d, avb.AvbHashtreeDescriptor)}
        self.assertEqual(names(new_rows)['system'], names(old_rows)['system'])
        self.assertEqual(names(new_rows)['system_ext'], new_tree.encode())
        self.assertNotEqual(new_tree.root_digest, old_tree.root_digest)
        self.assertTrue(report['signature']['resigning_the_original_reproduces_it'])
        readme = (folder / 'README.txt').read_text()
        self.assertIn(fix.sha((self.base / 'vbmeta_system_b.img').read_bytes()), readme)
        self.assertIn('signatures:[%s]' % tool.dumpsys(self.platform[1]), readme)
        self.assertNotIn('@', readme.replace('undo/', ''))
        self.assertEqual(json.loads((folder / 'manifest.json').read_text())['status'], 'built')

    def test_the_result_is_then_reported_as_done(self):
        _, folder = self.make()
        again = self.root / 'second'
        shutil.copytree(self.base, again)
        sums = ''
        for name in ('system_b.img', 'system_ext_b.img', 'vendor_b.img', 'vbmeta_system_b.img'):
            if (folder / name).exists():
                shutil.copyfile(folder / name, again / name)
            sums += '%s  %s\n' % (tool.file_sha(again / name), name)
        (again / 'SHA256SUMS').write_text(sums)
        try:
            report, out = self.make(folder=again, passphrase=None)
        finally:
            shutil.rmtree(again)
        self.assertEqual((report['status'], out), ('already_signed', None))
        self.assertEqual(len(list(self.root.glob(tool.OUT_PREFIX + '*'))), 1)

    def test_a_full_filesystem_grows_and_the_phone_script_resizes(self):
        files = dict(self.files, **{'/app/Fill.bin': os.urandom(380000)})
        tight = self.image_set('tight', files, 200)
        try:
            report, folder = self.make(folder=tight)
            old, new = (tight / 'system_ext_b.img').stat().st_size, (folder / 'system_ext_b.img').stat().st_size
            self.assertGreater(new, old)
            self.assertGreater(report['filesystem']['blocks_after'], report['filesystem']['blocks_before'])
            _, apk, _ = self.contents((folder / 'system_ext_b.img').read_bytes())
            self.assertEqual(tool.read_signature(apk)[3][0]['cert'], self.platform[1])
            run, tool_dir = self.phone(folder, old)
            code, out, log = run(folder / 'flash-b.sh', 'flash')
            self.assertEqual(code, 0, out)
            self.assertIn('resizing | system_ext_b %d -> %d' % (old, new), out)
            self.assertEqual(log, ['system_ext_b ' + tool.file_sha(folder / 'system_ext_b.img'),
                                   'vbmeta_system_b ' + tool.file_sha(folder / 'vbmeta_system_b.img')])
            code, out, log = run(folder / 'undo/flash-b.sh', 'flash')
            self.assertEqual(code, 0, out)
            self.assertEqual(log[2:], ['system_ext_b ' + tool.file_sha(tight / 'system_ext_b.img'),
                                       'vbmeta_system_b ' + tool.file_sha(tight / 'vbmeta_system_b.img')])
            self.assertIn('partition-size:system_ext_b 0x%X' % old, (tool_dir / 'vars').read_text())
        finally:
            shutil.rmtree(tight)

    def phone(self, folder, size):
        tool_dir = self.top / 'fb'
        shutil.rmtree(tool_dir, ignore_errors=True)
        tool_dir.mkdir()
        (tool_dir / 'fastboot').write_text(phone.FASTBOOT)
        (tool_dir / 'fastboot').chmod(0o755)
        rows = {'is-userspace': 'yes', 'current-slot': 'b', 'partition-size:super': hex(self.kit.super_bytes),
                'partition-size:system_ext_b': hex(size), 'is-logical:system_ext_b': 'yes',
                'partition-size:vbmeta_system_b': hex(65536), 'partition-size:odm_a': '0x100000', 'is-logical:odm_a': 'yes',
                'snapshot-update-status': 'none'}
        (tool_dir / 'vars').write_text(''.join('%s %s\n' % kv for kv in rows.items()))

        def run(script, mode):
            r = subprocess.run(['bash', str(script), mode], capture_output=True, text=True,
                               env=dict(os.environ, FASTBOOT=str(tool_dir / 'fastboot')))
            log = (tool_dir / 'log').read_text().split('\n')[:-1] if (tool_dir / 'log').exists() else []
            return r.returncode, r.stdout, log
        return run, tool_dir

    def test_the_phone_script_checks_and_writes_two_partitions(self):
        _, folder = self.make()
        size = (folder / 'system_ext_b.img').stat().st_size
        run, _ = self.phone(folder, size)
        code, out, log = run(folder / 'flash-b.sh', 'check')
        self.assertEqual((code, log), (0, []), out)
        code, out, log = run(folder / 'flash-b.sh', 'flash')
        self.assertEqual(code, 0, out)
        self.assertEqual([line.split()[0] for line in log], ['system_ext_b', 'vbmeta_system_b'])
        with open(folder / 'system_ext_b.img', 'r+b') as f:
            f.seek(1080)
            byte = f.read(1)
            f.seek(1080)
            f.write(bytes([byte[0] ^ 1]))
        code, out, log = run(folder / 'flash-b.sh', 'flash')
        self.assertEqual((code, len(log)), (1, 2), out)

    def test_wrong_passphrase_builds_nothing(self):
        with self.assertRaises(ValueError):
            self.make(passphrase='wrong')
        self.assertEqual(list(self.root.glob(tool.OUT_PREFIX + '*')), [])
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith('signapp-')], [])

    def test_only_the_public_test_key_is_replaced(self):
        saved, tool.TEST_PLATFORM = tool.TEST_PLATFORM, '00' * 32
        try:
            self.refused('a key this tool does not replace', dry_run=True)
        finally:
            tool.TEST_PLATFORM = saved

    def test_the_key_folder_must_hold_the_systems_platform_key(self):
        saved = tool.vault_public
        tool.vault_public = lambda kit, root, role=tool.ROLE: (self.sony[1], 2048)
        try:
            self.refused('not signed with the platform key in your key folder', dry_run=True)
        finally:
            tool.vault_public = saved

    def test_the_system_must_call_that_key_platform(self):
        saved = tool.mac_rows
        tool.mac_rows = lambda texts: {}
        try:
            self.refused('does not give apps signed with your platform key', dry_run=True)
        finally:
            tool.mac_rows = saved

    def test_a_system_that_trusts_the_test_key_is_named(self):
        saved = tool.mac_rows
        tool.mac_rows = lambda texts: {**saved(texts), self.test[1]: 'platform'}
        try:
            self.refused('treats Android\'s public test key as its platform key', dry_run=True)
        finally:
            tool.mac_rows = saved

    def test_a_changed_image_file_is_refused(self):
        copy = self.root / 'changed'
        shutil.copytree(self.base, copy)
        with open(copy / 'system_b.img', 'r+b') as f:
            f.seek(5000)
            f.write(b'\x01')
        try:
            self.refused('is not the file the set was built with', folder=copy, dry_run=True)
        finally:
            shutil.rmtree(copy)

    def test_the_kit_must_unlock_the_key_where_expected(self):
        keys = self.kit.make.keys
        saved = keys._verify
        keys._verify = lambda *a: dict(role=a[2], bits=a[3])
        try:
            self.refused('did not unlock the platform key where expected')
        finally:
            keys._verify = saved
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith('signapp-')], [])


if __name__ == '__main__':
    unittest.main()
