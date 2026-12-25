# SPDX-License-Identifier: GPL-2.0-only
"""Generated extent-based ext4 fixtures, no proprietary data needed."""
import struct



def fixture():
    b = bytearray(4096*12)

    def put(where, fmt, *args):
        struct.pack_into("<" + fmt, b, where, *args)

    put(1024, "II", 16, 12)
    put(1024+24, "I", 2)
    put(1024+32, "I", 32768)
    put(1024+40, "I", 16)
    put(1024+56, "H", 0xEF53)
    put(1024+88, "H", 256)
    put(1024+96, "I", 0x42)
    put(4096+8, "I", 2)
    items = [(b".", 2), (b"..", 2), (b"build.prop", 3), (b"test.rc", 4),
             (b"manifest.xml", 5), (b"alias", 6)]
    offset = 0
    for name, inode in items:
        size = (len(name)+11) & ~3 if inode != 6 else 4096-offset
        put(3*4096+offset, "IHBB"+str(len(name))+"s", inode, size, len(name), 0, name)
        offset += size

    def node(num, mode, length, physical):
        at = 8192+(num-1)*256
        put(at, "H2xI", mode, length)
        put(at+32, "I", 0x80000)
        put(at+40, "HHHHIIHHI", 0xF30A, 1, 4, 0, 0, 0, 1, 0, physical)
        return at

    node(2, 0x4000, 4096, 3)
    node(6, 0xA000, 6, 0)   # No symlink dereferencing.
    data = [b"ro.product.test.device=sample\nimport /test.prop",
            b"service sample /vendor/bin/sample\non boot\n    exec - user -- /vendor/bin/example",
            b'<manifest><hal format="aidl"><name>test</name><fqname>IThing/default</fqname></hal></manifest>']
    for block, text in enumerate(data, 4):
        at = node(block-1, 0x8000, len(text), block)
        b[block*4096:block*4096+len(text)] = text
    # Indirect extent for the XML.
    put(at+46, "H", 1)
    put(at+56, "IHH", 7, 0, 0)
    put(7*4096, "HHHHIIHHI", 0xF30A, 1, 340, 0, 0, 0, 1, 0, 6)
    return b
