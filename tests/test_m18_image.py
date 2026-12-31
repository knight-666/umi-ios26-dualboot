"""Check the M18 EFI inputs, two-worker record array and no-GIC handoff."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import build_loader, m12_image as image, pack_menu, probe_m13_umi


class M18Image(unittest.TestCase):
    def test_only_matching_kernel_and_exit(self):
        common = image.FIELDS | {"_umi26_m18_" + suffix for suffix in
                                 ("off", "state", "ready", "sample", "rounds", "after_spllo", "worker")}
        for virtual, op in ((True, "hvc"), (False, "smc")):
            expected = common | {"_umi26_m18_" + op}
            lines = [f"1000 s {name}" for name in expected]
            self.assertEqual(set(image.collect_symbols(lines, virtual, m18=True)), expected)
            with self.assertRaises(ValueError):
                image.collect_symbols(lines, not virtual, m18=True)
            for index, line in enumerate(lines):
                with self.subTest(missing=line), self.assertRaises(ValueError):
                    image.collect_symbols(lines[:index] + lines[index+1:], virtual, m18=True)
            for extra in ("m18_rounds", "m17_worker", "m16_off", "m15_pulses", "paired_hold", "irq_selftest"):
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    image.collect_symbols(lines + ["1000 s _umi26_" + extra], virtual, m18=True)
            old = [s.replace("m18_", "m17_") for s in lines]
            with self.assertRaises(ValueError):
                image.collect_symbols(old + ["1000 s _umi26_m18_state"], virtual, m17=True)

    def test_profiles_are_exclusive(self):
        for mode in ("core7", "features", "report", "memory", "exchange", "heartbeat", "mmu",
                     "handoff", "m12", "m13", "m14", "m15", "m16", "m17"):
            flags = {mode: True, "m18": True}
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "separate"):
                    build_loader.build(None, None, **flags)
                with self.assertRaisesRegex(ValueError, "separate"):
                    build_loader.verify_efi(b"", **flags)
                with self.assertRaisesRegex(ValueError, "separate"):
                    pack_menu.pack(None, None, None, **flags)
        with self.assertRaisesRegex(ValueError, "one USB"):
            build_loader.report_source("", m17=True, m18=True)
        with self.assertRaisesRegex(ValueError, "one XNU"):
            image.collect_symbols([], False, m17=True, m18=True)

    def test_round_window_and_headless_config(self):
        mmu = image.mmu
        base = mmu.BASE + mmu.LOAD - mmu.PHYS
        end = mmu.TREE - mmu.LOAD
        last = end - 600 * 64
        symbols = {name: base + offset for name, offset in (
            ("__start", 0), ("_umi26_live", 0x800), ("_cpu_ttep", 0x1000),
            ("_umi26_irq_stage", 0x1010), ("_umi26_irq_count", 0x1018),
            ("_umi26_m18_state", 0x1100), ("_bootstrap_pagetables", 0x4000),
            ("_umi26_m18_sample", 0x2000), ("_umi26_m18_rounds", last))}
        ram = bytearray(image.RAM_BYTES)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(image.subprocess, "check_output", return_value=b""), \
                patch.object(image, "collect_symbols", return_value=symbols), \
                patch.object(image, "clear_seed", return_value=end), \
                patch.object(mmu, "prepare", return_value=(ram, None, None)) as prepare:
            root = Path(tmp)
            kernel = root / "fixture"
            kernel.write_bytes(b"test")
            for offset in (0x2000, 0xbf80, last - 64, last + 128):
                with patch.dict(symbols, {"_umi26_m18_rounds": base + offset}), self.assertRaisesRegex(
                        ValueError, "M18 round array"):
                    image.stage(root, kernel, m18=True)
            for pos in (0x203f, last, end - 1, mmu.ARGS - mmu.LOAD + 87):
                ram[pos] = 1
                with self.assertRaisesRegex(ValueError, "M18"):
                    image.stage(root, kernel, m18=True)
                ram[pos] = 0
            self.assertFalse((root / "m12.bin").exists())
            for virtual in (True, False):
                image.stage(root, kernel, m18=True, virtual=virtual)
                self.assertEqual(prepare.call_args.kwargs, {"paired": virtual, "headless": True})
                config = (root / "m12-config.h").read_text().splitlines()
                self.assertIn("#define M12_PROFILE 18", config)
                self.assertIn(f"#define M12_VIRTUAL {int(virtual)}", config)
                self.assertIn(f"#define M12_ROUNDS {mmu.LOAD + last:#x}ULL", config)
                with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                    build_loader.build(root, None, m17=not virtual, m18=virtual)

    def test_efi_identity(self):
        header = bytearray(160)
        header[:2] = b"MZ"
        struct.pack_into("<I4sH", header, 60, 64, b"PE\0\0", 0xaa64)
        struct.pack_into("<H", header, 88, 0x20b)
        struct.pack_into("<H", header, 156, 10)
        header += b"darwin-board\0hakios-board\0umi26-abi\0UMI26: RAM menu\0"
        tags = (b"UMI26 1024 RAM MENU ZH-M18", b"OKAYM18-08-0-000", "UMI26M18".encode("utf-16le"))
        efi = header + b"".join(tags) + bytes(image.RAM_BYTES)
        build_loader.verify_efi(efi, m18=True)
        for tag in tags:
            with self.assertRaises(ValueError):
                build_loader.verify_efi(efi.replace(tag, b""), m18=True)
        for extra in (b"OKAYM17-", "UMI26M17".encode("utf-16le"), b"UMI26 1024 RAM MENU ZH-M17", b"download:"):
            with self.assertRaises(ValueError):
                build_loader.verify_efi(efi + extra, m18=True)

    def test_no_gic_requires_status_22_and_all_records_empty(self):
        base = 0x50000
        symbols = {"_umi26_m18_rounds": base}
        sample = (0x2143533831494d55, 22, 0, 0, 0, 0, 1, 0)
        records = bytearray(600 * 64)
        cpu = Mock()
        cpu.read.side_effect = lambda start, size: records[start-base:start-base+size]
        probe_m13_umi.check_no_gic(cpu, symbols, 18, sample)
        self.assertEqual([c.args for c in cpu.read.call_args_list],
                         [(base + off, min(1024, len(records) - off)) for off in range(0, len(records), 1024)])
        for bad in ((0x2143533731494d55, *sample[1:]), (sample[0], 0, *sample[2:]), (*sample[:-1], 1)):
            with self.assertRaisesRegex(ValueError, "unavailable GIC"):
                probe_m13_umi.check_no_gic(cpu, symbols, 18, bad)
        records[-1] = 1
        with self.assertRaisesRegex(ValueError, "M18 worker"):
            probe_m13_umi.check_no_gic(cpu, symbols, 18, sample)
