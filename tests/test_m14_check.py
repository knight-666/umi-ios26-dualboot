"""Check progress, final records and build selection for the CPU 7 IRQ trial."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.build_umi_platform import build
from tools.build_xnu_probe import compile_component


class M14SupervisorTest(unittest.TestCase):
    def test_incompatible_kernel_profiles(self):
        for mode in ("m12", "m13", "virt"):
            with self.assertRaises(ValueError):
                build(None, None, None, m14=True, **{mode: True})
            with self.assertRaises(ValueError):
                compile_component(None, Path("umi26_irq.c"), None, None, "machine_routines",
                                  m14=True, **{mode: True})
        with self.assertRaises(ValueError):
            compile_component(None, Path("umi26_platform.c"), None, None, "umi26_board", m14=True)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_stage_record_and_three_counts(self):
        src = Path(__file__).with_name("umi26_m14_check.c")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "m14-check.exe"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-O2", src, "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=5)
