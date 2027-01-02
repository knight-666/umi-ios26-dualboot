"""The QEMU tree fixture must be byte-identical even when read backwards."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.pack_apfs_tree import BLOCK_SIZE, BLOCKS, PACK_LIMIT, pack_tree

ROOT = Path(__file__).resolve().parents[1]


class TreePacking(unittest.TestCase):
    def test_reject_unpinned_content(self):
        for n in (0, BLOCK_SIZE * BLOCKS, BLOCK_SIZE * BLOCKS + 1):
            with self.subTest(size=n), self.assertRaises(ValueError):
                pack_tree(bytes(n))


@unittest.skipUnless(shutil.which("clang"), "requires clang")
class TreeBlocks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.exe = Path(folder.name) / "tree_blocks.exe"
        subprocess.run(["clang", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-I", ROOT / "kernel", ROOT / "tests/umi26_tree_blocks.c",
                        "-o", cls.exe], check=True)

    def test_token_and_address_bounds(self):
        subprocess.run([self.exe], check=True)

    @unittest.skipUnless(os.environ.get("UMI26_TEST_APFS_TREE"), "set UMI26_TEST_APFS_TREE")
    def test_round_trip_all_blocks(self):
        source = Path(os.environ["UMI26_TEST_APFS_TREE"])
        packed = pack_tree(source.read_bytes())
        self.assertLessEqual(len(packed), PACK_LIMIT)
        blob = self.exe.parent / "packed.dat"
        blob.write_bytes(packed)
        subprocess.run([self.exe, blob, source], check=True)
