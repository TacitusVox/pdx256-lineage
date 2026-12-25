# SPDX-License-Identifier: GPL-2.0-only
"""Read factory ext4 directories and copy regular files without mounting.
Handles extent trees, holes, unwritten ranges and shared blocks.
"""
import os
import stat
import struct

def _check(ok, message):
    if not ok:
        raise ValueError("ext4 inventory: " + message)


def _u32(b, off):
    return struct.unpack_from("<I", b, off)[0]


def _u16(b, off):
    return struct.unpack_from("<H", b, off)[0]


class Image:
    def __init__(self, f):
        self.f = f
        self.limit = os.fstat(f.fileno()).st_size
        sb = self.get(1024, 1024)
        _check(_u16(sb, 56) == 0xEF53, "missing ext4 superblock")
        features = _u32(sb, 96)
        _check(features & 0x42 == 0x42 and not features & ~0x62C2,
               f"unsupported incompatible features {features:#x}")
        _check(not _u32(sb, 100) & 0x200, "unsupported bigalloc layout")
        _check(_u32(sb, 24) in (0, 1, 2), "expected 1, 2 or 4 KiB blocks")
        self.bs = 1024 << _u32(sb, 24)
        self.blocks = _u32(sb, 4)
        self.ds = 32
        if features & 0x80:
            self.blocks += _u32(sb, 336) << 32
            self.ds = _u16(sb, 254)
            _check(self.ds == 64, "unsupported 64-bit descriptor size")
        _check(2048 <= self.blocks * self.bs <= self.limit, "filesystem size outside image")
        self.limit = self.blocks * self.bs   # Ignore appended AVB data.
        self.label = sb[120:136].split(b"\0", 1)[0].decode("utf-8", "replace")
        self.inodes, self.ipg, self.isize = _u32(sb, 0), _u32(sb, 40), _u16(sb, 88)
        _check(128 <= self.isize <= self.bs and self.bs % self.isize == 0,
               "unsupported inode size")
        first, bpg = _u32(sb, 20), _u32(sb, 32)
        _check(first == int(self.bs == 1024) and bpg > 0 and 0 < self.ipg <= self.bs * 8,
               "unexpected block group dimensions")
        groups = (self.blocks - first + bpg - 1) // bpg
        _check(1 <= groups <= 8192 and 2 <= self.inodes <= groups * self.ipg,
               "invalid or unsupported group count")
        self.tables = []
        for g in range(groups):
            d = self.get((first + 1) * self.bs + g * self.ds, self.ds)
            table = _u32(d, 8) + ((_u32(d, 40) << 32) if self.ds == 64 else 0)
            _check(0 < table < self.blocks and table*self.bs + self.ipg*self.isize <= self.limit,
                   "inode table out of bounds")
            self.tables.append(table * self.bs)
        self.dir_ids = set()
        self.entries = self.name_bytes = self.content_bytes = 0

    def get(self, off, size):
        _check(0 <= off <= off + size <= self.limit, "read outside filesystem")
        self.f.seek(off)
        b = self.f.read(size)
        _check(len(b) == size, "truncated image")
        return b

    def inode(self, num):
        _check(1 <= num <= self.inodes, "invalid inode number")
        g, i = divmod(num - 1, self.ipg)
        return self.get(self.tables[g] + i * self.isize, 128)

    @staticmethod
    def length(node):
        return _u32(node, 4) + (_u32(node, 108) << 32)

    def contents(self, node, limit):
        # Only directory metadata needs to be buffered.
        length = self.length(node)
        self.content_bytes += length
        _check(length <= limit and self.content_bytes <= 128 << 20, "metadata exceeds read budget")
        return b"".join(self.chunks(node))

    def chunks(self, node):
        """Yield an exact byte stream including holes in pieces up to 1 MiB."""
        length = self.length(node)
        current = 0
        for logical, physical, amount in self.ranges(node):
            _check(current <= logical and logical + amount <= length, "inconsistent range")
            while current < logical:
                size = min(1 << 20, logical - current)
                yield bytes(size)
                current += size
            for offset in range(0, amount, 1 << 20):
                size = min(1 << 20, amount - offset)
                yield self.get(physical + offset, size)
                current += size
        while current < length:
            size = min(1 << 20, length-current)
            yield bytes(size)
            current += size

    def ranges(self, node):
        length = self.length(node)
        _check(length <= self.limit, "file larger than filesystem")
        if not length:
            return
        _check(_u32(node, 32) & 0x80000, "non-extent inode")
        visited = set()
        end = 0

        def visit(data, level):
            nonlocal end
            magic, entries, maximum, depth = struct.unpack_from("<4H", data)
            _check(magic == 0xF30A and 0 <= depth == level <= 5 and
                   entries <= maximum <= (len(data)-12)//12, "invalid extent header")
            for i in range(entries):
                pos = 12 + i*12
                if depth:
                    child = _u32(data, pos+4) + (_u16(data, pos+8) << 32)
                    _check(child and child not in visited and len(visited) < 4096,
                           "invalid or excessive extent index")
                    visited.add(child)
                    yield from visit(self.get(child * self.bs, self.bs), depth-1)
                else:
                    logical, n, hi, lo = struct.unpack_from("<IHHI", data, pos)
                    blocks = n if n <= 32768 else n - 32768
                    physical = lo + (hi << 32)
                    _check(blocks and physical and physical + blocks <= self.blocks and
                           logical >= end, "invalid extent range")
                    end = logical + blocks
                    start = logical * self.bs
                    if start < length and n <= 32768:  # Unwritten extents and holes stay zero.
                        amount = min(blocks * self.bs, length - start)
                        yield start, physical * self.bs, amount
        yield from visit(node[40:100], _u16(node, 46))

    def walk(self, prefix, number=2, depth=0):
        _check(number not in self.dir_ids and depth <= 64, "cycle or deep directory tree")
        self.dir_ids.add(number)
        d = self.inode(number)
        _check(stat.S_ISDIR(_u16(d, 0)), "expected directory")
        data = self.contents(d, 16 << 20)
        _check(len(data) % self.bs == 0, "short directory block")
        names = set()
        for block in range(0, len(data), self.bs):
            pos, stop = block, block + self.bs
            while pos < stop:
                _check(stop-pos >= 8, "truncated directory record")
                ino, size, n, _ = struct.unpack_from("<IHBB", data, pos)
                _check(size >= 8+n and not size % 4 and pos+size <= stop, "invalid directory entry")
                raw = data[pos+8:pos+8+n]
                pos += size
                if not ino or raw in (b".", b".."):
                    continue
                name = raw.decode("utf-8")
                _check(name and "/" not in name and "\0" not in name and name not in names,
                       "invalid or duplicate filename")
                names.add(name)
                path = prefix + "/" + name
                self.entries += 1
                self.name_bytes += len(path)
                _check(self.entries <= 150_000 and len(path) < 4096 and
                       self.name_bytes <= 16_000_000, "excessive directory inventory")
                node = self.inode(ino)
                if stat.S_ISDIR(_u16(node, 0)):
                    yield from self.walk(path, ino, depth+1)
                else:
                    yield path, node
