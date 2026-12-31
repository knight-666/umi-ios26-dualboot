"""Synthetic, non-bootable Mach-O fixtures for the offline storage inventory."""
import struct
import unittest

from tools.audit_umi_storage import inventory
from tools.ram_executable import BASE

VA = BASE + 0x3000000
PC = VA + 0x400
SYMS = 0x4000


def fixture(*extra):
    buf = bytearray(0x8000)
    struct.pack_into("<8I", buf, 0, 0xfeedfacf, 0x100000c, 0, 2, 4, 536, 1, 0)
    struct.pack_into("<II16s4Q4I", buf, 32, 0x19, 152, b"__TEXT_EXEC", VA,
                     0x4000, 0, 0x4000, 5, 5, 1, 0)
    struct.pack_into("<16s16sQQ8I", buf, 104, b"__text", b"__TEXT_EXEC", PC, 256,
                     0x400, 2, 0, 0, 0x80000400, 0, 0, 0)
    struct.pack_into("<II16s4Q4I", buf, 184, 0x19, 72, b"__LINKEDIT", VA + SYMS,
                     0x4000, SYMS, 0x4000, 1, 1, 0, 0)
    records = [(b"__start", 15, 1, PC), (b"_start_first_cpu", 14, 1, PC + 8), *extra]
    offset = SYMS + 16 * len(records)
    strings = b"\0"
    for i, (name, kind, section, value) in enumerate(records):
        struct.pack_into("<IBBHQ", buf, SYMS + i * 16, len(strings), kind, section, 0, value)
        strings += name + b"\0"
    buf[offset:offset + len(strings)] = strings
    struct.pack_into("<6I", buf, 256, 2, 24, SYMS, len(records), offset, len(strings))
    struct.pack_into("<4I", buf, 280, 5, 288, 6, 68)
    struct.pack_into("<Q", buf, 552, PC)
    struct.pack_into("<I", buf, 0x400, 0x14000002)
    return buf


class StorageInventory(unittest.TestCase):
    def test_local_and_external_code_markers(self):
        sample = fixture((b"_mdevadd", 14, 1, PC + 16), (b"_apfs_mount", 15, 1, PC + 20))
        before = bytes(sample)
        report = inventory(sample)
        self.assertEqual(before, sample)
        self.assertEqual(report["symbol_records"], 4)
        self.assertEqual(report["undefined_records"], 0)
        self.assertEqual(report["dynamic_library_loads"], 0)
        self.assertEqual(report["groups"]["memory_device"]["found"], ["_mdevadd"])
        self.assertEqual(report["groups"]["thyme_filesystems"]["found"], ["_apfs_mount"])

    def test_metadata_debug_and_similar_strings_do_not_count_as_drivers(self):
        sample = fixture((b"_IOGetApfsPrebootUUID", 14, 1, PC + 16),
                         (b"_apfs_mount", 2, 0, PC + 20),  # absolute
                         (b"_apfs_mountroot", 0x24, 1, PC + 24),  # debug
                         (b"_apfs_mount_common.log", 14, 1, PC + 28),
                         (b"_hakios_ufs_init", 14, 2, VA + 0x4000))
        groups = inventory(sample)["groups"]
        self.assertTrue(groups["apfs_metadata"]["found"])
        self.assertFalse(groups["thyme_filesystems"]["found"])
        self.assertFalse(groups["thyme_storage"]["found"])
        self.assertIn("_hakios_ufs_init", groups["thyme_storage"]["not_seen"])

    def test_unresolved_and_dynamic_dependencies_rejected(self):
        for kind in (1, 13):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "dependency"):
                inventory(fixture((b"_mdevadd", kind, 0, 0)))
        sample = fixture()
        struct.pack_into("<II", sample, 16, 5, 560)
        struct.pack_into("<II", sample, 568, 0xc, 24)  # LC_LOAD_DYLIB
        with self.assertRaisesRegex(ValueError, "static image command"):
            inventory(sample)

    def test_invalid_code_locations_and_ambiguous_names(self):
        for address in (PC - 4, PC + 256, PC + 1):
            with self.subTest(address=address), self.assertRaises(ValueError):
                inventory(fixture((b"_mdevadd", 14, 1, address)))
        with self.assertRaises(ValueError):
            inventory(fixture((b"__start", 14, 1, PC)))

    def test_malformed_tables_and_wrong_architecture(self):
        for pos, value in ((4, 7), (16, 0), (20, 535), (36, 8), (152, 0),
                           (256, 0), (260, 16), (264, 12), (268, 0), (272, SYMS),
                           (276, 0xffffffff), (SYMS, 0xffffffff), (0x400, 0)):
            sample = fixture()
            struct.pack_into("<I", sample, pos, value)
            with self.subTest(offset=pos), self.assertRaises(ValueError):
                inventory(sample)
        with self.assertRaises(ValueError):
            inventory(b"short")
