import unittest
from unittest.mock import Mock

from tools import build_umi_platform as platform
from tools import probe_xnu_scheduler as sched
from tools.probe_efi_m12 import scheduler_record


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.symbols = {name: 4 * i for i, name in enumerate(sorted(sched.REQUIRED), 1)}
        self.lines = [f"{pc:x} T {name}" for name, pc in self.symbols.items()]

    def test_reject_invalid_baselines(self):
        self.assertEqual(sched.collect_symbols(self.lines), self.symbols)
        for key in sched.SCHEDULER | {"_trust_cache_runtime_init", "_minicrypto_init"}:
            with self.subTest(key=key), self.assertRaises(ValueError):
                sched.collect_symbols([s for s in self.lines if not s.endswith(" " + key)])
        for extra in (self.lines[0], "aaaa T _umi26_paired_off", "dddd T _umi26_m16_worker"):
            with self.assertRaises(ValueError):
                sched.collect_symbols(self.lines + [extra])
        with self.assertRaisesRegex(ValueError, "unexpected UMI scheduler"):
            platform.instrument_scheduler(b"unknown kernel")
        with self.assertRaisesRegex(ValueError, "unexpected IOService"):
            platform.diskless_service(b"unknown IOKit")

    def test_trace_requires_queued_callback_and_exact_stop(self):
        cpu = Mock()
        cpu.packet.return_value = "OK"
        target = self.symbols["_trust_cache_runtime_init"]
        trace = sched.SchedulerTrace(cpu, self.symbols)
        with self.assertRaisesRegex(ValueError, "missing delayed"):
            trace.run_to(target)
        trace.boot = 0x8000
        cpu.reg.return_value = 0x8001
        with self.assertRaisesRegex(ValueError, "wrong thread"):
            trace.run_to(self.symbols["_thread_call_enter_delayed"])
        cpu.reg.return_value = trace.boot
        trace.run_to(self.symbols["_thread_call_enter_delayed"])
        cpu.packet.return_value = "T05"
        cpu.reg.return_value = self.symbols["_pulse"]
        with self.assertRaisesRegex(ValueError, "unexpected stop"):
            trace.run_to(target)
        with self.assertRaisesRegex(ValueError, "cannot continue"):
            trace.run_to(target)

    def test_scheduler_record_checks_more_than_the_exit_code(self):
        good = b"SCHED FF 00000002 000EA600 00000002 01\r\n"
        late = b"SCHED 8F 00000002 00000000 00000002 00\r\n"
        empty = b"SCHED 00 00000000 00000000 00000000 00\r\n"
        self.assertEqual(scheduler_record(good, b"00-6-1"), (255, 2, 960000, 2, 1))
        self.assertEqual(scheduler_record(late, b"26-6-0"), (143, 2, 0, 2, 0))
        self.assertEqual(scheduler_record(empty, b"20-0-0"), (0,) * 5)
        for bad in (empty, good + good, late, good[1:], good.replace(b"FF", b"7F"),
                    good.replace(b"02", b"01", 1), good.replace(b"01\r", b"02\r"),
                    good.replace(b"000EA600", b"000EA5FF"), good.replace(b"000EA600", b"0124F800")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                scheduler_record(bad, b"00-6-1")
        for bad in (good, empty, late.replace(b"8F", b"87"), late.replace(b"00\r", b"01\r")):
            with self.assertRaises(ValueError):
                scheduler_record(bad, b"26-6-0")
        with self.assertRaises(ValueError):
            scheduler_record(late, b"02-0-0")
