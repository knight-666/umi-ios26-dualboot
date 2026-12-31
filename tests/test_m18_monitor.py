from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.probe_efi_m12 import check_trace, sustained_record, trace_points


class AlternatingWorkers(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_long_and_virtual_short_monitor(self):
        source = Path(__file__).with_name("umi26_m18_check.c")
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "test.exe"
            command = ["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", source, "-o", exe]
            for opts in ([], ["-DM18_SHORT", "-DUMI26_M12_VIRT"]):
                subprocess.run(command + opts, check=True)
                subprocess.run([exe], check=True, timeout=10)
            bad = subprocess.run(command + ["-DM18_SHORT"], capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"Only the virtual machine", bad.stderr)

    def test_counts_both_switch_paths(self):
        values = dict(zip(trace_points(True), (1, 1200, 1, 2400, 1200, 1200, 1203, 0, 0, 0, 2200)))
        values["missed"] = 0

        def verify(data):
            frame = "".join(f"M18-TRACE {k} {v}\n" for k, v in data.items())
            return check_trace(frame.encode(), 1203, True)

        self.assertEqual(verify(values), values)
        for field, value in (("missed", 1), ("_umi26_m18_worker", 1199),
                             ("_thread_call_cancel_wait", 1199), ("_bsd_init", 1),
                             ("_rtclock_intr", 1202), ("_panic", 1)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify(dict(values, **{field: value}))
        del values["_machine_stack_handoff"]
        with self.assertRaises(ValueError):
            verify(values)

    def test_durations(self):
        hz = 19200000

        def record(seconds, soak):
            values = (seconds * hz, seconds * hz + 1, 1200, 1200, 3)
            data = "ROUNDS " + " ".join(f"{v:016X}" for v in values) + "\r\n"
            return sustained_record(data.encode(), b"00-6-600", soak, True)

        for soak, seconds in ((True, 300), (False, 30)):
            self.assertEqual(record(seconds, soak)[0], seconds * hz)
            for wrong in (seconds - 1, seconds + 30):
                with self.assertRaises(ValueError):
                    record(wrong, soak)
