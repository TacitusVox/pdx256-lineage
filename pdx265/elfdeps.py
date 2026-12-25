# SPDX-License-Identifier: GPL-2.0-only
"""Read DT_NEEDED from little-endian ELF64 files. No loading or execution."""
import struct


def needed(data):
    if data[:6] != b'\x7fELF\x02\x01':
        return None

    def require(ok):
        if not ok:
            raise ValueError('Unsupported ELF layout')

    require(len(data) >= 64)
    start, = struct.unpack_from('<Q',data,32)
    stride, count = struct.unpack_from('<HH',data,54)
    require(stride == 56 and 0 < count <= 1024 and start+count*stride <= len(data))
    loads, section = [], None
    for i in range(count):
        kind, _, off, va, _, length, _, _ = struct.unpack_from('<II6Q',data,start+i*stride)
        if kind in (1,2):
            require(off+length <= len(data))
        if kind == 1:
            loads.append((va, va+length, off))
        elif kind == 2:
            section = data[off:off+length]
    if not section:
        return []
    require(len(section)%16 == 0 and len(section) <= 1048576)
    strings = size = None
    refs = []
    for key,value in struct.iter_unpack('<QQ',section):
        if key == 0:
            break
        if key == 1:
            refs.append(value)
        elif key == 5:
            strings=value
        elif key == 10:
            size=value
    if not refs:
        return []
    require(strings is not None and size and len(refs) <= 1024)
    for low,high,off in loads:
        if low <= strings and strings+size <= high:
            pos = off+strings-low
            libs = []
            for ref in refs:
                require(ref < size)
                end = data.find(b'\0',pos+ref,pos+size)
                require(0 < end-pos-ref < 4096)
                libs.append(data[pos+ref:end].decode('utf-8'))
            return libs
    raise ValueError('ELF string table outside a file-backed load segment')
