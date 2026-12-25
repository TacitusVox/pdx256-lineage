#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Tests for policy_gate.py on a PC, with a small copy of the conflict in docs/boot-loop.md.

The fixture repeats the real mechanism with a handful of types. A newer
framework declares virtual_face_prop as a system property. Its 202404 mapping
file also puts that type into the versioned attribute an older vendor policy
treats as a vendor property. The type therefore lands in
system_and_vendor_property_type and the framework's own neverallow fires in a
strict compile, while init's compile with -N succeeds.

Needs secilc and libsepol 3.4 or newer on the host. No phone, no firmware.

    python3 -I tools/test_policy_gate.py
"""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import policy_gate as gate  # noqa: E402

SECILC = shutil.which('secilc')
PERMS = 'append create getattr map open read relabelto rename setattr unlink write'

BASE = '''(handleunknown deny)
(mls true)
(policycap open_perms)
(sid kernel)
(sidorder (kernel))
(sensitivity s0)
(sensitivityorder (s0))
(class file (ioctl read write create getattr setattr lock relabelfrom relabelto append map unlink link rename execute open))
(class filesystem (mount remount unmount getattr relabelfrom relabelto associate))
(class property_service (set))
(class process (fork transition sigchld))
(classorder (file filesystem property_service process))
(user u)
(role r)
(role object_r)
(userrole u r)
(userrole u object_r)
(userlevel u (s0))
(userrange u ((s0) (s0)))
(typeattribute domain)
(typeattribute property_type)
(typeattribute system_property_type)
(typeattribute vendor_property_type)
(typeattribute system_and_vendor_property_type)
(typeattributeset system_and_vendor_property_type ((and (system_property_type) (vendor_property_type))))
(type kernel)
(type init)
(type tmpfs)
(type default_prop)
(type properties_serial)
(type virtual_face_prop)
(type virtual_fingerprint_prop)
(type virtual_face_hal_prop)
(type virtual_fingerprint_hal_prop)
(roletype r kernel)
(roletype r init)
(roletype object_r tmpfs)
(roletype object_r default_prop)
(roletype object_r properties_serial)
(roletype object_r virtual_face_prop)
(roletype object_r virtual_fingerprint_prop)
(roletype object_r virtual_face_hal_prop)
(roletype object_r virtual_fingerprint_hal_prop)
(typeattributeset domain (kernel init))
(typeattributeset property_type (default_prop virtual_face_prop virtual_fingerprint_prop))
(typeattributeset system_property_type (default_prop virtual_face_prop virtual_fingerprint_prop))
(sidcontext kernel (u r kernel ((s0) (s0))))
(allow property_type tmpfs (filesystem (associate)))
(allow properties_serial tmpfs (filesystem (associate)))
(allow init properties_serial (file (relabelto read write map open getattr)))
(neverallow domain system_and_vendor_property_type (file (all)))
(neverallow domain system_and_vendor_property_type (property_service (all)))
'''
GRANT = '(allow init property_type (file (%s)))\n(allow init property_type (property_service (set)))\n' % PERMS
# What the merge step wrote instead: the same grant minus the conflicting targets.
TRIMMED = ('(typeattribute filter_1)\n'
           '(typeattributeset filter_1 (and (property_type) (not (system_and_vendor_property_type))))\n'
           '(allow init filter_1 (file (%s)))\n'
           '(allow init filter_1 (property_service (set)))\n' % PERMS)
MAPPING = '''(typeattributeset virtual_face_hal_prop_202404 (virtual_face_hal_prop virtual_face_prop))
(typeattributeset virtual_fingerprint_hal_prop_202404 (virtual_fingerprint_hal_prop virtual_fingerprint_prop))
(typeattributeset default_prop_202404 (default_prop))
'''
VERSIONED = '''(typeattribute virtual_face_hal_prop_202404)
(typeattribute virtual_fingerprint_hal_prop_202404)
(typeattribute default_prop_202404)
(typeattributeset property_type (virtual_face_hal_prop_202404 virtual_fingerprint_hal_prop_202404))
(typeattributeset vendor_property_type (virtual_face_hal_prop_202404 virtual_fingerprint_hal_prop_202404))
'''
VENDOR = '''(type vendor_default_prop)
(roletype object_r vendor_default_prop)
(typeattributeset property_type (vendor_default_prop))
(typeattributeset vendor_property_type (vendor_default_prop))
(type hal_fingerprint_default)
(roletype r hal_fingerprint_default)
(typeattributeset domain (hal_fingerprint_default))
'''
PLAT_CONTEXTS = '''# comment u:object_r:not_a_label:s0
ro.default. u:object_r:default_prop:s0
persist.vendor.face.virtual.type u:object_r:virtual_face_prop:s0 exact string
persist.vendor.fingerprint.virtual.type u:object_r:virtual_fingerprint_prop:s0 exact string
'''
VENDOR_CONTEXTS = 'vendor. u:object_r:vendor_default_prop:s0\n'


def build_id(cil, mapping):
    return (hashlib.sha256((cil + mapping).encode()).hexdigest() + '\n').encode()


def files(trimmed=False):
    plat = BASE + (TRIMMED if trimmed else GRANT)
    return {
        'SYSTEM/etc/selinux/plat_sepolicy.cil': plat.encode(),
        'SYSTEM/etc/selinux/mapping/202404.cil': MAPPING.encode(),
        'SYSTEM/etc/selinux/plat_sepolicy_and_mapping.sha256': build_id(plat, MAPPING),
        'SYSTEM/etc/selinux/plat_property_contexts': PLAT_CONTEXTS.encode(),
        'SYSTEM/etc/vintf/compatibility_matrix.device.xml':
            b'<compatibility-matrix><sepolicy><kernel-sepolicy-version>30</kernel-sepolicy-version></sepolicy></compatibility-matrix>',
        'VENDOR/etc/selinux/plat_sepolicy_vers.txt': b'202404\n',
        'VENDOR/etc/selinux/plat_pub_versioned.cil': VERSIONED.encode(),
        'VENDOR/etc/selinux/vendor_sepolicy.cil': VENDOR.encode(),
        'VENDOR/etc/selinux/vendor_property_contexts': VENDOR_CONTEXTS.encode(),
    }


def write_tree(top, members):
    for name, data in members.items():
        p = Path(top) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def run(path, *extra):
    out = io.StringIO()
    old = sys.stdout
    sys.stdout = out
    try:
        code = gate.main([str(path), *extra])
    finally:
        sys.stdout = old
    return code, out.getvalue()


@unittest.skipUnless(SECILC, 'secilc is not installed on this host')
class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='gate-test-')
        self.top = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def compiled(self, members, strict=False):
        work = self.top / ('work-%d' % len(list(self.top.iterdir())))
        tree_dir = work / 'tree'
        write_tree(tree_dir, members)
        tree = gate.Tree.open(tree_dir)
        try:
            return gate.compile_like_init(tree, SECILC, work, strict=strict)
        finally:
            tree.close()

    def with_cache(self, members, policy, stale=False):
        out = dict(members)
        out['ODM/etc/selinux/precompiled_sepolicy'] = policy
        ident = b'0' * 64 + b'\n' if stale else members['SYSTEM/etc/selinux/plat_sepolicy_and_mapping.sha256']
        out['ODM/etc/selinux/precompiled_sepolicy.plat_sepolicy_and_mapping.sha256'] = ident
        return out

    def test_strict_compile_of_the_original_policy_fails(self):
        row, data = self.compiled(files(), strict=True)
        self.assertNotEqual(row['exit_code'], 0)
        self.assertIsNone(data)
        self.assertGreaterEqual(row['neverallow_failures'], 1)
        self.assertIn('neverallow', row['log_tail'])

    def test_init_flags_compile_the_original_policy(self):
        row, data = self.compiled(files())
        self.assertEqual(row['exit_code'], 0)
        self.assertEqual(struct.unpack_from('<I', data)[0], gate.MAGIC)
        self.assertEqual(row['sources'], ['/system/etc/selinux/plat_sepolicy.cil',
                                          '/system/etc/selinux/mapping/202404.cil',
                                          '/vendor/etc/selinux/plat_pub_versioned.cil',
                                          '/vendor/etc/selinux/vendor_sepolicy.cil'])

    def test_original_policy_without_cache_passes(self):
        write_tree(self.top / 'a', files())
        code, text = run(self.top / 'a')
        self.assertEqual(code, 0, text)
        self.assertIn('compile the CIL files on the phone', text)
        self.assertIn('PASS | compiled policy', text)

    def test_trimmed_policy_passes_strict_compile_and_fails_the_gate(self):
        members = files(trimmed=True)
        row, strict = self.compiled(members, strict=True)
        self.assertEqual(row['exit_code'], 0, row['log_tail'])
        write_tree(self.top / 'b', self.with_cache(members, strict))
        report = self.top / 'report.json'
        code, text = run(self.top / 'b', '--json', str(report))
        self.assertEqual(code, 1, text)
        self.assertIn('load /odm/etc/selinux/precompiled_sepolicy', text)
        self.assertIn('Failed to initialize property area', text)
        doc = json.loads(report.read_text())
        self.assertEqual(doc['verdict'], 'init_cannot_initialize_property_area')
        self.assertEqual(doc['init_policy_source']['source'], 'precompiled')
        bad = doc['policies'][0]['unlabelable']
        self.assertEqual([r['label'] for r in bad], ['virtual_face_prop', 'virtual_fingerprint_prop'])
        for row in bad:
            self.assertEqual(row['missing'], list(gate.CRITICAL))
            self.assertEqual(row['denied_by'], ['type_enforcement'])
        self.assertEqual(bad[0]['property'], 'persist.vendor.face.virtual.type')
        self.assertEqual(bad[0]['line'], 3)

    def test_untrimmed_cache_built_with_init_flags_passes(self):
        members = files()
        _, policy = self.compiled(members)
        write_tree(self.top / 'c', self.with_cache(members, policy))
        code, text = run(self.top / 'c', '--compile')
        self.assertEqual(code, 0, text)
        self.assertIn('matches the compile of the CIL files beside it', text)
        self.assertEqual(text.count('PASS |'), 2)

    def test_stale_vendor_cache_means_compile_on_the_phone(self):
        # Sony's own cache next to a different framework: the ids differ, so
        # init ignores the file and compiles. The trimmed binary is never used.
        _, trimmed = self.compiled(files(trimmed=True), strict=True)
        write_tree(self.top / 'd', self.with_cache(files(), trimmed, stale=True))
        code, text = run(self.top / 'd')
        self.assertEqual(code, 0, text)
        self.assertIn('precompiled copy differ', text)
        self.assertNotIn('FAIL', text)

    def test_compile_on_the_phone_needs_the_compiler_in_the_system_image(self):
        members = dict(files(), **{'META/misc_info.txt': b'ab_update=true\n'})
        write_tree(self.top / 'without', members)
        code, text = run(self.top / 'without', '--secilc', SECILC)
        self.assertEqual(code, 1, text)
        self.assertIn('SYSTEM/bin/secilc is not in this input', text)
        members['SYSTEM/bin/secilc'] = b'\x7fELF'
        write_tree(self.top / 'with', members)
        code, text = run(self.top / 'with', '--secilc', SECILC)
        self.assertEqual(code, 0, text)
        self.assertIn('/system/bin/secilc is in the input', text)
        archive = self.top / 'target_files.zip'
        with zipfile.ZipFile(archive, 'x') as z:
            for name, data in members.items():
                z.writestr(name, data)
        code, text = run(archive, '--secilc', SECILC)
        self.assertEqual(code, 0, text)
        self.assertIn('/system/bin/secilc is in the input', text)
        # A partial sample says nothing about /system/bin, so it is not judged.
        write_tree(self.top / 'partial', files())
        code, text = run(self.top / 'partial', '--secilc', SECILC)
        self.assertEqual(code, 0, text)
        self.assertIn('not checked', text)

    def test_framework_and_device_inputs_are_read_as_one_tree(self):
        # The state before any merge: the framework archive beside the device
        # archive, whose own cache names another system.
        _, trimmed = self.compiled(files(trimmed=True), strict=True)
        everything = self.with_cache(files(), trimmed, stale=True)
        framework = {k: v for k, v in everything.items() if k.startswith('SYSTEM/')}
        framework.update({'META/misc_info.txt': b'ab_update=true\n', 'SYSTEM/bin/secilc': b'\x7fELF'})
        device = {k: v for k, v in everything.items() if not k.startswith('SYSTEM/')}
        write_tree(self.top / 'framework', framework)
        archive = self.top / 'device.zip'
        with zipfile.ZipFile(archive, 'x') as z:
            for name, data in device.items():
                z.writestr(name, data)
        code, text = run('system,system_ext,product=' + str(self.top / 'framework'),
                         'vendor,odm=' + str(archive), '--secilc', SECILC)
        self.assertEqual(code, 0, text)
        self.assertIn('compile the CIL files on the phone', text)
        self.assertIn('/system/bin/secilc is in the input', text)
        self.assertIn('PASS | compiled policy', text)
        # A partition filter leaves the rest of an input out.
        code, text = run('system=' + str(self.top / 'framework'), 'odm=' + str(archive))
        self.assertEqual(code, 2, text)
        # The same file from two inputs is never resolved by guessing.
        write_tree(self.top / 'again', device)
        code, text = run(self.top / 'framework', str(archive), str(self.top / 'again'), '--secilc', SECILC)
        self.assertEqual(code, 2, text)
        self.assertIn('name the partitions', text)

    def test_compiled_policy_can_be_saved_once(self):
        write_tree(self.top / 's', files())
        target = self.top / 'saved.bin'
        code, text = run(self.top / 's', '--secilc', SECILC, '--save-policy', str(target))
        self.assertEqual(code, 0, text)
        _, expected = self.compiled(files())
        self.assertEqual(target.read_bytes(), expected)
        # The saved file itself passes when checked against the same context files.
        code, text = run(self.top / 's', '--policy', str(target))
        self.assertEqual(code, 0, text)
        # An existing file is never overwritten.
        code, text = run(self.top / 's', '--secilc', SECILC, '--save-policy', str(target))
        self.assertEqual(code, 2, text)
        self.assertEqual(target.read_bytes(), expected)

    def test_android_host_tool_gets_its_library_directories(self):
        layer = self.top / 'out' / 'host' / 'linux-x86'
        (layer / 'bin').mkdir(parents=True)
        (layer / 'lib64').mkdir()
        tool = layer / 'bin' / 'secilc'
        tool.write_bytes(b'')
        env = gate.tool_env(str(tool))
        self.assertEqual(env['LD_LIBRARY_PATH'].split(':')[0], str(layer / 'lib64'))
        self.assertEqual(gate.tool_env('/usr/bin/secilc').get('LD_LIBRARY_PATH'),
                         os.environ.get('LD_LIBRARY_PATH'))

    def test_startup_sample_zip_with_trimmed_cache(self):
        _, trimmed = self.compiled(files(trimmed=True), strict=True)
        sample = self.top / 'sample.zip'
        with zipfile.ZipFile(sample, 'x') as z:
            z.writestr('root/system/etc/selinux/plat_property_contexts', PLAT_CONTEXTS)
            z.writestr('root/vendor/etc/selinux/vendor_property_contexts', VENDOR_CONTEXTS)
            z.writestr('root/vendor/etc/selinux/plat_sepolicy_vers.txt', '202404\n')
            z.writestr('root/odm/etc/selinux/precompiled_sepolicy', trimmed)
            z.writestr('root/system/bin/init', b'\x7fELF')
            z.writestr('layout.json', '{}')
        code, text = run(sample)
        self.assertEqual(code, 1, text)
        self.assertIn('probably load /odm/etc/selinux/precompiled_sepolicy', text)
        self.assertIn('virtual_fingerprint_prop', text)

    def test_label_missing_from_policy_is_fatal(self):
        members = files()
        members['VENDOR/etc/selinux/vendor_property_contexts'] += b'vendor.x u:object_r:absent_prop:s0\n'
        write_tree(self.top / 'e', members)
        code, text = run(self.top / 'e')
        self.assertEqual(code, 1, text)
        self.assertIn('absent_prop', text)
        self.assertIn('context is not valid', text)

    def test_unknown_policy_capability_is_masked(self):
        _, policy = self.compiled(files())
        buf = bytearray(policy)
        at = 8 + struct.unpack_from('<I', buf, 4)[0] + 16
        mapsize, highbit, count = struct.unpack_from('<III', buf, at)
        self.assertEqual((mapsize, count), (64, 1))
        start, bits = struct.unpack_from('<IQ', buf, at + 12)
        struct.pack_into('<Q', buf, at + 16, bits | 1 << 61)
        data, dropped = gate.mask_unknown_capabilities(bytes(buf), lambda bit: bit < 40)
        self.assertEqual(dropped, [start + 61])
        self.assertEqual(data, policy)
        loaded = gate.Policy(bytes(buf))
        self.assertEqual(loaded.masked, [start + 61])
        self.assertIsNotNone(loaded.sid('u:r:init:s0'))

    def test_compiler_that_cannot_run_is_not_reported_as_a_policy_failure(self):
        write_tree(self.top / 'g', files())
        for tool in ('/bin/false', str(self.top / 'absent-secilc')):
            code, text = run(self.top / 'g', '--secilc', tool)
            self.assertEqual(code, 2, text)
            self.assertIn('STOP |', text)
            self.assertNotIn('FAIL', text)

    def test_a_compiler_older_than_the_policy_is_no_fault_of_the_images(self):
        # Each line is valid in form and unknown to every secilc, as a later Android's lines are to an old one.
        for line in ('(allowx init property_type (not_yet_known file (0x1)))', '(policycap not_yet_known)'):
            members = files()
            members['VENDOR/etc/selinux/vendor_sepolicy.cil'] += (line + '\n').encode()
            top = self.top / hashlib.sha256(line.encode()).hexdigest()[:8]
            write_tree(top, members)
            code, text = run(top)
            self.assertEqual(code, 2, text)
            self.assertIn('older than this policy', text)
            self.assertNotIn('FAIL', text)

    def test_the_compiler_of_the_android_tree_comes_first(self):
        tool = self.top / 'out/host/linux-x86/bin/secilc'
        tool.parent.mkdir(parents=True)
        shutil.copy(SECILC, tool)
        with mock.patch.dict(os.environ, ANDROID_HOST_OUT=str(self.top / 'out/host/linux-x86')):
            self.assertEqual(gate.secilc_candidates(), [str(tool), SECILC])
        self.assertEqual(gate.secilc_candidates('named'), ['named'])

    def test_missing_secilc_is_reported_not_guessed(self):
        write_tree(self.top / 'f', files())
        old = gate.secilc_candidates
        gate.secilc_candidates = lambda explicit=None: []
        try:
            code, text = run(self.top / 'f')
        finally:
            gate.secilc_candidates = old
        self.assertEqual(code, 2)
        self.assertIn('STOP |', text)

    def test_a_broken_compiler_is_skipped_for_one_that_runs(self):
        write_tree(self.top / 'b', files())
        old = gate.secilc_candidates
        gate.secilc_candidates = lambda explicit=None: ['/bin/false', SECILC]
        try:
            code, text = run(self.top / 'b')
        finally:
            gate.secilc_candidates = old
        self.assertEqual(code, 0, text)
        self.assertIn('PASS | compiled policy', text)


class LayoutTest(unittest.TestCase):
    def test_classify(self):
        c = gate.classify
        self.assertEqual(c('SYSTEM/etc/selinux/plat_sepolicy.cil'), ('system', 'etc/selinux/plat_sepolicy.cil'))
        self.assertEqual(c('root/odm/etc/selinux/precompiled_sepolicy'), ('odm', 'etc/selinux/precompiled_sepolicy'))
        self.assertEqual(c('system/system/etc/selinux/mapping/202404.cil'), ('system', 'etc/selinux/mapping/202404.cil'))
        self.assertEqual(c('SYSTEM_EXT/etc/selinux/mapping/202404.compat.cil'),
                         ('system_ext', 'etc/selinux/mapping/202404.compat.cil'))
        for name in ('IMAGES/system.img', 'META/misc_info.txt', 'VENDOR/etc/init/x.rc',
                     'BOOT/etc/selinux/x', 'SYSTEM/etc/selinux/../../x', 'ROOT/system/etc/selinux/x'):
            self.assertIsNone(c(name), name)

    def test_decision_follows_init(self):
        class Fake:
            def __init__(self, members):
                self.m = members

            def has(self, part, rel):
                return (part, rel) in self.m

            def read(self, part, rel):
                return self.m[(part, rel)]
        cil = ('system', 'etc/selinux/plat_sepolicy.cil')
        ident = ('system', 'etc/selinux/plat_sepolicy_and_mapping.sha256')
        cache = ('odm', gate.CACHE)
        saved = ('odm', gate.CACHE + '.plat_sepolicy_and_mapping.sha256')
        base = {cil: b'', cache: b'x'}
        self.assertEqual(gate.decide(Fake({cil: b''}))['source'], 'compile')
        self.assertEqual(gate.decide(Fake({**base, ident: b'a\n', saved: b'a\n'}))['source'], 'precompiled')
        self.assertEqual(gate.decide(Fake({**base, ident: b'a\n', saved: b'b\n'}))['source'], 'compile')
        self.assertEqual(gate.decide(Fake({**base, ident: b'\n', saved: b'\n'}))['source'], 'compile')
        self.assertEqual(gate.decide(Fake({**base, saved: b'a\n'}))['source'], 'compile')
        self.assertEqual(gate.decide(Fake({**base, ident: b'a\n'}))['source'], 'compile')
        # Init accepts a cache when no id exists on either side.
        self.assertEqual(gate.decide(Fake(base))['source'], 'precompiled')
        self.assertEqual(gate.decide(Fake({cache: b'x'}))['source'], 'unknown')


if __name__ == '__main__':
    unittest.main()
