# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic cases for lp.parse, with no firmware dependencies."""

import hashlib
import json
import struct
import unittest

from . import lp


def _prefix(*, second=2048, kind=0, source=0, limit=4 << 20,
            extent_count=2, table_stride=52, device_count=1,
            group_index=1, b_name=b"test_b"):
    """A small device with two extents stored in reverse physical order."""
    geometry = bytearray(struct.pack("<II32sIII", 0x616C4467, 52, b"", 65536, 3, 4096))
    geometry[8:40] = hashlib.sha256(geometry).digest()
    geometry = geometry.ljust(4096, b"\0")

    partitions = (struct.pack("<36sIIII", b"test_a", 1, 0, extent_count, group_index)
                  + struct.pack("<36sIIII", b_name, 1, 2, 0, 2))
    extents = (struct.pack("<QIQI", 16, 0, 4096, 0)
               + struct.pack("<QIQI", 8, kind, second, source))
    groups = (struct.pack("<36sIQ", b"default", 0, 0)
              + struct.pack("<36sIQ", b"somc_dynamic_partitions_a", 0, limit)
              + struct.pack("<36sIQ", b"somc_dynamic_partitions_b", 0, limit))
    device = struct.pack("<QIIQ36sI", 2048, 1 << 20, 0, 8 << 20, b"super", 0)
    tables = partitions + extents + groups + device * device_count
    header = bytearray(256)
    struct.pack_into("<IHHI32sI32s", header, 0, 0x414C5030, 10, 2, 256, b"",
                     len(tables), hashlib.sha256(tables).digest())
    struct.pack_into("<13I", header, 80, 0, 2, table_stride, 104, 2, 24,
                     152, 3, 48, 296, device_count, 64, 1)
    header[12:44] = hashlib.sha256(header).digest()
    slot = (header + tables).ljust(65536, b"\0")
    return bytes(4096) + geometry * 2 + slot * 6


class MetadataTests(unittest.TestCase):
    def test_layout_and_order(self):
        data = _prefix()
        self.assertEqual(len(data), lp.PREFIX_SIZE)
        layout = lp.parse(data + b"trailing image bytes")
        self.assertEqual(layout["super_size"], 8 << 20)
        self.assertEqual(layout["group_limit"], 4 << 20)
        self.assertEqual(layout["metadata"]["metadata_copies"], 6)
        self.assertEqual(layout["partitions"]["test_a"]["size"], 12288)
        self.assertEqual(layout["partitions"]["test_a"]["extents"],
                         [[2 << 20, 8192], [1 << 20, 4096]])
        self.assertEqual(layout["partitions"]["test_b"]["extents"], [])
        self.assertEqual(layout["partitions"]["test_b"]["size"], 0)
        self.assertEqual(layout, json.loads(json.dumps(layout)))

    def test_short_input(self):
        with self.assertRaisesRegex(ValueError, "expanded super"):
            lp.parse(_prefix()[:-1])

    def test_checksum_checks_including_last_copy(self):
        # Corrupt fields selectively to distinguish geometry, header and table checks.
        for offset, error in [(4096 + 8, "geometry 1"), (8192 + 8, "geometry 2"),
                              (12288 + 12, "header checksum"),
                              (12288 + 5 * 65536 + 256, "tables checksum")]:
            with self.subTest(offset=offset):
                data = bytearray(_prefix())
                data[offset] ^= 1
                with self.assertRaisesRegex(ValueError, error):
                    lp.parse(data)

    def test_conflicting_valid_copies(self):
        data = _prefix()[:-65536] + _prefix(second=6144)[-65536:]
        with self.assertRaisesRegex(ValueError, "differs"):
            lp.parse(data)

    def test_invalid_but_checksummed_layouts(self):
        for kwargs, error in [
            ({"second": 0}, "outside"),
            ({"second": 16384}, "outside"),
            ({"second": 2049}, "Misaligned"),
            ({"second": 4096}, "Overlapping"),
            ({"source": 1}, "Unsupported mapping"),
            ({"kind": 1}, "Unsupported mapping"),
            ({"limit": 8192}, "limit exceeded"),
            ({"group_index": 3}, "group index"),
            ({"extent_count": 1}, "Unreferenced"),
            ({"extent_count": 3}, "invalid LP extent indices"),
            ({"table_stride": 128}, "descriptor"),
            ({"device_count": 2}, "one LP block device"),
            ({"b_name": b"other_b"}, "Incomplete LP A/B"),
            ({"b_name": b"../test_b"}, "Invalid LP name"),
        ]:
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(ValueError, error):
                    lp.parse(_prefix(**kwargs))


if __name__ == "__main__":
    unittest.main()
