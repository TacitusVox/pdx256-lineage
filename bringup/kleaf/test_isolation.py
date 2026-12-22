# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the output plan offline. No mounts, tool execution or Android checkout."""
from pathlib import Path
import tempfile
import unittest

import output554a as out
import strategy554a as diag


class Isolation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.base = root / 'pdx256-kernel-r553'
        self.base.mkdir(mode=0o700)
        self.old = self.base / 'src/out' / out.LEAF / 'common/host_tools'
        self.old.mkdir(parents=True)
        for name in out.TOOLS:
            (self.old / name).symlink_to('/work/src/out/old/' + name)
        self.runpath = root / 'pdx256-lineage-r554a-abcdefgh'
        self.runpath.mkdir(mode=0o700)
        out.create(root, self.runpath)

    def command(self, dest, network=False):
        work = self.runpath / dest
        work.mkdir(mode=0o700)
        ns = ['bwrap', '--unshare-all', '--chdir', '/work/src']
        if network:
            ns.append('--share-net')
        report = {}
        result = out.command(self.base, work, 'kleaf', ns, ['tools/bazel'], report)
        self.assertEqual(report['isolation']['previous_links'], list(out.TOOLS))
        return [result[i+1:i+3] for i, s in enumerate(result) if s == '--bind']

    def test_same_cache_different_scratch(self):
        ref = self.command('reference-abcdefgh')
        mod = self.command('kernel')
        self.assertEqual(ref[0], mod[0])
        self.assertEqual(ref[0], [str(self.runpath / out.CACHE), '/work/src/out'])
        self.assertNotEqual(ref[1][0], mod[1][0])
        self.assertEqual(ref[1][1], '/work/src/out/android15-6.6')
        self.assertTrue(all((self.old / name).is_symlink() for name in out.TOOLS))

    def test_refuses_shared_network(self):
        with self.assertRaisesRegex(ValueError, 'unexpected_kernel_namespace'):
            self.command('kernel', network=True)

    def test_literal_echo_is_not_a_sandbox_failure(self):
        output = diag.describe(b'error executing KernelModulesInstall command\n'
                               b'echo "FATAL: this action must be executed in a sandbox!"\n'
                               b'tar: had errors')
        self.assertEqual(output['action_mnemonics'], ['KernelModulesInstall'])
        self.assertFalse(output['sandbox_guard_failed'])
        real = diag.describe(b'FATAL: this action must be executed in a sandbox! Actual: /execroot/_main')
        self.assertTrue(real['sandbox_guard_failed'])
        self.assertEqual(real['working_directory'], 'plain_execroot')
