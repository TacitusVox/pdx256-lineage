# SPDX-License-Identifier: GPL-2.0-only
"""Decode factory SIN containers into newly created local files only.

A Sony 'super.NNN' is an independent sparse overlay. Every overlay starts at
physical offset zero. DONT_CARE leaves previous data alone. CAC5 contains
one raw LZ4 block. No filesystem, command, or path inside a SIN is executed.
"""
import ctypes
import hashlib
import io
import struct
import tarfile
from contextlib import ExitStack

from . import lp

MIB = 1024**2
SUFFIX = '_X-FLASH-ALL-B083.sin'
SUPER_SIZE = 19327352832
TABLE_SHA = '35914bad8a840e760e7b6d0b241f625c3fbd67fe54c115ebad0f0a60b1251e6b'
PREFIX_SHA = '51b9bfc5742ba21388371fc56787003b4f09f5963291936606e69240ebbf3940'
ODM_SHA = 'dd66eff212954346ef545ab2d6df82ee4d14f61eed9e42499c982ff47ada4a15'
MAGIC = b'\x3a\xff\x26\xed'


def check(condition, why):
    if not condition:
        raise ValueError(why)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def exact(f, n):
    data = f.read(n)
    check(len(data) == n, 'Truncated image or archive member')
    return data


def lz4(payload, n):
    check(0 < len(payload) <= 260*MIB and 0 < n <= 256*MIB, 'Unexpected LZ4 size')
    fun = ctypes.CDLL('liblz4.so.1').LZ4_decompress_safe
    fun.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    fun.restype = ctypes.c_int
    out = ctypes.create_string_buffer(n)
    check(fun(payload, out, len(payload), n) == n, 'Invalid Sony LZ4 block')
    return memoryview(out).cast('B')


def sparse(f, length, emit, bound, *, stop=None):
    """f starts just after magic. stop is for reading an exact prefix only."""
    major, minor, fh, ch, block, total, count, crc = struct.unpack('<HHHHIIII', exact(f, 24))
    size = block * total
    check(major == 1 and 28 <= fh <= 4096 and 12 <= ch <= 4096 and block == 4096
          and 0 < size <= bound and 0 < count <= 2000000, 'Unsupported sparse header')
    # Do not imply a CRC was verified if present. Sony samples use 0 here.
    check(not crc, 'Nonzero sparse CRC is unsupported')
    exact(f, fh - 28)
    cursor, consumed = 0, fh
    for i in range(count):
        if stop is not None and cursor >= stop:
            return size
        kind, _, blocks, stored = struct.unpack_from('<HHII', exact(f, ch))
        span = block * blocks
        n = stored - ch
        consumed += stored
        check(n >= 0 and consumed <= length and cursor+span <= size,
              f'Invalid sparse chunk {i} bounds')
        if kind == 0xCAC1:
            check(n == span, 'RAW length')
            for p in range(0, span, 4*MIB):
                emit(cursor+p, exact(f, min(span-p, 4*MIB)))
        elif kind == 0xCAC2:
            check(n == 4, 'FILL length')
            word = exact(f, 4)
            piece = word * (min(4*MIB, span)//4)
            for p in range(0, span, 4*MIB):
                emit(cursor+p, piece[:span-p])
        elif kind == 0xCAC3:
            check(n == 0, 'DONT_CARE length')
        elif kind == 0xCAC5:
            check(0 < n <= 260*MIB and 0 < span <= 256*MIB, 'Oversized compressed block')
            emit(cursor, lz4(exact(f, n), span))
        else:
            raise ValueError(f'Unsupported sparse chunk type {kind:#x} at index {i}')
        cursor += span
    check(cursor == size and consumed == length, 'Sparse block count or length mismatch')
    return size


def members(path, target):
    check(target == 'super', 'Unsupported SIN')
    index = -1
    with tarfile.open(path, 'r|*', bufsize=MIB) as archive:
        for m in archive:
            name = target + ('.cms' if index == -1 else f'.{index:03d}')
            check(m.isreg() and not m.issparse() and m.name == name and m.size > 0,
                  f'{path.name} expected {name}, got {m.name!r}')
            if index >= 0:
                with archive.extractfile(m) as f:
                    yield f, m.size
            index += 1
    check(index > 0, f'No payload in {path.name}')


class Sink:
    """Each new file starts zero-filled. Reject conflicting split ranges."""
    def __init__(self, f, size):
        self.f, self.size, self.ranges = f, size, []
        f.truncate(size)

    def write(self, offset, data):
        end = offset+len(data)
        check(0 <= offset <= end <= self.size, 'Output exceeds partition')
        if not data:
            return
        regions = self.ranges
        if regions and offset == regions[-1][1]:
            regions[-1][1] = end
        elif not regions or offset > regions[-1][1]:
            regions.append([offset, end])
        else:
            merged = []
            for start, finish in regions:
                lo, hi = max(offset, start), min(end, finish)
                if hi > lo:
                    self.f.seek(lo)
                    check(self.f.read(hi-lo) == data[lo-offset:hi-offset],
                          f'Conflicting split writes at {lo}')
            for start, finish in sorted(regions+[[offset, end]]):
                if merged and start <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], finish)
                else:
                    merged.append([start, finish])
            self.ranges = merged
        self.f.seek(offset)
        self.f.write(data)


