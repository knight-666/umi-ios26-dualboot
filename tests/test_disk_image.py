"""Keep the synthetic disk protocol separate from phone and scheduler images."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import m12_image as image


class VirtualDiskImage(unittest.TestCase):
    def setUp(self):
        self.common = image.FIELDS | {"_umi26_m18_" + suffix for suffix in
                                     ("sample", "state", "rounds", "ready", "worker",
                                      "off", "hvc", "after_spllo")}
        self.disk = {"_umi26_disk_read", "_umi26_disk_check", "_umi26_disk_result"}

    def test_disk_requires_virtual_m18(self):
        for virtual, m18 in ((False, False), (False, True), (True, False)):
            options = dict(virtual=virtual, m18=m18, disk_probe=True)
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "virtual M18"):
                image.collect_symbols([], **options)
            with self.assertRaisesRegex(ValueError, "virtual M18"):
                image.stage(None, None, **options)
        with self.assertRaisesRegex(ValueError, "one XNU"):
            image.collect_symbols([], True, m17=True, m18=True, disk_probe=True)

    def test_symbol_isolation(self):
        names = self.common | self.disk
        lines = [f"1000 s {name}" for name in names]
        self.assertEqual(set(image.collect_symbols(lines, True, m18=True, disk_probe=True)), names)
        for name in self.disk:
            with self.subTest(symbol=name):
                line = f"1000 s {name}"
                with self.assertRaisesRegex(ValueError, "missing"):
                    image.collect_symbols([s for s in lines if s != line], True, m18=True, disk_probe=True)
                with self.assertRaisesRegex(ValueError, "duplicate"):
                    image.collect_symbols(lines + [line], True, m18=True, disk_probe=True)
        for virtual in (True, False):
            clean = [f"1000 s {name if virtual else name.replace('_hvc', '_smc')}" for name in self.common]
            image.collect_symbols(clean, virtual, m18=True)
            for marker in ("1000 s _umi26_disk_result", "1000 s _umi26_disk_other", "U _umi26_disk_read"):
                with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "unexpected disk"):
                    image.collect_symbols(clean + [marker], virtual, m18=True)

    def test_control_window_and_workers(self):
        mmu = image.mmu
        base = mmu.BASE + mmu.LOAD - mmu.PHYS
        end = mmu.TREE - mmu.LOAD
        last = end - 128
        offsets = {name: 0 for name in self.common}
        offsets.update({"_umi26_live": 0x800, "_cpu_ttep": 0x1000,
                        "_umi26_irq_stage": 0x1100, "_umi26_irq_count": 0x1200,
                        "_umi26_m18_state": 0x1300, "_bootstrap_pagetables": 0x4000,
                        "_umi26_m18_sample": 0x2000, "_umi26_m18_rounds": 0xc000,
                        "_umi26_disk_read": 0x2400, "_umi26_disk_check": 0x2480,
                        "_umi26_disk_result": last})
        ram = bytearray(image.RAM_BYTES)
        with tempfile.TemporaryDirectory() as tmp, patch.object(image.subprocess, "check_output") as nm, \
                patch.object(image, "clear_seed", return_value=end), \
                patch.object(mmu, "prepare", return_value=(ram, None, None)):
            root = Path(tmp)
            kernel = root / "fixture"
            kernel.write_bytes(b"fixture")

            def stage(**changes):
                records = dict(offsets, **changes)
                nm.side_effect = [b"", "\n".join(f"{base + v:x} s {k}" for k, v in records.items())]
                image.stage(root, kernel, virtual=True, m18=True, disk_probe=True)

            for offset in (-128, 0, 0x800, 0x900, 0x1000, 0x1100, 0x1200, 0x1300, 0x2000,
                           0x2400, 0x2480, 0x4000, 0xbf80, 0xc000, 0xc000 + image.ROUNDS_BYTES - 128,
                           last + 64, end):
                with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "disk result"):
                    stage(_umi26_disk_result=offset)
            for offset in (0, 0x2400, 0x2481, 0x4000, 0xc000, end):
                with self.subTest(worker=offset), self.assertRaisesRegex(ValueError, "disk worker"):
                    stage(_umi26_disk_check=offset)
            for position in (last, last + 63):
                ram[position] = 1
                with self.assertRaisesRegex(ValueError, "disk result"):
                    stage()
                ram[position] = 0
            self.assertFalse((root / "m12-config.h").exists())
            stage()
            config = (root / "m12-config.h").read_text()
            self.assertIn(f"#define M12_DISK {mmu.LOAD + last:#x}ULL\n", config)
            self.assertIn("#define M12_VIRTUAL 1\n", config)
            self.assertIn("#define M12_PROFILE 18\n", config)
