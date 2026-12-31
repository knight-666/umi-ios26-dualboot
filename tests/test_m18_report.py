"""Check the five-minute two-worker report without accessing a phone."""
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


def complete(elapsed=303410, monitored=304500, interrupts=1205, switches=1854, late=201234):
    fields = (elapsed, monitored, interrupts, switches, late)
    return "umi26-report: M18-00-6-600" + "".join(f"-{n:08X}" for n in fields)


def cases():
    """Independent expected statuses for each progress point, including invalid inputs."""
    for stage, count in itertools.product(range(8), range(602)):
        allowed = set()
        if stage < 7 and (not count or stage == 6 and count <= 600):
            allowed.update((6, 7, 14, 15, 16, 17, 18))
            if stage == 0:
                allowed.update((1, 2, 3, 4, 5, 8, 10, 11, 12, 13, 19, 20))
            if stage >= 4:
                allowed.add(24)
            if stage == 4:
                allowed.add(22)
            if stage == 6:
                allowed.update((0, 27) if count == 600 else (26, 27, 28))
        yield stage, count, allowed


class M18ReportTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_firmware_all_tuples_and_truncated_milliseconds(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(__file__).with_name("umi26_report.c")
            exe = Path(tmp) / "m18-report.exe"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-DUMI26_MEMORY_TEST", "-DUMI26_USB_REPORT", "-DUMI26_M12",
                            "-DUMI26_M18", source, "-o", exe], check=True)
            lines = subprocess.check_output([exe], text=True, timeout=15).splitlines()
        self.assertEqual(len(lines), 30 * 8 * 602)
        for stage, count, allowed in cases():
            for code in range(30):
                line = lines[(code * 8 + stage) * 602 + count]
                expected = f"umi26-report: M18-{code:02d}-{stage}-{count:03d}"
                if code not in allowed:
                    expected = "umi26-report: M18-08-0-000"
                elif code == 0:
                    expected = complete()
                self.assertEqual(line, expected, (code, stage, count))

    def test_receiver_all_tuples_and_worker_count_only_on_success(self):
        for stage, count, allowed in cases():
            for code in range(30):
                frame = f"umi26-report: M18-{code:02d}-{stage}-{count:03d}"
                if code == 0 and code in allowed:
                    frame = complete()
                try:
                    result = report.parse_m18(frame)
                except ValueError:
                    if code in allowed:
                        self.fail("rejected valid frame " + frame)
                    continue
                self.assertIn(code, allowed, frame)
                self.assertEqual((result["status"], result["stage"], result["round_count"]),
                                 (code, stage, count))
                self.assertEqual(result["worker_count"], 1200 if code == 0 else None)
                self.assertEqual(result["wakeup_ok"], code == 0)
                self.assertEqual(result["xnu_ok"], code == 0)
                self.assertEqual("duration_ms" in result, code == 0)

    def test_timing_boundaries_and_units(self):
        for values in ((300000, 300000, 600, 600, 19199),
                       (324999, 329999, 600, 600, 28799999),
                       (303410, 304500, 1205, 1854, 201234)):
            result = report.parse_m18(complete(*values))
            fields = ("duration_ms", "monitored_ms", "timer_irqs", "boot_switches", "max_late_ticks")
            self.assertEqual(tuple(result[k] for k in fields), values)
            self.assertNotIn("duration_ticks", result)
        for bad in (complete(elapsed=299999), complete(325000, 325000), complete(monitored=303409),
                    complete(monitored=330000), complete(interrupts=599), complete(switches=599),
                    complete(late=28800000), complete(300000, 300001, late=4800000),
                    complete(late=38400000), complete(1171200000, 1190400000)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                report.parse_m18(bad)

    def test_reject_ambiguous_incomplete_or_wrong_mode(self):
        frame = complete()
        for bad in (frame[:-1], frame[:-45], frame[:-45] + frame[-45:].lower(), frame.replace("00-6", "27-6"),
                    frame.replace("600-", "0600-"), frame.replace("M18", "M17"),
                    frame + "\n" + frame, frame + "\numi26-report: M17-27-6-600",
                    "umi26-report: M18-28-6-01", "umi26-report: M18-26-6-0\u06601"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                report.parse_m18(bad)
        with self.assertRaises(ValueError):
            report.parse_m17(frame)

    def test_usb_exclusivity_and_timeout_limits(self):
        response = subprocess.CompletedProcess([], 0, "", "(bootloader) " + complete())
        with patch.object(report.subprocess, "run", return_value=response) as run:
            for mode in ("memory", "exchange", "heartbeat", "mmu", "handoff",
                         "m12", "m13", "m14", "m15", "m16", "m17"):
                with self.assertRaises(ValueError):
                    report.collect("fb", 9, m18=True, **{mode: True})
                with self.assertRaises(ValueError):
                    report.collect("fb", 301, **{mode: True})
            for timeout in (0, 481):
                with self.assertRaises(ValueError):
                    report.collect("fb", timeout, m18=True)
            run.assert_not_called()
            result = report.collect("fb", 480, m18=True)
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M18", "getvar", "umi26-report"])
            self.assertLessEqual(run.call_args.kwargs["timeout"], 480)
            self.assertEqual(result["diagnostic"], "M18")

    def test_cli_wait_and_recovery(self):
        for frame, returned in ((complete(), True), (complete(), False),
                                ("umi26-report: M18-27-6-600", True), ("umi26-report: M18-28-6-599", True)):
            response = subprocess.CompletedProcess([], 0, frame, "")
            with patch("sys.argv", ["read_umi_report.py", "--m18", "--watch-android", "adb"]), \
                    patch.object(report, "android_session", return_value=("umi", "before")), \
                    patch.object(report, "observe_return", return_value=returned), \
                    patch.object(report.subprocess, "run", return_value=response) as run, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                if frame == complete() and returned:
                    report.main()
                else:
                    with self.assertRaises(SystemExit) as raised:
                        report.main()
                    self.assertEqual(raised.exception.code, 3)
                self.assertGreaterEqual(run.call_args.kwargs["timeout"], 430)
                text = output.getvalue()
                result = json.loads(text[text.index("{"):])
                self.assertEqual(result["android_return_confirmed"], returned)
                self.assertEqual(result["wakeup_ok"], frame == complete())

    def test_watch_checks_android_even_without_a_valid_report(self):
        before = ("umi", "before")
        for error in (ValueError(), TimeoutError()):
            with patch.object(report, "android_session", return_value=before), \
                    patch.object(report, "observe_return", return_value=True) as observe, \
                    patch.object(report, "collect", side_effect=error) as collect, \
                    contextlib.redirect_stdout(io.StringIO()):
                result = report.watch("adb", "fb", m18=True)
                self.assertGreaterEqual(collect.call_args.args[1], 430)
                observe.assert_called_once_with("adb", before)
                self.assertEqual(result, {"diagnostic": "M18", "status": None,
                                          "android_return_confirmed": True})
