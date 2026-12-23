#!/usr/bin/env python3
"""Give the telephony service app of slot B the signature of this build, on the PC.

QtiTelephonyService.apk went into the release as a file that keeps its signature.
The signature it kept is the one of Android's public test key, which the lab build
used as its platform key. The release has its own platform key, so the phone does
not treat the app as a platform app: the rule that gives the process com.qti.phone
its role asks for exactly that, the app runs as an ordinary app, is refused its
radio service and restarts without end.

This tool replaces the signature and nothing else. The files inside the APK stay
byte for byte as they are. It puts the APK back into system_ext with the owner,
mode and label it had, seals the image again and signs a vbmeta_system_b that
describes it. Before it signs it proves, from the images, that the key it will use
is the one this system calls "platform".

    python3 -I b_sign_app.py --dry-run     everything, with a throwaway key. Saves nothing
    python3 -I b_sign_app.py               asks for the signing passphrase once

It starts from the image set the phone runs: the newest ~/xperia-265/pdx256-gapps-b-*
folder, or the one named with --base. Output: ~/xperia-265/pdx256-signed-b-<id>/ with
system_ext_b.img, vbmeta_system_b.img, flash-b.sh (check | flash, for fastbootd), an
undo folder that puts the two earlier images back, README.txt and manifest.json.

It sends no phone command. b_gapps.py, b_fastboot_pkg.py, b_policy_fix.py and
policy_gate.py must lie beside this file. It needs e2fsprogs and openssl.
"""
import argparse
import base64
import hashlib
import hmac
import inspect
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
    import b_gapps as gapps
    import b_policy_fix as fix
except ImportError as exc:
    sys.exit('STOP | b_gapps.py, b_fastboot_pkg.py, b_policy_fix.py and policy_gate.py must lie beside this file: %s' % exc)

Stop, need, sha, say = fix.Stop, fix.need, fix.sha, fix.say
BLOCK = fix.BLOCK
PART, TOP = 'system_ext', 'vbmeta_system'
TARGET = '/app/QtiTelephonyService/QtiTelephonyService.apk'
PACKAGE = 'com.qualcomm.qti.telephonyservice'
PROCESS = 'com.qti.phone'
ROLE = 'platform'
BASE_PREFIX = 'pdx256-gapps-b-'
OUT_PREFIX = 'pdx256-signed-b-'
# SHA-256 of the platform certificate in target/product/security of AOSP and LineageOS.
# Its private key is public. Android shows this certificate as "b4addb29" in dumpsys.
TEST_PLATFORM = 'c8a2e9bccf597c2fb6dc66bee293fc13f2fc47ec77bc6b2b0d52c11f51192ab8'
KEY_API = ('VAULT', 'MANIFEST', 'SCHEMA', '_directory', '_read', '_ask', '_mac', '_tmpfs', '_program', '_verify')
APKSIGNER_HINTS = tuple(h.rsplit('/', 2)[0] + '/framework/apksigner.jar' for h in fix.gate.TOOL_HINTS)
TOOL_DIRS = gapps.TOOL_DIRS

# ---- 1. the APK signature, schemes v2 and v3 ----------------------------------------

V2, V3, PADDING = 0x7109871a, 0xf05368c0, 0x42726577
STRIPPING = 0xbeeff00d
MAGIC = b'APK Sig Block 42'
CHUNK = 1 << 20
# RSASSA-PKCS1-v1_5 with SHA-256 or SHA-512. The id, the hash and the DigestInfo header.
ALGOS = {0x0103: ('sha256', bytes.fromhex('3031300d060960864801650304020105000420')),
         0x0104: ('sha512', bytes.fromhex('3051300d060960864801650304020305000440'))}
RSA_OID = bytes.fromhex('2a864886f70d010101')
V3_MIN_SDK, MAX_SDK = 28, 0x7fffffff


def u32(buf, pos):
    need(pos + 4 <= len(buf), 'a signature field is cut short')
    return struct.unpack_from('<I', buf, pos)[0]


def take(buf, pos):
    n = u32(buf, pos)
    need(pos + 4 + n <= len(buf), 'a signature field is longer than its container')
    return buf[pos + 4:pos + 4 + n], pos + 4 + n


def items(buf):
    out, pos = [], 0
    while pos < len(buf):
        one, pos = take(buf, pos)
        out.append(one)
    return out


def lp(data):
    return struct.pack('<I', len(data)) + data


def seq(parts):
    return b''.join(lp(p) for p in parts)


def split(data):
    """The four parts of an APK: entries, signing block, central directory, end record."""
    end = data.rfind(b'PK\x05\x06')
    need(end >= 0 and len(data) - end >= 22, 'not a ZIP file')
    need(end + 22 + struct.unpack_from('<H', data, end + 20)[0] == len(data), 'the ZIP end record is not at the end')
    need(data[max(0, end - 20):end][:4] != b'PK\x06\x07', 'ZIP64 archives are not supported')
    count, total, size, offset = struct.unpack_from('<HHII', data, end + 8)
    need(count == total and offset + size == end, 'the central directory does not end at the ZIP end record')
    start, pairs = offset, []
    if offset >= 32 and data[offset - 16:offset] == MAGIC:
        length = struct.unpack_from('<Q', data, offset - 24)[0]
        start = offset - length - 8
        need(length >= 24 and start >= 0 and struct.unpack_from('<Q', data, start)[0] == length,
             'the signing block is damaged')
        pos, stop = start + 8, offset - 24
        while pos < stop:
            need(pos + 12 <= stop, 'the signing block is damaged')
            n, ident = struct.unpack_from('<QI', data, pos)
            need(n >= 4 and pos + 8 + n <= stop, 'the signing block is damaged')
            pairs.append((ident, data[pos + 12:pos + 8 + n]))
            pos += 8 + n
    return dict(entries=data[:start], directory=data[offset:end], end=data[end:], pairs=pairs)


