"""Host-side report parsing and mock EDK2 USB tests, never a real phone."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.read_umi_report import android_session, collect, observe_return, parse_report, watch
from tools.build_loader import report_source


class ReportTests(unittest.TestCase):
    def test_u6_100_without_reported_flags(self):
        result = parse_report("umi26-report: U6-100-0-0")
        self.assertTrue(result["core7_cycle_ok"])
        for core in ("core0", "core7"):
            self.assertEqual(result[core], {"address_reported": False, "generic_reported": False})

    def test_session_requires_completed_android_boot(self):
        replies = ["device", "umi", "unit", "0"]
        with patch("tools.read_umi_report.subprocess.run", side_effect=[
                subprocess.CompletedProcess([], 0, x, "") for x in replies]) as run:
            self.assertIsNone(android_session("adb"))
        self.assertEqual(run.call_args.args[0], ["adb", "-d", "shell", "getprop", "sys.boot_completed"])

    def test_recovery_rejects_wrong_phone_or_same_boot(self):
        sequence = [None, ("other", "new"), ("umi1", "old"), ("umi1", "new")]
        with patch("tools.read_umi_report.android_session", side_effect=sequence) as session, \
                patch("tools.read_umi_report.time.sleep"):
            self.assertTrue(observe_return("adb", ("umi1", "old")))
            self.assertEqual(session.call_count, 4)

    def test_missing_usb_report_still_checks_recovery(self):
        with patch("tools.read_umi_report.android_session", return_value=("device-a", "boot-a")), \
                patch("tools.read_umi_report.collect", side_effect=TimeoutError), \
                patch("tools.read_umi_report.observe_return", return_value=True), patch("builtins.print"):
            result = watch("adb", "fastboot", 1)
        self.assertEqual(result, {"diagnostic": "U6", "status": None, "android_return_confirmed": True})

    def test_report_alone_cannot_confirm_recovery(self):
        report = parse_report("umi26-report: U6-100-0-0")
        with patch("tools.read_umi_report.android_session", return_value=("device-a", "boot-a")), \
                patch("tools.read_umi_report.collect", return_value=report), \
                patch("tools.read_umi_report.observe_return", return_value=False), patch("builtins.print"):
            result = watch("adb", "fastboot", 1)
        self.assertFalse(result["android_return_confirmed"])
        self.assertNotIn("device-a", str(result))
        self.assertNotIn("boot-a", str(result))

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_controller_to_parser(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "report-test.exe"
            subprocess.run(["clang", "-Wall", "-Wextra", "-Werror", "-std=c11",
                            Path(__file__).with_name("umi26_report.c"), "-o", exe], check=True)
            result = parse_report(subprocess.check_output([exe], text=True, timeout=5))
        self.assertTrue(result["core7_cycle_ok"])
        self.assertTrue(result["core0"]["address_reported"])
        self.assertTrue(result["core7"]["generic_reported"])
        self.assertFalse(result["core7"]["address_reported"])

    def test_failure_is_not_absence(self):
        result = parse_report("(bootloader) umi26-report: U6-500-0-X\nFinished.")
        self.assertIsNone(result["core7"])
        self.assertFalse(result["core7_cycle_ok"])
        self.assertFalse(result["core0"]["address_reported"])

    def test_reject_invalid_replies(self):
        for reply in ("U6-100-4-X", "U6-500-3-0", "U6-200-3-X", "U6-101-0-0",
                      "U6-000-0-0", "U6-100-0-0 extra", "U6-100-X-X\numi26-report: U6-100-1-2"):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                parse_report("umi26-report: " + reply)

    def test_timeout_only_sends_query(self):
        with patch("tools.read_umi_report.subprocess.run",
                   side_effect=subprocess.TimeoutExpired("fastboot", 2)) as run:
            with self.assertRaises(TimeoutError):
                collect("fb", 2)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26U06", "getvar", "umi26-report"])

    def test_stock_fastboot_stderr(self):
        response = subprocess.CompletedProcess([], 0, "", "umi26-report: U6-100-3-3\nFinished.\n")
        with patch("tools.read_umi_report.subprocess.run", return_value=response):
            self.assertEqual(collect("fb", 3)["status"], 100)

    def test_changed_source_rejected(self):
        with self.assertRaises(ValueError):
            report_source("unexpected")
