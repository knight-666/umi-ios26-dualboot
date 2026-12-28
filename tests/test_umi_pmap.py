from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tools.build_umi_pmap import check_cache
from tools.run_pmap_probe import cases

ROOT = Path(__file__).resolve().parents[1]


class PmapTests(unittest.TestCase):
    def test_cache_requires_real_clean_and_both_barriers(self):
        code = """
_CleanPoC_DcacheRegion_internal:
 1f4: 9f 3f 03 d5 dsb sy
 210: 20 7a 0b d5 dc cvac, x0
 220: 9f 3f 03 d5 dsb sy
 224: c0 03 5f d6 ret
_CleanPoC_DcacheRegion_Force:
 22c: f2 ff ff 17 b _CleanPoC_DcacheRegion_internal
"""
        check_cache(code)
        for change in (code.replace("dc cvac, x0", "nop"),
                       code.replace("dsb sy", "nop", 1),
                       code.replace("b _Clean", "bl _Clean"),
                       code.replace("dc cvac, x0", "msr x0\ndc cvac, x0")):
            with self.assertRaises(ValueError):
                check_cache(change)

    def test_bounds_cross_four_gib(self):
        checks = dict(cases())
        self.assertEqual(checks[(0, 0xffffc000, 0x100004000, 0x100000000)], 1)
        self.assertEqual(checks[(0, 0xffffc000, 0x100004000, 0x100004000)], 0)
        self.assertEqual(checks[(1, 0x200000000, 0x200000000, 0x80000)], 0)

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("clang"), "Linux host fixture")
    def test_adapter(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / "adapter"
            subprocess.run(["clang", "-std=c11", "-O2", "-Wall", "-Werror",
                            "-Wno-unused-function", ROOT / "tests/xnu26/pmap_adapter.c",
                            "-o", exe], check=True)
            subprocess.run([exe], check=True)
