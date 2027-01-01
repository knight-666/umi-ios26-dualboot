"""Host checks for the QEMU-only APFS disk, including its implicit zero tail."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.build_umi_platform import stage_apfs_fixture
from tools.inspect_apfs import inspect_apfs

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("clang"), "requires clang")
class APFSVolume(unittest.TestCase):
    def test_sparse_tail_and_bounds(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "sparse.c"
            src.write_text(r"""
#include <assert.h>
#include "umi26_ramdisk.h"
static uint8_t source[UMI26_STORED_BYTES], dst[8194];
int main(void)
{
    assert(sizeof(source) == 94 * 4096 && UMI26_DISK_BYTES == 4194304);
    source[sizeof(source)-1] = 42;
    for (unsigned i = 0; i < sizeof(dst); i++) dst[i] = 0xa5;
    assert(umi26_ramdisk_transfer(source, sizeof(source), 1, 93, 2, dst+1, 8192));
    for (unsigned i = 0; i < sizeof(dst); ++i)
        assert(dst[i] == (!i || i == 8193 ? 0xa5 : i == 4096 ? 42 : 0));
    assert(umi26_ramdisk_transfer(source, sizeof(source), 1, 1023, 1, dst+1, 4096));
    assert(dst[4096] == 0);
    assert(!umi26_ramdisk_transfer(source, sizeof(source), 1, 1023, 2, dst, 8192));
    assert(!umi26_ramdisk_transfer(source, sizeof(source), 2, 0, 1, dst, 4096));
    assert(!umi26_ramdisk_transfer(source, sizeof(source), 1, 0, 1, source, 4096));
    assert(!umi26_ramdisk_transfer(source, sizeof(source)-1, 1, 93, 2, dst, 8192));
    return 0;
}
""")
            exe = root / "sparse.exe"
            cmd = ["clang", "-Wall", "-Wextra", "-Werror", "-std=c11", "-I", ROOT / "kernel",
                   "-DUMI26_APFS_FIXTURE", "-DUMI26_VOLUME_PROBE", src, "-o", exe]
            denied = subprocess.run(cmd, capture_output=True)
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn(b"virtual only", denied.stderr)
            subprocess.run(cmd + ["-DUMI26_QEMU_PAIRED"], check=True)
            subprocess.run([exe], check=True, timeout=10)

    @unittest.skipUnless(os.environ.get("UMI26_TEST_APFS"), "set UMI26_TEST_APFS to the generated probe.apfs")
    def test_external_fixture(self):
        image = Path(os.environ["UMI26_TEST_APFS"])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stage_apfs_fixture(image, root)
            before = image.read_bytes()
            self.assertEqual(inspect_apfs(image, check_umi=True)["file_bytes"], 5000)
            exe = root / "apfs.exe"
            subprocess.run(["clang", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                            "-std=c11", "-O2", ROOT / "tests/umi26_apfs.c", "-o", exe], check=True)
            subprocess.run([exe, image], check=True, timeout=15)
            self.assertEqual(before, image.read_bytes())
            if os.environ.get("UMI26_TEST_APFS_ALT"):
                alternate = Path(os.environ["UMI26_TEST_APFS_ALT"])
                other = root / "alternate"
                other.mkdir()
                stage_apfs_fixture(alternate, other)
                subprocess.run([exe, alternate, "--alternate"], check=True, timeout=15)
                report = inspect_apfs(alternate, check_alternate=True)
                self.assertEqual(report["volumes"][0]["tree_records"], 14)
                self.assertEqual((report["file_bytes"], report["sibling_bytes"]), (5000, 4096))
                with self.assertRaises(FileNotFoundError):
                    inspect_apfs(alternate, check_umi=True)
