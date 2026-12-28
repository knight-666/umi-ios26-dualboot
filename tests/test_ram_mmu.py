import struct
import unittest
from unittest.mock import patch

from tools.build_umi_platform import instrument
from tools.probe_ram_mmu import BASE, PHYS, check_channel, walk
from tools.ram_guest_tree import guest_tree


class RamMMUTest(unittest.TestCase):
    def test_table_walk(self):
        va, root, l2 = BASE + 0x3104123, 0x4000, 0x8000
        table = {root + 7 * 8: l2 | 3, l2 + 3 * 8: (PHYS + 0x2000000) | 0x401}

        def read(addr, size):
            self.assertEqual(size, 8)
            return struct.pack("<Q", table[addr])

        self.assertEqual(walk(read, root, va), PHYS + 0x3104123)
        for entry in (0, 1, 0x403):
            table[l2 + 3 * 8] = entry
            with self.assertRaises(ValueError):
                walk(read, root, va)
        table[root + 7 * 8] = 0
        with self.assertRaisesRegex(ValueError, "L1"):
            walk(read, root, va)

    def test_log_bounds_and_stage(self):
        raw = bytearray(218)
        va = BASE + 0x3300000
        struct.pack_into("<8s9Q8sQ", raw, 0, b"XNULIVE!", 4, va + 137, va + 128,
                         va + 132, va + 136, 80, 0, 0, 0, b"XNULIVE2", 0)
        raw[128] = 64
        raw[137:217] = (b" " * 15 + b"\n") * 5
        check_channel(raw, va, 4)
        for offset in (0, 8, 16, 24, 32, 40, 48, 56, 64, 72, 80, 88, 128, 136, 152):
            broken = raw.copy()
            broken[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                check_channel(broken, va, 4)

    def test_tree_seed_and_layout(self):
        with patch("tools.ram_guest_tree.os.urandom", return_value=bytes(256)) as rng:
            data = guest_tree(PHYS, 6335 << 20)
            rng.assert_called_once_with(256)
        self.assertLess(len(data), 65536)
        self.assertEqual(len(data) % 4, 0)
        offset = data.index(b"random-seed\0")
        self.assertEqual(struct.unpack_from("<I", data, offset + 32), (256,))

    def test_reject_changed_assembly(self):
        with self.assertRaises(ValueError):
            instrument(b"unknown")
