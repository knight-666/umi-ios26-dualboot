"""Proof requirements for the disposable private-heap test."""
import struct
import unittest
from unittest.mock import Mock

from tools import probe_umi_heap as heap
from tools import probe_trust_abi as abi


class HeapTests(unittest.TestCase):
    def test_parser_requires_both_old_gaps_and_no_new_ones(self):
        core = heap.NEW | {"_other"}
        before = (core - {heap.HEAP}) | heap.OLD
        self.assertEqual(heap.compare(before, core, core), (5, 4))
        for symbol in heap.OLD:
            with self.assertRaises(ValueError):
                heap.compare(before - {symbol}, core, core)
            with self.assertRaises(ValueError):
                heap.compare(before, core | {symbol}, core)
        for symbol in heap.NEW:
            with self.assertRaises(ValueError):
                heap.compare(before, core - {symbol}, core)
        with self.assertRaises(ValueError):
            heap.compare(before, core | {"_new_dependency"}, core)

    def test_allocation_pairs(self):
        syms = {key: (i+1)*4096 for i, key in enumerate(sorted(
            heap.Monitor.points | heap.NEW | {heap.COUNTS}))}
        for change in ("none", "heap", "size", "pointer", "result", "version", "bytes", "failed"):
            with self.subTest(change=change):
                guest, monitor, points = Mock(), heap.Monitor(), {}
                guest.packet.return_value = "OK"
                guest.read.return_value = bytes(20)
                monitor.check(guest, syms, heap.START, points)
                self.assertEqual(set(points.values()), {heap.ALLOC, heap.FREE})

                def run():
                    for i, count in enumerate(heap.SIZES):
                        guest.reg.side_effect = {0: count-1, 1: i%7+i//7}.__getitem__
                        monitor.check(guest, syms, heap.CYCLE, points)
                        site = syms[heap.CYCLE] + 52
                        guest.reg.side_effect = {0: syms[heap.HEAP], 1: count, 30: site}.__getitem__
                        monitor.check(guest, syms, heap.ALLOC, points)
                        guest.reg.side_effect = {0: 0 if change == "result" else 123,
                                                 32: site}.__getitem__
                        monitor.returned(guest, "return alloc")
                        guest.reg.side_effect = {0: syms[heap.HEAP] + (change == "heap"),
                                                 1: 123 + (change == "pointer"),
                                                 2: count + (change == "size")}.__getitem__
                        monitor.check(guest, syms, heap.FREE, points)
                    self.assertFalse(points)
                    guest.read.return_value = struct.pack("<5I", 14, 82470 + (change == "bytes"),
                                                          14, change == "failed", 4 - (change == "version"))
                    monitor.check(guest, syms, "_umi26_trust_sample", points)
                    monitor.check(guest, syms, "_panic", points)

                if change == "none":
                    run()
                else:
                    with self.assertRaises(ValueError):
                        run()

    def test_trace_preserves_boot_checks(self):
        events = heap.Monitor.sequence
        self.assertEqual(tuple(n for n in events if n in heap.boot.POINTS), heap.boot.EXPECTED)
        for key in (heap.ALLOC, heap.FREE, heap.CYCLE, "return alloc"):
            self.assertEqual(events.count(key), 14)
        self.assertLess(events.index(heap.START), events.index("_umi26_trust_sample"))

    def test_missing_v3_slot_is_not_offset_zero(self):
        values = dict.fromkeys(abi.FIELDS, 0)
        values["TrustCache version"] = 3
        values["queryGetUUID offset"] = 0xffffffff
        self.assertEqual(len([k for k in values if k.endswith(" offset")]), 17)
        self.assertIsNone(abi.read_report(abi.REPORT.pack(*values.values()))["queryGetUUID offset"])
        values["TrustCache version"] = 4
        with self.assertRaises(ValueError):
            abi.read_report(abi.REPORT.pack(*values.values()))
        with self.assertRaises(ValueError):
            abi.measure(None, amfi_only=True)
