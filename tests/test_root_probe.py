"""The QEMU root-mount profile must prove more than a successful read."""
from collections import Counter
from pathlib import Path
import unittest

from tools import build_umi_platform as platform
from tools import probe_efi_m12 as probe


def trace(mode, reorder=None, extra=None, sibling=False, init_probe=False):
    names = probe.trace_points(True, volume_probe=True, root_probe=True, sibling=sibling,
                               init_probe=init_probe)
    events = list(probe.root_events(mode, sibling, init_probe=init_probe))
    if reorder:
        i, j = [next(k for k, (_, sym) in enumerate(events) if sym == name) for name in reorder]
        events[i], events[j] = events[j], events[i]
    calls = Counter(name for _, name in events)
    calls.update(dict(zip(names[:11], (1, 1200, 1, 2450, 1200, 1200, 1203, 0, 0, 0, 2291))))
    if extra:
        calls[extra] += 1
    records = [f"ROOT-ORDER {ordinal} {name}" for ordinal, name in events]
    records += [f"M18-TRACE {k} {calls[k]}" for k in (*names, "missed")]
    return ("\n".join(records) + "\n").encode()


def check(data, mode=2, sibling=False, init_probe=False):
    return probe.check_trace(data, 1203, True, mode=mode, volume_probe=True,
                             apfs=True, root_probe=True, sibling=sibling, init_probe=init_probe)


def receipt(mode):
    n = {2: 21, 8: 2, 9: 19}[mode]
    values = (0x21544F4F52494D55, 0 if mode == 2 else 14, 255, n, n, n * 4096,
              5000 if mode == 2 else 0, sum(65 + i % 26 for i in range(5000)) if mode == 2 else 0)
    return ("VOLUME" + "".join(f" {v:016X}" for v in values) + "\r\n").encode()


