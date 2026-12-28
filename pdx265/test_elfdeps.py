# SPDX-License-Identifier: GPL-2.0-only
import struct
import unittest
from . import elfdeps


class Dependencies(unittest.TestCase):
    def test_elf64(self):
        data = bytearray(512)
        data[:6] = b'\x7fELF\x02\x01'
        struct.pack_into('<Q',data,32,64)
        struct.pack_into('<HH',data,54,56,2)
        struct.pack_into('<II6Q',data,64,1,0,0,4096,0,512,512,4096)
        struct.pack_into('<II6Q',data,120,2,0,256,4352,0,64,64,8)
        struct.pack_into('<8Q',data,256,1,1,5,4496,10,64,0,0)
        data[401:411] = b'libtest.so'
        self.assertEqual(elfdeps.needed(data),['libtest.so'])
        struct.pack_into('<Q',data,264,64)
        with self.assertRaises(ValueError):
            elfdeps.needed(data)

    def test_not_elf_or_short(self):
        self.assertIsNone(elfdeps.needed(b'plain text'))
        with self.assertRaises(ValueError):
            elfdeps.needed(b'\x7fELF\x02\x01')
