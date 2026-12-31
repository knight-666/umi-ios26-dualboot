"""Reject mixed or phone builds before accessing any local XNU tree."""
from pathlib import Path
import shutil
import subprocess
import unittest

from tools import build_umi_platform, build_xnu_probe, m12_image


class BlockBuild(unittest.TestCase):
    def test_profile_isolation(self):
        for options in ({}, {"m18": True}, {"paired": True}, {"paired": True, "m17": True},
                        {"paired": True, "m18": True, "disk_probe": True}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "block probe"):
                build_umi_platform.build(None, None, None, block_probe=True, **options)
            for source, recipe in (("umi26_irq.c", "machine_routines"), ("umi26_block.c", "memdev")):
                with self.subTest(source=source, options=options), self.assertRaisesRegex(ValueError, "block probe"):
                    build_xnu_probe.compile_component(None, Path(source), None, None, recipe,
                                                      block_probe=True, **options)

    def test_shared_io_must_be_a_storage_build(self):
        helper = ["1000 s _umi26_ramdisk_transfer"]
        for virtual in (False, True):
            with self.assertRaisesRegex(ValueError, "unexpected shared RAM disk"):
                m12_image.collect_symbols(helper, virtual, m18=True)
        for kind in ("block_probe", "disk_probe"):
            with self.assertRaisesRegex(ValueError, "missing"):
                m12_image.collect_symbols(helper, True, m18=True, **{kind: True})

    def test_compilation_recipe(self):
        for name, recipe, enabled in (("umi26_block.c", "kern_mib", True),
                                      ("umi26_irq.c", "memdev", True),
                                      ("umi26_block.c", "memdev", False),
                                      ("umi26_irq.c", "memdev", False)):
            with self.subTest(name=name, recipe=recipe), self.assertRaisesRegex(ValueError, "block probe"):
                build_xnu_probe.compile_component(None, Path(name), None, None, recipe, paired=True,
                                                  m18=True, block_probe=enabled)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_header_guards(self):
        header = Path(__file__).resolve().parents[1] / "kernel/umi26_block.h"
        flags = ["-DUMI26_QEMU_PAIRED", "-DUMI26_M18", "-DUMI26_BLOCK_PROBE"]
        cmd = ["clang", "-x", "c", "-std=c11", "-fsyntax-only", header]
        subprocess.run(cmd + flags, check=True)
        invalid = [[flag for flag in flags if flag != missing] for missing in flags]
        for case in invalid + [flags + ["-DUMI26_DISK_PROBE"]]:
            with self.subTest(case=case):
                result = subprocess.run(cmd + case, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"separate paired M18", result.stderr)
