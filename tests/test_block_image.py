"""Keep the QEMU BSD block observer separate from disk and phone builds."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import m12_image as image


class VirtualBlockImage(unittest.TestCase):
    def setUp(self):
        self.common = image.FIELDS | {f"_umi26_m18_{name}" for name in
                                     ("sample", "state", "rounds", "ready", "worker",
                                      "off", "hvc", "after_spllo")}
        self.workers = ("_umi26_block_strategy", "_umi26_block_submit",
                        "_umi26_block_check", "_umi26_block_done")
        self.block = set(self.workers) | {"_umi26_block_result"}
        self.config = dict(virtual=True, m18=True, block_probe=True)

    def test_profile_guards(self):
        for change, reason in (({"virtual": False}, "virtual M18"), ({"m18": False}, "virtual M18"),
                               ({"m17": True}, "one XNU"), ({"disk_probe": True}, "one storage")):
            options = {**self.config, **change}
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, reason):
                image.collect_symbols([], **options)
            with self.assertRaisesRegex(ValueError, reason):
                image.stage(None, None, **options)

    def test_mandatory_symbols_and_cross_profile_rejection(self):
        names = self.common | self.block
        lines = [f"1000 s {name}" for name in names]
        self.assertEqual(set(image.collect_symbols(lines, **self.config)), names)
        for name in self.block:
            entry = f"1000 s {name}"
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "missing"):
                image.collect_symbols([line for line in lines if line != entry], **self.config)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                image.collect_symbols([*lines, entry], **self.config)
        with self.assertRaisesRegex(ValueError, "unexpected disk"):
            image.collect_symbols([*lines, "1000 s _umi26_disk_result"], **self.config)
        for options in (dict(virtual=False), dict(virtual=True), dict(virtual=True, disk_probe=True)):
            for entry in ("1000 s _umi26_block_unknown", "U _umi26_block_submit", "_umi26_block_result"):
                with self.subTest(options=options, entry=entry), self.assertRaisesRegex(ValueError, "unexpected block"):
                    image.collect_symbols([entry], m18=True, **options)

    def test_record_and_worker_layout(self):
        mmu = image.mmu
        base = mmu.BASE + mmu.LOAD - mmu.PHYS
        end = mmu.TREE - mmu.LOAD
        last = end - 128
        offsets = dict.fromkeys(self.common, 0)
        offsets.update({"_umi26_live": 0x800, "_cpu_ttep": 0x1000,
                        "_umi26_irq_stage": 0x1100, "_umi26_irq_count": 0x1200,
                        "_umi26_m18_state": 0x1300, "_bootstrap_pagetables": 0x4000,
                        "_umi26_m18_sample": 0x2000, "_umi26_m18_rounds": 0xc000,
                        "_umi26_block_result": last})
        offsets.update({name: 0x2400 + i * 0x80 for i, name in enumerate(self.workers)})
        ram = bytearray(image.RAM_BYTES)
        with tempfile.TemporaryDirectory() as tmp, patch.object(image.subprocess, "check_output") as nm, \
                patch.object(image, "clear_seed", return_value=end), \
                patch.object(mmu, "prepare", return_value=(ram, None, None)):
            root = Path(tmp)
            kernel = root / "fixture"
            kernel.write_bytes(b"fixture")

            def stage(**changes):
                records = {**offsets, **changes}
                nm.side_effect = [b"", "\n".join(f"{base + v:x} s {k}" for k, v in records.items())]
                image.stage(root, kernel, **self.config)

            for offset in (-128, 0, 0x800, 0x900, 0x1000, 0x1100, 0x1200, 0x1300, 0x2000,
                           *(offsets[name] for name in self.workers), 0x4000, 0xbf80, 0xc000,
                           0xc000 + image.ROUNDS_BYTES - 128, last + 64, end):
                with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "block result"):
                    stage(_umi26_block_result=offset)
            for worker in self.workers:
                for offset in (0, 0x2481, 0x4000, 0xc000, end):
                    with self.subTest(worker=worker, offset=offset), self.assertRaisesRegex(ValueError, "block worker"):
                        stage(**{worker: offset})
            with self.assertRaisesRegex(ValueError, "block worker"):
                stage(_umi26_block_done=offsets["_umi26_block_check"])
            for position in (last, last + 63):
                ram[position] = 1
                with self.assertRaisesRegex(ValueError, "block result"):
                    stage()
                ram[position] = 0
            self.assertFalse((root / "m12-config.h").exists())
            stage()
            config = (root / "m12-config.h").read_text()
            self.assertIn(f"#define M12_BLOCK {mmu.LOAD + last:#x}ULL\n", config)
            self.assertNotIn("M12_DISK", config)
            self.assertIn("#define M12_VIRTUAL 1\n", config)
            self.assertIn("#define M12_PROFILE 18\n", config)
