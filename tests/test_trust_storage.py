"""Check the UMI mutable workspace and the unchanged no-cache boot state."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools.build_umi_platform import check_trust_code, trust_source
from tools.probe_ram_mmu import BASE, LOAD, PHYS, STORAGE, STORAGE_FIELDS, check_storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.cpu = Mock()
        self.names = {key: 0x1000 + 128 * n for n, key in enumerate(sorted(STORAGE_FIELDS))}
        self.slots = {"_trust_cache_mut_rt": self.names[STORAGE],
                      "_trust_cache_rt": self.names["_trust_cache_rt_storage"],
                      "_segLOWEST": BASE + LOAD - PHYS}
        self.buf = bytearray(64)

        def read(address, size):
            if address == self.names[STORAGE]:
                self.assertEqual(size, 64)
                return self.buf
            self.assertEqual(size, 8)
            key = next(k for k, v in self.names.items() if v == address)
            return self.slots.get(key, 0).to_bytes(8, "little")

        self.cpu.read.side_effect = read

    def test_reject_unreviewed_source(self):
        with self.assertRaisesRegex(ValueError, "kern_trustcache"):
            trust_source(b"unknown revision")

    def test_instruction_changes_rejected(self):
        def extract(args, cwd, check):
            self.assertTrue(check)
            self.assertEqual(args[:2], ["llvm-objcopy", "--dump-section"])
            (cwd / args[2].split("=")[1]).write_bytes(args[3].read_bytes())

        with tempfile.TemporaryDirectory() as directory, \
                patch("tools.build_umi_platform.subprocess.run", extract):
            tmp = Path(directory)
            original, rebuilt = tmp / "old", tmp / "new"
            original.write_bytes(b"abc")
            for value in (b"", b"ab", b"abd"):
                rebuilt.write_bytes(value)
                with self.assertRaisesRegex(ValueError, "instructions changed"):
                    check_trust_code(tmp, original, rebuilt)
            original.write_bytes(b"")
            rebuilt.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "instructions changed"):
                check_trust_code(tmp, original, rebuilt)

    def test_aligned_and_zeroed(self):
        check_storage(self.cpu, self.names)
        for index in (0, 7, 8, 63):
            self.buf[index] = 1
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "not zero"):
                check_storage(self.cpu, self.names)
            self.buf[index] = 0

    def test_pointer_mismatch(self):
        for key in ("_trust_cache_mut_rt", "_trust_cache_rt"):
            self.slots[key] += 8
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "address"):
                check_storage(self.cpu, self.names)
            self.slots[key] -= 8

    def test_lock_must_be_separate(self):
        self.names["_trust_cache_rt_lock"] = self.names[STORAGE] + 8
        with self.assertRaisesRegex(ValueError, "overlaps"):
            check_storage(self.cpu, self.names)

    def test_unaligned(self):
        self.names[STORAGE] += 8
        self.slots["_trust_cache_mut_rt"] = self.names[STORAGE]
        with self.assertRaisesRegex(ValueError, "alignment"):
            check_storage(self.cpu, self.names)

    def test_unexpected_cache_or_kernel_boundary(self):
        for key in ("_segLOWEST", "_segTRUSTCACHE", "_segSizeTRUSTCACHE"):
            before = self.slots.get(key, 0)
            self.slots[key] = 1
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "boundary"):
                check_storage(self.cpu, self.names)
            self.slots[key] = before
