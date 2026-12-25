# SPDX-License-Identifier: GPL-2.0-only
"""Read Android liblp metadata from an expanded Xperia 1 VII factory super.

The accepted format is the .265 factory layout (LP 10.2, 3 mirrored slots,
one block device, explicit A/B names). Live OTA and snapshot layouts may
legitimately differ and are rejected. All returned sizes/offsets are in bytes.
Format reference: system/core/fs_mgr/liblp/include/liblp/metadata_format.h
"""

import hashlib
import re
import struct


_SECTOR = 512
_BLOCK = 4096
_SLOTS = 3
_SLOT_SIZE = 65536
_METADATA_START = 3 * _BLOCK  # Reserved block followed by two geometries.
PREFIX_SIZE = _METADATA_START + 2 * _SLOTS * _SLOT_SIZE
_GEOMETRY = struct.Struct("<II32sIII")
_HEADER = struct.Struct("<IHHI32sI32s")
_ENTRIES = (
    struct.Struct("<36sIIII"),   # partition
    struct.Struct("<QIQI"),      # extent
    struct.Struct("<36sIQ"),     # group
    struct.Struct("<QIIQ36sI"),  # physical device
)
_A = "somc_dynamic_partitions_a"
_B = "somc_dynamic_partitions_b"


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _checksum(data, offset, what):
    # liblp computes the digest over the entire structure with its hash zeroed.
    digest = hashlib.sha256(data[:offset] + bytes(32) + data[offset + 32:]).digest()
    _require(data[offset:offset + 32] == digest, what + " checksum mismatch")
    return digest.hex()


def _name(raw):
    value = raw.rstrip(b"\0")
    _require(re.fullmatch(rb"[A-Za-z0-9_]+", value), "Invalid LP name")
    return value.decode("ascii")


def _read_slot(slot, index):
    label = f"LP metadata copy {index}"
    magic, major, minor, size, _, length, tables_hash = _HEADER.unpack_from(slot)
    _require((magic, major, minor, size) == (0x414C5030, 10, 2, 256),
             f"{label} has an unexpected format")
    _require(size + length <= len(slot), f"{label} tables exceed slot")
    header = slot[:size]
    header_hash = _checksum(header, 12, label + " header")
    tables = slot[size:size + length]
    _require(hashlib.sha256(tables).digest() == tables_hash,
             f"{label} tables checksum mismatch")
    return header, tables, header_hash, tables_hash.hex()


def _decode_tables(header, tables):
    entries = []
    cursor = 0
    for i, fmt in enumerate(_ENTRIES):
        offset, count, stride = struct.unpack_from("<III", header, 80 + i * 12)
        _require(offset == cursor and stride == fmt.size,
                 f"Unexpected LP descriptor {i} offset or entry size")
        cursor += count * stride
        _require(cursor <= len(tables), f"LP descriptor {i} exceeds tables")
        entries.append(list(fmt.iter_unpack(tables[offset:cursor])))
    _require(cursor == len(tables), "Unclaimed bytes in LP tables")
    return entries


