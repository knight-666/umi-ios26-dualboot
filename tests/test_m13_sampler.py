"""The read-only sampler must work on both core 7 affinity encodings."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.build_umi_platform import build
from tools.build_xnu_probe import compile_component


class SamplerTest(unittest.TestCase):
    def test_profile_isolation(self):
        for mode in ("virt", "m12"):
            with self.assertRaises(ValueError):
                build(None, None, None, m13=True, **{mode: True})
            with self.assertRaises(ValueError):
                compile_component(None, Path("umi26_irq.c"), None, None, "machine_routines",
                                  m13=True, **{mode: True})
        with self.assertRaises(ValueError):
            compile_component(None, Path("umi26_early.c"), None, None, "umi26_board", m13=True)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_read_only_frames_counter_and_commit_order(self):
        src = Path(__file__).with_name("umi26_m13.c")
        with tempfile.TemporaryDirectory() as tmp:
            for paired in (False, True):
                exe = Path(tmp) / f"m13-{paired}.exe"
                flags = ["-DUMI26_QEMU_PAIRED"] if paired else []
                with self.subTest(paired=paired):
                    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                                    "-O2", *flags, src, "-o", exe], check=True)
                    subprocess.run([exe], check=True, timeout=5)
