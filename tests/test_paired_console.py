"""Exercise the local X7 transport without QEMU, Fastboot or a phone."""
import io
import subprocess
import unittest
from unittest.mock import patch, Mock

from tools import paired_console as console
from tools.probe_ram_mmu import guest_args
from tools.read_umi_report import parse_report


class ConsoleTest(unittest.TestCase):
    def test_stage_is_not_exit(self):
        for status in (0, 6, 7):
            self.assertEqual(console.parse(f"OKAYX7-{status}-4-1-1\n".encode()), (status, 4, 1, 1))
        with self.assertRaises(ValueError):
            parse_report("umi26-report: X7-0-4-1-1")

    def test_invalid_frames(self):
        for line in (b"OKAYU6-100-1-1\n", b"OKAYX7-0-4-0-1\n", b"OKAYX7-0-3-1-1\n",
                     b"OKAYX7-0-4-1-2\n", b"OKAYX7-8-4-1-1\n", b"OKAYX7-6-5-1-1\n",
                     b"OKAYX7-0-4-1-1", b"OKAYX7-0-4-1-1\nOKAYX7-0-4-1-1\n"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                console.parse(line)

    def test_exchange_limits(self):
        proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(b"A" * 64))
        with patch("tools.paired_console.select.select", return_value=([1], [], [])):
            with self.assertRaises(ValueError):
                console.exchange(proc, b"query", float("inf"))
            with self.assertRaises(EOFError):
                console.exchange(proc, b"query", float("inf"))
        with self.assertRaises(TimeoutError):
            console.exchange(proc, b"query", 0)

    def test_no_debugger_and_rollback_rejected(self):
        args = guest_args("qemu", 2047 << 20, True, 0x102040000)
        frames = [b"FAILread only\n", b"OKAYX7-7-4-1-1\n", b"OKAYX7-6-0-1-1\n"]
        with patch("tools.paired_console.exchange", side_effect=frames), \
             patch("tools.paired_console.subprocess.Popen") as launch:
            with self.assertRaisesRegex(ValueError, "regressing"):
                console.receive(args, b"", b"")
            argv = launch.call_args.args[0]
            self.assertNotIn("-gdb", argv)
            self.assertNotIn("-S", argv)
            self.assertIn("-serial", argv)
            self.assertEqual(launch.call_args.kwargs["stdout"], subprocess.PIPE)
            launch.return_value.__enter__.return_value.kill.assert_called_once()
