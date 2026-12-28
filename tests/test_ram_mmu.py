import struct
from pathlib import Path
import shutil
import subprocess
import tempfile
import zlib
import unittest
from unittest.mock import patch

from tools.build_umi_platform import instrument, virtual_timer
from tools.probe_ram_mmu import BASE, PHYS, check_channel, walk
from tools.ram_guest_tree import empty_bank, guest_tree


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
        raw = bytearray(234)
        va = BASE + 0x3300000
        struct.pack_into("<8s9Q8sQ", raw, 0, b"XNULIVE!", 4, va + 137, va + 128,
                         va + 132, va + 136, 96, 0, 0, 0, b"XNULIVE2", 0)
        raw[128] = 64
        raw[137:233] = (b" " * 15 + b"\n") * 6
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
        with self.assertRaises(ValueError):
            virtual_timer(b"unknown")

    def test_irq_profiles(self):
        for virt in (True, False):
            tree = guest_tree(PHYS, 6335 << 20, virt)
            self.assertIn(struct.pack("<32sII", b"reg", 4, 0 if virt else 0x700), tree)
            for address in (0x8000000, 0x17a00000):
                entry = struct.pack("<QQ", address - 0x100000, 0x10000)
                self.assertEqual(entry in tree, virt == (address == 0x8000000))

    def test_empty_options(self):
        bank = empty_bank()
        self.assertEqual(len(bank), 8192)
        self.assertEqual(struct.unpack_from("<I", bank, 16)[0], zlib.adler32(bank[20:]))
        self.assertFalse(any(bank[48:]))

    @unittest.skipUnless(shutil.which("clang"), "requires host clang")
    def test_umi_irq(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "irq-test.exe"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            Path(__file__).with_name("umi26_irq.c"), "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=5)
