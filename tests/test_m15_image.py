"""CPU 7 heartbeat storage and M15 menu isolation, using synthetic inputs."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tools import build_loader, m12_image as image, pack_menu


class M15Image(unittest.TestCase):
    def test_profile_and_exit_symbols(self):
        base = image.FIELDS | {"_umi26_m15_" + suffix for suffix in
                               ("ready", "off", "sample", "state", "pulses")}
        for virtual, op, wrong in ((True, "hvc", "smc"), (False, "smc", "hvc")):
            required = base | {f"_umi26_m15_{op}"}
            lines = [f"1000 s {key}" for key in required]
            self.assertEqual(set(image.collect_symbols(lines, virtual, m15=True)), required)
            with self.assertRaises(ValueError):
                image.collect_symbols(lines, not virtual, m15=True)
            for marker in lines:
                with self.assertRaises(ValueError):
                    image.collect_symbols([s for s in lines if s != marker], virtual, m15=True)
            for bad in (f"m15_{wrong}", "m15_pulses", "m14_state", "m13_off", "m12_off",
                        "paired_hold", "irq_selftest"):
                with self.assertRaises(ValueError):
                    image.collect_symbols(lines + [f"1000 s _umi26_{bad}"], virtual, m15=True)
            for profile in ("m13", "m14"):
                flags = {profile: True}
                with self.assertRaises(ValueError):
                    image.collect_symbols(lines, virtual, m15=True, **flags)
                old = [s.replace("m15_", profile + "_") for s in lines if "pulses" not in s]
                image.collect_symbols(old, virtual, **flags)
                with self.assertRaises(ValueError):
                    image.collect_symbols(old + ["1000 s _umi26_m15_pulses"], virtual, **flags)

    def test_exclusive_profile(self):
        for old in ("core7", "features", "report", "memory", "exchange", "heartbeat", "mmu",
                    "handoff", "m12", "m13", "m14"):
            modes = {old: True, "m15": True}
            with self.assertRaises(ValueError):
                build_loader.build(None, None, **modes)
            with self.assertRaisesRegex(ValueError, "separate"):
                build_loader.verify_efi(b"", **modes)
            with self.assertRaises(ValueError):
                pack_menu.pack(None, None, None, **modes)
        with self.assertRaises(ValueError):
            build_loader.build(None, None, xnu_probe=True, m15=True)
        with self.assertRaisesRegex(ValueError, "one USB"):
            build_loader.report_source("", m14=True, m15=True)

    def test_heartbeat_boundaries_and_initial_contents(self):
        mmu = image.mmu
        base = mmu.BASE + mmu.LOAD - mmu.PHYS
        end = mmu.TREE - mmu.LOAD
        sample, pulses = "_umi26_m15_sample", "_umi26_m15_pulses"
        symbols = {name: base + pos for name, pos in (
            ("__start", 0), ("_umi26_live", 0x800), ("_cpu_ttep", 0x1000),
            ("_umi26_irq_stage", 0x1010), ("_umi26_irq_count", 0x1018),
            ("_umi26_m15_state", 0x1100), ("_bootstrap_pagetables", 0x4000),
            (sample, 0x2000), (pulses, 0x2080))}
        ram = bytearray(image.RAM_BYTES)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(image.subprocess, "check_output", return_value=b""), \
                patch.object(image, "collect_symbols", return_value=symbols), \
                patch.object(image.mmu, "prepare", return_value=(ram, None, None)), \
                patch.object(image, "clear_seed", return_value=end):
            root = Path(tmp)
            kernel = root / "test.macho"
            kernel.write_bytes(b"test")
            for name, pos in ((sample, 0x2010), (sample, 0x880), (sample, end),
                              (pulses, -128), (pulses, 0x2108), (pulses, 0x880),
                              (pulses, 0x1d80), (pulses, 0x2000), (pulses, 0x3d80),
                              (pulses, 0x8000), (pulses, end - 768 + 128),
                              ("_cpu_ttep", 0x880)):
                with self.subTest(name=name, pos=pos), patch.dict(symbols, {name: base + pos}):
                    with self.assertRaisesRegex(ValueError, "M15"):
                        image.stage(root, kernel, m15=True)
            for pos in (0x203f, 0x2080, 0x2080 + 767):
                ram[pos] = 1
                with self.subTest(pos=pos), self.assertRaisesRegex(ValueError, "M15"):
                    image.stage(root, kernel, m15=True)
                ram[pos] = 0
            self.assertFalse((root / "m12.bin").exists())
            # Half-open intervals may touch the next interval at one boundary.
            for pos in (0x1d00, 0x2080, 0x3d00, 0xc000, end - 768):
                symbols[pulses] = base + pos
                image.stage(root, kernel, m15=True, virtual=True)
                config = (root / "m12-config.h").read_text().splitlines()
                self.assertIn(f"#define M12_PULSES {mmu.LOAD + pos:#x}ULL", config)
                self.assertIn(f"#define M12_SAMPLE {mmu.LOAD + 0x2000:#x}ULL", config)
                self.assertIn("#define M12_PROFILE 15", config)
                self.assertIn("#define M12_VIRTUAL 1", config)
            with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                build_loader.build(root, None, m15=True)
            image.stage(root, kernel, m15=True)
            with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                build_loader.build(root, None, m14=True)

    def test_efi_identity_and_command_exclusion(self):
        header = bytearray(160)
        header[:2] = b"MZ"
        struct.pack_into("<I4sH", header, 60, 64, b"PE\0\0", 0xaa64)
        struct.pack_into("<H", header, 88, 0x20b)
        struct.pack_into("<H", header, 156, 10)
        header += b"darwin-board\0hakios-board\0umi26-abi\0UMI26: RAM menu\0"
        tags = (b"UMI26 1024 RAM MENU ZH-M15", b"OKAYM15-", "UMI26M15".encode("utf-16le"))
        short = header + b"".join(tags)
        valid = short + bytes(image.RAM_BYTES)
        build_loader.verify_efi(valid, m15=True)
        with self.assertRaises(ValueError):
            build_loader.verify_efi(short, m15=True)
        for tag in tags:
            with self.assertRaises(ValueError):
                build_loader.verify_efi(valid.replace(tag, b""), m15=True)
            with self.assertRaisesRegex(ValueError, "unexpected M15"):
                build_loader.verify_efi(header + b"UMI26 1024 RAM MENU ZH-04" + tag)
        for bad in (b"OKAYM14-", b"UMI26 1024 RAM MENU ZH-M14", "UMI26M14".encode("utf-16le"),
                    b"OKAYM13-", "UMI26M07".encode("utf-16le"), b"download:"):
            with self.assertRaises(ValueError):
                build_loader.verify_efi(valid + bad, m15=True)
