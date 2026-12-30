"""Heartbeat supervisor, USB controller and host parser without a real phone."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.build_loader import build, verify_efi
from tools.pack_menu import pack
from tools.read_umi_report import collect, parse_exchange, parse_handoff, parse_heartbeat, parse_mmu


class HeartbeatTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_m9_supervisor_and_usb(self):
        self.run_supervisor(parse_heartbeat)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_m10_supervisor_and_usb(self):
        self.run_supervisor(parse_mmu, "-DUMI26_MMU_TEST")

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_m11_supervisor_and_usb(self):
        self.run_supervisor(parse_handoff, "-DUMI26_MMU_TEST", "-DUMI26_HANDOFF")

    def run_supervisor(self, decoder, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            sources = ("umi26_heartbeat", "umi26_report")
            for name in sources:
                src = Path(__file__).with_name(name + ".c")
                exe = Path(tmp) / (name + ".exe")
                subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                                "-Wno-unused-function", "-O2", "-DUMI26_MEMORY_TEST",
                                "-DUMI26_HEARTBEAT", *flags, "-I", src.parents[1] / "kernel", src,
                                "-o", exe], check=True)
                output = subprocess.check_output([exe], text=True, timeout=5)
            ok, late = map(decoder, output.splitlines())
            self.assertTrue(ok["heartbeat_ok"])
            self.assertEqual(ok["beats"], 5)
            self.assertFalse(late["heartbeat_ok"])
            self.assertEqual((late["beats"], late["status"]), (5, 16))

    def test_m9_requires_exit_and_five_beats(self):
        for reply in ("M8-00-3", "M9-00-4", "M9-00-6", "M9-16-3", "M9-18-1",
                      "M9-02-3", "M9-14-5", "M9-00-5\numi26-report: M9-00-5"):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                parse_heartbeat("umi26-report: " + reply)
        with self.assertRaises(ValueError):
            parse_exchange("umi26-report: M9-00-5")
        with self.assertRaises(ValueError):
            build(None, None, exchange=True, heartbeat=True)
        for status in (6, 7, 15, 16, 17):
            r = parse_heartbeat(f"umi26-report: M9-{status:02d}-5")
            self.assertFalse(r["heartbeat_ok"])

    def test_m10_excludes_other_profiles_and_incomplete_reports(self):
        for reply in ("M9-00-5", "M10-00-4", "M10-00-6", "M10-16-3", "M10-18-1",
                      "M10-02-3", "M10-14-5", "M10-00-5\numi26-report: M10-00-5"):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                parse_mmu("umi26-report: " + reply)
        with self.assertRaises(ValueError):
            parse_heartbeat("umi26-report: M10-00-5")
        with self.assertRaises(ValueError):
            build(None, None, heartbeat=True, mmu=True)
        for status in (6, 7, 15, 16, 17, 18):
            self.assertFalse(parse_mmu(f"umi26-report: M10-{status:02d}-5")["heartbeat_ok"])
        self.assertFalse(parse_mmu("umi26-report: M10-15-0")["heartbeat_ok"])

    def test_m10_query_only(self):
        reply = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M10-00-5\n")
        with patch("tools.read_umi_report.subprocess.run", return_value=reply) as run:
            result = collect("fb", 2, mmu=True)
            self.assertTrue(result["heartbeat_ok"])
            self.assertEqual(result["diagnostic"], "M10")
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M10", "getvar", "umi26-report"])

    def test_m11_rejects_ambiguous_or_incomplete_reports(self):
        for reply in ("M10-00-5", "M9-00-5", "M11-00-4", "M11-00-6", "M11-16-3",
                      "M11-18-1", "M11-02-3", "M11-14-5", "M11-00-5\numi26-report: M10-00-5"):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                parse_handoff("umi26-report: " + reply)
        with self.assertRaises(ValueError):
            parse_mmu("umi26-report: M11-00-5")
        for reply in ("M11-15-0", "M11-15-5", "M11-16-5", "M11-18-5"):
            self.assertFalse(parse_handoff("umi26-report: " + reply)["heartbeat_ok"])

    def test_m11_exclusive_and_read_only(self):
        with self.assertRaises(ValueError):
            build(None, None, mmu=True, handoff=True)
        with self.assertRaises(ValueError):
            pack(None, None, None, heartbeat=True, handoff=True)
        reply = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M11-00-5\n")
        with patch("tools.read_umi_report.subprocess.run", return_value=reply) as run:
            with self.assertRaises(ValueError):
                collect("fb", 2, mmu=True, handoff=True)
            run.assert_not_called()
            result = collect("fb", 2, handoff=True)
            self.assertEqual(result["diagnostic"], "M11")
            self.assertTrue(result["heartbeat_ok"])
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M11", "getvar", "umi26-report"])

    def test_m11_efi_markers(self):
        header = bytearray(160)
        header[:2] = b"MZ"
        struct.pack_into("<I4sH", header, 60, 64, b"PE\0\0", 0xaa64)
        struct.pack_into("<H", header, 88, 0x20b)
        struct.pack_into("<H", header, 156, 10)
        header += b"darwin-board\0hakios-board\0umi26-abi\0UMI26: RAM menu\0"
        tags = [b"UMI26 1024 RAM MENU ZH-M11", b"OKAYM11-", "UMI26M11".encode("utf-16le")]
        valid = header + b"".join(tags)
        verify_efi(valid, handoff=True)
        for tag in tags:
            with self.assertRaises(ValueError):
                verify_efi(valid.replace(tag, b""), handoff=True)
        for tag in (b"OKAYM10-", b"UMI26 1024 RAM MENU ZH-M10",
                    "UMI26M09".encode("utf-16le"), b"download:"):
            with self.assertRaises(ValueError):
                verify_efi(valid + tag, handoff=True)

    def test_query_only(self):
        reply = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M9-00-5\n")
        with patch("tools.read_umi_report.subprocess.run", return_value=reply) as run:
            self.assertTrue(collect("fb", 2, heartbeat=True)["heartbeat_ok"])
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M09", "getvar", "umi26-report"])
