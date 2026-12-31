"""Exercise the paired disk worker contract without booting a kernel."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).with_name("umi26_disk_probe.c")
PROFILES = ("-DUMI26_DISK_PROBE", "-DUMI26_QEMU_PAIRED", "-DUMI26_M18")


@unittest.skipUnless(shutil.which("clang"), "requires clang")
class DiskWorkerProbe(unittest.TestCase):
    def test_read_verify_and_detect_damage(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "disk-worker.exe"
            subprocess.run(["clang", "-O2", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            *PROFILES, SOURCE, "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=15)

    def test_only_paired_m18(self):
        for missing in PROFILES:
            flags = [p for p in PROFILES if p != missing]
            with self.subTest(missing=missing):
                result = subprocess.run(["clang", "-fsyntax-only", *flags, SOURCE], capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"Synthetic worker disk requires the paired M18 QEMU probe", result.stderr)
