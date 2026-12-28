#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check a split SELinux policy the way Android's init will use it.

PC only. The input is a target-files ZIP, or a directory or ZIP that holds the
partition trees (system/etc/selinux/..., vendor/etc/selinux/..., and so on).
Several inputs are read as one tree, so a framework archive and a device
archive can be checked together before any merge. Nothing is written into an
input and no phone is opened.

Second-stage init creates one file per property label under
/dev/__properties__ and labels it. If the loaded policy does not let the init
domain do that for every label, init stops with "Failed to initialize
property area" about a second after the kernel starts and the phone restarts.
A strict neverallow compile cannot see this. It only proves that grants are
absent. This check asks the opposite question: are the grants init depends on
still present in the policy that init will load?

It answers three things.

1. Which policy init would use. It repeats the build-id comparison in
   FindPrecompiledSplitPolicy() from system/core/init/selinux.cpp.
2. What that policy is. Either the precompiled file, or a compile of the CIL
   files with the flags OpenSplitPolicy() uses on the phone (needs secilc).
3. Whether init may label, size and map every property area in it. The
   access decisions come from libsepol, not from a text search.

When init would compile on the phone and the input is a target-files tree,
it also requires SYSTEM/bin/secilc, the compiler init runs there.

Exit status 0 means init can label every property area, 1 means it cannot,
2 means the question could not be answered from this input.

    python3 -I tools/policy_gate.py partitions/
    python3 -I tools/policy_gate.py merged-target_files.zip --compile \
        --secilc out/host/linux-x86/bin/secilc
    python3 -I tools/policy_gate.py system,system_ext,product=framework.zip \
        vendor,odm=device.zip --secilc PATH

A secilc or libsepol that is older than the policy cannot read it. Then build
the ones of the Android tree (m secilc libsepol) and name both files with
--secilc and --libsepol.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

PARTS = ('system', 'system_ext', 'product', 'vendor', 'odm')
KEEP = re.compile(r'etc/(?:selinux/[^\0]+|vintf/compatibility_matrix\.device\.xml)\Z')
MAX_MEMBER = 96 << 20
CACHE = 'etc/selinux/precompiled_sepolicy'
SIDECARS = (('system', 'plat'), ('system_ext', 'system_ext'), ('product', 'product'))
CONTEXT_FILES = (('system', 'plat'), ('system_ext', 'system_ext'), ('vendor', 'vendor'),
                 ('product', 'product'), ('odm', 'odm'))
# What map_prop_area_rw() in bionic needs on the new label: fsetxattr,
# ftruncate, then a shared writable mmap.
CRITICAL = ('relabelto', 'write', 'read', 'map')
SERIAL = 'properties_serial'
LABEL = re.compile(rb'u:object_r:([A-Za-z0-9_.-]+):s0(?![A-Za-z0-9_:.-])')
MAGIC = 0xf97cff8c
REASONS = ((1, 'type_enforcement'), (2, 'constraint'), (4, 'role'), (8, 'type_bounds'))
# What secilc says about a policy that is newer than itself.
TOO_OLD = re.compile(r'Unknown permissionx kind|Invalid policycap|Unknown keyword')


class Stop(Exception):
    """The input cannot answer the question."""


def classify(name):
    """Map an archive or directory path to (partition, path below it)."""
    parts = [p for p in name.split('/') if p not in ('', '.')]
    if parts and parts[0] == 'root':
        parts = parts[1:]
    if len(parts) < 3 or parts[0].lower() not in PARTS:
        return None
    part, rest = parts[0].lower(), parts[1:]
    if part == 'system' and rest[0] == 'system':
        rest = rest[1:]
    rel = '/'.join(rest)
    return (part, rel) if KEEP.match(rel) and '..' not in rest else None


def is_phone_secilc(name):
    """True for the path of /system/bin/secilc in either input layout."""
    parts = [p for p in name.split('/') if p not in ('', '.')]
    if parts and parts[0] == 'root':
        parts = parts[1:]
    return bool(parts) and parts[0].lower() == 'system' and \
        parts[1:] in (['bin', 'secilc'], ['system', 'bin', 'secilc'])


