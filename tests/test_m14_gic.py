"""Check round trips, busy interrupts and partial writes in a local GICR model."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class M14BankTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_isolation_and_restore(self):
        src = Path(__file__).with_name("umi26_m14_gic.c")
        with tempfile.TemporaryDirectory() as tmp:
            for paired in (False, True):
                exe = Path(tmp) / f"bank-{paired}.exe"
                flags = ["-DUMI26_QEMU_PAIRED"] if paired else []
                with self.subTest(paired=paired):
                    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                                    "-O2", *flags, src, "-o", exe], check=True)
                    subprocess.run([exe], timeout=5, check=True)
