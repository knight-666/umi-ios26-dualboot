"""Host-side report parsing and mock EDK2 USB tests, never a real phone."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.read_umi_report import collect, parse_report
from tools.build_loader import report_source


class ReportTests(unittest.TestCase):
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