def parse_input(spec):
    """Split 'PATH' or 'part[,part...]=PATH' into (path, partitions to take)."""
    head, sep, tail = str(spec).partition('=')
    names = head.split(',')
    if sep and tail and all(n in PARTS for n in names):
        return Path(tail).expanduser(), frozenset(names)   # the shell leaves a ~ after = alone
    return Path(str(spec)), frozenset(PARTS)


class Tree:
    """The policy files of the five partitions, read from ZIPs or directories."""

    def __init__(self, origin):
        self.origin = str(origin)
        self._files = {}
        self._zips = []
        self.target_files = False   # a full target-files layout, so absence means something
        self.phone_secilc = False   # /system/bin/secilc is in the input

    @classmethod
    def open(cls, *specs):
        parsed = [parse_input(spec) for spec in specs]
        tree = cls(', '.join(path.name for path, _ in parsed))
        try:
            for path, allowed in parsed:
                if path.is_dir():
                    tree._scan_directory(path, allowed)
                elif path.is_file() and zipfile.is_zipfile(path):
                    tree._scan_zip(path, allowed)
                else:
                    raise Stop('input is neither a directory nor a ZIP archive: ' + path.name)
            if not tree._files:
                raise Stop('no etc/selinux files for system, system_ext, product, vendor or odm found')
        except BaseException:
            tree.close()
            raise
        return tree

    def _add(self, key, loader):
        if key in self._files:
            raise Stop('two input files map to %s/%s. With several inputs, name the partitions to take '
                       'from each, for example system,system_ext,product=A vendor,odm=B' % key)
        self._files[key] = loader

    def _scan_zip(self, path, allowed):
        archive = zipfile.ZipFile(path)
        self._zips.append(archive)
        for info in archive.infolist():
            if 'system' in allowed:
                if info.filename == 'META/misc_info.txt':
                    self.target_files = True
                if not info.is_dir() and is_phone_secilc(info.filename):
                    self.phone_secilc = True
            kind = stat.S_IFMT(info.external_attr >> 16)
            if info.is_dir() or kind not in (0, stat.S_IFREG):
                continue
            key = classify(info.filename)
            if key is None or key[0] not in allowed:
                continue
            if info.file_size > MAX_MEMBER:
                raise Stop('policy file too large: ' + info.filename)
            self._add(key, lambda i=info, z=archive: z.read(i))

    def _scan_directory(self, top, allowed):
        roots = [top] + ([top / 'root'] if (top / 'root').is_dir() else [])
        if 'system' in allowed and (top / 'META' / 'misc_info.txt').is_file():
            self.target_files = True
        for root in roots:
            for entry in sorted(root.iterdir()):
                part = entry.name.lower()
                if part not in allowed or entry.is_symlink() or not entry.is_dir():
                    continue
                base = entry / 'system' if part == 'system' and (entry / 'system' / 'etc').is_dir() else entry
                if part == 'system' and os.path.lexists(base / 'bin' / 'secilc'):
                    self.phone_secilc = True
                for sub in ('etc/selinux', 'etc/vintf'):
                    folder = base / sub
                    if not folder.is_dir() or folder.is_symlink():
                        continue
                    for here, dirs, names in os.walk(folder, followlinks=False):
                        dirs.sort()
                        for name in sorted(names):
                            p = Path(here) / name
                            rel = p.relative_to(base).as_posix()
                            if p.is_symlink() or not p.is_file() or not KEEP.match(rel):
                                continue
                            if p.stat().st_size > MAX_MEMBER:
                                raise Stop('policy file too large: ' + str(p))
                            self._add((part, rel), p.read_bytes)

    def has(self, part, rel):
        return (part, rel) in self._files

    def read(self, part, rel):
        return self._files[(part, rel)]()

    def close(self):
        for archive in self._zips:
            archive.close()


def first_line(data):
    """ReadFirstLine() in init: everything before the first newline."""
    return data.split(b'\n', 1)[0].decode('ascii', 'replace')