def content_digest(parts, where, name):
    """The digest both schemes sign: every part in 1 MiB chunks, then the digest of those.
    The end record counts as if the central directory began where the signing block does."""
    tail = bytearray(parts['end'])
    struct.pack_into('<I', tail, 16, where)
    chunks = []
    for part in (parts['entries'], parts['directory'], bytes(tail)):
        for pos in range(0, len(part), CHUNK):
            piece = part[pos:pos + CHUNK]
            chunks.append(hashlib.new(name, b'\xa5' + struct.pack('<I', len(piece)) + piece).digest())
    return hashlib.new(name, b'\x5a' + struct.pack('<I', len(chunks)) + b''.join(chunks)).digest()


def _tlv(data, pos, stop):
    need(pos + 2 <= stop, 'a certificate is cut short')
    tag, n, body = data[pos], data[pos + 1], pos + 2
    if n & 0x80:
        width = n & 0x7f
        need(0 < width <= 4 and body + width <= stop, 'a certificate is cut short')
        n = int.from_bytes(data[body:body + width], 'big')
        body += width
    need(body + n <= stop, 'a certificate is cut short')
    return tag, body, body + n


def _fields(data, start, stop):
    out, pos = [], start
    while pos < stop:
        tag, body, after = _tlv(data, pos, stop)
        out.append((tag, pos, body, after))
        pos = after
    return out


def public_key(cert):
    """(SubjectPublicKeyInfo, modulus, exponent) of an X.509 certificate with an RSA key."""
    tag, body, after = _tlv(cert, 0, len(cert))
    need(tag == 0x30 and after == len(cert), 'not a certificate')
    tbs = _fields(cert, body, after)[0]
    rows = _fields(cert, tbs[2], tbs[3])
    rows = rows[1:] if rows and rows[0][0] == 0xa0 else rows
    need(len(rows) >= 6 and rows[5][0] == 0x30, 'unexpected certificate layout')
    info = cert[rows[5][1]:rows[5][3]]
    algo, bits = _fields(info, *_tlv(info, 0, len(info))[1:])[:2]
    oid = _fields(info, algo[2], algo[3])[0]
    need(info[oid[2]:oid[3]] == RSA_OID and bits[0] == 0x03 and info[bits[2]] == 0, 'the certificate does not hold an RSA key')
    key = info[bits[2] + 1:bits[3]]
    n, e = _fields(key, *_tlv(key, 0, len(key))[1:])[:2]
    need(n[0] == e[0] == 0x02, 'the certificate does not hold an RSA key')
    return info, int.from_bytes(key[n[2]:n[3]], 'big'), int.from_bytes(key[e[2]:e[3]], 'big')


def rsa_ok(n, e, algo, message, signature):
    name, head = ALGOS[algo]
    size = (n.bit_length() + 7) // 8
    wanted = head + hashlib.new(name, message).digest()
    block = b'\x00\x01' + b'\xff' * (size - len(wanted) - 3) + b'\x00' + wanted
    return len(signature) == size and pow(int.from_bytes(signature, 'big'), e, n) == int.from_bytes(block, 'big')


def signers(value, scheme):
    rows, _ = take(value, 0)
    out = []
    for signer in items(rows):
        signed, pos = take(signer, 0)
        pos += 8 if scheme == 3 else 0
        signatures, pos = take(signer, pos)
        key, pos = take(signer, pos)
        digests, at = take(signed, 0)
        certs, at = take(signed, at)
        out.append(dict(signed=signed, key=key, certs=items(certs),
                        digests=[(u32(d, 0), take(d, 4)[0]) for d in items(digests)],
                        signatures=[(u32(s, 0), take(s, 4)[0]) for s in items(signatures)]))
    return out


def read_signature(data):
    """Who signed an APK under v2 and v3, and whether those signatures hold.
    Returns {scheme: [dict(cert=DER, checked=bool)]}. A signature this tool can check
    and that does not hold stops the run. One of another kind is reported unchecked."""
    parts = split(data)
    out = {}
    for scheme, ident in ((2, V2), (3, V3)):
        values = [v for i, v in parts['pairs'] if i == ident]
        if not values:
            continue
        need(len(values) == 1, 'the APK holds two v%d signature blocks' % scheme)
        out[scheme] = []
        for signer in signers(values[0], scheme):
            need(signer['certs'], 'a signer carries no certificate')
            cert, checked = signer['certs'][0], False
            listed = dict(signer['digests'])
            for algo, signature in signer['signatures']:
                if algo not in ALGOS:
                    continue
                info, n, e = public_key(cert)
                need(info == signer['key'] and rsa_ok(n, e, algo, signer['signed'], signature) and
                     listed.get(algo) == content_digest(parts, len(parts['entries']), ALGOS[algo][0]),
                     'the v%d signature of the APK does not hold' % scheme)
                checked = True
            out[scheme].append(dict(cert=cert, checked=checked))
    return out


