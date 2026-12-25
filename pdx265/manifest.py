# SPDX-License-Identifier: GPL-2.0-only
"""Read selected compiled Android manifest fields and APK directory names offline.

For locally verified stock inputs only. Reads no bytecode or native library bodies.
No resource resolution, signature checks or assumptions about runtime privileges.
"""
from functools import lru_cache
import re
import struct
import zipfile
import zlib

_ANDROID = 'http://schemas.android.com/apk/res/android'
_NONE = 0xffffffff
_LIMIT = 4 << 20


def _check(ok):
    if not ok:
        raise ValueError('Unsupported or malformed APK manifest')


def _pool(chunk, header):
    count, styles, flags, start, end = struct.unpack_from('<5I', chunk, 8)
    end = end or len(chunk)
    _check(28 <= header and header + 4 * (count + styles) <= start <= end <= len(chunk))
    utf8 = flags & 0x100

    def length(pos, width):
        flag = 1 << (8 * width - 1)
        fmt = '<B' if width == 1 else '<H'
        n, = struct.unpack_from(fmt, chunk, pos)
        pos += width
        if n & flag:
            low, = struct.unpack_from(fmt, chunk, pos)
            pos += width
            n = (n ^ flag) * (2 * flag) + low
        return n, pos

    @lru_cache(maxsize=512)
    def string(index):
        _check(index < count)
        offset, = struct.unpack_from('<I', chunk, header + index * 4)
        pos = start + offset
        width = 1 if utf8 else 2
        size, pos = length(pos, width)
        if utf8:
            size, pos = length(pos, 1)
        stop = pos + size * width
        _check(size <= 4096 and stop + width <= end and not any(chunk[stop:stop + width]))
        return bytes(chunk[pos:stop]).decode('utf-8' if utf8 else 'utf-16-le')
    return string


def _elements(data):
    kind, offset, total = struct.unpack_from('<HHI', data)
    _check(kind == 3 and 8 <= offset <= total == len(data))
    string = None
    stack = []
    root_seen = False
    wanted = {'manifest': {'package', 'sharedUserId'},
              'uses-sdk': {'minSdkVersion', 'targetSdkVersion'},
              'uses-library': {'name', 'required'}}
    while offset < total:
        kind, header, size = struct.unpack_from('<HHI', data, offset)
        _check(8 <= header <= size <= total - offset)
        chunk = data[offset:offset + size]
        offset += size
        if kind == 1:
            _check(string is None)
            string = _pool(chunk, header)
            continue
        if kind not in (0x102, 0x103):
            continue
        _check(string is not None and header >= 16)
        ns, tag_id = struct.unpack_from('<II', chunk, header)
        tag = string(tag_id)
        if kind == 0x103:
            _check(stack and stack.pop() == (ns, tag))
            continue
        _check(len(stack) < 64)
        if not stack:
            _check(not root_seen and tag == 'manifest' and ns == _NONE)
            root_seen = True
        parent = stack[-1][1] if stack else None
        stack.append((ns, tag))
        if tag not in wanted or ns != _NONE:
            continue
        if (tag == 'uses-sdk' and parent != 'manifest') or (tag == 'uses-library' and parent != 'application'):
            continue
        first, stride, count = struct.unpack_from('<HHH', chunk, header + 8)
        _check(first >= 20 and stride >= 20 and header + first + stride * count <= size)
        attrs = {}
        for i in range(count):
            namespace, name_id, raw, length, _, typ, value = struct.unpack_from(
                '<IIIHBBI', chunk, header + first + i * stride)
            name = string(name_id)
            if name not in wanted[tag]:
                continue
            if name == 'package':
                _check(namespace == _NONE)
            elif namespace == _NONE or string(namespace) != _ANDROID:
                continue
            _check(length == 8 and name not in attrs)
            if typ == 3:
                attrs[name] = string(value)
            elif typ in (0x10, 0x11):
                attrs[name] = value
            elif typ == 0x12:
                attrs[name] = bool(value)
            elif raw != _NONE:
                attrs[name] = string(raw)
            else:
                raise ValueError('Manifest field needs Android resource resolution')
        yield tag, attrs
    _check(root_seen and not stack)


def inspect_apk(path):
    """Summarize a stock APK. Raise ValueError if metadata cannot be decoded."""
    libraries, native = [], {}
    result = dict(package=None, shared_user_id=None, min_sdk=None, target_sdk=None,
                  uses_libraries=libraries, dex_count=0, native_libraries=native)
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            _check(len(entries) <= 65536)
            manifests = [i for i in entries if i.filename == 'AndroidManifest.xml']
            _check(len(manifests) == 1 and 0 < manifests[0].file_size <= _LIMIT)
            info = manifests[0]
            _check(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
            _check(0 < info.compress_size <= _LIMIT + 65536)
            with archive.open(info) as stream:
                data = memoryview(stream.read(_LIMIT + 1))
            _check(len(data) == info.file_size)
            for item in entries:
                if re.fullmatch(r'classes(?:[0-9]+)?[.]dex', item.filename):
                    result['dex_count'] += 1
                match = re.fullmatch(r'lib/([a-zA-Z0-9_-]{1,32})/([^/]{1,255}[.]so)', item.filename)
                if match:
                    native.setdefault(match[1], []).append(match[2])
            for names in native.values():
                names.sort()
        for tag, attrs in _elements(data):
            if tag == 'manifest':
                package = attrs.get('package')
                _check(isinstance(package, str) and package)
                result.update(package=package, shared_user_id=attrs.get('sharedUserId'))
            elif tag == 'uses-sdk':
                result.update(min_sdk=attrs.get('minSdkVersion'), target_sdk=attrs.get('targetSdkVersion'))
            elif tag == 'uses-library':
                name = attrs.get('name')
                required = attrs.get('required', True)
                _check(isinstance(name, str) and name and len(libraries) < 256)
                _check(required in (True, False, 'true', 'false'))
                libraries.append(dict(name=name, required=required in (True, 'true')))
    except (struct.error, UnicodeError, zipfile.BadZipFile, RuntimeError, EOFError, zlib.error, OSError) as exc:
        raise ValueError('Cannot read compiled APK manifest') from exc
    return result