def decide(tree):
    """Repeat FindPrecompiledSplitPolicy(). Says which policy init would load."""
    where = next((p for p in ('odm', 'vendor') if tree.has(p, CACHE)), None)
    complete = tree.has('system', 'etc/selinux/plat_sepolicy.cil')
    out = dict(cache=where and '/%s/%s' % (where, CACHE), pairs={})
    if where is None:
        out.update(source='compile' if complete else 'unknown',
                   reason='no precompiled policy in odm or vendor')
        return out
    seen = 0
    verdict = None
    for part, stem in SIDECARS:
        actual = 'etc/selinux/%s_sepolicy_and_mapping.sha256' % stem
        saved = CACHE + '.%s_sepolicy_and_mapping.sha256' % stem
        a, b = tree.has(part, actual), tree.has(where, saved)
        seen += a + b
        if not a:
            state = 'precompiled id exists but the partition id does not' if b else 'both absent'
            if b:
                verdict = verdict or state
        elif not b:
            state = 'precompiled id missing'
            verdict = verdict or state
        else:
            x, y = first_line(tree.read(part, actual)), first_line(tree.read(where, saved))
            state = 'equal' if x and x == y else 'differ'
            if state != 'equal':
                verdict = verdict or '/%s/%s and its precompiled copy differ' % (part, actual)
        out['pairs'][stem] = state
    if not complete and not seen:
        out.update(source='unknown',
                   reason='partial input without build ids. Assuming init loads the precompiled file.')
    elif verdict:
        out.update(source='compile', reason=verdict)
    else:
        out.update(source='precompiled', reason='all build ids agree')
    return out


def init_sources(tree):
    """CIL inputs in the order OpenSplitPolicy() passes them to secilc."""
    if not tree.has('vendor', 'etc/selinux/plat_sepolicy_vers.txt'):
        raise Stop('missing /vendor/etc/selinux/plat_sepolicy_vers.txt')
    vers = first_line(tree.read('vendor', 'etc/selinux/plat_sepolicy_vers.txt')).strip()
    if not re.fullmatch(r'[0-9]{1,8}(?:\.[0-9]{1,4})?', vers):
        raise Stop('unexpected vendor policy version')
    genfs = '202404'
    if tree.has('vendor', 'etc/selinux/genfs_labels_version.txt'):
        genfs = first_line(tree.read('vendor', 'etc/selinux/genfs_labels_version.txt')).strip()
        if not re.fullmatch(r'[0-9]{1,8}', genfs):
            raise Stop('unexpected genfs labels version')
    order = (('system', 'etc/selinux/plat_sepolicy.cil', True),
             ('system', 'etc/selinux/mapping/%s.cil' % vers, True),
             ('system', 'etc/selinux/mapping/%s.compat.cil' % vers, False),
             ('system_ext', 'etc/selinux/system_ext_sepolicy.cil', False),
             ('system_ext', 'etc/selinux/mapping/%s.cil' % vers, False),
             ('system_ext', 'etc/selinux/mapping/%s.compat.cil' % vers, False),
             ('product', 'etc/selinux/product_sepolicy.cil', False),
             ('product', 'etc/selinux/mapping/%s.cil' % vers, False),
             ('vendor', 'etc/selinux/plat_pub_versioned.cil', True),
             ('vendor', 'etc/selinux/vendor_sepolicy.cil', True),
             ('odm', 'etc/selinux/odm_sepolicy.cil', False),
             ('system', 'etc/selinux/plat_sepolicy_genfs_%s.cil' % genfs, False))
    found = []
    for part, rel, required in order:
        if tree.has(part, rel):
            found.append((part, rel))
        elif required:
            raise Stop('missing /%s/%s' % (part, rel))
    return vers, found


def policy_version(tree):
    """The kernel policy version. selinux.cpp compiles it in. The framework matrix repeats it."""
    rel = 'etc/vintf/compatibility_matrix.device.xml'
    if tree.has('system', rel):
        m = re.search(rb'<kernel-sepolicy-version>\s*([0-9]{1,3})\s*</kernel-sepolicy-version>',
                      tree.read('system', rel))
        if m:
            return m.group(1).decode()
    return '30'


def secilc_candidates(explicit=None):
    """The compiler named on the command line, else that of the Android tree in use, else PATH."""
    if explicit:
        return [explicit]
    built = os.environ.get('ANDROID_HOST_OUT')      # set by lunch
    found = [built and os.path.join(built, 'bin/secilc'), shutil.which('secilc')]
    return list(dict.fromkeys(c for c in found if c and os.path.isfile(c) and os.access(c, os.X_OK)))


