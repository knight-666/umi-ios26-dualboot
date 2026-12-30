"""M14 staging, menu and EFI separation. All inputs are synthetic."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tools import build_loader, m12_image as image, pack_menu


class M14Image(unittest.TestCase):
    def test_kernel_profiles(self):
        base = image.FIELDS | {"_umi26_m14_ready", "_umi26_m14_sample", "_umi26_m14_off",
                               "_umi26_m14_state"}
        for virtual, op, wrong in [(True, "hvc", "smc"), (False, "smc", "hvc")]:
            required = base | {f"_umi26_m14_{op}"}
            lines = [f"1000 s {key}" for key in required]
            self.assertEqual(set(image.collect_symbols(lines, virtual, m14=True)), required)
            with self.assertRaises(ValueError):
                image.collect_symbols(lines, not virtual, m14=True)
            with self.assertRaises(ValueError):
                image.collect_symbols(lines, virtual, m13=True, m14=True)
            for bad in (f"m14_{wrong}", "m13_off", "m12_off", "paired_hold", "irq_selftest"):
                with self.assertRaises(ValueError):
                    image.collect_symbols(lines + [f"1000 s _umi26_{bad}"], virtual, m14=True)
            for marker in lines:
                with self.assertRaises(ValueError):
                    image.collect_symbols([s for s in lines if s != marker], virtual, m14=True)
            for older in (False, True):
                with self.assertRaises(ValueError):
                    image.collect_symbols(lines, virtual, m13=older)
                # Also reject an M14 marker in an otherwise complete older profile.
                old = [s.replace("_m14_", "_m13_") for s in lines] if older else [
                    f"1000 s {key}" for key in image.FIELDS | (
                        {"_umi26_paired_off", "_umi26_paired_state", "_umi26_paired_hold"} if virtual else
                        {"_umi26_m12_off", "_umi26_m12_state"})]
                image.collect_symbols(old, virtual, m13=older)
                with self.assertRaises(ValueError):
                    image.collect_symbols(old + ["1000 s _umi26_m14_off"], virtual, m13=older)

    def test_reject_mixed_builds_before_disk_access(self):
        for old in ("core7", "features", "report", "memory", "exchange", "heartbeat",
                    "mmu", "handoff", "m12", "m13"):
            modes = {old: True, "m14": True}
            with self.assertRaises(ValueError):
                build_loader.build(None, None, **modes)
            with self.assertRaisesRegex(ValueError, "separate"):
                build_loader.verify_efi(b"", **modes)
            with self.assertRaises(ValueError):
                pack_menu.pack(None, None, None, **modes)
        with self.assertRaises(ValueError):
            build_loader.build(None, None, xnu_probe=True, m14=True)
        with self.assertRaisesRegex(ValueError, "one USB"):
            build_loader.report_source("", m13=True, m14=True)

    def test_position_and_clean_sample(self):
        mmu = image.mmu
        base = mmu.BASE + mmu.LOAD - mmu.PHYS
        symbols = {name: base + pos for name, pos in (
            ("__start", 0), ("_umi26_live", 0x800), ("_cpu_ttep", 0x1000),
            ("_umi26_irq_stage", 0x1010), ("_umi26_irq_count", 0x1018),
            ("_umi26_m14_state", 0x1100), ("_bootstrap_pagetables", 0x4000))}
        ram = bytearray(image.RAM_BYTES)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(image.subprocess, "check_output", return_value=b""), \
                patch.object(image, "collect_symbols", return_value=symbols), \
                patch.object(image.mmu, "prepare", return_value=(ram, None, None)), \
                patch.object(image, "clear_seed", return_value=mmu.TREE - mmu.LOAD):
            root = Path(tmp)
            kernel = root / "test.macho"
            kernel.write_bytes(b"dummy")
            for pos in (-128, 0x1208, 0x1100, 0x880, 0x8000, mmu.TREE - mmu.LOAD):
                symbols["_umi26_m14_sample"] = base + pos
                with self.subTest(pos=pos), self.assertRaisesRegex(ValueError, "M14 status"):
                    image.stage(root, kernel, m14=True)
            symbols["_umi26_m14_sample"] = base + 0x1200
            ram[0x123f] = 1
            with self.assertRaisesRegex(ValueError, "M14 status"):
                image.stage(root, kernel, m14=True)
            self.assertFalse((root / "m12.bin").exists())
            ram[0x123f] = 0
            image.stage(root, kernel, virtual=True, m14=True)
            config = (root / "m12-config.h").read_text().splitlines()
            self.assertIn(f"#define M12_SAMPLE {mmu.LOAD + 0x1200:#x}ULL", config)
            self.assertIn("#define M12_PROFILE 14", config)
            self.assertIn("#define M12_VIRTUAL 1", config)
            with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                build_loader.build(root, None, m14=True)
            image.stage(root, kernel, m14=True)
            with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                build_loader.build(root, None, m13=True)

    def test_efi_identity_and_command_exclusion(self):
        header = bytearray(160)
        header[:2] = b"MZ"
        struct.pack_into("<I4sH", header, 60, 64, b"PE\0\0", 0xaa64)
        struct.pack_into("<H", header, 88, 0x20b)
        struct.pack_into("<H", header, 156, 10)
        header += b"darwin-board\0hakios-board\0umi26-abi\0UMI26: RAM menu\0"
        tags = (b"UMI26 1024 RAM MENU ZH-M14", b"OKAYM14-", "UMI26M14".encode("utf-16le"))
        short = header + b"".join(tags)
        valid = short + bytes(image.RAM_BYTES)
        build_loader.verify_efi(valid, m14=True)
        with self.assertRaises(ValueError):
            build_loader.verify_efi(short, m14=True)
        for tag in tags:
            with self.assertRaises(ValueError):
                build_loader.verify_efi(valid.replace(tag, b""), m14=True)
            with self.assertRaisesRegex(ValueError, "unexpected M14"):
                build_loader.verify_efi(header + b"UMI26 1024 RAM MENU ZH-04" + tag)
        for bad in (b"OKAYM13-", b"UMI26 1024 RAM MENU ZH-M12",
                    "UMI26M07".encode("utf-16le"), b"download:"):
            with self.assertRaises(ValueError):
                build_loader.verify_efi(valid + bad, m14=True)
