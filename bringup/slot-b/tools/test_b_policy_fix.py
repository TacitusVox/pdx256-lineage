#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Host tests for b_policy_fix.py on a miniature of slot B.

Builds a small ext4 odm image with a trimmed precompiled policy, seals and signs it
with a throwaway key, and runs the repair on it. The "fec" tool and the key vault are
stand-ins. The phone script runs against two ordinary files in place of the phone's
storage. No phone, no firmware, no real key.

    python3 -I tools/test_b_policy_fix.py
"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import b_policy_fix as fix  # noqa: E402
import policy_gate as gate  # noqa: E402
import test_policy_gate as mini  # noqa: E402

REPO = HERE.parent
TOOLS = ('secilc', 'openssl', 'mke2fs', 'e2fsck')
PATH = '/usr/sbin:/usr/bin:/sbin:/bin'
MISSING = [t for t in TOOLS if not shutil.which(t, path=PATH)]

FEC = r'''#!/usr/bin/env python3
# Stand-in for Android's fec. Deterministic bytes of the right shape, not real parity.
import hashlib, struct, sys
a = sys.argv[1:]
size = lambda n: 4096 * (1 + n // (4096 * 64))
if a[0] == '--print-fec-size':
    print(size(int(a[1])))
elif a[0] == '--encode':
    data = open(a[3], 'rb').read()
    n = size(len(data))
    seed = hashlib.sha256(data).digest()
    body = (seed * (n // 32 + 1))[:n]
    open(a[4], 'wb').write(body + struct.pack('<LLLLLQ32s', 0xfecfecfe, 0, 60, int(a[2]), n, len(data), seed))
else:
    sys.exit(2)
'''

KEYS = r'''# Stand-in for the held-back keys546.py. Same calls as make576.build() makes.
import contextlib, hashlib, hmac, json, os, tempfile
from pathlib import Path
VAULT, MANIFEST, SCHEMA = 'vault', 'manifest.json', 'test-vault'
def _directory(path, *_): assert Path(path).is_dir()
def _read(path, limit=1 << 20): return Path(path).read_bytes()
def _mac(body, password): return hmac.new(password, json.dumps(body, sort_keys=True).encode(), hashlib.sha256).hexdigest()
def _ask(_again, _say, check):
    password = os.environ['PDX_TEST_PASSPHRASE'].encode()
    if not check(password): raise ValueError('wrong_passphrase')
    return password
def _tmpfs(): return tempfile.gettempdir()
@contextlib.contextmanager
def _program(_folder, _unused): yield '/usr/bin/openssl', None
def _verify(_ssl, folder, role, bits, _cert, enc, _password, _again):
    (Path(folder) / (role + '.pem')).write_bytes(enc)
    return dict(role=role, bits=bits)
'''


LIST = b'''<?xml version="1.0" encoding="utf-8"?>
<!-- test list -->
<permissions>
    <privapp-permissions package="org.codeaurora.ims">
        <permission name="android.permission.READ_PHONE_STATE"/>
    </privapp-permissions>
</permissions>
'''


def run(*cmd, **kw):
    env = dict(os.environ, PATH=kw.pop('path', PATH))
    return subprocess.run(list(map(str, cmd)), check=True, capture_output=True, env=env, **kw)


