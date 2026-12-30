"""M16 scheduler records, USB status and package isolation. No device required."""
import contextlib
import io
import itertools
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import build_loader, build_umi_platform, build_xnu_probe, m12_image as image
from tools import pack_menu, read_umi_report as report


SUCCESS = "umi26-report: M16-00-6-1"
NOT_RUN = "umi26-report: M16-08-0-0"
OLDER = ("memory", "exchange", "heartbeat", "mmu", "handoff", "m12", "m13", "m14", "m15")


def cases():
    # The first six stages cannot report a completed worker. Shutdown or
    # restoration failures can still report one, but must never signal success.
    allowed = {(0, 6, 1), (22, 4, 0), (26, 6, 0)}
    allowed.update((code, 0, 0) for code in (1, 2, 3, 4, 5, 8, 10, 11, 12, 13, 19, 20))
    for code in (6, 7, 14, 15, 16, 17, 18, 24):
        allowed.update((code, stage, 0) for stage in range(4 if code == 24 else 0, 7))
        allowed.add((code, 6, 1))
    for code, stage, count in itertools.product(range(28), range(8), range(3)):
        line = f"umi26-report: M16-{code:02d}-{stage}-{count}"
        yield line, (code, stage, count) in allowed


def run_fixture(name, *defines):
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "check.exe"
        subprocess.run(["clang", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                        *defines, Path(__file__).with_name(name), "-o", exe], check=True)
        return subprocess.check_output([exe], text=True, timeout=5).splitlines()


