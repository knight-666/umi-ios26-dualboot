"""Check records independently from the EFI guest and kernel."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.build_umi_platform import build
from tools.build_xnu_probe import compile_component


class M15CheckTest(unittest.TestCase):
    def test_no_mixed_timer_kernel(self):
        for mode in ("m12", "m13", "m14", "virt"):
            with self.assertRaises(ValueError):
                build(None, None, None, m15=True, **{mode: True})
            with self.assertRaises(ValueError):
                compile_component(None, Path("umi26_irq.c"), None, None, "machine_routines",
                                  m15=True, **{mode: True})

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_monotonic_records_and_final_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "check.exe"
            subprocess.run(["clang", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                            Path(__file__).with_name("umi26_m15_check.c"), "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=5)