def find_secilc(explicit=None):
    return next(iter(secilc_candidates(explicit)), None)


def working_secilc(explicit, work):
    """The first candidate that compiles the probe. A broken one is skipped, not trusted."""
    problem = None
    for candidate in secilc_candidates(explicit):
        try:
            secilc_runs(candidate, work)
            return candidate
        except Stop as exc:
            problem = problem or exc
    if problem:
        raise problem
    raise Stop('init would compile on the phone. Pass --secilc with the Android host tool to repeat that here.')


def tool_env(secilc):
    """Environment for an Android host tool, which needs the lib64 beside its bin."""
    env = dict(os.environ)
    tool = Path(secilc).resolve()
    if 'linux-x86' not in tool.parts:
        return env
    beside = tool.parent.parent / 'lib64'
    if beside.is_dir():
        env['LD_LIBRARY_PATH'] = ':'.join([str(beside)] + [v for v in (env.get('LD_LIBRARY_PATH'),) if v])
    return env


PROBE = ('(handleunknown deny)(mls true)(sid kernel)(sidorder (kernel))(sensitivity s0)'
         '(sensitivityorder (s0))(class file (read))(classorder (file))(user u)(role r)(type t)'
         '(userrole u r)(roletype r t)(userlevel u (s0))(userrange u ((s0) (s0)))'
         '(sidcontext kernel (u r t ((s0) (s0))))(allow t self (file (read)))')


def secilc_runs(secilc, work):
    """Compile a one-type policy first, so a compiler that cannot start is
    never reported as a policy that cannot be built."""
    src, out = Path(work) / 'probe.cil', Path(work) / 'probe.bin'
    src.write_text(PROBE)
    try:
        run = subprocess.run([secilc, str(src), '-M', 'true', '-c', '30', '-o', str(out), '-f', os.devnull],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             timeout=120, check=False, env=tool_env(secilc))
    except OSError as exc:
        raise Stop('cannot start %s (%s)' % (secilc, type(exc).__name__)) from None
    if run.returncode or not out.is_file() or out.read_bytes()[:4] != struct.pack('<I', MAGIC):
        first = run.stderr.decode('utf-8', 'replace').strip().splitlines()[:1]
        raise Stop('%s does not run on this host (exit %d%s). Android host tools need their own lib64 '
                   'directory beside bin.' % (secilc, run.returncode, ': ' + first[0][:160] if first else ''))


def compile_like_init(tree, secilc, work, strict=False, version=None):
    """Run secilc with init's flags. strict=True leaves out -N (see docs/boot-loop.md)."""
    vers, sources = init_sources(tree)
    paths = []
    for n, (part, rel) in enumerate(sources):
        p = Path(work) / ('%02d-%s-%s' % (n, part, rel.rsplit('/', 1)[1]))
        p.write_bytes(tree.read(part, rel))
        paths.append(str(p))
    out = Path(work) / ('strict.bin' if strict else 'init.bin')
    argv = [secilc, paths[0], '-m', '-M', 'true', '-G'] + ([] if strict else ['-N'])
    argv += ['-c', version or policy_version(tree), paths[1], '-o', str(out), '-f', os.devnull]
    argv += paths[2:]
    run = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, timeout=1800, check=False, env=tool_env(secilc))
    log = run.stderr.decode('utf-8', 'replace')
    data = out.read_bytes() if run.returncode == 0 and out.is_file() else None
    return dict(exit_code=run.returncode, sources=['/%s/%s' % s for s in sources],
                vendor_mapping=vers, neverallow_check=strict,
                neverallow_failures=len(re.findall(r'(?m)^neverallow check failed', log)),
                log_tail=log[-1500:] if run.returncode else ''), data


def property_labels(tree):
    """Every label init creates an area for, with the first property that uses it."""
    labels = {SERIAL: dict(file='bionic ContextsSerialized', line=0, property='')}
    files = 0
    for part, stem in CONTEXT_FILES:
        rel = 'etc/selinux/%s_property_contexts' % stem
        if not tree.has(part, rel):
            continue
        files += 1
        for n, row in enumerate(tree.read(part, rel).splitlines(), 1):
            row = row.partition(b'#')[0]
            for m in LABEL.finditer(row):
                labels.setdefault(m.group(1).decode(), dict(
                    file='/%s/%s' % (part, rel), line=n,
                    property=row.split()[0].decode('ascii', 'replace')))
    if not files:
        raise Stop('no property_contexts file in the input')
    return files, labels


