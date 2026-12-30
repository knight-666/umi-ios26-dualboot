"""Run the M14 read-only USB report and receiver against host fixtures."""
import contextlib
import io
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import read_umi_report as report


class M14ReportTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_controller_and_receiver_agree(self):
        src = Path(__file__).with_name("umi26_report.c")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "m14-report.exe"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-DUMI26_MEMORY_TEST", "-DUMI26_USB_REPORT", "-DUMI26_M12",
                            "-DUMI26_M14", src, "-o", exe], check=True)
            replies = subprocess.check_output([exe], text=True, timeout=5).splitlines()
        cases = list(itertools.product(range(26), range(7), range(4)))
        self.assertEqual(len(cases), len(replies))
        for (code, stage, raw_count), reply in zip(cases, replies):
            with self.subTest(code=code, stage=stage, count=raw_count):
                count = min(raw_count, 2)
                line = f"umi26-report: M14-{code:02d}-{stage}-{count}"
                try:
                    report.parse_m14(line)
                except ValueError:
                    line = "umi26-report: M14-08-0-0"
                self.assertEqual(reply, line)
                decoded = report.parse_m14(reply)
                self.assertEqual(decoded["irq_ok"], (code, stage, raw_count) == (0, 5, 1))
                self.assertEqual(decoded["xnu_ok"], decoded["irq_ok"])

    def test_failure_at_each_phase(self):
        for code in (*range(1, 9), *range(10, 21)):
            self.assertFalse(report.parse_m14(f"umi26-report: M14-{code:02d}-0-0")["irq_ok"])
        for frame in ("22-4-0", "23-5-0", "23-5-1", "23-5-2", "24-4-0", "24-5-1", "06-5-1"):
            result = report.parse_m14("umi26-report: M14-" + frame)
            self.assertEqual(result["irq_count"], int(frame[-1]))
            self.assertFalse(result["irq_ok"])
            self.assertFalse(result["xnu_ok"])
        self.assertIn("at least two", result["scope"])

    def test_reject_invalid_and_stale_frames(self):
        for frame in ("M12-00-4", "M13-00-4-1F", "M14-00-5", "M14-00-5-01", "M14-00-4-1",
                      "M14-00-5-0", "M14-00-5-2", "M14-00-6-1", "M14-20-4-0", "M14-21-4-0",
                      "M14-09-0-0", "M14-22-5-0", "M14-22-4-1", "M14-23-4-0", "M14-23-5-3",
                      "M14-24-3-0", "M14-25-5-1", "M14-00-5-1 extra", "M14-00-5-1\numi26-report: M13-00-4-1F",
                      "M14-00-5-1\numi26-report: M14-00-5-1"):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                report.parse_m14("umi26-report: " + frame)
        for decode in (report.parse_m12, report.parse_m13):
            with self.assertRaises(ValueError):
                decode("umi26-report: M14-00-5-1")

    def test_exclusive_read_only_query(self):
        response = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M14-00-5-1\n")
        with patch.object(report.subprocess, "run", return_value=response) as run:
            for mode in ("memory", "exchange", "heartbeat", "mmu", "handoff", "m12", "m13"):
                with self.assertRaises(ValueError):
                    report.collect("fb", 5, m14=True, **{mode: True})
            run.assert_not_called()
            result = report.collect("fb", 5, m14=True)
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M14", "getvar", "umi26-report"])
            self.assertEqual((result["diagnostic"], result["stage"], result["irq_count"]), ("M14", 5, 1))
            self.assertTrue(result["irq_ok"])
            self.assertIn("Does not establish", result["scope"])

    def test_watch_and_cli_require_both_results(self):
        for frame, recovered in (("M14-23-5-0", True), ("M14-00-5-1", False)):
            response = subprocess.CompletedProcess([], 0, "umi26-report: " + frame, "")
            with patch("sys.argv", ["read_umi_report.py", "--m14", "--watch-android", "adb"]), \
                    patch.object(report, "android_session", return_value=("umi", "before")), \
                    patch.object(report, "observe_return", return_value=recovered), \
                    patch.object(report.subprocess, "run", return_value=response), \
                    contextlib.redirect_stdout(io.StringIO()) as output, \
                    self.assertRaises(SystemExit) as raised:
                report.main()
            self.assertEqual(raised.exception.code, 3)
            text = output.getvalue()
            result = json.loads(text[text.index("{"):])
            self.assertEqual(result["android_return_confirmed"], recovered)
            self.assertEqual(result["irq_ok"], frame == "M14-00-5-1")
