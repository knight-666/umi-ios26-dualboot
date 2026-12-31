"""Verify M17 USB producer and receiver behavior without touching a device."""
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


TIMING = "".join(f"-{n:08X}" for n in (1171200000, 1190400000, 603, 1200, 154000))
SUCCESS = "umi26-report: M17-00-6-600" + TIMING
NOT_RUN = "umi26-report: M17-08-0-000"


def cases():
    """Define legal tuples independently of either implementation."""
    allowed = {(0, 6, 600), (22, 4, 0)}
    allowed.update((c, 0, 0) for c in (1, 2, 3, 4, 5, 8, 10, 11, 12, 13, 19, 20))
    for code in (6, 7, 14, 15, 16, 17, 18, 24):
        allowed.update((code, s, 0) for s in range(4 if code == 24 else 0, 6))
        allowed.update((code, 6, n) for n in range(601))
    for code in (26, 27, 28):
        allowed.update((code, 6, n) for n in range(601 if code == 27 else 600))
    for code, stage, count in itertools.product(range(30), range(8), range(602)):
        frame = f"umi26-report: M17-{code:02d}-{stage}-{count:03d}"
        if (code, stage, count) == (0, 6, 600):
            frame += TIMING
        yield frame, (code, stage, count) in allowed


class M17ReportTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_firmware_all_tuples(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(__file__).with_name("umi26_report.c")
            exe = Path(tmp) / "m17-report.exe"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-DUMI26_MEMORY_TEST", "-DUMI26_USB_REPORT", "-DUMI26_M12",
                            "-DUMI26_M17", source, "-o", exe], check=True)
            lines = subprocess.check_output([exe], text=True, timeout=15).splitlines()
        self.assertEqual(len(lines), 30 * 8 * 602)
        for (frame, valid), line in zip(cases(), lines):
            self.assertEqual(line, frame if valid else NOT_RUN, frame)

    def test_receiver_all_tuples(self):
        for frame, valid in cases():
            try:
                result = report.parse_m17(frame)
            except ValueError:
                if valid:
                    self.fail("rejected valid frame " + frame)
                continue
            self.assertTrue(valid, frame)
            self.assertEqual((result["status"], result["stage"], result["worker_count"]),
                             tuple(map(int, frame.split("M17-")[1].split("-")[:3])))
            self.assertEqual(result["wakeup_ok"], frame == SUCCESS)
            self.assertEqual(result["xnu_ok"], frame == SUCCESS)
        self.assertIn("timed out", report.parse_m17("umi26-report: M17-28-6-599")["result"])
        self.assertIn("inconsistent", report.parse_m17("umi26-report: M17-27-6-600")["result"])

    def test_timing_totals(self):
        result = report.parse_m17(SUCCESS)
        self.assertEqual([result[k] for k in ("duration_ticks", "monitored_ticks", "timer_irqs",
                                               "boot_switches", "max_late_ticks")],
                         [1171200000, 1190400000, 603, 1200, 154000])
        for bad in (SUCCESS[:-1], SUCCESS[:-45], SUCCESS.replace("00-6-600", "27-6-600"),
                    SUCCESS.replace("0000025B", "00000257"), SUCCESS.replace("000004B0", "00000001"),
                    SUCCESS[:-8] + "FFFFFFFF", SUCCESS.replace(TIMING, "-00000000" * 5)):
            with self.assertRaises(ValueError):
                report.parse_m17(bad)

    def test_only_unique_fixed_width_m17(self):
        for bad in ("M16-00-6-1", "M17-00-6-0600", "M17-26-6-1", "M17-26-6-01", "M17-27-6-999",
                    "M17-26-6-0\u06601", "M17-00-6-600 extra", "M17-00-6-600\n" + SUCCESS,
                    "M17-00-6-600\numi26-report: M16-00-6-1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                report.parse_m17("umi26-report: " + bad)
        for old in (report.parse_m12, report.parse_m13, report.parse_m14, report.parse_m15, report.parse_m16):
            with self.assertRaises(ValueError):
                old(SUCCESS)

    def test_exclusive_read_only_receiver(self):
        response = subprocess.CompletedProcess([], 0, "", "(bootloader) " + SUCCESS)
        with patch.object(report.subprocess, "run", return_value=response) as run:
            for mode in ("memory", "exchange", "heartbeat", "mmu", "handoff", "m12", "m13", "m14", "m15", "m16"):
                with self.assertRaises(ValueError):
                    report.collect("fb", 9, m17=True, **{mode: True})
            run.assert_not_called()
            result = report.collect("fb", 9, m17=True)
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M17", "getvar", "umi26-report"])
            self.assertLessEqual(run.call_args.kwargs["timeout"], 9)
            self.assertEqual(result["diagnostic"], "M17")
            self.assertEqual(result["worker_count"], 600)

    def test_cli_wait_budget_and_android_return(self):
        for line, recovered in ((SUCCESS, True), (SUCCESS, False), ("umi26-report: M17-27-6-600", True),
                                ("umi26-report: M17-28-6-474", True), ("umi26-report: M17-26-6-003", True)):
            response = subprocess.CompletedProcess([], 0, line, "")
            with self.subTest(line=line, recovered=recovered), \
                    patch("sys.argv", ["read_umi_report.py", "--m17", "--watch-android", "adb"]), \
                    patch.object(report, "android_session", return_value=("umi", "before")), \
                    patch.object(report, "observe_return", return_value=recovered), \
                    patch.object(report.subprocess, "run", return_value=response) as run, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                if recovered and line == SUCCESS:
                    report.main()
                else:
                    with self.assertRaises(SystemExit) as raised:
                        report.main()
                    self.assertEqual(raised.exception.code, 3)
                self.assertGreater(run.call_args.kwargs["timeout"], 230)
                text = output.getvalue()
                result = json.loads(text[text.index("{"):])
                self.assertEqual(result["android_return_confirmed"], recovered)
                self.assertEqual(result["wakeup_ok"], line == SUCCESS)
