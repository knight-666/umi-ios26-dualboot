"""Independent checks for the virtual devfs and FAT12 path."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tools import build_umi_platform, build_xnu_probe, m12_image
from tools.probe_efi_m12 import (check_trace, probe, sustained_record, trace_points,
                                 volume_record)


def frame(*values):
    return ("VOLUME " + " ".join(f"{n:016X}" for n in values) + "\r\n").encode()


class VolumeMonitor(unittest.TestCase):
    def test_results(self):
        for mode, fields in ((2, (0, 255, 7, 7, 28672, 5000, 387428)),
                             (8, (8, 255, 3, 3, 12288, 0, 0)),
                             (9, (9, 255, 5, 5, 20480, 0, 0))):
            values = (0x21534656494d55, *fields)
            data = frame(*values)
            self.assertEqual(volume_record(data, mode), fields)
            for other in {2, 7, 8, 9} - {mode}:
                with self.assertRaises(ValueError):
                    volume_record(data, other)
            for prefix in (b"VOLUME", b"BLOCK", b"DISK"):
                with self.assertRaises(ValueError):
                    volume_record(data + data.replace(b"VOLUME", prefix), mode)
            for i in range(8):
                bad = list(values)
                bad[i] ^= 1
                with self.assertRaises(ValueError):
                    volume_record(frame(*bad), mode)

    def test_apfs_record_and_profile(self):
        for mode, n in ((2, 21), (8, 2), (9, 19)):
            result = (0 if mode == 2 else 14, 255, n, n, n * 4096,
                      5000 if mode == 2 else 0, 387428 if mode == 2 else 0)
            data = frame(0x21534656494d55, *result)
            self.assertEqual(volume_record(data, mode, apfs=True), result)
            with self.assertRaises(ValueError):
                volume_record(data, mode)
            for other in {2, 8, 9} - {mode}:
                with self.assertRaises(ValueError):
                    volume_record(data, other, apfs=True)
        with self.assertRaises(ValueError):
            probe(None, None, None, None, None, m18=True, apfs=True)
        with self.assertRaises(ValueError):
            build_umi_platform.build(None, None, None, m18=True, paired=True, apfs_fixture=Path("x"))
        with self.assertRaises(ValueError):
            build_xnu_probe.compile_component(None, Path("umi26_block.c"), None, None, "memdev",
                                              m18=True, paired=True, block_probe=True, apfs_fixture=True)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for size in (100, 4194304, 4194305):
                sample = folder / "different.raw"
                sample.write_bytes(bytes(size))
                with self.assertRaises(ValueError):
                    build_umi_platform.stage_apfs_fixture(sample, folder)
                self.assertFalse((folder / "umi26_apfs_fixture.h").exists())

    def test_intervals(self):
        def run(ticks):
            values = (ticks, ticks, 1203, 1200, 0)
            record = ("ROUNDS " + " ".join(f"{v:016X}" for v in values) + "\r\n").encode()
            return sustained_record(record, b"00-6-600", False, True, True)
        self.assertEqual(run(30450 * 19200)[0], 30450 * 19200)
        for ticks in (30000 * 19200, 30450 * 19200 - 1, 55450 * 19200):
            with self.assertRaises(ValueError):
                run(ticks)

    def test_profile_boundaries(self):
        for opt in ({}, {"paired": True}, {"m18": True}, {"m18": True, "paired": True, "block_probe": True},
                    {"m18": True, "paired": True, "disk_probe": True}):
            with self.assertRaises(ValueError):
                build_umi_platform.build(None, None, None, volume_probe=True, **opt)
            with self.assertRaises(ValueError):
                build_xnu_probe.compile_component(None, Path("umi26_block.c"), None, None,
                                                  "memdev", volume_probe=True, **opt)
        for opt in ({}, {"m18": True, "disk_probe": True}, {"m18": True, "block_probe": True},
                    {"m18": True, "soak": True}):
            with self.assertRaises(ValueError):
                probe(None, None, None, None, None, volume_probe=True, **opt)

    def test_required_symbols(self):
        config = dict(virtual=True, m18=True, volume_probe=True)
        symbols = m12_image.FIELDS | {"_umi26_m18_" + suffix for suffix in
                                      ("sample", "state", "rounds", "ready", "worker",
                                       "off", "hvc", "after_spllo")}
        workers = {"_umi26_block_done", "_umi26_block_strategy", "_umi26_volume_run",
                   "_umi26_volume_check", "_umi26_volume_read_sector", "_umi26_volume_result"}
        lines = [f"1000 s {name}" for name in symbols | workers]
        self.assertEqual(set(m12_image.collect_symbols(lines, **config)), symbols | workers)
        for name in workers:
            with self.assertRaises(ValueError):
                m12_image.collect_symbols([s for s in lines if not s.endswith(name)], **config)
        for other in ("block_result", "block_submit", "block_check", "disk_read"):
            with self.assertRaises(ValueError):
                m12_image.collect_symbols(lines + ["1000 s _umi26_" + other], **config)
        for opt in ({"virtual": False}, {"disk_probe": True}, {"block_probe": True}, {"m18": False}):
            with self.assertRaises(ValueError):
                m12_image.collect_symbols(lines, **{**config, **opt})
        for opt in ({"virtual": False}, {"virtual": True, "block_probe": True},
                    {"virtual": True, "disk_probe": True}):
            with self.assertRaisesRegex(ValueError, "unexpected volume"):
                m12_image.collect_symbols(["1000 s _umi26_volume_run"], m18=True, **opt)

    def test_calls_match_each_read(self):
        points = trace_points(True, volume_probe=True)

        def verify(values, mode, apfs):
            data = "".join(f"M18-TRACE {k} {v}\n" for k, v in values.items()).encode()
            return check_trace(data, 1203, True, volume_probe=True, mode=mode, apfs=apfs)

        for mode, n, apfs in ((2, 7, False), (8, 3, False), (9, 5, False),
                              (2, 21, True), (8, 2, True), (9, 19, True)):
            counts = (1, 1200, 1, 2420, 1200, 1200, 1203, 0, 0, 0, 2276,
                      2, 1, 1, n + 4, 1, n, n, n, n, 1, 1, 1)
            counts += {2: (1, 1, 2, 4, 5, 3, 2, 1), 8: (1, 1, 0, 0, 0, 0, 0, 0),
                       9: (1, 1, 2, 4, 5, 0, 0, 1)}[8 if apfs and mode == 9 else mode]
            self.assertEqual(len(points), len(counts))
            values = dict(zip(points, counts), missed=0)
            self.assertEqual(verify(values, mode, apfs), values)
            with self.assertRaises(ValueError):
                verify(values, mode, not apfs)
            for field in points[11:]:
                with self.assertRaises(ValueError):
                    verify(dict(values, **{field: abs(values[field] - 1)}), mode, apfs)

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("cc"), "requires Linux cc")
    def test_trace_requires_lookups_and_order(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            targets = trace_points(True, volume_probe=True)
            (root / "targets.h").write_text("".join(f'{{"{p}", 0, 0}},\n' for p in targets))
            code = root / "replay.c"
            code.write_text(r"""