def mask_unknown_capabilities(data, known):
    """Clear policy capability bits the host libsepol cannot name.

    Capabilities switch kernel behaviour. They do not add or remove allow
    rules, so the access decisions below are unaffected.
    """
    try:
        magic, n = struct.unpack_from('<II', data, 0)
        if magic != MAGIC or n > 64:
            return data, []
        at = 8 + n
        version = struct.unpack_from('<I', data, at)[0]
        at += 16
        if version < 22:
            return data, []
        mapsize, _, count = struct.unpack_from('<III', data, at)
        if mapsize != 64 or count > 16:
            return data, []
        buf = bytearray(data)
        dropped = []
        for i in range(count):
            where = at + 12 + i * 12
            start, bits = struct.unpack_from('<IQ', buf, where)
            for bit in range(64):
                if bits >> bit & 1 and not known(start + bit):
                    bits &= ~(1 << bit)
                    dropped.append(start + bit)
            struct.pack_into('<Q', buf, where + 4, bits)
        return bytes(buf), dropped
    except struct.error:
        return data, []


class Policy:
    """A binary kernel policy loaded into the host libsepol."""

    def __init__(self, data, library=None):
        if len(data) < 64 or struct.unpack_from('<I', data, 0)[0] != MAGIC:
            raise Stop('not a binary SELinux kernel policy')
        try:
            lib = self.lib = ctypes.CDLL(library or 'libsepol.so.2')
        except OSError:
            raise Stop('libsepol.so.2 not found. Install libsepol or pass --libsepol.') from None
        u32, u16, ptr = ctypes.c_uint32, ctypes.c_uint16, ctypes.c_void_p
        try:
            lib.sepol_polcap_getname.restype = ctypes.c_char_p
            lib.sepol_polcap_getname.argtypes = [ctypes.c_uint]
            lib.sepol_set_policydb_from_file.argtypes = [ptr]
            lib.sepol_context_to_sid.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(u32)]
            lib.sepol_string_to_security_class.argtypes = [ctypes.c_char_p, ctypes.POINTER(u16)]
            lib.sepol_string_to_av_perm.argtypes = [u16, ctypes.c_char_p, ctypes.POINTER(u32)]
            lib.sepol_compute_av_reason.argtypes = [u32, u32, u16, u32, ctypes.c_void_p,
                                                    ctypes.POINTER(ctypes.c_uint)]
        except AttributeError:
            raise Stop('this libsepol does not export the access query functions (3.4 or newer needed)') from None
        data, self.masked = mask_unknown_capabilities(
            data, lambda bit: lib.sepol_polcap_getname(bit) is not None)
        libc = ctypes.CDLL(None)
        libc.fopen.restype = ptr
        libc.fopen.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        libc.fclose.argtypes = [ptr]
        with tempfile.NamedTemporaryFile(prefix='policy-gate-') as tmp:
            tmp.write(data)
            tmp.flush()
            fp = libc.fopen(os.fsencode(tmp.name), b'rb')
            if not fp:
                raise Stop('cannot reopen the temporary policy copy')
            try:
                if lib.sepol_set_policydb_from_file(fp):
                    raise Stop('the libsepol of this PC cannot load the policy. Either the library is older than '
                               'the policy or the file is damaged. Try --libsepol with a newer one.')
            finally:
                libc.fclose(fp)

    def sid(self, context):
        out = ctypes.c_uint32()
        raw = context.encode('ascii')
        return None if self.lib.sepol_context_to_sid(raw, len(raw), ctypes.byref(out)) else out.value

    def klass(self, name):
        out = ctypes.c_uint16()
        return None if self.lib.sepol_string_to_security_class(name.encode(), ctypes.byref(out)) else out.value

    def perm(self, klass, name):
        out = ctypes.c_uint32()
        return None if self.lib.sepol_string_to_av_perm(klass, name.encode(), ctypes.byref(out)) else out.value

    def allowed(self, source, target, klass, wanted):
        """Return the granted subset of wanted and why the rest is denied."""
        decision = (ctypes.c_uint32 * 16)()
        reason = ctypes.c_uint()
        if self.lib.sepol_compute_av_reason(source, target, klass, wanted, decision, ctypes.byref(reason)):
            raise Stop('libsepol could not compute an access decision')
        return decision[0] & wanted, [name for bit, name in REASONS if reason.value & bit]