def zipped(path, members):
    with zipfile.ZipFile(path, 'x', zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(members.items()):
            z.writestr(name, data)
    return path


@unittest.skipIf(MISSING, 'needs ' + ' '.join(MISSING))
class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='test-policyfix-')
        top = cls.top = Path(cls.temp.name)
        (top / 'bin').mkdir()
        cls.fec = top / 'bin/fec'
        cls.fec.write_text(FEC)
        cls.fec.chmod(0o755)
        cls.key = top / 'avb.pem'
        run('openssl', 'genrsa', '-out', cls.key, '4096')
        # Policy: unedited sources compile like init. The merged tree carries the trimmed compile.
        good, bad = mini.files(False), mini.files(True)
        # The kit also leaves a comment where a grant had no remainder, and a blank line.
        # A grant that lost some permissions comes back under its own names, without a mark.
        bad['SYSTEM/etc/selinux/plat_sepolicy.cil'] += (
            b'; pdx256 r544 grant disjoint remainder is empty\n\n'
            b'(allow kernel default_prop (file (getattr read)))\n')
        good['SYSTEM/etc/selinux/plat_sepolicy.cil'] += b'(allow kernel default_prop (file (getattr read write)))\n'
        cls.framework = zipped(top / 'framework.zip', {k: v for k, v in good.items() if k.startswith('SYSTEM/')})
        cls.device = zipped(top / 'device.zip', {k: v for k, v in good.items() if k.startswith('VENDOR/')})
        mini.write_tree(top / 'trimmed', bad)
        tree = gate.Tree.open(str(top / 'trimmed'))
        (top / 'w').mkdir()
        _, cls.old_policy = gate.compile_like_init(tree, shutil.which('secilc'), str(top / 'w'))
        tree.close()
        cls.merged = zipped(top / 'merged.zip', dict(bad, **{fix.MEMBER: cls.old_policy}))
        # Filesystem: the policy file plus bystanders that must survive untouched.
        src = top / 'odm'
        (src / 'etc/selinux').mkdir(parents=True)
        (src / 'etc/selinux/precompiled_sepolicy').write_bytes(cls.old_policy)
        (src / 'etc/selinux/odm_sepolicy.cil').write_bytes(b'(type bystander)\n' * 4000)
        (src / 'etc/build.prop').write_bytes(b'ro.odm.build.fingerprint=test\n')
        (src / 'lib').mkdir()
        (src / 'lib/blob.so').write_bytes(os.urandom(70000))
        fs = top / 'odm.ext4'
        run('mke2fs', '-q', '-t', 'ext4', '-O', '^has_journal', '-b', '4096', '-I', '256', '-d', src, fs, '256')
        sealed = top / 'odm_b.img'
        shutil.copyfile(fs, sealed)
        avb = [sys.executable, '-I', fix.AVBTOOL]
        with_fec = str(top / 'bin') + ':' + PATH
        run(*avb, 'add_hashtree_footer', '--partition_name', 'odm', '--partition_size', '0', '--hash_algorithm', 'sha256',
            '--salt', 'ab' * 32, '--fec_num_roots', '2', '--rollback_index', '7', '--rollback_index_location', '0',
            '--prop', 'com.android.build.odm.os_version:16', '--prop', 'com.android.build.odm.security_patch:2026-09-01',
            '--image', sealed, path=with_fec)
        vb = top / 'vbmeta_b.img'
        run(*avb, 'make_vbmeta_image', '--algorithm', 'SHA256_RSA4096', '--key', cls.key, '--flags', '0',
            '--rollback_index', '1788220800', '--rollback_index_location', '0', '--padding_size', '65536',
            '--prop', 'neighbour:stays', '--include_descriptors_from_image', sealed, '--output', vb)
        cls.image, cls.vbmeta = sealed.read_bytes(), vb.read_bytes()
        # A second partition for the permission entry, under its own signed table.
        src = top / 'system_ext'
        (src / 'etc/permissions').mkdir(parents=True)
        (src / 'etc/permissions/pdx256-ims-privapp.xml').write_bytes(LIST)
        (src / 'app').mkdir()
        (src / 'app/Other.apk').write_bytes(os.urandom(50000))
        fs = top / 'system_ext.ext4'
        run('mke2fs', '-q', '-t', 'ext4', '-O', '^has_journal', '-b', '4096', '-I', '256', '-d', src, fs, '128')
        (top / 'se').mkdir()
        sealed = top / 'se/system_ext.img'
        shutil.copyfile(fs, sealed)
        run(*avb, 'add_hashtree_footer', '--partition_name', 'system_ext', '--partition_size', '0',
            '--hash_algorithm', 'sha256', '--salt', 'cd' * 32, '--fec_num_roots', '2', '--rollback_index', '0',
            '--rollback_index_location', '0', '--prop', 'com.android.build.system_ext.os_version:16',
            '--image', sealed, path=with_fec)
        vbs = top / 'vbmeta_system_b.img'
        run(*avb, 'make_vbmeta_image', '--algorithm', 'SHA256_RSA4096', '--key', cls.key, '--flags', '0',
            '--rollback_index', '1788220800', '--rollback_index_location', '0', '--padding_size', '65536',
            '--include_descriptors_from_image', sealed, '--output', vbs)
        cls.image2, cls.vbmeta2 = sealed.read_bytes(), vbs.read_bytes()
        # The PC folder: packet, vault and the two kit stand-ins on sys.path.
        root = cls.root = top / 'xperia-265'
        (root / 'vault').mkdir(parents=True)
        packet = b'\x11' * 409600 + cls.image + b'\x22' * 8192 + cls.vbmeta + cls.image2 + cls.vbmeta2
        (root / 'packet.bin').write_bytes(packet)
        (top / 'fake').mkdir()
        (top / 'fake/keys546.py').write_text(KEYS)
        for folder in (REPO / 'port/installer/r571', REPO / 'port/boot/r576', top / 'fake'):
            sys.path.insert(0, str(folder))
        import make576
        enc, cert = cls.key.read_bytes(), b'unused certificate'
        (root / 'vault/avb.enc.pem').write_bytes(enc)
        (root / 'vault/avb.x509.pem').write_bytes(cert)
        body = dict(schema='test-vault', roles=dict(avb=4096), keys=dict(avb=dict(role='avb', bits=4096)),
                    files={'avb.enc.pem': hashlib.sha256(enc).hexdigest(), 'avb.x509.pem': hashlib.sha256(cert).hexdigest()})
        mac = hmac.new(b'correct horse', json.dumps(body, sort_keys=True).encode(), hashlib.sha256).hexdigest()
        (root / 'vault/manifest.json').write_text(json.dumps(dict(body=body, hmac_sha256=mac)))
        cls.kit = types.SimpleNamespace(
            make=make576, avb=make576.avb, packet='packet.bin', prefix_bytes=8192, layout='00' * 32,
            super_bytes=8 << 20, top_pin=fix.sha(cls.vbmeta),
            rows=dict(odm=(409600, 4 << 20, len(cls.image), fix.sha(cls.image)),
                      vbmeta=(409600 + len(cls.image) + 8192, 0, 65536, fix.sha(cls.vbmeta)),
                      system_ext=(409600 + len(cls.image) + 8192 + 65536, 5 << 20, len(cls.image2), fix.sha(cls.image2)),
                      vbmeta_system=(409600 + len(cls.image) + 8192 + 65536 + len(cls.image2), 0, 65536,
                                     fix.sha(cls.vbmeta2))))
        cls.pin = fix.INSTALLED_POLICY
        fix.INSTALLED_POLICY = fix.sha(cls.old_policy)
        cls.saved_hints = gate.TOOL_HINTS

    @classmethod
    def tearDownClass(cls):
        fix.INSTALLED_POLICY = cls.pin
        cls.temp.cleanup()

    def build(self, **kw):
        os.environ['PDX_TEST_PASSPHRASE'] = kw.pop('passphrase', 'correct horse')
        quiet, fix.say = fix.say, lambda *a: self.lines.append(' '.join(map(str, a)))
        try:
            return fix.build(self.kit, self.root, self.framework, self.device, self.merged,
                             shutil.which('secilc'), str(self.fec), **kw)
        finally:
            fix.say = quiet

    def setUp(self):
        self.lines = []
        for old in self.root.glob(fix.OUT_PREFIX + '*'):
            shutil.rmtree(old)


