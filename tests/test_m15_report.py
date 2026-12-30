"""Cross-check M15's USB producer and host parser without connecting a phone."""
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


def valid(code, stage, count):
    if stage > 5 or count > 5 or (stage != 5 and count):
        return False
    if code == 0:
        return stage == count == 5
    if code in (6, 7, 14, 15, 16, 17, 18):
        return True
    if code in (1, 2, 3, 4, 5, 8, 10, 11, 12, 13, 19, 20):
        return stage == 0
    return stage in {22: (4,), 23: (5,), 24: (4, 5), 25: (5,)}.get(code, ())


class M15ReportTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_firmware_and_receiver(self):
        src = Path(__file__).with_name("umi26_report.c")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "m15-report.exe"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-DUMI26_MEMORY_TEST", "-DUMI26_USB_REPORT", "-DUMI26_M12",
                            "-DUMI26_M15", src, "-o", exe], check=True)
            replies = subprocess.check_output([exe], text=True, timeout=5).splitlines()
        cases = list(itertools.product(range(27), range(7), range(7)))
        self.assertEqual(len(replies), len(cases))
        for (code, stage, count), reply in zip(cases, replies):
            with self.subTest(code=code, stage=stage, count=count):
                line = f"umi26-report: M15-{code:02d}-{stage}-{count}"
                if not valid(code, stage, count):
                    with self.assertRaises(ValueError):
                        report.parse_m15(line)
                    line = "umi26-report: M15-08-0-0"
                self.assertEqual(reply, line)
                result = report.parse_m15(reply)
                self.assertEqual(result["pulse_count"], int(line[-1]))
                self.assertEqual(result["irq_ok"], (code, stage, count) == (0, 5, 5))
                self.assertEqual(result["xnu_ok"], result["irq_ok"])

    def test_full_count_is_not_enough(self):
        for code in (6, 7, 15, 16, 17, 23, 24, 25):
            result = report.parse_m15(f"umi26-report: M15-{code:02d}-5-5")
            self.assertFalse(result["irq_ok"])
            self.assertFalse(result["xnu_ok"])
            self.assertEqual(result["pulse_count"], 5)

    def test_reject_stale_extra_and_partial_frames(self):
        success = "umi26-report: M15-00-5-5"
        for invalid in ("M14-00-5-1", "M15-00-5", "M15-00-5-05", "M15-00-5-4", "M15-00-5-6",
                        "M15-25-4-0", "M15-00-5-5 extra", "M15-00-5-5\n" + success,
                        "M15-00-5-5\numi26-report: M14-00-5-1"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                report.parse_m15("umi26-report: " + invalid)
        for old in (report.parse_m12, report.parse_m13, report.parse_m14):
            with self.assertRaises(ValueError):
                old(success)

    def test_exclusive_read_only_query(self):
        response = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M15-00-5-5\n")
        with patch.object(report.subprocess, "run", return_value=response) as run:
            for mode in ("memory", "exchange", "heartbeat", "mmu", "handoff", "m12", "m13", "m14"):
                with self.assertRaises(ValueError):
                    report.collect("fb", 5, m15=True, **{mode: True})
            run.assert_not_called()
            result = report.collect("fb", 5, m15=True)
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M15", "getvar", "umi26-report"])
            self.assertEqual((result["diagnostic"], result["stage"], result["pulse_count"]), ("M15", 5, 5))
            self.assertTrue(result["irq_ok"])
            self.assertIn("Does not establish", result["scope"])

    def test_watch_requires_both_checks(self):
        for frame, recovered in (("M15-25-5-2", True), ("M15-00-5-5", False)):
            response = subprocess.CompletedProcess([], 0, "umi26-report: " + frame, "")
            with patch("sys.argv", ["read_umi_report.py", "--m15", "--watch-android", "adb"]), \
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
            self.assertEqual(result["irq_ok"], frame == "M15-00-5-5")
