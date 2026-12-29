import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.read_umi_report import collect, parse_exchange, parse_memory
from tools.build_loader import build


class ExchangeTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_m8_supervisor_and_usb(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("umi26_exchange", "umi26_report"):
                src = Path(__file__).with_name(name + ".c")
                exe = Path(tmp) / (name + ".exe")
                subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                                "-Wno-unused-function", "-O2", "-DUMI26_MEMORY_TEST",
                                "-DUMI26_EXCHANGE", "-I", src.parents[1] / "kernel", src,
                                "-o", exe], check=True)
                output = subprocess.check_output([exe], text=True, timeout=5)
            ok, bad = map(parse_exchange, output.splitlines())
            self.assertTrue(ok["exchange_ok"])
            self.assertEqual(ok["rounds"], 3)
            self.assertFalse(bad["exchange_ok"])
            self.assertEqual((bad["rounds"], bad["status"]), (2, 15))

    def test_inconsistent_reports(self):
        for reply in ("M7-0", "M8-00-2", "M8-00-4", "M8-16-2", "M8-99-0", "M8-02-1",
                      "M8-15-3", "M8-00-3\numi26-report: M8-00-3"):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                parse_exchange("umi26-report: " + reply)
        with self.assertRaises(ValueError):
            parse_memory("umi26-report: M8-00-3")
        with self.assertRaises(ValueError):
            build(None, None, memory=True, exchange=True)
        for code in (6, 7, 16, 17):
            result = parse_exchange(f"umi26-report: M8-{code:02d}-3")
            self.assertFalse(result["exchange_ok"])

    def test_query_only(self):
        answer = subprocess.CompletedProcess([], 0, "", "(bootloader) umi26-report: M8-00-3\n")
        with patch("tools.read_umi_report.subprocess.run", return_value=answer) as run:
            self.assertTrue(collect("fb", 3, exchange=True)["exchange_ok"])
            self.assertEqual(run.call_args.args[0], ["fb", "-s", "UMI26M08", "getvar", "umi26-report"])
