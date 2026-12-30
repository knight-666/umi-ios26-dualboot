"""Check M13 profile separation and CPU 0's handling of CPU 7 evidence."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import m12_image, build_loader


class M13Image(unittest.TestCase):
    def test_profiles(self):
        base = m12_image.FIELDS | {"_umi26_m13_ready", "_umi26_m13_sample",
                                   "_umi26_m13_off", "_umi26_m13_state"}
        for virtual, call in [(False, "_umi26_m13_smc"), (True, "_umi26_m13_hvc")]:
            lines = [f"1000 s {s}" for s in base | {call}]
            self.assertEqual(set(m12_image.collect_symbols(lines, virtual, True)), base | {call})
            for v in (True, False):
                with self.assertRaises(ValueError):
                    m12_image.collect_symbols(lines, v)
            with self.assertRaises(ValueError):
                m12_image.collect_symbols(lines, not virtual, True)
            for bad in ("_umi26_irq_selftest", "_umi26_paired_hold", "_umi26_m12_ready"):
                with self.assertRaises(ValueError):
                    m12_image.collect_symbols(lines + [f"1010 s {bad}"], virtual, True)
        with self.assertRaises(ValueError):
            build_loader.build(None, None, m12=True, m13=True)
        with self.assertRaises(ValueError):
            build_loader.verify_efi(b"", m12=True, m13=True)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "decode.exe"
            src = Path(__file__).with_name("umi26_m13_decode.c")
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            src, "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=5)
