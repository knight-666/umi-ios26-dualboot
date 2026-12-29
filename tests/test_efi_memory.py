from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.probe_efi_memory import verify
from tools.read_umi_report import parse_memory, parse_report, collect, watch


class MemoryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_firmware_and_controller(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("umi26_memory", "umi26_report"):
                exe = Path(tmp) / (name + ".exe")
                src = Path(__file__).with_name(name + ".c")
                subprocess.run(["clang", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                                "-DUMI26_MEMORY_TEST", "-I", src.parents[1] / "kernel",
                                src, "-o", exe], check=True)
                output = subprocess.check_output([exe], text=True, timeout=5)
            statuses = [parse_memory(s)["status"] for s in output.splitlines()]
            self.assertEqual(statuses, list(range(9)) + [8])

    def test_firmware_transcript(self):
        line = b"M7-IMAGE=inside\r\nUMI26-M7=2\r\n"
        verify(line, 2, True)
        for data in (line * 2, line.replace(b"=2", b"=0"), b"", line.replace(b"inside", b"outside")):
            with self.assertRaises(ValueError):
                verify(data, 2, True)

    def test_version_separation(self):
        for invalid in ("M7-9", "M7-00", "M7-0 extra", "U6-100-0-0", "M7-0\numi26-report: M7-0"):
            with self.assertRaises(ValueError):
                parse_memory("umi26-report: " + invalid)
        with self.assertRaises(ValueError):
            parse_report("umi26-report: M7-0")
        self.assertFalse(parse_memory("umi26-report: M7-6")["reservation_ok"])

    def test_only_queries_m7(self):
        reply = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M7-0\n")
        with patch("tools.read_umi_report.subprocess.run", return_value=reply) as run:
            self.assertTrue(collect("fb", 2, True)["reservation_ok"])
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M07", "getvar", "umi26-report"])

    def test_android_recovery_separate(self):
        with patch("tools.read_umi_report.android_session", return_value=("device", "a")), \
             patch("tools.read_umi_report.collect", side_effect=TimeoutError), \
             patch("tools.read_umi_report.observe_return", return_value=True), patch("builtins.print"):
            result = watch("adb", "fb", 1, True)
            self.assertEqual(result, {"diagnostic": "M7", "status": None, "android_return_confirmed": True})