#include "umi26_tcg_m17.c"
int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    #define SECTOR V_READ, V_FIND, V_STRATEGY, V_BIODONE, V_DONE
    unsigned events[] = {
        BEGIN, V_ADD, V_ADD, V_INIT, V_FIND, V_MAKE, V_FIND, SWITCH, WORK, V_RUN,
        F_OPS, F_MOUNT, SECTOR, SECTOR, SECTOR, SECTOR,
        F_PRIVATE, F_ROOT, F_LOOKUP, F_ROOT, F_LOOKUP, SECTOR, F_LOOKUP,
        F_ROOT, F_LOOKUP, F_LOOKUP, F_READ, SECTOR, SECTOR,
        F_MOVE, F_READ, F_MOVE, F_READ, F_UNMOUNT, F_PRIVATE, F_ROOT,
        HANDOFF, WORK, V_CHECK, V_FIND, V_DROP, V_FIND, V_REMOVE, EXIT
    };
    unsigned changes[][2] = {{0,0}, {3,5}, {12,13}, {13,14}, {15,16}, {65,66},
                             {68,69}, {10,11}, {33,34}, {57,58}};
    unsigned *pair = changes[argv[1][0] - '0'], temp = events[pair[0]];
    events[pair[0]] = events[pair[1]];
    events[pair[1]] = temp;
    for (unsigned i = 0; i < sizeof(events)/sizeof(events[0]); ++i)
        observe(7, &points[events[i]]);
    return (missed != 0) != (argv[1][0] != '0');
}
""")
            exe = root / "replay"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2", "-ffunction-sections",
                            "-Wl,--gc-sections", "-I", root, "-I", Path(__file__).resolve().parent,
                            "-DTRACE_M18=1", "-DTRACE_VOLUME=1", code, "-o", exe], check=True)
            for change in range(10):
                subprocess.run([exe, str(change)], check=True, timeout=5)
