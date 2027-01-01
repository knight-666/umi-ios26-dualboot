from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(shutil.which("clang"), "requires clang")
class SmallFatFixture(unittest.TestCase):
    def test_reject_torn_and_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "fat12.exe"
            subprocess.run(["clang", "-Wall", "-Wextra", "-Werror", "-std=c11", "-O2",
                            Path(__file__).with_name("umi26_fat12.c"), "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=10)

    @unittest.skipUnless(shutil.which("7z"), "requires independent FAT reader")
    def test_independent_fat12_extraction(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "fat12.exe"
            image = Path(folder) / "sample.fat"
            subprocess.run(["clang", "-O2", Path(__file__).with_name("umi26_fat12.c"), "-o", exe], check=True)
            subprocess.run([exe, image], check=True, timeout=10)
            self.assertEqual(image.stat().st_size, 65536)
            data = subprocess.check_output(["7z", "x", "-so", "-tFAT", image, "BOOT/UMI26.TXT"], timeout=15)
            self.assertEqual(data, bytes(65 + i % 26 for i in range(5000)))