def signing_block(pairs):
    body = b''.join(struct.pack('<QI', len(value) + 4, ident) + value for ident, value in pairs)
    size = 8 + len(body) + 8 + 16
    if size % 4096:
        pad = 4096 - size % 4096
        pad += 4096 if pad < 12 else 0
        body += struct.pack('<QI', pad - 8, PADDING) + bytes(pad - 12)
        size += pad
    return struct.pack('<Q', size - 8) + body + struct.pack('<Q', size - 8) + MAGIC


def sign_apk(data, cert, sign):
    """The same APK signed under v2 and v3 by one RSA key. sign(algo, message) -> signature.
    Entries, central directory and end record keep their bytes. An earlier signing block
    is dropped. Only the offset of the central directory changes."""
    parts = split(data)
    info, n, _ = public_key(cert)
    algo = 0x0103 if n.bit_length() <= 3072 else 0x0104
    where = len(parts['entries'])
    digests = seq([struct.pack('<I', algo) + lp(content_digest(parts, where, ALGOS[algo][0]))])
    certs = seq([cert])
    sdk = struct.pack('<II', V3_MIN_SDK, MAX_SDK)
    signed2 = lp(digests) + lp(certs) + lp(seq([struct.pack('<II', STRIPPING, 3)])) + lp(b'')
    signed3 = lp(digests) + lp(certs) + sdk + lp(b'')

    def signature(message):
        return lp(seq([struct.pack('<I', algo) + lp(sign(algo, message))]))
    two = lp(seq([lp(signed2) + signature(signed2) + lp(info)]))
    three = lp(seq([lp(signed3) + sdk + signature(signed3) + lp(info)]))
    block = signing_block([(V2, two), (V3, three)])
    tail = bytearray(parts['end'])
    struct.pack_into('<I', tail, 16, where + len(block))
    return parts['entries'] + block + parts['directory'] + bytes(tail)


def check_signed(old, new, cert):
    """The new APK is signed by this certificate alone, and its content is the old content."""
    before, after = split(old), split(new)
    need(before['entries'] == after['entries'] and before['directory'] == after['directory'] and
         before['end'][:16] == after['end'][:16] and before['end'][20:] == after['end'][20:],
         'signing changed more than the signature')
    found = read_signature(new)
    need(set(found) == {2, 3} and all(len(rows) == 1 and rows[0]['checked'] and rows[0]['cert'] == cert
                                      for rows in found.values()), 'the new signature is not the one intended')
    try:
        with zipfile.ZipFile(io.BytesIO(old)) as a, zipfile.ZipFile(io.BytesIO(new)) as b:
            need(a.namelist() == b.namelist() and b.testzip() is None, 'the signed APK does not read back as the same archive')
            return len(b.namelist()), sorted(n for n in b.namelist() if re.fullmatch(r'META-INF/[^/]+\.(SF|RSA|DSA|EC)', n))
    except zipfile.BadZipFile as exc:
        raise Stop('the signed APK is not a readable archive: %s' % exc) from exc


def openssl(*args, data=None):
    path = shutil.which('openssl', path=TOOL_DIRS)
    need(path, 'the program openssl is missing')
    try:
        p = subprocess.run([path, *map(str, args)], input=data, capture_output=True, timeout=120, check=False,
                           env=dict(PATH=TOOL_DIRS, LC_ALL='C', OPENSSL_CONF='/dev/null'))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop('openssl did not run: %s' % exc) from exc
    need(p.returncode == 0, 'openssl %s failed: %s' % (args[0], p.stderr.decode('utf8', 'replace').strip()[-300:]))
    return p.stdout


def key_signer(key):
    """Sign with a private key file. The key is read by openssl, never by this program."""
    def sign(algo, message):
        return openssl('dgst', '-' + ALGOS[algo][0], '-sign', key, data=message)
    return sign


def der_of(pem):
    if pem[:2] == b'\x30\x82':
        return bytes(pem)
    found = re.search(rb'-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----', pem, re.S)
    need(found, 'not a PEM certificate')
    try:
        return base64.b64decode(found.group(1), validate=False)
    except ValueError as exc:
        raise Stop('not a PEM certificate: %s' % exc) from exc


def dumpsys(cert):
    """The eight digits Android's "dumpsys package" prints for a signing certificate."""
    h = 1
    for b in cert:
        h = (31 * h + (b - 256 if b > 127 else b)) & 0xffffffff
    return '%x' % h


