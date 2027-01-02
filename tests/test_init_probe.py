"""Keep legacy registration separate from the VM-only user program check."""
import os
from pathlib import Path
import struct
import tempfile
import unittest

from tools import build_init_fixture as fixture
from tools import build_umi_platform as platform
from tools import probe_reference_registration as legacy


class InitProbeTests(unittest.TestCase):
    def test_wrong_legacy_table(self):
        table = bytearray(472)
        struct.pack_into("<I", table, 280, 3)
        struct.pack_into("<Q", table, 368, 7)
        legacy.check_legacy_layout(table, 7)
        for wrong in (table[:-1], table + bytes(56), bytes(472)):
            with self.assertRaises(ValueError):
                legacy.check_legacy_layout(wrong, 7)
        with self.assertRaises(ValueError):
            legacy.check_legacy_layout(table, 8)
        struct.pack_into("<Q", table, 376, 7)
        with self.assertRaises(ValueError):
            legacy.check_legacy_layout(table, 7)

    def test_reject_unknown_files(self):
        with self.assertRaises(ValueError):
            legacy.load(Path(__file__), "unused")
        with self.assertRaises(ValueError):
            fixture.inspect_program(bytes(50096))
        with self.assertRaises(ValueError):
            fixture.inspect_disk(Path(__file__))

    @unittest.skipUnless(os.getenv("UMI26_REFERENCE_KERNEL"), "requires pinned legacy reference")
    def test_registration(self):
        kernel = Path(os.environ["UMI26_REFERENCE_KERNEL"])
        result = legacy.observe(*legacy.load(kernel, "llvm-nm"))
        self.assertIn("Duplicate stopped at panic", result)

    @unittest.skipUnless(os.getenv("UMI26_TEST_APFS_INIT"), "requires local user program disk")
    def test_disk_and_byte_integrity(self):
        disk = Path(os.environ["UMI26_TEST_APFS_INIT"])
        fixture.inspect_disk(disk)
        with disk.open("rb") as stream:
            container = fixture.Container(stream, 4194304)
            container.report()
            program = container.read_file("/sbin/umi-init")
        fixture.inspect_program(program)
        for offset in [i * 4096 for i in range(13)] + [36, 49552, 49576, 50095]:
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                changed = bytearray(program)
                changed[offset] ^= 1
                fixture.inspect_program(changed)
        with tempfile.TemporaryDirectory() as tmp:
            inc = Path(tmp)
            with self.assertRaises(ValueError):
                platform.stage_apfs_fixture(disk, inc)
            platform.stage_apfs_fixture(disk, inc, root_probe=True)
            self.assertIn("UMI26_INIT_PROBE 1", (inc / "umi26_apfs_layout.h").read_text())