class BuildTest(Fixture):
    def test_dry_run_passes_and_saves_nothing(self):
        report, folder = self.build(dry_run=True)
        self.assertIsNone(folder)
        self.assertEqual(report['status'], 'dry_run_passed')
        self.assertEqual(list(self.root.glob(fix.OUT_PREFIX + '*')), [])
        self.assertEqual(report['policy']['denied_before'], ['virtual_face_prop', 'virtual_fingerprint_prop'])
        self.assertTrue(report['recipe']['reproduces_whole_image'])

    def test_full_build_changes_one_file_and_one_descriptor(self):
        report, folder = self.build()
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        fixed, top = (folder / 'fixed-odm_b.img').read_bytes(), (folder / 'fixed-vbmeta_b.img').read_bytes()
        self.assertEqual((folder / 'original-odm_b.img').read_bytes(), self.image)
        self.assertEqual((folder / 'original-vbmeta_b.img').read_bytes(), self.vbmeta)
        self.assertEqual((len(fixed), len(top)), (len(self.image), 65536))
        self.assertTrue(report['signature']['resigning_the_original_reproduces_it'])
        # The new image verifies under the new vbmeta with the public key of the old one.
        avb = self.kit.avb
        public, rows = self.kit.make.meta(top)
        self.assertEqual(public, self.kit.make.meta(self.vbmeta)[0])
        tree = [r for r in rows if isinstance(r, avb.AvbHashtreeDescriptor)][0]
        self.assertEqual(tree.root_digest.hex(), report['plan']['odm_b']['root_digest'])
        self.assertIn('neighbour', [r.key for r in rows if isinstance(r, avb.AvbPropertyDescriptor)])
        # Read the filesystem independently: only the policy file differs.
        ext, d = fix.load_ext(), __import__('delta537')
        size = report['recipe']['data_bytes']
        before, after = self.top / 'before.ext4', self.top / 'after.ext4'
        before.write_bytes(self.image[:size])
        after.write_bytes(fixed[:size])
        old, new = ext._inspect(before, {})[0][1], ext._inspect(after, {})[0][1]
        self.assertEqual(old.keys(), new.keys())
        self.assertEqual([k for k in old if old[k] != new[k]], [fix.INNER])
        policy = (folder / 'new-precompiled_sepolicy').read_bytes()
        self.assertEqual(new[fix.INNER][:2], (len(policy), hashlib.sha256(policy).digest()))
        self.assertEqual(new[fix.INNER][2:], old[fix.INNER][2:])
        for path in (before, after):
            path.unlink()
        del d

    def test_wrong_passphrase_builds_nothing(self):
        with self.assertRaises(Exception):
            self.build(passphrase='wrong')
        self.assertEqual(list(self.root.glob(fix.OUT_PREFIX + '*')), [])

    def test_a_different_installed_image_is_refused(self):
        rows = dict(self.kit.rows)
        self.kit.rows = dict(rows, odm=rows['odm'][:3] + ('0' * 64,))
        try:
            with self.assertRaisesRegex(fix.Stop, 'installed odm_b'):
                self.build(dry_run=True)
        finally:
            self.kit.rows = rows

    def test_policy_added_by_the_merge_outside_the_trimming_is_refused(self):
        bad = mini.files(True)
        bad['SYSTEM/etc/selinux/plat_sepolicy.cil'] += b'(type added_by_merge)\n'
        other = zipped(self.top / 'other.zip', dict(bad, **{fix.MEMBER: self.old_policy}))
        merged, self.__class__.merged = self.merged, other
        try:
            with self.assertRaisesRegex(fix.Stop, 'outside the trimming'):
                self.build(dry_run=True)
        finally:
            self.__class__.merged = merged
            other.unlink()

    def refused(self, extra, original=b''):
        tree = lambda cil: types.SimpleNamespace(
            has=lambda part, rel: (part, rel) == fix.CIL_FILES[0], read=lambda part, rel: cil)
        base = b'(type a)\n(allow a b (file (read write)))\n(allow a (c d) (file (read)))\n'
        try:
            fix.only_trimming(tree(base + original), tree(b'(type a)\n' + extra))
        except fix.Stop as exc:
            return str(exc)
        return None

    def test_only_the_three_shapes_of_trimming_are_accepted(self):
        self.assertIsNone(self.refused(b'(allow a b (file (read)))\n; note\n\n'))
        self.assertIsNone(self.refused(b'(allow a pdx256_r544_filter_0 (file (read write)))'
                                       b' (allow pdx256_r544_filter_1 b (file (write)))\n'))
        self.assertIsNone(self.refused(b'(allow a b (file (write))) ; trailing comment\n'))
        for extra in (b'(allow a b (file (read write)))\n(allow a b (file (read execute)))\n',   # a new permission
                      b'(allow a b (file (read)))\n(allow a e (file (read)))\n',                # another target
                      b'(allow a b (dir (read)))\n',                                             # another class
                      b'(allow a b (file (read))) (type sneaked)\n',                             # second statement
                      b'(allow a b (file (read)))\n(allow a b (file (read\n',                    # not a whole statement
                      b'(allow a (c d) (file (read)))\n(allow a (c) (file (read)))\n',           # not the same names
                      b'(allow a b (file ()))\n'):                                               # nothing granted
            self.assertIn('outside the trimming', self.refused(extra) or '', extra)

    def test_a_full_filesystem_is_reported(self):
        ext = fix.load_ext()
        fs = self.top / 'full.ext4'
        fs.write_bytes(self.image[:fix.recipe(self.kit.avb, self.image)[0]['data_bytes']])
        with tempfile.TemporaryDirectory() as work:
            with self.assertRaisesRegex(fix.Stop, 'free blocks'):
                fix.replace_file(fs, fix.INNER, os.urandom(4 << 20), work)
        fs.unlink()
        del ext

    def test_resign_rejects_another_key(self):
        other = self.top / 'other.pem'
        run('openssl', 'genrsa', '-out', other, '4096')
        tree = fix.recipe(self.kit.avb, self.image)[1]
        tree.root_digest = bytes(32)
        with self.assertRaisesRegex(fix.Stop, 'not the one that signed'):
            fix.resign(self.kit.make, self.vbmeta, tree, other)
        other.unlink()


