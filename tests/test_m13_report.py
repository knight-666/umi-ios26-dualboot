"""Exercise M13 USB encoding and host decoding without a device."""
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


class M13ReportTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_controller_and_host_agree(self):
        src = Path(__file__).with_name("umi26_report.c")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "m13-report.exe"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-DUMI26_MEMORY_TEST", "-DUMI26_USB_REPORT", "-DUMI26_M12",
                            "-DUMI26_M13", src, "-o", exe], check=True)
            lines = subprocess.check_output([exe], text=True, timeout=5).splitlines()
        records = list(map(report.parse_m13, lines))
        self.assertEqual([(r["status"], r["stage"], r["flags"]) for r in records],
                         [(8, 0, 0), (0, 4, 255), (0, 4, 17), (16, 4, 63),
                          (21, 4, 16), (21, 4, 1)] + [(8, 0, 0)] * 5)
        self.assertEqual(sum(r["xnu_ok"] for r in records), 2)

    def test_all_success_flag_combinations(self):
        fields = ("cpu7_redistributor_found", "gicd_group1_are_ready", "waker_awake",
                  "sre_available", "counter_advanced", "virtual_timer_enabled",
                  "virtual_timer_masked", "virtual_timer_condition_met")
        for flags in range(256):
            with self.subTest(flags=flags):
                line = f"umi26-report: M13-00-4-{flags:02X}"
                if flags & 0x11 != 0x11 or flags & 0xA0 == 0x80:
                    with self.assertRaises(ValueError):
                        report.parse_m13(line)
                    continue
                result = report.parse_m13(line)
                self.assertTrue(result["xnu_ok"])
                self.assertEqual(result["flags"], flags)
                self.assertEqual(result["observations"],
                                 {field: bool(flags & (1 << bit)) for bit, field in enumerate(fields)})
                self.assertIn("Read-only", result["scope"])

    def test_every_nonzero_status_is_a_failure(self):
        for code in (*range(1, 9), *range(10, 22)):
            with self.subTest(code=code):
                result = report.parse_m13(f"umi26-report: M13-{code:02d}-0-00")
                self.assertFalse(result["xnu_ok"])
                self.assertEqual(result["status"], code)
        incomplete = report.parse_m13("umi26-report: M13-21-4-10")
        self.assertFalse(incomplete["xnu_ok"])
        self.assertIn("incomplete", incomplete["result"])
        self.assertFalse(report.parse_m13("umi26-report: M13-16-4-FF")["xnu_ok"])

    def test_frame_integrity_and_version(self):
        for frame in ("M12-00-4", "M12-00-4-11", "M13-00-4", "M13-00-4-ff",
                      "M13-00-4-111", "M13-00-4-F", "M13-00-4-1G", "M13-21-4-80",
                      "M13-00-3-FF", "M13-20-4-11", "M13-22-0-00", "M13-09-0-00",
                      "M13-00-4-11\numi26-report: M12-00-4", "M13-00-4-11 extra"):
            with self.subTest(frame=frame), self.assertRaises(ValueError):
                report.parse_m13("umi26-report: " + frame)
        with self.assertRaises(ValueError):
            report.parse_m12("umi26-report: M13-00-4-11")

    def test_query_only_and_exclusive(self):
        response = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M13-00-4-1F\n")
        with patch.object(report.subprocess, "run", return_value=response) as run:
            for flag in ("memory", "exchange", "heartbeat", "mmu", "handoff", "m12"):
                with self.assertRaises(ValueError):
                    report.collect("fb", 5, m13=True, **{flag: True})
            run.assert_not_called()
            result = report.collect("fb", 5, m13=True)
            self.assertEqual(result["diagnostic"], "M13")
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M13", "getvar", "umi26-report"])

    def test_watch_and_cli(self):
        response = subprocess.CompletedProcess([], 0, "umi26-report: M13-21-4-01", "")
        with patch("sys.argv", ["read_umi_report.py", "--m13", "--watch-android", "adb"]), \
                patch.object(report, "android_session", return_value=("umi", "before")), \
                patch.object(report, "observe_return", return_value=True), \
                patch.object(report.subprocess, "run", return_value=response), \
                contextlib.redirect_stdout(io.StringIO()) as output, \
                self.assertRaises(SystemExit) as raised:
            report.main()
        self.assertEqual(raised.exception.code, 3)
        text = output.getvalue()
        result = json.loads(text[text.index("{"):])
        self.assertTrue(result["android_return_confirmed"])
        self.assertFalse(result["xnu_ok"])
        self.assertEqual(result["flags"], 1)
