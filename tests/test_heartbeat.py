"""M9 heartbeat supervisor, USB controller and host parser without a real phone."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.build_loader import build
from tools.read_umi_report import collect, parse_exchange, parse_heartbeat, parse_mmu


class HeartbeatTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_m9_supervisor_and_usb(self):
        self.run_supervisor(parse_heartbeat)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_m10_supervisor_and_usb(self):
        self.run_supervisor(parse_mmu, "-DUMI26_MMU_TEST")

    def run_supervisor(self, decoder, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("umi26_heartbeat", "umi26_report"):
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

    def test_query_only(self):
        reply = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M9-00-5\n")
        with patch("tools.read_umi_report.subprocess.run", return_value=reply) as run:
            self.assertTrue(collect("fb", 2, heartbeat=True)["heartbeat_ok"])
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M09", "getvar", "umi26-report"])