def check_labels(policy, labels):
    """Can u:r:init:s0 label, size and map an area for each property label?"""
    init = policy.sid('u:r:init:s0')
    if init is None:
        raise Stop('u:r:init:s0 is not a valid context in this policy')
    fclass = policy.klass('file')
    if fclass is None:
        raise Stop('the policy has no file class')
    bits = {}
    for name in CRITICAL:
        bits[name] = policy.perm(fclass, name)
        if bits[name] is None:
            raise Stop('the file class has no %s permission' % name)
    wanted = 0
    for b in bits.values():
        wanted |= b
    fs = policy.klass('filesystem')
    assoc = policy.perm(fs, 'associate') if fs is not None else None
    tmpfs = policy.sid('u:object_r:tmpfs:s0') if assoc is not None else None
    failures = []
    for label in sorted(labels):
        target = policy.sid('u:object_r:%s:s0' % label)
        if target is None:
            failures.append(dict(labels[label], label=label, problem='invalid_context', missing=[]))
            continue
        got, why = policy.allowed(init, target, fclass, wanted)
        missing = [n for n in CRITICAL if not got & bits[n]]
        problem = 'init_denied' if missing else None
        if tmpfs is not None and not policy.allowed(target, tmpfs, fs, assoc)[0]:
            missing.append('associate(tmpfs)')
            problem = problem or 'no_tmpfs_association'
        if problem:
            failures.append(dict(labels[label], label=label, problem=problem, missing=missing,
                                 denied_by=why))
    return failures


def digest(data):
    return hashlib.sha256(data).hexdigest()


