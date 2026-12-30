"""M12 negative checks independent of local builds and connected devices."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from tools import m12_image as image
from tools.build_loader import build, verify_efi


class ImageTest(unittest.TestCase):
    def test_reject_mixed_profiles(self):
        with self.assertRaises(ValueError):
            build(None, None, handoff=True, m12=True)
        with self.assertRaises(ValueError):
            verify_efi(b"", mmu=True, m12=True)
        names = image.FIELDS | {"_umi26_m12_state", "_umi26_m12_off"}
        good = [f"1000 s {name}" for name in names]
        self.assertEqual(set(image.collect_symbols(good, False)), names)
        with self.assertRaises(ValueError):
            image.collect_symbols(good, True)
        for bad in (good[:-1], good + good, good + ["1000 s _umi26_paired_off"],
                    good + ["1000 s _umi26_irq_selftest"]):
            with self.assertRaises(ValueError):
                image.collect_symbols(bad, False)

    def test_seed_slot(self):
        buf = bytearray(image.RAM_BYTES)
        start = image.mmu.TREE - image.mmu.LOAD
        length = image.mmu.ARGS - image.mmu.LOAD + 104
        key = b"random-seed".ljust(32, b"\0") + struct.pack("<I", 256)
        buf[start:start + 36] = key
        buf[start+36:start+292] = bytes(range(256))
        for n in (0, 291, 65537):
            struct.pack_into("<I", buf, length, n)
            with self.assertRaises(ValueError):
                image.clear_seed(buf)
        struct.pack_into("<I", buf, length, 600)
        self.assertEqual(image.clear_seed(buf), start + 36)
        self.assertEqual(buf[start+36:start+292], bytes(256))
        buf[start+300:start+336] = key
        with self.assertRaises(ValueError):
            image.clear_seed(buf)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_stage_four_requires_all_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "check.exe"
            src = Path(__file__).with_name("umi26_m12_check.c")
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            src, "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=5)
