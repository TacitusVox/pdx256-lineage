# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic Android XML and ZIP fixtures. No stock package or Android SDK."""
import io
from struct import pack
import unittest
import zipfile

from .manifest import inspect_apk


def compiled(utf8=True):
    strings = []
    no = 0xffffffff

    def idx(s):
        if s not in strings:
            strings.append(s)
        return strings.index(s)

    android = idx('http://schemas.android.com/apk/res/android')

    def attr(key, value, typ=3):
        return pack('<IIIHBBI', no if key == 'package' else android, idx(key), no,
                    8, 0, typ, idx(value) if typ == 3 else value)

    def tag(name, attrs=(), children=b''):
        def node(code, ext):
            return pack('<HHIIIII', code, 16, 24 + len(ext), 1, no, no, idx(name)) + ext
        body = pack('<6H', 20, 20, len(attrs), 0, 0, 0) + b''.join(attrs)
        return node(0x102, body) + children + node(0x103, b'')

    libs = tag('uses-library', [attr('name', 'required.lib')])
    libs += tag('uses-library', [attr('name', 'optional.lib'), attr('required', 0, 0x12)])
    sdk = tag('uses-sdk', [attr('minSdkVersion', 29, 16), attr('targetSdkVersion', 36, 16)])
    root = tag('manifest', [attr('package', 'test.synthetic'), attr('sharedUserId', 'sample.uid')],
               sdk + tag('application', [], libs))
    offsets, data = b'', b''
    for s in strings:
        offsets += pack('<I', len(data))
        data += (bytes([len(s), len(s)]) + s.encode() + b'\0' if utf8
                 else pack('<H', len(s)) + s.encode('utf-16-le') + b'\0\0')
    data += bytes(-len(data) % 4)
    start = 28 + len(offsets)
    pool = pack('<HH6I', 1, 28, start + len(data), len(strings), 0, 256 if utf8 else 0, start, 0)
    xml = pool + offsets + data + root
    return pack('<HHI', 3, 8, len(xml) + 8) + xml


def apk(xml, compression=zipfile.ZIP_DEFLATED):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', compression) as archive:
        if xml is not None:
            archive.writestr('AndroidManifest.xml', xml)
        for s in ['classes.dex', 'classes2.dex', 'assets/classes.dex', 'lib/arm64-v8a/libexample.so']:
            archive.writestr(s, b'fixture')
    stream.seek(0)
    return stream


class ManifestTests(unittest.TestCase):
    def test_manifest(self):
        for utf8, compression in [(True, zipfile.ZIP_DEFLATED), (False, zipfile.ZIP_STORED)]:
            with self.subTest(utf8=utf8):
                self.assertEqual(inspect_apk(apk(compiled(utf8), compression)), {
                    'package': 'test.synthetic', 'shared_user_id': 'sample.uid',
                    'min_sdk': 29, 'target_sdk': 36, 'dex_count': 2,
                    'uses_libraries': [{'name': 'required.lib', 'required': True},
                                       {'name': 'optional.lib', 'required': False}],
                    'native_libraries': {'arm64-v8a': ['libexample.so']}})

    def test_invalid(self):
        data = compiled()
        for bad in (None, b'plain text', b'', data[:-1], data[:12] + bytes(4) + data[16:],
                    data[:36] + bytes([255]) * 4 + data[40:], bytes((4 << 20) + 1)):
            with self.assertRaises(ValueError):
                inspect_apk(apk(bad))
        with self.assertRaises(ValueError):
            inspect_apk(io.BytesIO(b'this is not an APK'))