def evaluate(tree, args, say):
    report = dict(schema='pdx256-policy-gate-1', input=tree.origin,
                  phone_access=False, verdict='not_evaluated')
    choice = report['init_policy_source'] = decide(tree)
    files, labels = property_labels(tree)
    report['property_context_files'] = files
    report['property_labels'] = len(labels)
    say('Property labels   | %d from %d context files' % (len(labels), files))
    candidates = []
    if args.policy:
        data = Path(args.policy).read_bytes()
        candidates.append(('given file', data))
        report['init_policy_source'] = dict(source='given', reason='--policy')
    else:
        say('Init would        | %s (%s)' % (
            {'precompiled': 'load ' + str(choice['cache']), 'compile': 'compile the CIL files on the phone',
             'unknown': 'probably load ' + str(choice['cache'])}[choice['source']]
            if choice['cache'] or choice['source'] == 'compile' else 'unknown', choice['reason']))
        if choice['source'] == 'compile':
            state = 'present' if tree.phone_secilc else 'missing' if tree.target_files else 'not_in_input'
            report['phone_secilc'] = state
            if state == 'missing':
                report['verdict'] = 'init_has_no_compiler'
                say('FAIL | init would compile on the phone, and SYSTEM/bin/secilc is not in this input.')
                return report, 1
            say('Compiler on phone | ' + ('/system/bin/secilc is in the input' if state == 'present'
                                          else 'not checked. This input does not list /system/bin'))
        if choice['source'] in ('precompiled', 'unknown') and choice['cache']:
            part = choice['cache'].split('/')[1]
            candidates.append(('precompiled', tree.read(part, CACHE)))
        if args.compile or args.save_policy or choice['source'] == 'compile':
            with tempfile.TemporaryDirectory(prefix='policy-gate-') as work:
                secilc = working_secilc(args.secilc, work)
                row, data = compile_like_init(tree, secilc, work, version=args.policy_version)
                report['compile'] = row
                if data is None and TOO_OLD.search(row['log_tail']):
                    raise Stop('%s is older than this policy and cannot read it. Pass --secilc with the one of '
                               'the Android tree. This says nothing about the images.' % secilc)
                if data is None:
                    report['verdict'] = 'init_compile_fails'
                    say('FAIL | secilc with init\'s flags exits %d. Init cannot build a policy.' % row['exit_code'])
                    say(row['log_tail'].rstrip())
                    return report, 1
                row.update(bytes=len(data), sha256=digest(data))
                say('Compiled like init | %d sources | %d bytes | %s' % (
                    len(row['sources']), len(data), row['sha256'][:16]))
                if candidates:
                    row['equals_precompiled'] = data == candidates[0][1]
                    say('Precompiled file   | %s the compile of the CIL files beside it' % (
                        'matches' if row['equals_precompiled'] else 'DIFFERS from'))
                candidates.append(('compiled', data))
                if args.save_policy:
                    with open(args.save_policy, 'xb') as out:
                        out.write(data)
                    row['saved'] = True
                    say('Saved              | %s' % args.save_policy)
    if not candidates:
        raise Stop('nothing to evaluate. The input has no precompiled policy and no complete CIL set.')
    report['policies'] = []
    worst = 0
    for name, data in candidates:
        policy = Policy(data, args.libsepol)
        failures = check_labels(policy, labels)
        fatal = bool(failures)
        report['policies'].append(dict(
            which=name, bytes=len(data), sha256=digest(data),
            masked_policy_capabilities=policy.masked, unlabelable=failures,
            init_can_label_all_property_areas=not fatal))
        if fatal:
            worst = 1
            say('FAIL | %s policy %s | init cannot set up %d of %d property areas' % (
                name, digest(data)[:16], len(failures), len(labels)))
            for row in failures:
                detail = 'context is not valid' if row['problem'] == 'invalid_context' else \
                    'missing ' + ' '.join(row['missing'])
                first = ' | first used by %s at %s:%d' % (row['property'], row['file'], row['line']) \
                    if row['line'] else ''
                say('     %-34s %s%s' % (row['label'], detail, first))
        else:
            say('PASS | %s policy %s | init may label, size and map all %d property areas' % (
                name, digest(data)[:16], len(labels)))
    # The policy init actually loads decides the verdict. With --compile on a
    # tree whose precompiled file is used, the compiled result is a comparison.
    used = report['policies'][0] if report['init_policy_source']['source'] != 'compile' \
        else report['policies'][-1]
    report['verdict'] = 'ok' if used['init_can_label_all_property_areas'] else \
        'init_cannot_initialize_property_area'
    if worst and report['verdict'] == 'ok':
        report['verdict'] = 'ok_but_other_candidate_fails'
    if report['verdict'] == 'init_cannot_initialize_property_area':
        say('Second-stage init stops in PropertyInit() with "Failed to initialize property area".')
    return report, 0 if report['verdict'] == 'ok' else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], allow_abbrev=False)
    parser.add_argument('input', nargs='+',
                        help='target-files ZIP, startup sample ZIP or directory of partition trees. '
                             'Prefix with partitions to take only those, as in vendor,odm=device.zip')
    parser.add_argument('--compile', action='store_true',
                        help='also compile the CIL files with init\'s flags and check the result')
    parser.add_argument('--secilc', help='path to the Android host secilc')
    parser.add_argument('--save-policy', metavar='FILE',
                        help='write the policy compiled with init\'s flags to this new file')
    parser.add_argument('--policy', help='check this binary policy instead of the one in the input')
    parser.add_argument('--policy-version', help='kernel policy version for --compile (default from the input, else 30)')
    parser.add_argument('--libsepol', help='path to libsepol.so.2')
    parser.add_argument('--json', help='write the report to this new file')
    args = parser.parse_args(argv)
    say = lambda text: print(text, flush=True)
    tree = None
    try:
        tree = Tree.open(*args.input)
        report, code = evaluate(tree, args, say)
    except Stop as exc:
        say('STOP | ' + str(exc))
        return 2
    except (OSError, zipfile.BadZipFile, subprocess.TimeoutExpired) as exc:
        say('STOP | ' + type(exc).__name__)
        return 2
    finally:
        if tree:
            tree.close()
    if args.json:
        with open(args.json, 'x') as out:
            out.write(json.dumps(report, sort_keys=True, indent=2) + '\n')
        say('Report            | ' + args.json)
    return code


if __name__ == '__main__':
    sys.exit(main())
