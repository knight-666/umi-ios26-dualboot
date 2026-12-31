from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import build_umi_platform as platform, build_xnu_probe as xnu
from tools.probe_efi_m12 import TRACE_POINTS, check_trace, sustained_record


def detail(*values):
    return ("ROUNDS " + " ".join(f"{v:016X}" for v in values) + "\r\n").encode()


class SustainedScheduler(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_controller_both_durations(self):
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root) / "check.exe"
            source = Path(__file__).with_name("umi26_m17_check.c")
            for options in ([], ["-DM17_SOAK", "-DUMI26_M12_VIRT"]):
                subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                                *options, source, "-o", exe], check=True)
                subprocess.run([exe], check=True, timeout=10)

    def test_duration_and_counts(self):
        hz = 19200000
        for soak in (False, True):
            duration = (300 if soak else 60) * hz
            values = (duration, duration + 1, 601, 612, 0)
            frame = detail(*values)
            expected = b"00-6-600"
            self.assertEqual(sustained_record(frame, expected, soak), values)
            for bad in (frame + frame, frame[:-2], frame[1:], detail(0, 0, 0, 0, 0),
                        detail(duration - 1, duration, 600, 600, 0),
                        detail(duration, duration + 30 * hz, 600, 600, 0),
                        detail(duration, duration - 1, 600, 600, 0),
                        detail(duration, duration, 600, 599, 0),
                        detail(duration, duration, 599, 600, 0),
                        detail(duration, duration, 600, 600, 1)):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    sustained_record(bad, expected, soak)
        for code, seconds in ((b"26-6-007", 2), (b"28-6-007", 5)):
            sustained_record(detail(hz, (seconds + 1)*hz, 7, 7, 0), code, False)
            with self.assertRaises(ValueError):
                sustained_record(detail(hz, (seconds + 1)*hz - 1, 7, 7, 0), code, False)

    def test_trace_needs_real_context_switches_and_unique_entries(self):
        def trace(**replacements):
            valid = dict(zip(TRACE_POINTS, (1, 600, 1, 2415, 600, 600, 604, 0, 0, 0)))
            valid.update(missed=0)
            valid.update(replacements)
            return "".join(f"M17-TRACE {key} {n}\n" for key, n in valid.items()).encode()

        self.assertEqual(check_trace(trace(), 604)["_umi26_m17_worker"], 600)
        for bad in (b"", trace() + trace(), trace(_panic=1), trace(_bsd_init=1),
                    trace(_trust_cache_runtime_init=1), trace(missed=1), trace(_Switch_context=599),
                    trace(_rtclock_intr=603), trace(_umi26_m17_worker=599),
                    trace(_thread_call_cancel_wait=601), trace(_thread_call_enter1_delayed=599)):
            with self.assertRaises(ValueError):
                check_trace(bad, 604)

    def test_profiles(self):
        for key in ("virt", "m12", "m13", "m14", "m15", "m16"):
            with self.assertRaises(ValueError):
                platform.build(None, None, None, m17=True, **{key: True})
            with self.assertRaises(ValueError):
                xnu.compile_component(None, Path("umi26_irq.c"), None, None, "machine_routines",
                                      m17=True, **{key: True})
