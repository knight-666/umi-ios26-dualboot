"""M17 image isolation and the full 600-record window with synthetic inputs."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tools import build_loader, m12_image as image, pack_menu


class M17Image(unittest.TestCase):
    def test_required_symbols_and_psci_conduit(self):
        common = image.FIELDS | {"_umi26_m17_" + suffix for suffix in
                                 ("off", "state", "ready", "sample", "rounds", "after_spllo", "worker")}
        for virtual, op, wrong in ((True, "hvc", "smc"), (False, "smc", "hvc")):
            required = common | {f"_umi26_m17_{op}"}
            lines = [f"1000 s {name}" for name in required]
            self.assertEqual(set(image.collect_symbols(lines, virtual, m17=True)), required)
            with self.assertRaises(ValueError):
                image.collect_symbols(lines, not virtual, m17=True)
            for name in lines:
                with self.subTest(missing=name), self.assertRaises(ValueError):
                    image.collect_symbols([line for line in lines if line != name], virtual, m17=True)
            for bad in (f"m17_{wrong}", "m17_rounds", "m16_worker", "m15_pulses", "m14_off",
                        "m13_state", "m12_off", "paired_hold", "irq_selftest"):
                with self.subTest(extra=bad), self.assertRaises(ValueError):
                    image.collect_symbols(lines + ["1000 s _umi26_" + bad], virtual, m17=True)
            old = [line.replace("m17_", "m16_") for line in lines if "rounds" not in line]
            image.collect_symbols(old, virtual, m16=True)
            with self.assertRaises(ValueError):
                image.collect_symbols(old + ["1000 s _umi26_m17_rounds"], virtual, m16=True)
            for mode in ("m13", "m14", "m15", "m16"):
                with self.assertRaises(ValueError):
                    image.collect_symbols(lines, virtual, m17=True, **{mode: True})

    def test_separate_packages(self):
        for mode in ("core7", "features", "report", "memory", "exchange", "heartbeat", "mmu",
                     "handoff", "m12", "m13", "m14", "m15", "m16"):
            flags = {mode: True, "m17": True}
            with self.assertRaises(ValueError):
                build_loader.build(None, None, **flags)
            with self.assertRaisesRegex(ValueError, "separate"):
                build_loader.verify_efi(b"", **flags)
            with self.assertRaises(ValueError):
                pack_menu.pack(None, None, None, **flags)
        with self.assertRaises(ValueError):
            build_loader.build(None, None, xnu_probe=True, m17=True)
        with self.assertRaisesRegex(ValueError, "one USB"):
            build_loader.report_source("", m16=True, m17=True)

    def test_full_round_window(self):
        mmu = image.mmu
        base, end = mmu.BASE + mmu.LOAD - mmu.PHYS, mmu.TREE - mmu.LOAD
        width = 600 * 64
        sample, rounds = "_umi26_m17_sample", "_umi26_m17_rounds"
        symbols = {key: base + pos for key, pos in (
            ("__start", 0), ("_umi26_live", 0x800), ("_cpu_ttep", 0x1000),
            ("_umi26_irq_stage", 0x1010), ("_umi26_irq_count", 0x1018),
            ("_umi26_m17_state", 0x1100), ("_bootstrap_pagetables", 0x4000),
            (sample, 0x2000), (rounds, 0xc000))}
        ram = bytearray(image.RAM_BYTES)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(image.subprocess, "check_output", return_value=b""), \
                patch.object(image, "collect_symbols", return_value=symbols), \
                patch.object(image, "clear_seed", return_value=end), \
                patch.object(mmu, "prepare", return_value=(ram, None, None)) as prepare:
            root = Path(tmp)
            kernel = root / "test.macho"
            kernel.write_bytes(b"test")
            for name, pos in ((rounds, -128), (rounds, 0xc040), (rounds, end - width + 128),
                              (rounds, 0xbf80), (sample, 0xc000), (sample, 0xc000 + width - 128),
                              ("_cpu_ttep", 0xc000 + width - 8), ("_cpu_ttep", 0x880)):
                with self.subTest(name=name, pos=pos), patch.dict(symbols, {name: base + pos}):
                    with self.assertRaisesRegex(ValueError, "M17"):
                        image.stage(root, kernel, m17=True)
            for pos in (0x2000, 0x203f, 0xc000, 0xc000 + width // 2, 0xc000 + width - 1):
                ram[pos] = 1
                with self.assertRaisesRegex(ValueError, "M17"):
                    image.stage(root, kernel, m17=True)
                ram[pos] = 0
            ram[mmu.ARGS - mmu.LOAD + 87] = 1
            with self.assertRaisesRegex(ValueError, "framebuffer"):
                image.stage(root, kernel, m17=True)
            ram[mmu.ARGS - mmu.LOAD + 87] = 0
            self.assertFalse((root / "m12.bin").exists())
            for virtual, offset in ((True, 0xc000), (False, end - width)):
                symbols[rounds] = base + offset
                image.stage(root, kernel, m17=True, virtual=virtual)
                self.assertEqual(prepare.call_args.kwargs, {"paired": virtual, "headless": True})
                config = (root / "m12-config.h").read_text().splitlines()
                self.assertIn("#define M12_PROFILE 17", config)
                self.assertIn(f"#define M12_VIRTUAL {int(virtual)}", config)
                self.assertIn(f"#define M12_ROUNDS {mmu.LOAD + offset:#x}ULL", config)
                self.assertIn(f"#define M12_SAMPLE {mmu.LOAD + 0x2000:#x}ULL", config)
                with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                    build_loader.build(root, None, m16=not virtual, m17=virtual)

    def test_reject_missing_or_ambiguous_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = "#define M12_PROFILE 17\n#define M12_VIRTUAL 0\n"
            rounds = "#define M12_ROUNDS 0x10300c000ULL\n"
            for extra in ("", rounds * 2, rounds + "#define M12_PROFILE 16\n",
                          rounds + "#define M12_VIRTUAL 1\n"):
                (root / "m12-config.h").write_text(base + extra)
                with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                    build_loader.build(root, None, m17=True)

    def test_efi_identity_and_no_command_dispatch(self):
        header = bytearray(160)
        header[:2] = b"MZ"
        struct.pack_into("<I4sH", header, 60, 64, b"PE\0\0", 0xaa64)
        struct.pack_into("<H", header, 88, 0x20b)
        struct.pack_into("<H", header, 156, 10)
        header += b"darwin-board\0hakios-board\0umi26-abi\0UMI26: RAM menu\0"
        tags = (b"UMI26 1024 RAM MENU ZH-M17", b"OKAYM17-", "UMI26M17".encode("utf-16le"))
        short = header + b"".join(tags)
        valid = short + bytes(image.RAM_BYTES)
        build_loader.verify_efi(valid, m17=True)
        with self.assertRaises(ValueError):
            build_loader.verify_efi(short, m17=True)
        for tag in tags:
            with self.assertRaises(ValueError):
                build_loader.verify_efi(valid.replace(tag, b""), m17=True)
            with self.assertRaisesRegex(ValueError, "unexpected M17"):
                build_loader.verify_efi(header + b"UMI26 1024 RAM MENU ZH-04" + tag)
        for bad in (b"OKAYM16-", b"UMI26 1024 RAM MENU ZH-M16", "UMI26M16".encode("utf-16le"),
                    b"OKAYM15-", b"download:", b"oem run", b"oem survey"):
            with self.assertRaises(ValueError):
                build_loader.verify_efi(valid + bad, m17=True)