class AllowlistTest(Fixture):
    def allow(self, **kw):
        os.environ['PDX_TEST_PASSPHRASE'] = 'correct horse'
        quiet, fix.say = fix.say, lambda *a: self.lines.append(' '.join(map(str, a)))
        try:
            return fix.build_allowlist(self.kit, self.root, str(self.fec), **kw)
        finally:
            fix.say = quiet

    def setUp(self):
        super().setUp()
        for old in self.root.glob('pdx256-allowlistfix-*'):
            shutil.rmtree(old)

    def test_the_entry_is_added_and_nothing_else(self):
        new = fix.add_allowlist(LIST)
        self.assertEqual(new.replace(
            b'    <privapp-permissions package="com.qualcomm.qti.telephonyservice">\n'
            b'        <permission name="android.permission.MODIFY_AUDIO_ROUTING"/>\n'
            b'    </privapp-permissions>\n', b''), LIST)
        with self.assertRaisesRegex(fix.Stop, 'already lists'):
            fix.add_allowlist(new)
        for bad in (b'<permissions><oops></permissions>', b'<other/>', b'not xml'):
            with self.assertRaises(fix.Stop):
                fix.add_allowlist(bad)

    def test_dry_run_and_full_build(self):
        report, folder = self.allow(dry_run=True)
        self.assertEqual((report['status'], folder), ('dry_run_passed', None))
        self.assertTrue(report['recipe']['reproduces_whole_image'])
        self.assertEqual(list(self.root.glob('allowlistfix-*')), [])
        report, folder = self.allow()
        names = sorted(p.name for p in folder.iterdir())
        self.assertEqual(names, ['fixed-system_ext_b.img', 'fixed-vbmeta_system_b.img', 'new-pdx256-ims-privapp.xml',
                                 'original-system_ext_b.img', 'original-vbmeta_system_b.img', 'phone-fix.sh', 'review.json'])
        fixed = (folder / 'fixed-system_ext_b.img').read_bytes()
        self.assertEqual((folder / 'original-system_ext_b.img').read_bytes(), self.image2)
        self.assertEqual(len(fixed), len(self.image2))
        ext = fix.load_ext()
        size = report['recipe']['data_bytes']
        before, after = self.top / 'b2.ext4', self.top / 'a2.ext4'
        before.write_bytes(self.image2[:size])
        after.write_bytes(fixed[:size])
        old, new = ext._inspect(before, {})[0][1], ext._inspect(after, {})[0][1]
        inner = '/etc/permissions/pdx256-ims-privapp.xml'
        self.assertEqual([k for k in old if old[k] != new[k]], [inner])
        self.assertEqual(fix.read_inner(ext, after, inner), fix.add_allowlist(LIST))
        before.unlink()
        after.unlink()
        script = (folder / 'phone-fix.sh').read_text()
        for line in ('node vbmeta_system_b 128', 'put fixed-system_ext_b.img "$SUPER"', 'ODM_START=%d' % ((5 << 20) // 4096),
                     'put original-vbmeta_system_b.img "$TOP"'):
            self.assertIn(line, script)
        self.assertNotIn('odm_b', script)
        public, rows = self.kit.make.meta((folder / 'fixed-vbmeta_system_b.img').read_bytes())
        self.assertEqual(public, self.kit.make.meta(self.vbmeta2)[0])
        self.assertEqual(rows[-1].root_digest.hex(), report['plan']['system_ext_b']['root_digest'])

    def test_a_table_that_does_not_hold_the_image_is_refused(self):
        rows = dict(self.kit.rows)
        self.kit.rows = dict(rows, vbmeta_system=rows['vbmeta'])
        try:
            with self.assertRaisesRegex(fix.Stop, 'exactly one|does not hold the descriptor'):
                self.allow(dry_run=True)
        finally:
            self.kit.rows = rows


class StandaloneTest(Fixture):
    """Outside a checkout: avbtool from the kit archive, ext546 from the R5.59 kit ZIP."""
    def test_build_without_the_repository_files(self):
        probe = (
            'import sys, unittest\n'
            'sys.path.insert(0, %r)\n'
            'import b_policy_fix as fix, test_b_policy_fix as t\n'
            'from pathlib import Path\n'
            'class Alone(t.Fixture):\n'
            '    def test(self):\n'
            '        fix.AVBTOOL = fix.EXT = Path("/nonexistent")\n'
            '        self.kit.avbtool_source = (Path(%r) / "port/installer/r571/avbtool.py").read_bytes()\n'
            '        report, folder = self.build(kit559=%r)\n'
            '        assert report["status"] == "built" and "ext546" in sys.modules\n'
            '        assert sys.modules["ext546"].__file__.startswith(%r)\n'
            'r = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(Alone))\n'
            'sys.exit(0 if r.wasSuccessful() and r.testsRun == 1 and not r.skipped else 1)\n')
        kit559 = self.top / 'r559.zip'
        with zipfile.ZipFile(kit559, 'w') as z:
            z.write(REPO / 'port/lineage/r559/ext546.py', 'ext546.py')
        p = subprocess.run([sys.executable, '-I', '-c', probe % (str(HERE), str(REPO), str(kit559), str(kit559))],
                           capture_output=True, text=True, check=False)
        kit559.unlink()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_an_older_policy_gate_is_named(self):
        fix.current_gate()
        saved = gate.tool_env
        del gate.tool_env
        try:
            with self.assertRaisesRegex(fix.Stop, 'older copy'):
                fix.current_gate()
        finally:
            gate.tool_env = saved


class PhoneScriptTest(Fixture):
    """The generated script against two files that stand in for super and vbmeta_b."""
    def setUp(self):
        super().setUp()
        self.dir = Path(tempfile.mkdtemp(dir=self.top))
        self.old = os.urandom(3 * 4096), os.urandom(65536)
        self.new = os.urandom(3 * 4096), os.urandom(65536)
        self.before = os.urandom(8 * 4096)
        self.after = os.urandom(5 * 4096)
        self.super, self.vb = self.dir / 'super', self.dir / 'vbmeta_b'
        self.super.write_bytes(self.before + self.old[0] + self.after)
        self.vb.write_bytes(self.old[1])
        plan = dict(super_bytes=16 * 4096, layout_prefix_bytes=8192, layout_sha256=fix.sha(self.before[:8192]),
                    odm_b=dict(super_offset=8 * 4096, bytes=3 * 4096, original_sha256=fix.sha(self.old[0]),
                               fixed_sha256=fix.sha(self.new[0])),
                    vbmeta_b=dict(original_sha256=fix.sha(self.old[1]), fixed_sha256=fix.sha(self.new[1])))
        guard = 'DROP=/dev/null\nSUPER=%s\nTOP=%s' % (self.super, self.vb)
        (self.dir / 'phone-fix.sh').write_text(fix.phone_script(plan, guard))
        for name, data in (('original-odm_b.img', self.old[0]), ('original-vbmeta_b.img', self.old[1]),
                           ('fixed-odm_b.img', self.new[0]), ('fixed-vbmeta_b.img', self.new[1])):
            (self.dir / name).write_bytes(data)

    def sh(self, mode):
        p = subprocess.run(['sh', str(self.dir / 'phone-fix.sh'), mode], capture_output=True, text=True,
                           env=dict(PATH=PATH), check=False)
        return p.returncode, p.stdout + p.stderr

    def state(self):
        return self.super.read_bytes(), self.vb.read_bytes()

    def test_check_reads_only(self):
        code, text = self.sh('check')
        self.assertEqual(code, 0, text)
        self.assertIn('PAIR | original', text)
        self.assertEqual(self.state(), (self.before + self.old[0] + self.after, self.old[1]))

    def test_write_then_undo_round_trip(self):
        code, text = self.sh('write')
        self.assertEqual(code, 0, text)
        self.assertIn('PAIR | fixed', text)
        self.assertEqual(self.state(), (self.before + self.new[0] + self.after, self.new[1]))
        code, text = self.sh('write')
        self.assertEqual(code, 0, text)
        self.assertEqual(self.state(), (self.before + self.new[0] + self.after, self.new[1]))
        code, text = self.sh('undo')
        self.assertEqual(code, 0, text)
        self.assertIn('PAIR | original', text)
        self.assertEqual(self.state(), (self.before + self.old[0] + self.after, self.old[1]))

    def test_a_damaged_image_file_writes_nothing(self):
        (self.dir / 'fixed-odm_b.img').write_bytes(os.urandom(3 * 4096))
        code, text = self.sh('write')
        self.assertEqual(code, 1, text)
        self.assertIn('STOP |', text)
        self.assertEqual(self.state(), (self.before + self.old[0] + self.after, self.old[1]))

    def test_unknown_content_on_the_phone_writes_nothing(self):
        strange = self.before + os.urandom(3 * 4096) + self.after
        self.super.write_bytes(strange)
        for mode in ('write', 'undo'):
            code, text = self.sh(mode)
            self.assertEqual(code, 1, text)
            self.assertIn('Nothing written', text)
            self.assertEqual(self.state(), (strange, self.old[1]))

    def test_a_different_partition_table_writes_nothing(self):
        moved = os.urandom(8 * 4096) + self.old[0] + self.after
        self.super.write_bytes(moved)
        code, text = self.sh('write')
        self.assertEqual(code, 1, text)
        self.assertIn('partition table', text)
        self.assertEqual(self.state(), (moved, self.old[1]))

    def test_a_mixed_pair_is_named_and_can_be_completed_or_undone(self):
        self.vb.write_bytes(self.new[1])
        code, text = self.sh('check')
        self.assertIn('MIXED', text)
        code, text = self.sh('undo')
        self.assertEqual(code, 0, text)
        self.assertEqual(self.state(), (self.before + self.old[0] + self.after, self.old[1]))

    def test_production_guard_is_in_the_real_script(self):
        plan = dict(super_bytes=19327352832, layout_prefix_bytes=8192, layout_sha256='ab' * 32,
                    odm_b=dict(super_offset=7844397056, bytes=2371584, original_sha256='01' * 32, fixed_sha256='02' * 32),
                    vbmeta_b=dict(original_sha256='03' * 32, fixed_sha256='04' * 32))
        text = fix.phone_script(plan)
        for line in ('ODM_START=1915136', 'ODM_BLOCKS=579', 'SUPER_SECTORS=37748736', 'node super 37748736',
                     'node vbmeta_b 128', 'ro.boot.slot_suffix)" = _a', 'PATH=/system/bin'):
            self.assertIn(line, text)
        self.assertNotIn('@', text)
        self.assertEqual(subprocess.run(['sh', '-n'], input=text, text=True, check=False).returncode, 0)
        for word in ('set_active', 'reboot', 'fastboot'):
            self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