class RootProbeTests(unittest.TestCase):
    def test_reject_incompatible_builds_before_staging(self):
        for flags in ({}, {"apfs_fixture": Path("probe.apfs")},
                      {"apfs_fixture": Path("probe.apfs"), "volume_probe": True, "m18": True}):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                platform.build(None, None, None, root_probe=True, **flags)
        for flags in ({"apfs": True}, {"trace_workers": True}, {"apfs": True, "trace_workers": True}):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                probe.probe(None, None, None, None, None, root_probe=True, **flags)
        with self.assertRaises(ValueError):
            probe.trace_points(True, root_probe=True)

    def test_receipts_are_profile_specific(self):
        for mode in (2, 8, 9):
            data = receipt(mode)
            self.assertEqual(probe.volume_record(data, mode, True, True)[-2], 5000 if mode == 2 else 0)
            with self.assertRaises(ValueError):
                probe.volume_record(data, mode, True)
            with self.assertRaises(ValueError):
                probe.volume_record(data, mode, False, True)
            with self.assertRaises(ValueError):
                probe.volume_record(data.replace(b"21544F4F52494D55", b"0021534656494D55"), mode, True, True)

    def test_root_and_fault_paths(self):
        for mode, sectors in ((2, 21), (8, 2), (9, 19)):
            with self.subTest(mode=mode):
                counts = check(trace(mode), mode)
                self.assertEqual(counts["_vfs_mountroot"], 1)
                self.assertEqual(counts["_umi26_block_strategy"], sectors)
                self.assertEqual(counts["_VFS_START"], int(mode == 2))
                self.assertEqual(counts["_namei"], 3 if mode == 2 else 0)
                self.assertEqual(counts["_VNOP_LOOKUP"], 5 if mode == 2 else 0)
                self.assertEqual(counts["_vnode_create"], 3 if mode == 2 else 0)
                self.assertEqual(counts["_VNOP_READ"], 3 if mode == 2 else 0)
                self.assertLess(len(probe.root_events(mode)), 256)
        with self.assertRaises(ValueError):
            check(trace(8), 9)

    def test_interleaved_file_reads(self):
        both = trace(2, sibling=True)
        counts = check(both, sibling=True)
        self.assertEqual(counts["_umi26_root_sibling"], 1)
        self.assertEqual(counts["_namei"], 4)
        self.assertEqual(counts["_vnode_create"], 4)
        self.assertEqual(counts["_VNOP_LOOKUP"], 7)
        self.assertEqual(counts["_umi26_block_strategy"], 24)
        self.assertEqual(counts["_VNOP_READ"], 4)
        self.assertEqual(counts["_uiomove"], 3)
        self.assertLess(len(probe.root_events(2, True)), 256)
        for mode in (8, 9):
            counts = check(trace(mode, sibling=True), mode, sibling=True)
            self.assertEqual(counts["_umi26_root_sibling"], 0)
            self.assertEqual(counts["_VNOP_READ"], 0)
        with self.assertRaises(ValueError):
            check(both)
        with self.assertRaises(ValueError):
            check(trace(2), sibling=True)
        with self.assertRaises(ValueError):
            check(trace(2, ("_VNOP_READ", "_umi26_root_sibling"), sibling=True), sibling=True)
        values = (0x21544F4F52494D55, 0, 255, 24, 24, 98304, 9096, 747876)
        data = ("VOLUME" + "".join(f" {v:016X}" for v in values) + "\r\n").encode()
        self.assertEqual(probe.volume_record(data, 2, True, True, True), values[1:])
        with self.assertRaises(ValueError):
            probe.volume_record(data, 2, True, True)
        with self.assertRaises(ValueError):
            probe.volume_record(receipt(2), 2, True, True, True)

    def test_initial_program_trace(self):
        for mode, n in ((2, 32), (8, 2), (9, 19)):
            good = mode == 2
            log = trace(mode, init_probe=True)
            counts = check(log, mode, init_probe=True)
            self.assertEqual(counts["_umi26_block_strategy"], n)
            for symbol, count in (("_vn_rdwr", 4), ("_mac_vnode_check_read", 4),
                                  ("_grade_binary", 1), ("_umi26_volume_init_pages", 3),
                                  ("_SHA256_Init", 31), ("_SHA256_Update", 31), ("_SHA256_Final", 31)):
                self.assertEqual(counts[symbol], count if good else 0)
            values = (0x21544F4F52494D55, 0 if good else 14, 255, n, n, n * 4096,
                      50096 if good else 0, 105869 if good else 0)
            data = ("VOLUME" + "".join(f" {v:016X}" for v in values) + "\r\n").encode()
            self.assertEqual(probe.volume_record(data, mode, True, True, init_probe=True), values[1:])
        with self.assertRaises(ValueError):
            check(trace(2, reorder=("_grade_binary", "_vn_rdwr"), init_probe=True), init_probe=True)
        with self.assertRaises(ValueError):
            check(trace(2, extra="_SHA256_Final", init_probe=True), init_probe=True)
        with self.assertRaises(ValueError):
            probe.volume_record(receipt(2), 2, True, True, init_probe=True)
        for flags in ({}, {"root_probe": True, "sibling": True}, {"root_probe": True, "tree": True}):
            with self.assertRaises(ValueError):
                probe.trace_points(True, volume_probe=True, init_probe=True, **flags)

    def test_order_and_worker_are_mandatory(self):
        for pair in (("_kauth_init", "_proc_ro_alloc"), ("_bdevvp", "_VNOP_OPEN"),
                     ("_VFS_START", "_VFS_ROOT"), ("_namei", "_VNOP_LOOKUP")):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                check(trace(2, reorder=pair))
        valid = trace(2)
        for substitute in (b"", b"ROOT-ORDER 1 _umi26_volume_check\n"):
            with self.assertRaises(ValueError):
                check(valid.replace(b"ROOT-ORDER 2 _umi26_volume_check\n", substitute))

    def test_extra_entries_rejected(self):
        for name in (*probe.ROOT_FORBIDDEN, "_panic", "_bsd_init", "_trust_cache_runtime_init",
                     "_VFS_MOUNT", "missed"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check(trace(2, extra=name))
