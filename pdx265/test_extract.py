"""Replay both input routes using a small synthetic A/B layout and ext4."""
import contextlib
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from . import extract, sony, test_fsmeta, test_lp

B = 4096
M = 1 << 20


def sha(data):
    return hashlib.sha256(data).hexdigest()


def synthetic_sin(path, image, partition=b'vendor'):
    # 8 MiB synthetic super with the two metadata geometries and six LP copies.
    base = test_lp._prefix()[:3 * B]
    hdr = bytearray(256)
    part = b''.join(struct.pack('<36sIIII', name, 1, first, count, group)
                    for name, first, count, group in [(b'odm_a', 0, 1, 1), (b'odm_b', 1, 0, 2),
                                                       (partition+b'_a', 1, 1, 1),
                                                       (partition+b'_b', 2, 0, 2)])
    ext = struct.pack('<QIQI', 8, 0, 2048, 0) + struct.pack('<QIQI', len(image)//512, 0, 10240, 0)
    groups = b''.join(struct.pack('<36sIQ', name, 0, limit) for name, limit in
                      [(b'default', 0), (b'somc_dynamic_partitions_a', 4*M),
                       (b'somc_dynamic_partitions_b', 4*M)])
    device = struct.pack(
        '<QIIQ36sI', 2048, M, 0, 8*M, b'super', 0)
    tables = part + ext + groups + device
    struct.pack_into('<IHHI32sI32s', hdr, 0, 0x414C5030, 10, 2, 256, b'',
                     len(tables), hashlib.sha256(tables).digest())
    struct.pack_into('<13I', hdr, 80, 0, 4, 52, 208, 2, 24, 256, 3, 48, 400, 1, 64, 1)
    hdr[12:44] = hashlib.sha256(hdr).digest()
    raw = (base + (hdr + tables).ljust(65536, b'\0') * 6).ljust(1023*B, b'\0')
    def chunk(kind, n, data=b''):
        return struct.pack('<HHII', kind, 0, n, len(data)+12) + data
    def sparse(*chunks):
        return struct.pack('<I4H4I', 0xed26ff3a, 1, 0, 28, 12, B, 2048, len(chunks), 0) + b''.join(chunks)
    first = sparse(chunk(0xcac1, 1023, raw), chunk(0xcac2, 1, bytes(4)),
                   chunk(0xcac1, 1, bytes(B)), chunk(0xcac3, 1023))
    compress = ctypes.CDLL('liblz4.so.1').LZ4_compress_default
    compress.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    compress.restype = ctypes.c_int
    buf = ctypes.create_string_buffer(len(image)*2)
    n = compress(bytes(image), buf, len(image), len(buf))
    if n <= 0:
        raise RuntimeError('Cannot build fixture')
    last = sparse(chunk(0xcac3, 1280), chunk(0xcac5, 12, buf[:n]), chunk(0xcac3, 756))
    with tarfile.open(path, 'w') as tar:
        for name, data in [('super.cms', b'test'), ('super.000', first), ('super.001', last)]:
            member = tarfile.TarInfo(name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    return dict(TABLE_SHA=sha(tables), PREFIX_SHA=sha(first[:4*M]), ODM_SHA=sha(bytes(B)),
                SUPER_SIZE=8*M)


class Extraction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.factory = self.base / extract.FACTORY
        self.factory.mkdir()
        self.images = self.base / 'pdx256-demo' / 'local-images'
        self.images.mkdir(parents=True)
        self.img = self.images / 'vendor.img'
        self.data = test_fsmeta.fixture()
        self.img.write_bytes(self.data)
        self.pins = {'vendor': {'bytes': len(self.data), 'sha256': sha(self.data)}}
        self.paths = extract.selection({'vendor-demo': ['/vendor/manifest.xml', '/vendor/test.rc']})

    def invoke(self, source=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return extract.run(self.base, self.base, source, None, self.paths, self.pins)

    def check_result(self, review):
        text = (review / extract.REPORT).read_text()
        record = json.loads(text)
        self.assertEqual(record['files_verified'], 2)
        self.assertEqual(record['metadata_warnings'], 0)
        self.assertFalse(record['installable'])
        self.assertNotIn(str(self.base), text)
        self.assertNotIn('IThing/default', text)
        for path, row in record['files'].items():
            copy = review / 'private' / path[1:]
            self.assertEqual(sony.digest(copy), row['sha256'])
            self.assertFalse(os.access(copy, os.X_OK))
        self.assertIn(b'IThing/default', (review/'private/vendor/manifest.xml').read_bytes())
        self.assertFalse(any(review.parent.glob('work-*')))
        return record

    def test_raw_images_and_no_overwrite(self):
        first = self.invoke()
        second = self.invoke()
        self.assertNotEqual(first, second)
        self.assertEqual(self.check_result(first)['input'], 'images')
        self.assertEqual(sony.digest(self.img), self.pins['vendor']['sha256'])

    def test_sin_and_images_identical(self):
        raw = self.check_result(self.invoke())
        pins = synthetic_sin(self.factory / extract.SIN, self.data)
        with patch.multiple(sony, **pins):
            result = self.check_result(self.invoke(self.factory))
        self.assertEqual(result['input'], 'sin')
        self.assertEqual(raw['files'], result['files'])

    def test_system_both_layouts(self):
        # A conventional image starts directly with the relevant files.
        # A system-as-root image adds a real /system directory above them.
        self.paths = extract.selection({'camera-libs': ['/system/manifest.xml']})
        for nested in (False, True):
            with self.subTest(system_as_root=nested):
                image = test_fsmeta.fixture()
                if nested:
                    # Inode 7 becomes the original directory, rooted under /system.
                    root = 2*B + 256
                    child = 2*B + 6*256
                    image[child:child+256] = image[root:root+256]
                    struct.pack_into('<I', image, root+60, 8)
                    struct.pack_into('<IHBB6s', image, 8*B, 7, B, 6, 0, b'system')
                (self.images / 'system.img').write_bytes(image)
                self.pins = {'system': {'bytes': len(image), 'sha256': sha(image)}}
                result = self.invoke()
                self.assertIn(b'IThing/default', (result/'private/system/manifest.xml').read_bytes())
                report = json.loads((result / extract.REPORT).read_bytes())
                self.assertEqual(report['kit'], 'pdx256-blobs-r11')
                self.assertEqual(report['groups'], {'camera-libs': 1})
                pins = synthetic_sin(self.factory / extract.SIN, image, b'system')
                with patch.multiple(sony, **pins):
                    other = self.invoke(self.factory)
                self.assertEqual(json.loads((other/extract.REPORT).read_bytes())['files'], report['files'])

    def test_wrong_revision(self):
        self.data[-1] = 1
        self.img.write_bytes(self.data)
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
            self.invoke()
        self.assertFalse(list(self.base.glob('pdx256-blobs-*/review')))

    def test_invalid_path(self):
        for path in ['/vendor/../secret', '/vendor//x', '//vendor/x', '/vendor/./x',
                     '../vendor/test', '/data/user', '/vendor/x\n', '/vendor/a\\b']:
            with self.assertRaises(ValueError):
                extract.selection({'vendor-bad': [path]})
        with self.assertRaises(ValueError):
            extract.selection({'vendor-one': ['/vendor/a'], 'vendor-two': ['/vendor/a']})

    def test_checkouts(self):
        for marker in ['.git', '.repo']:
            parent = self.base / marker[1:]
            parent.mkdir()
            (parent / marker).touch()
            with self.assertRaises(ValueError):
                extract.safe_parent(parent / 'out', self.images)
        with self.assertRaises(ValueError):
            extract.safe_parent(self.images / 'out', self.images)

    def test_symlink_and_missing(self):
        for tail in ['alias', 'missing']:
            self.paths['/vendor/' + tail] = 'vendor-demo'
            with self.assertRaisesRegex(ValueError, 'Missing regular file'):
                self.invoke()
            del self.paths['/vendor/' + tail]
        self.img.rename(self.images / 'other.img')
        self.img.symlink_to('other.img')
        with contextlib.ExitStack() as stack, self.assertRaises(ValueError):
            extract.verify_image(self.img, self.pins['vendor'], stack)

    def test_zero_extent_and_hole(self):
        # Two blocks, one unwritten extent and a hole. The physical block holds nonzero bytes.
        start = 8192 + 2 * 256
        struct.pack_into('<I', self.data, start + 4, 2 * B)
        struct.pack_into('<H', self.data, start + 56, 32769)
        self.img.write_bytes(self.data)
        with self.img.open('rb') as handle:
            fs = extract.ext4.Image(handle)
            self.assertEqual(b''.join(fs.chunks(fs.inode(3))), bytes(2*B))

    def test_published_selection(self):
        plan = extract.load('selection')
        self.assertEqual(len(extract.selection(plan)), 119)
        delta = extract.selection(plan, extract.DEFAULT_GROUPS)
        self.assertEqual(len(delta), 11)
        self.assertEqual({p.split('/')[1] for p in delta}, {'system', 'system_ext', 'vendor'})
        self.assertEqual(len(extract.selection(plan, ['camera-libs'])), 4)
        original = extract.selection(plan, set(plan).difference(extract.DEFAULT_GROUPS))
        self.assertEqual(len(original), 108)
        self.assertFalse(set(original).intersection(delta))
        self.assertEqual(len(extract.selection(plan, ['camera'])), 7)
        self.assertEqual(len(extract.selection(plan, ['ims'])), 34)
        with self.assertRaises(ValueError):
            extract.selection(plan, ['unknown'])

    def test_conflicting_overlays(self):
        sink = sony.Sink(io.BytesIO(), 10)
        sink.write(1, b'hello')
        sink.write(2, b'ell')
        with self.assertRaises(ValueError):
            sink.write(2, b'X')
        with self.assertRaises(ValueError):
            sink.write(9, b'ab')
