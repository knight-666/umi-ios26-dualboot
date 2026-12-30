"""M12 stage reporting and read-only host checks. No device required."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import read_umi_report as report


class M12ReportTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_usb_and_parser(self):
        src = Path(__file__).with_name("umi26_report.c")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "m12-report.exe"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-DUMI26_MEMORY_TEST", "-DUMI26_USB_REPORT", "-DUMI26_M12",
                            src, "-o", exe], check=True)
            output = subprocess.check_output([exe], text=True, timeout=5)
        decoded = [report.parse_m12(line) for line in output.splitlines()]
        self.assertEqual([(r["status"], r["stage"]) for r in decoded],
                         [(8, 0), (19, 0), (20, 0), (14, 2), (15, 3), (16, 4),
                          (0, 4), (8, 0), (8, 0), (8, 0), (8, 0)])
        self.assertEqual(sum(r["xnu_ok"] for r in decoded), 1)

    def test_only_normal_stage_four_is_success(self):
        for code in (*range(9), *range(10, 21)):
            for stage in range(5):
                with self.subTest(code=code, stage=stage):
                    line = f"umi26-report: M12-{code:02d}-{stage}"
                    if ((code == 0 and stage != 4) or
                            (stage and code not in (0, 6, 7, 14, 15, 16, 17, 18))):
                        with self.assertRaises(ValueError):
                            report.parse_m12(line)
                        continue
                    result = report.parse_m12(line)
                    self.assertEqual((result["diagnostic"], result["status"], result["stage"]),
                                     ("M12", code, stage))
                    self.assertEqual(result["xnu_ok"], (code, stage) == (0, 4))
                    self.assertNotIn("beats", result)
                    if code == 19:
                        self.assertIn("layout", result["result"])
                    if code == 20:
                        self.assertIn("entropy", result["result"])

    def test_rejects_stale_ambiguous_and_malformed(self):
        for frame in ("M11-00-5", "M12-09-0", "M12-21-0", "M12-00-5", "M12-00-04",
                      "M12-00-4extra", "M12-00-4\numi26-report: M12-00-4",
                      "M12-00-4\numi26-report: M11-00-5"):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                report.parse_m12("umi26-report: " + frame)
        with self.assertRaises(ValueError):
            report.parse_handoff("umi26-report: M12-00-4")

    def test_query_only_and_exclusive(self):
        response = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M12-00-4\n")
        with patch.object(report.subprocess, "run", return_value=response) as run:
            for flag in ("memory", "exchange", "heartbeat", "mmu", "handoff"):
                with self.assertRaises(ValueError):
                    report.collect("fb", 5, m12=True, **{flag: True})
            run.assert_not_called()
            self.assertTrue(report.collect("fb", 5, m12=True)["xnu_ok"])
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M12", "getvar", "umi26-report"])

    def test_watch_keeps_android_recovery_separate(self):
        with patch.object(report, "android_session", return_value=("umi", "before")), \
                patch.object(report, "observe_return", return_value=True), \
                patch.object(report, "collect", side_effect=ValueError), \
                contextlib.redirect_stdout(io.StringIO()):
            result = report.watch("adb", "fb", 5, m12=True)
            self.assertTrue(result["android_return_confirmed"])
            self.assertIsNone(result["status"])
            self.assertEqual(result["diagnostic"], "M12")

    def test_cli_fails_even_when_stage_four_was_reached(self):
        response = subprocess.CompletedProcess([], 0, "umi26-report: M12-16-4", "")
        with patch("sys.argv", ["read_umi_report.py", "--m12"]), \
                patch.object(report.subprocess, "run", return_value=response), \
                contextlib.redirect_stdout(io.StringIO()) as output, \
                self.assertRaises(SystemExit) as raised:
            report.main()
        self.assertEqual(raised.exception.code, 3)
        self.assertFalse(json.loads(output.getvalue())["xnu_ok"])