def map_prefix(sample):
    check(hashlib.sha256(sample).hexdigest() == PREFIX_SHA, 'Wrong 4 MiB super.000 prefix')
    f = io.BytesIO(sample)
    check(exact(f, 4) == MAGIC, 'Expected Sony sparse super')
    # The first 4 MiB of compressed data includes all of ODM before product.
    first = Sink(io.BytesIO(), 4*MIB)
    def emit(offset, data):
        if offset < 4*MIB:
            first.write(offset, data[:4*MIB-offset])
    size = sparse(f, len(sample), emit, SUPER_SIZE, stop=4*MIB)
    raw = first.f.getvalue()
    layout = lp.parse(raw)
    check(layout['metadata']['tables_sha256'] == TABLE_SHA and size == SUPER_SIZE
          and layout['super_size'] == SUPER_SIZE, 'Layout differs from Sony .265')
    odm = b''.join(raw[p:p+n] for p, n in layout['partitions']['odm_a']['extents'])
    check(hashlib.sha256(odm).hexdigest() == ODM_SHA, 'ODM baseline mismatch')
    return layout, odm


def baseline(path):
    stream = members(path, 'super')
    try:
        f, n = next(stream)
        check(n >= 4*MIB, 'Short super.000')
        return map_prefix(exact(f, 4*MIB))
    finally:
        stream.close()


def from_super(path, layout, out, parts):
    """Stream the logical extents straight to disk. No 18 GiB intermediate."""
    with ExitStack() as stack:
        mappings = []
        for name in sorted(set(parts) | {'odm'}):
            check(name in {'odm', 'product', 'vendor', 'system', 'system_ext'}, 'Unexpected partition')
            row = layout['partitions'][name + '_a']
            f = stack.enter_context((out/(name+'.img')).open('xb+'))
            sink = Sink(f, row['size'])
            logical = 0
            for offset, n in row['extents']:
                mappings.append((offset, offset+n, sink, logical))
                logical += n
        prefix = Sink(io.BytesIO(), lp.PREFIX_SIZE)
        mappings.append((0, lp.PREFIX_SIZE, prefix, 0))

        def emit(offset, data):
            for start, end, sink, dest in mappings:
                lo, hi = max(offset, start), min(offset+len(data), end)
                if lo < hi:
                    sink.write(dest+lo-start, memoryview(data)[lo-offset:hi-offset])

        for i, (f, length) in enumerate(members(path, 'super')):
            if i % 10 == 0:
                print(f'  Reading super.{i:03d}', flush=True)
            check(exact(f, 4) == MAGIC, f'Expected sparse super.{i:03d}')
            total = sparse(f, length, emit, SUPER_SIZE)
            check(total == layout['super_size'], 'Split sparse span mismatch')
        check(lp.parse(prefix.f.getvalue()) == layout, 'Reassembled layout changed')
    check(digest(out/'odm.img') == ODM_SHA, 'Reassembled ODM mismatch')
    return i+1