def apksigner(apk, cert, work):
    """Android's own verifier, where this PC has it. Returns its report, or None without it."""
    java = shutil.which('java', path=TOOL_DIRS)
    jar = next((str(fix.HOME / h) for h in APKSIGNER_HINTS if (fix.HOME / h).is_file()), None)
    if not java or not jar:
        return None
    path = work / 'verify.apk'
    path.write_bytes(apk)
    try:
        p = subprocess.run([java, '-jar', jar, 'verify', '--min-sdk-version', str(V3_MIN_SDK), '--print-certs', str(path)],
                           capture_output=True, timeout=300, check=False, stdin=subprocess.DEVNULL,
                           env=dict(PATH=TOOL_DIRS, LC_ALL='C'))
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        path.unlink()
    text = (p.stdout + p.stderr).decode('utf8', 'replace')
    if p.returncode != 0 and 'DOES NOT VERIFY' not in text and 'certificate SHA-256' not in text:
        return None
    need(p.returncode == 0 and sha(cert) in text.lower(), 'Android\'s apksigner rejects the signed APK: %s' % text.strip()[-300:])
    return text


# ---- 2. the image set the phone runs ------------------------------------------------

def find_base(root, explicit=None):
    if explicit:
        folder = Path(explicit).expanduser().resolve()
        need(folder.is_dir(), 'no folder ' + str(explicit))
        return folder
    hits = sorted((p for p in Path(root).glob(BASE_PREFIX + '*') if (p / 'manifest.json').is_file()),
                  key=lambda p: p.stat().st_mtime)
    need(hits, 'no folder ~/xperia-265/%s* found. Name the image set the phone runs with --base' % BASE_PREFIX)
    return hits[-1]


def file_sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 22), b''):
            h.update(chunk)
    return h.hexdigest()


def base_set(folder, wanted, optional):
    """Paths of the images of a built set, each checked against the set's own SHA256SUMS."""
    try:
        manifest = json.loads((folder / 'manifest.json').read_text())
        sums = dict(reversed(line.split('  ', 1)) for line in (folder / 'SHA256SUMS').read_text().splitlines() if line)
    except (OSError, ValueError) as exc:
        raise Stop('%s is not a finished image set: %s' % (folder.name, exc)) from exc
    need(manifest.get('status', 'built') == 'built', folder.name + ' is not a finished image set')
    out = {}
    for name in wanted + optional:
        path = folder / (name + '_b.img')
        if not path.is_file():
            need(name in optional, '%s lacks %s_b.img' % (folder.name, name))
            continue
        need(sums.get(path.name) == file_sha(path), '%s in %s is not the file the set was built with' % (path.name, folder.name))
        out[name] = path
    return out, sums


def file_names(ext, fs):
    try:
        with open(fs, 'rb') as f:
            image = ext.d.Image(f)
            return [name for name, node in image.walk('') if stat.S_ISREG(ext.d._u16(node, 0))]
    except ValueError as exc:
        raise Stop('the filesystem %s could not be read: %s' % (Path(fs).name, exc)) from exc


def mac_rows(texts):
    """{certificate DER: seinfo} from mac_permissions files. Signers with one certificate only."""
    out = {}
    for text in texts:
        need(b'<!DOCTYPE' not in text.upper() and b'<!ENTITY' not in text.upper(), 'unexpected markup in a mac_permissions file')
        try:
            tree = ET.fromstring(text)
        except ET.ParseError as exc:
            raise Stop('a mac_permissions file could not be read: %s' % exc) from exc
        for signer in tree.findall('signer'):
            certs = [signer.attrib['signature']] if 'signature' in signer.attrib else []
            certs += [c.attrib.get('signature', '') for c in signer.findall('cert')]
            info = signer.find('seinfo')
            if len(certs) == 1 and info is not None and re.fullmatch(r'(?:[0-9a-fA-F]{2})+', certs[0]):
                out.setdefault(bytes.fromhex(certs[0]), info.attrib.get('value'))
    return out


def trust(ext, images):
    """What the images say about signers: the mac_permissions rows of every partition,
    the rules that name the telephony process, and who signed the framework."""
    texts, rules, apps = [], [], {}
    for name, path in sorted(images.items()):
        if name.startswith('vbmeta'):
            continue
        names = file_names(ext, path)
        macs = {n for n in names if n.endswith('mac_permissions.xml')}
        seapp = {n for n in names if n.endswith('seapp_contexts')}
        extra = {n for n in names if n.endswith('.apk') and name in ('vendor', 'odm') and re.search(r'/(priv-)?app/', n)}
        extra |= {n for n in names if n.endswith('/framework/framework-res.apk') and name == 'system'}
        extra |= {n for n in names if n == '/priv-app/ims/ims.apk' and name == PART}
        found = gapps.read_files(ext, path, macs | seapp | extra)
        texts += [found[n] for n in sorted(macs)]
        for n in sorted(seapp):
            rules += ['%s%s: %s' % (name, n, line.strip()) for line in found[n].decode('utf8', 'replace').splitlines()
                      if re.search(r'(^|\s)name=%s(\s|$)' % re.escape(PROCESS), line) and not line.lstrip().startswith('#')]
        apps.update({(name, n): found[n] for n in extra})
    return mac_rows(texts), rules, apps


def signer_of(apk):
    """The one certificate that signs an APK under its newest scheme, or None."""
    try:
        found = read_signature(apk)
    except Stop:
        return None
    rows = found.get(3) or found.get(2) or []
    return rows[0]['cert'] if len(rows) == 1 else None


def describe(cert, macs, platform):
    if cert is None:
        return 'not signed under v2 or v3, or by several signers'
    tag = 'this build\'s platform key' if cert == platform else 'Android\'s public test key' if sha(cert) == TEST_PLATFORM else 'another key'
    return 'signer %s (dumpsys %s), %s, seinfo %s' % (sha(cert)[:16], dumpsys(cert), tag, macs.get(cert, 'default'))