class M16Report(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_loader_checks_worker_timing_and_exit(self):
        run_fixture("umi26_m16_check.c")

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_firmware_all_tuples(self):
        replies = run_fixture("umi26_report.c", "-DUMI26_MEMORY_TEST", "-DUMI26_USB_REPORT",
                              "-DUMI26_M12", "-DUMI26_M16")
        self.assertEqual(replies, [line if valid else NOT_RUN for line, valid in cases()])

    def test_receiver_all_tuples(self):
        for line, valid in cases():
            with self.subTest(line=line):
                if not valid:
                    with self.assertRaises(ValueError):
                        report.parse_m16(line)
                    continue
                result = report.parse_m16(line)
                self.assertEqual((result["status"], result["stage"], result["worker_count"]),
                                 tuple(map(int, line.split("-")[-3:])))
                self.assertEqual(result["wakeup_ok"], line == SUCCESS)
                self.assertEqual(result["xnu_ok"], line == SUCCESS)
        self.assertIn("wakeup failed", report.parse_m16("umi26-report: M16-26-6-0")["result"])

    def test_stale_truncated_or_ambiguous_response(self):
        for frame in ("M15-00-5-5", "M14-00-5-1", "M16-00-6", "M16-00-6-01", "M16-00-6-1 more",
                      "M16-00-6-1\n" + SUCCESS, "M16-00-6-1\numi26-report: M15-00-5-5"):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                report.parse_m16("umi26-report: " + frame)
        for decoder in (report.parse_m12, report.parse_m13, report.parse_m14, report.parse_m15):
            with self.assertRaises(ValueError):
                decoder(SUCCESS)

    def test_only_read_m16(self):
        response = subprocess.CompletedProcess([], 0, "", "(bootloader) " + SUCCESS + "\n")
        with patch.object(report.subprocess, "run", return_value=response) as run:
            for mode in OLDER:
                with self.assertRaises(ValueError):
                    report.collect("fb", 5, m16=True, **{mode: True})
            run.assert_not_called()
            result = report.collect("fb", 5, m16=True)
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M16", "getvar", "umi26-report"])
            self.assertEqual(result["diagnostic"], "M16")
            self.assertTrue(result["wakeup_ok"])

    def test_success_requires_wakeup_and_android_return(self):
        for line, recovered in ((SUCCESS, False), ("umi26-report: M16-26-6-0", True),
                                ("umi26-report: M16-24-6-1", True), (SUCCESS, True)):
            response = subprocess.CompletedProcess([], 0, line, "")
            with self.subTest(line=line, recovered=recovered), \
                    patch("sys.argv", ["read_umi_report.py", "--m16", "--watch-android", "adb"]), \
                    patch.object(report, "android_session", return_value=("umi", "before")), \
                    patch.object(report, "observe_return", return_value=recovered), \
                    patch.object(report.subprocess, "run", return_value=response), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                if recovered and line == SUCCESS:
                    report.main()
                else:
                    with self.assertRaises(SystemExit) as raised:
                        report.main()
                    self.assertEqual(raised.exception.code, 3)
                text = output.getvalue()
                result = json.loads(text[text.index("{"):])
                self.assertEqual(result["android_return_confirmed"], recovered)
                self.assertEqual(result["wakeup_ok"], line == SUCCESS)


class M16Image(unittest.TestCase):
    def test_kernel_markers_and_exit_conduit(self):
        base = image.FIELDS | {"_umi26_m16_" + suffix for suffix in
                               ("ready", "off", "sample", "state", "after_spllo", "worker")}
        for virtual, op, wrong in ((True, "hvc", "smc"), (False, "smc", "hvc")):
            need = base | {f"_umi26_m16_{op}"}
            lines = [f"1000 s {key}" for key in need]
            self.assertEqual(set(image.collect_symbols(lines, virtual, m16=True)), need)
            with self.assertRaises(ValueError):
                image.collect_symbols(lines, not virtual, m16=True)
            for missing in lines:
                with self.subTest(missing=missing), self.assertRaises(ValueError):
                    image.collect_symbols([s for s in lines if s != missing], virtual, m16=True)
            for bad in (f"m16_{wrong}", "m16_worker", "m15_pulses", "m14_state", "m13_off",
                        "m12_off", "paired_hold", "irq_selftest"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    image.collect_symbols(lines + ["1000 s _umi26_" + bad], virtual, m16=True)
            for mode in ("m13", "m14", "m15"):
                with self.assertRaises(ValueError):
                    image.collect_symbols(lines, virtual, m16=True, **{mode: True})

    def test_reject_mixed_builds(self):
        for mode in ("virt", "m12", "m13", "m14", "m15"):
            with self.assertRaises(ValueError):
                build_umi_platform.build(None, None, None, m16=True, **{mode: True})
            with self.assertRaises(ValueError):
                build_xnu_probe.compile_component(None, Path("umi26_irq.c"), None, None,
                                                  "machine_routines", m16=True, **{mode: True})
        for mode in ("core7", "features", "report", *OLDER):
            modes = {mode: True, "m16": True}
            with self.assertRaises(ValueError):
                build_loader.build(None, None, **modes)
            with self.assertRaisesRegex(ValueError, "separate"):
                build_loader.verify_efi(b"", **modes)
            with self.assertRaises(ValueError):
                pack_menu.pack(None, None, None, **modes)
        with self.assertRaises(ValueError):
            build_loader.build(None, None, xnu_probe=True, m16=True)
        with self.assertRaisesRegex(ValueError, "one USB"):
            build_loader.report_source("", m15=True, m16=True)

    def test_sample_bounds_and_staged_profile(self):
        mmu = image.mmu
        base = mmu.BASE + mmu.LOAD - mmu.PHYS
        end = mmu.TREE - mmu.LOAD
        sample = "_umi26_m16_sample"
        symbols = {name: base + pos for name, pos in (
            ("__start", 0), ("_umi26_live", 0x800), ("_cpu_ttep", 0x1000),
            ("_umi26_irq_stage", 0x1010), ("_umi26_irq_count", 0x1018),
            ("_umi26_m16_state", 0x1100), ("_bootstrap_pagetables", 0x4000), (sample, 0x2000))}
        ram = bytearray(image.RAM_BYTES)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(image.subprocess, "check_output", return_value=b""), \
                patch.object(image, "collect_symbols", return_value=symbols), \
                patch.object(mmu, "prepare", return_value=(ram, None, None)), \
                patch.object(image, "clear_seed", return_value=end):
            root = Path(tmp)
            kernel = root / "test.macho"
            kernel.write_bytes(b"test")
            for name, pos in ((sample, -128), (sample, 0x2010), (sample, 0x880), (sample, 0x8000),
                              (sample, end), ("_cpu_ttep", 0x880)):
                with self.subTest(name=name, pos=pos), patch.dict(symbols, {name: base + pos}):
                    with self.assertRaisesRegex(ValueError, "M16"):
                        image.stage(root, kernel, m16=True)
            for pos in (0x2000, 0x203f):
                ram[pos] = 1
                with self.assertRaisesRegex(ValueError, "M16"):
                    image.stage(root, kernel, m16=True)
                ram[pos] = 0
            for field in range(40, 88, 8):
                offset = mmu.ARGS - mmu.LOAD + field
                ram[offset] = 1
                with self.assertRaisesRegex(ValueError, "framebuffer"):
                    image.stage(root, kernel, m16=True)
                ram[offset] = 0
            self.assertFalse((root / "m12.bin").exists())
            image.stage(root, kernel, m16=True, virtual=True)
            config = (root / "m12-config.h").read_text().splitlines()
            self.assertIn("#define M12_PROFILE 16", config)
            self.assertIn("#define M12_VIRTUAL 1", config)
            self.assertIn(f"#define M12_SAMPLE {mmu.LOAD + 0x2000:#x}ULL", config)
            with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                build_loader.build(root, None, m16=True)
            image.stage(root, kernel, m16=True)
            with self.assertRaisesRegex(ValueError, "staged XNU profile"):
                build_loader.build(root, None, m15=True)

    def test_efi_identity_and_command_exclusion(self):
        header = bytearray(160)
        header[:2] = b"MZ"
        struct.pack_into("<I4sH", header, 60, 64, b"PE\0\0", 0xaa64)
        struct.pack_into("<H", header, 88, 0x20b)
        struct.pack_into("<H", header, 156, 10)
        header += b"darwin-board\0hakios-board\0umi26-abi\0UMI26: RAM menu\0"
        tags = (b"UMI26 1024 RAM MENU ZH-M16", b"OKAYM16-", "UMI26M16".encode("utf-16le"))
        short = header + b"".join(tags)
        valid = short + bytes(image.RAM_BYTES)
        build_loader.verify_efi(valid, m16=True)
        with self.assertRaises(ValueError):
            build_loader.verify_efi(short, m16=True)
        for tag in tags:
            with self.assertRaises(ValueError):
                build_loader.verify_efi(valid.replace(tag, b""), m16=True)
            with self.assertRaisesRegex(ValueError, "unexpected M16"):
                build_loader.verify_efi(header + b"UMI26 1024 RAM MENU ZH-04" + tag)
        for bad in (b"OKAYM15-", b"UMI26 1024 RAM MENU ZH-M15", "UMI26M15".encode("utf-16le"),
                    b"OKAYM14-", "UMI26M07".encode("utf-16le"), b"download:", b"oem run"):
            with self.assertRaises(ValueError):
                build_loader.verify_efi(valid + bad, m16=True)