def parse(data: bytes) -> dict:
    """Validate the raw super prefix and return its logical-to-physical map.

    Extents are [physical byte offset, byte length] in logical file order.
    A zero-sized slot B partition has an empty list. Reject mismatched copies
    even if one valid copy would be enough for an Android device to boot.
    """
    _require(len(data) >= PREFIX_SIZE, f"Need {PREFIX_SIZE} bytes of expanded super")
    data = bytes(data[:PREFIX_SIZE])
    for i in (1, 2):
        block = data[i * _BLOCK:(i + 1) * _BLOCK]
        magic, size, _, maximum, slots, logical = _GEOMETRY.unpack_from(block)
        _require((magic, size, maximum, slots, logical) ==
                 (0x616C4467, _GEOMETRY.size, _SLOT_SIZE, _SLOTS, _BLOCK),
                 f"Unexpected LP geometry {i}")
        geometry_hash = _checksum(block[:size], 8, f"LP geometry {i}")
        _require(block == data[_BLOCK:2 * _BLOCK], "LP geometries differ")
    for i in range(2 * _SLOTS):
        start = _METADATA_START + i * _SLOT_SIZE
        slot = data[start:start + _SLOT_SIZE]
        header, tables, header_hash, table_hash = _read_slot(slot, i)
        _require(slot == data[_METADATA_START:_METADATA_START + _SLOT_SIZE],
                 f"LP metadata copy {i} differs from first copy")

    flags, = struct.unpack_from("<I", header, 128)
    _require(flags == 1 and not any(header[132:]), "Expected factory virtual A/B flags")
    parts, extents, groups, devices = _decode_tables(header, tables)
    _require(len(devices) == 1, "Expected one LP block device")
    first, align, shift, total, device, device_flags = devices[0]
    first *= _SECTOR
    _require(_name(device) == "super" and device_flags == 0, "Unexpected LP device")
    _require(PREFIX_SIZE <= first < total and total % _BLOCK == 0,
             "Invalid LP device bounds")
    _require(align > 0 and align % _BLOCK == 0 and shift == 0 and first % align == 0,
             "Unexpected LP device alignment")

    limits = {}
    for raw_name, group_flags, limit in groups:
        name = _name(raw_name)
        _require(name not in limits and not group_flags, "Invalid or duplicate LP group")
        _require(limit <= total - first and limit % _BLOCK == 0, "Invalid LP group limit")
        limits[name] = limit
    _require(set(limits) == {"default", _A, _B} and limits["default"] == 0
             and limits[_A] == limits[_B] > 0, "Expected matching Sony A/B group limits")

    result = {}
    used = dict.fromkeys(limits, 0)
    taken = set()
    spans = []
    for raw_name, attrs, start, count, gi in parts:
        name = _name(raw_name)
        _require(name not in result and attrs == 1, f"Invalid or duplicate partition {name}")
        _require(gi < len(groups), f"{name} has invalid LP group index")
        group = _name(groups[gi][0])
        _require(group in (_A, _B) and name.endswith(group[-2:]),
                 f"{name} has incorrect LP group")
        _require(start + count <= len(extents), f"{name} has invalid LP extent indices")
        ranges = []
        size = 0
        for ix in range(start, start + count):
            _require(ix not in taken, f"LP extent {ix} is referenced more than once")
            taken.add(ix)
            sectors, kind, sector, source = extents[ix]
            _require(kind == source == 0, f"Unsupported mapping for {name}")
            offset, length = sector * _SECTOR, sectors * _SECTOR
            _require(length > 0 and offset >= first and offset + length <= total,
                     f"{name} extent outside LP device bounds")
            _require(offset % align == 0 and length % _BLOCK == 0,
                     f"Misaligned LP extent for {name}")
            ranges.append([offset, length])
            spans.append((offset, offset + length, name))
            size += length
        used[group] += size
        _require(used[group] <= limits[group], f"{group} limit exceeded")
        result[name] = {"size": size, "extents": ranges, "group": group}

    _require(len(taken) == len(extents), "Unreferenced LP extent")
    spans.sort()
    for left, right in zip(spans, spans[1:]):
        _require(left[1] <= right[0], f"Overlapping extents for {left[2]} and {right[2]}")
    _require(used[_A] > 0 and used[_B] == 0, "Expected factory allocation in A only")
    _require({n[:-2] for n in result if n.endswith("_a")} ==
             {n[:-2] for n in result if n.endswith("_b")}, "Incomplete LP A/B pairs")

    return {
        "super_size": total,
        "first_logical_byte": first,
        "alignment": align,
        "logical_block_size": _BLOCK,
        "group_limit": limits[_A],
        "group_limits": limits,
        "group_usage": used,
        "partitions": result,
        "metadata": {
            "version": "10.2", "virtual_ab": True,
            "geometry_copies": 2, "metadata_slots": _SLOTS,
            "metadata_copies": 2 * _SLOTS, "metadata_max_size": _SLOT_SIZE,
            "geometry_sha256": geometry_hash, "header_sha256": header_hash,
            "tables_sha256": table_hash,
        },
    }