# ---- 3. the filesystem --------------------------------------------------------------

def replace_apk(ext, fs, path, data, work):
    """Put the file at path in place of the one there, with the same owner, mode and label.
    Its time moves on by one second, which is what makes Android read its signature again.
    Then read the whole filesystem back: nothing else may have changed."""
    before = gapps.inventory(ext, fs)
    old = before.get(path)
    need(old and stat.S_ISREG(old['mode']), '%s is not a file in the image' % path)
    host, label, script = work / 'new.apk', work / 'label.bin', work / 'edit.txt'
    host.write_bytes(data)
    for p in (host, label):
        need(gapps.HOST_PATH.fullmatch(str(p)), 'the work folder has a path debugfs cannot take: %s' % p)
    gapps.tool('debugfs', '-R', 'ea_get -f %s %s security.selinux' % (label, path), fs)
    need(label.is_file() and label.stat().st_size, 'the file in the image carries no label')
    blocks = lambda n: -(-n // BLOCK) + 2 + n // (32 << 20)
    first, _ = gapps.grow(fs, blocks(len(data)) - blocks(old['bytes']) + 8, 0)
    when = old['mtime'] + 1
    lines = ['rm %s' % path, 'write %s %s' % (host, path), 'sif %s mode 0%o' % (path, old['mode']),
             'sif %s uid %d' % (path, old['uid']), 'sif %s gid %d' % (path, old['gid'])]
    lines += ['sif %s %s @%d' % (path, field, when) for field in ('atime', 'ctime', 'mtime', 'crtime')]
    lines.append('ea_set -f %s %s security.selinux' % (label, path))
    script.write_text('\n'.join(lines) + '\n')
    said = gapps.tool('debugfs', '-w', '-f', script, fs)
    odd = [line for line in said.splitlines() if line.strip() and not line.startswith(('debugfs', 'Allocated inode'))]
    hint = ' debugfs said: %s' % odd[0][:200] if odd else ''
    gapps.tool('e2fsck', '-fn', fs)
    after = gapps.inventory(ext, fs)
    need(set(after) == set(before), 'the filesystem holds other entries than before.' + hint)
    for name, row in before.items():
        if name == path:
            continue
        keys = ('mode', 'uid', 'gid', 'attrs') + (() if stat.S_ISDIR(row['mode']) else ('bytes', 'sha256', 'mtime'))
        need(all(after[name][k] == row[k] for k in keys), 'an entry that was there changed: %s.%s' % (name or '/', hint))
    new = after[path]
    need(all(new[k] == old[k] for k in ('mode', 'uid', 'gid', 'attrs')) and new['bytes'] == len(data) and
         new['sha256'] == sha(data) and new['mtime'] == when, 'the new file is not as planned.' + hint)
    left = gapps.superblock(fs)
    return dict(entries=len(after), every_other_entry_unchanged=True, e2fsck_clean=True, label_kept=True,
                bytes_before=old['bytes'], bytes_after=len(data), mtime_before=old['mtime'], mtime_after=when,
                blocks_before=first['blocks'], blocks_after=left['blocks'], free_blocks_after=left['free_blocks'])


# ---- 4. the keys --------------------------------------------------------------------

def vault_public(kit, root, role=ROLE):
    """The public certificate of a signing role, read without any passphrase."""
    keys = kit.make.keys
    missing = [n for n in KEY_API if not hasattr(keys, n)]
    need(not missing, 'the key module of the R5.76 kit lacks ' + ', '.join(missing))
    vault = Path(root) / keys.VAULT
    need(vault.is_dir(), 'the key folder ~/xperia-265/%s is missing. Restore it first' % keys.VAULT)
    try:
        body = json.loads(keys._read(vault / keys.MANIFEST, 1 << 20))['body']
        need(body.get('schema') == keys.SCHEMA and role in body['roles'] and 'avb' in body['roles'],
             'the key folder holds no %s role' % role)
        pem = keys._read(vault / (role + '.x509.pem'))
        need(sha(pem) == body['files'][role + '.x509.pem'], 'the %s certificate in the key folder changed' % role)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Stop('the key folder could not be read: %s' % exc) from exc
    return der_of(pem), body['roles'][role]


def unlocked(kit, root, roles, use):
    """R5.76's unlock sequence (make576.build), for more than one role. use() gets
    {role: path of the unlocked key}. The keys live in memory-backed storage and are
    gone when this returns."""
    keys = kit.make.keys
    vault = Path(root) / keys.VAULT
    keys._directory(vault)
    doc = json.loads(keys._read(vault / keys.MANIFEST, 1 << 20))
    body = doc['body']
    need(body.get('schema') == keys.SCHEMA and all(r in body['roles'] for r in roles), 'the key folder is not the release set')
    password = keys._ask(False, print, lambda p: hmac.compare_digest(keys._mac(body, p), doc['hmac_sha256']))

    def load(name):
        value = keys._read(vault / name)
        need(sha(value) == body['files'][name], 'a signer in the key folder changed')
        return value
    with tempfile.TemporaryDirectory(dir=keys._tmpfs(), prefix='signapp-') as temp:
        folder, paths = Path(temp), {}
        with keys._program(folder, None) as (ssl, _):
            for role in roles:
                info = keys._verify(ssl, folder, role, body['roles'][role], load(role + '.x509.pem'),
                                    load(role + '.enc.pem'), password, False)
                need(info == body['keys'][role], 'the %s key is not the one on record' % role)
                paths[role] = folder / (role + '.pem')
                need(paths[role].is_file(), 'the kit did not unlock the %s key where expected' % role)
            return use(paths)


def throwaway(work, bits):
    """A key that exists for one dry run. It has the size of the real one, so the dry
    run predicts the real sizes."""
    key, cert = work / 'dry-key.pem', work / 'dry-cert.pem'
    openssl('req', '-x509', '-newkey', 'rsa:%d' % bits, '-nodes', '-keyout', key, '-out', cert, '-days', '2',
            '-subj', '/CN=dry run, not a signer')
    return key, der_of(cert.read_bytes())


def key_module_notes(kit):
    """How the kit's key module is called, for review. Source text only, no key material."""
    keys, out = kit.make.keys, []
    for name in ('_verify', '_program', '_ask'):
        try:
            out.append('%s%s' % (name, inspect.signature(getattr(keys, name))))
        except (TypeError, ValueError):
            out.append(name + ' (signature not readable)')
    try:
        out += ['    ' + line for line in inspect.getsource(keys._verify).splitlines()[:40]]
    except (OSError, TypeError):
        out.append('    (source of _verify not readable)')
    return out


# ---- 5. the whole run ---------------------------------------------------------------

README = '''The telephony service app of slot B, signed with this build's platform key
==========================================================================

@WHAT@

This folder was built from the image set in
  @BASE@
and is right only for a phone that runs that set. Check before you write, with
slot B running and root allowed for the shell:

  adb shell su -c 'sha256sum /dev/block/by-name/vbmeta_system_b'

It must print
  @OLDTOP@

Use
---
1. From Android:            adb reboot fastboot      (the screen shows fastbootd)
2. Read only:               ./flash-b.sh check
3. Write, your decision:    ./flash-b.sh flash
4. Start:                   fastboot reboot

It writes system_ext_b and vbmeta_system_b and nothing else. It does not touch
init_boot_b, the data or slot A.

After the start, read only:
  adb shell "ps -AZ | grep com.qti.phone"
The line should begin with u:r:vendor_qtelephony:s0 and keep the same process
number when you ask again a minute later.
  adb shell "dumpsys package @PACKAGE@ | grep -m1 signatures"
The line should show signatures:[@DIGITS@].

To go back
----------
From fastbootd:             undo/flash-b.sh flash
That writes the two images this folder was built from.

Do not publish this folder. The app is Qualcomm's and Sony's, and system_ext
holds the Google apps.
'''


def store(root, images, base, old, script_rows, super_bytes, readme, manifest):
    folder = Path(root) / (OUT_PREFIX + secrets.token_hex(4))
    folder.mkdir(mode=0o700)
    (folder / 'undo').mkdir(mode=0o700)
    for where, source in ((folder, images), (folder / 'undo', old)):
        sums = []
        for name in (PART, TOP):
            target = where / (name + '_b.img')
            if isinstance(source[name], bytes):
                fix.save(where, target.name, source[name])
            else:
                try:
                    os.link(source[name], target)
                except OSError:
                    shutil.copyfile(source[name], target)
            sums.append('%s  %s\n' % (file_sha(target), target.name))
        fix.save(where, 'SHA256SUMS', ''.join(sums))
        rows = script_rows[where.name == 'undo']
        fix.save(where, 'flash-b.sh', pkg.script(rows, super_bytes, 'b_sign_app.py'))
        os.chmod(where / 'flash-b.sh', 0o700)
    fix.save(folder, 'README.txt', readme)
    fix.save(folder, 'manifest.json', json.dumps(manifest, indent=1, sort_keys=True) + '\n')
    return folder


def build(kit, root, base=None, fec=None, dry_run=False, kit559=None, unlock=unlocked):
    root = Path(root)
    avb, make = kit.avb, kit.make
    folder = find_base(root, base)
    short = str(folder).replace(str(fix.HOME), '~')
    say('1/6  Reading the image set the phone runs: %s' % short)
    paths, sums = base_set(folder, (PART, TOP, 'system'), ('vendor', 'odm', 'product'))
    ext = fix.load_ext(kit559)
    old_image, old_top = paths[PART].read_bytes(), paths[TOP].read_bytes()
    rec, old_tree = fix.recipe(avb, old_image, PART)
    fix.in_table(make, old_top, old_tree, PART)
    report = dict(schema='pdx256-signed-b-1', phone_access=False, base=dict(
        folder=folder.name, images={n: sums[p.name] for n, p in sorted(paths.items())}))
    say('     %d images match the set\'s own list | %s_b is described by %s_b' % (len(paths), PART, TOP))

    with tempfile.TemporaryDirectory(prefix='signapp-', dir=str(root)) as temp:
        work = Path(temp)
        tool_py = None
        if getattr(kit, 'avbtool_source', None):
            tool_py = work / 'avbtool.py'
            tool_py.write_bytes(kit.avbtool_source)
        need(tool_py or fix.AVBTOOL.is_file(), 'avbtool.py not found')
        fs = work / (PART + '.ext4')
        fs.write_bytes(old_image[:rec['data_bytes']])

        say('2/6  The app as it is installed')
        apk = gapps.read_files(ext, fs, {TARGET}).get(TARGET)
        need(apk, 'the image holds no %s' % TARGET)
        summary = gapps.apk_summary(io.BytesIO(apk))
        need(summary['package'] == PACKAGE, 'the file is the app %s, not %s' % (summary['package'], PACKAGE))
        found = read_signature(apk)
        need(found, 'the app carries no v2 or v3 signature. This tool does not handle that')
        certs = {row['cert'] for rows in found.values() for row in rows}
        need(len(certs) == 1 and all(row['checked'] for rows in found.values() for row in rows),
             'the app is signed in a way this tool does not handle')
        current = certs.pop()
        say('     %s, %d bytes, shared user %s' % (PACKAGE, len(apk), summary['shared']))
        say('     signed under %s by %s (dumpsys %s). The signature holds' % (
            ' and '.join('v%d' % s for s in sorted(found)), sha(current)[:16], dumpsys(current)))

        say('3/6  The key this system calls "platform"')
        macs, rules, apps = trust(ext, dict(paths, **{PART: fs}))
        platform, bits = vault_public(kit, root)
        _, modulus, _ = public_key(platform)
        need(modulus.bit_length() == bits, 'the platform certificate does not have the size on record')
        framework = [signer_of(data) for (part, name), data in apps.items() if name.endswith('framework-res.apk')]
        need(len(framework) == 1 and framework[0] == platform,
             'the framework in the system image is not signed with the platform key in your key folder')
        need(macs.get(platform) == 'platform',
             'the system does not give apps signed with your platform key the seinfo "platform"')
        need(sha(platform) != TEST_PLATFORM, 'the platform key in your key folder is Android\'s public test key')
        say('     the certificate in your key folder, %s (dumpsys %s, RSA %d):' % (sha(platform)[:16], dumpsys(platform), bits))
        say('     it signs the framework of this system, and mac_permissions maps it to seinfo "platform"')
        for rule in rules:
            say('     rule | ' + rule)
        if not rules:
            say('     no rule for the process %s in the images at hand. The phone showed one' % PROCESS)
        report['trust'] = dict(platform_certificate_sha256=sha(platform), platform_dumpsys=dumpsys(platform), rsa_bits=bits,
                               signs_framework=True, seinfo='platform', rules_for_process=rules,
                               mac_permissions_signers=len(macs))
        report['other_apps'] = {}
        for (part, name), data in sorted(apps.items()):
            if name.endswith('framework-res.apk'):
                continue
            try:
                package = gapps.apk_summary(io.BytesIO(data))['package']
            except Stop:
                package = '?'
            line = describe(signer_of(data), macs, platform)
            report['other_apps']['%s%s' % (part, name)] = dict(package=package, signer=line)
            say('     also | %-8s %-46s %s' % (part, package, line))
        if current == platform:
            say('DONE | the app already carries this build\'s platform signature. Nothing to do.')
            report['status'] = 'already_signed'
            return report, None
        need(sha(current) == TEST_PLATFORM,
             'the app is signed by a key this tool does not replace: %s. It replaces Android\'s public test key only' % sha(current))
        say('     the app is signed with Android\'s public test key: seinfo %s. That is the fault' % macs.get(current, 'default'))
        need(macs.get(current) != 'platform', 'this system treats Android\'s public test key as its platform key')

        say('4/6  Checking that the sealing recipe reproduces the installed %s_b' % PART)
        fec = fix.find_fec(fec) if rec['fec_roots'] else None
        again, tree = fix.seal(avb, fs, len(old_image), rec, work / 'again', fec, tool_py, PART)
        covered = rec['data_bytes'] + rec['tree_bytes'] + rec['fec_bytes']
        need(tree.encode() == old_tree.encode() and again[:covered] == old_image[:covered],
             'the sealing recipe does not reproduce the installed %s_b' % PART)
        del again
        shutil.rmtree(work / 'again')

        def rest(keys):
            if dry_run:
                key, cert = throwaway(work, bits)
            else:
                key, cert = keys[ROLE], platform
            new = sign_apk(apk, cert, key_signer(key))
            count, stale = check_signed(apk, new, cert)
            also = apksigner(new, cert, work)
            say('     %d -> %d bytes | all %d files inside are byte for byte the same | v2 and v3 hold' % (
                len(apk), len(new), count))
            say('     Android\'s apksigner %s' % ('verifies it too' if also else 'is not on this PC. Skipped'))
            if stale:
                say('     the old v1 signature files stay inside (%s). Android 9 and later read v3 and ignore them' % ', '.join(stale))
            say('6/6  %s: replacing the file, reading everything back, sealing' % PART)
            result = replace_apk(ext, fs, TARGET, new, work)
            length = fs.stat().st_size
            same = length == rec['data_bytes']
            image, new_tree = fix.seal(avb, fs, len(old_image) if same else None, dict(rec, data_bytes=length),
                                       work / 'fixed', fec, tool_py, PART)
            shutil.rmtree(work / 'fixed')
            need(len(image) % BLOCK == 0 and new_tree.root_digest != old_tree.root_digest, 'the new %s_b is not as intended' % PART)
            say('     %d other entries unchanged | owner, mode and label kept | %s_b %d -> %d bytes%s' % (
                result['entries'] - 1, PART, len(old_image), len(image), '' if len(image) != len(old_image) else ', the same size'))
            report.update(app=dict(path=TARGET, package=PACKAGE, shared_user=summary['shared'], bytes_before=len(apk),
                                   bytes_after=len(new), sha256_before=sha(apk), sha256_after=None if dry_run else sha(new),
                                   signer_before=sha(current), signer_after=None if dry_run else sha(cert),
                                   files_inside=count, files_inside_unchanged=True, stale_v1_files=stale,
                                   apksigner_verified=bool(also)),
                          filesystem=result,
                          image=dict(bytes_before=len(old_image), bytes_after=len(image), sha256_before=sha(old_image),
                                     sha256_after=None if dry_run else sha(image)))
            if dry_run:
                return image, None
            say('     Signing %s_b with the existing local signer' % TOP)
            top, untouched = gapps.resign(make, old_top, {PART: new_tree}, keys['avb'])
            report['signature'] = dict(resigning_the_original_reproduces_it=untouched, descriptors_changed=[PART])
            return image, top

        if dry_run:
            say('5/6  Dry run: signing the app with a throwaway key of the same size')
            image, _ = rest(None)
            say('DRY RUN PASSED | nothing saved | %s_b would be %d bytes, %s' % (PART, len(image), (
                'the size it has now' if len(image) == len(old_image) else 'and is resized when written')))
            for line in key_module_notes(kit):
                say('     key module | ' + line)
            report['status'] = 'dry_run_passed'
            return report, None
        say('5/6  Signing the app with the platform key. Never share your passphrase.')
        image, top = unlock(kit, root, (ROLE, 'avb'), rest)
    fix.in_table(make, top, fix.recipe(avb, image, PART)[1], PART)
    rows = ([(PART, len(image), True), (TOP, len(top), False)], [(PART, len(old_image), True), (TOP, len(old_top), False)])
    report.update(status='built', images={PART: dict(bytes=len(image), sha256=sha(image)),
                                           TOP: dict(bytes=len(top), sha256=sha(top))})
    what = ('%s in system_ext was signed with Android\'s public test key. It now carries the\n'
            'signature of this build\'s platform key (certificate %s).\nThe files inside the APK are unchanged.' % (
                TARGET.rsplit('/', 1)[1], sha(platform)[:16]))
    readme = README.replace('@WHAT@', what).replace('@BASE@', short).replace('@OLDTOP@', sha(old_top)).replace(
        '@PACKAGE@', PACKAGE).replace('@DIGITS@', dumpsys(platform))
    out = store(root, {PART: image, TOP: top}, folder, {PART: paths[PART], TOP: paths[TOP]}, rows, kit.super_bytes, readme, report)
    say('BUILT | %s' % str(out).replace(str(fix.HOME), '~'))
    say('      %s_b %s' % (PART, sha(image)))
    say('      %s_b %s' % (TOP, sha(top)))
    say('      the phone must run the set it was built from: vbmeta_system_b there is %s' % sha(old_top))
    say('      No phone command was sent.')
    return report, out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--dry-run', action='store_true', help='sign with a throwaway key. Needs no passphrase and saves nothing')
    ap.add_argument('--base', help='the image set the phone runs. Default: the newest ~/xperia-265/%s*' % BASE_PREFIX)
    ap.add_argument('--root', default=str(fix.ROOT))
    ap.add_argument('--kit576', default=str(fix.KIT576))
    ap.add_argument('--kit571', default=str(fix.KIT571))
    ap.add_argument('--kit559', default=str(fix.KIT559))
    ap.add_argument('--fec')
    args = ap.parse_args(argv)
    try:
        need(sys.flags.isolated and os.geteuid() != 0, 'run as your usual user with python3 -I. No sudo')
        need(hasattr(pkg, 'script') and hasattr(gapps, 'resign') and hasattr(gapps, 'grow'),
             'b_gapps.py or b_fastboot_pkg.py beside this file is an older copy. Download it again')
        fix.current_gate()
        os.umask(0o077)
        kit = fix.load_kits(Path(args.kit576).resolve(), Path(args.kit571).resolve())
        if not args.dry_run:
            need(sys.stdin.isatty() and sys.stdout.isatty(), 'signing needs an interactive terminal')
            for key in ('AVB_INVOCATION_LOGFILE', 'OPENSSL_MODULES', 'OPENSSL_ENGINES', 'OPENSSL_CONF',
                        'TMPDIR', 'TMP', 'TEMP'):
                os.environ.pop(key, None)
            os.environ.update(OPENSSL_CONF='/dev/null', LC_ALL='C', PATH='/usr/bin:/bin')
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        build(kit, Path(args.root), args.base, args.fec, args.dry_run, kit559=args.kit559)
        return 0
    except (Stop, fix.gate.Stop) as exc:
        say('STOP | %s' % exc)
        say('     Nothing was saved and no phone command was sent.')
        return 2


if __name__ == '__main__':
    sys.exit(main())
