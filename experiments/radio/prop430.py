"""Append one network default to a private copy of a plain Android build.prop."""
import re

KEY = b'ro.telephony.default_network'
LINE = KEY + b'=26\n'
LIMIT = 1 << 20
# Permit Android property names, including vendor names with @, : or -.
_NAME = re.compile(rb'[A-Za-z0-9_@:-]+(?:\.[A-Za-z0-9_@:-]+)*')
_UNSAFE = re.compile(r'[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\ufeff]')


def change(data: bytes) -> bytes:
    """Preserve all bytes and fail closed on an existing key or ambiguous input."""
    if type(data) is not bytes or not data or len(data) > LIMIT:
        raise ValueError('build_prop_input')
    sep = b'' if data.endswith(b'\n') else b'\n'
    if len(data) + len(sep) + len(LINE) > LIMIT:
        raise ValueError('build_prop_output_size')
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        raise ValueError('build_prop_encoding') from None
    if _UNSAFE.search(text):
        raise ValueError('build_prop_control')
    seen = set()
    for raw in data.split(b'\n'):
        line = raw.strip(b' ')
        if line.endswith(b'\\'):
            raise ValueError('build_prop_continuation')
        if not line or line.startswith(b'#'):
            continue
        # Values may be empty, contain spaces, further '=' signs or literal '#'.
        name, equals, _ = line.partition(b'=')
        name = name.rstrip(b' ')
        if name.rstrip(b'?:+').rstrip(b' ') == KEY:
            raise ValueError('network_default_present')
        if name == b'import' or name.startswith(b'import '):
            raise ValueError('build_prop_import')
        if not equals or not _NAME.fullmatch(name):
            raise ValueError('build_prop_syntax')
        if name in seen:
            raise ValueError('build_prop_duplicate')
        seen.add(name)
    if not seen:
        raise ValueError('build_prop_empty')
    return data + sep + LINE
