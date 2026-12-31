"""Check paired XNU block results without a kernel or a phone."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tools.probe_efi_m12 import block_record, check_trace, disk_record, probe, trace_points


def frame(*values):
    return ("BLOCK " + " ".join(f"{v:016X}" for v in values) + "\r\n").encode()


class BlockMonitor(unittest.TestCase):
    def test_normal_and_early_detach(self):
        for mode, fields in ((2, (0, 255, 144, 136, 8, 3342336, 144)),
                             (7, (7, 255, 1, 1, 0, 4096, 1))):
            values = (0x214b4c42494d55, *fields)
            data = frame(*values)
            self.assertEqual(block_record(data, mode), fields)
            for other in (2, 5, 7):
                if mode != other:
                    with self.assertRaises(ValueError):
                        block_record(data, other)
            for invalid in (b"", data + data, data.lower(), data[:-1], data[:-2], data[1:],
                            data + data.replace(b"BLOCK", b"DISK")):
                with self.assertRaises(ValueError):
                    block_record(invalid, mode)
            for i in range(len(values)):
                bad = list(values)
                bad[i] ^= 1
                with self.assertRaises(ValueError):
                    block_record(frame(*bad), mode)
            with self.assertRaises(ValueError):
                disk_record(data, mode)

    def test_register_dispatch_complete_and_remove(self):
        points = trace_points(True, block_probe=True)
        required = ("_bdevsw_add", "_bdevsw_remove", "_umi26_block_submit",
                    "_umi26_block_strategy", "_buf_biodone", "_umi26_block_done",
                    "_umi26_block_check")
        self.assertEqual(points[-7:], required)

        def verify(values, mode):
            output = "".join(f"M18-TRACE {name} {n}\n" for name, n in values.items())
            return check_trace(output.encode(), 1203, True, block_probe=True, mode=mode)

        for mode, requests in ((2, 144), (7, 1)):
            counts = (1, 1200, 1, 2420, 1200, 1200, 1203, 0, 0, 0, 2276, 2, 1) + (requests,) * 5
            values = dict(zip(points, counts), missed=0)
            self.assertEqual(verify(values, mode), values)
            for name in required + ("missed", "_bsd_init", "_panic", "_trust_cache_runtime_init"):
                with self.subTest(field=name, mode=mode), self.assertRaises(ValueError):
                    verify(dict(values, **{name: values[name] + 1}), mode)
            for wrong in (None, 2, 5, 7):
                if wrong != mode:
                    with self.assertRaises(ValueError):
                        verify(values, wrong)

    def test_only_short_paired_m18(self):
        for options in ({}, {"m17": True}, {"m18": True, "disk_probe": True},
                        {"m18": True, "soak": True}):
            with self.assertRaisesRegex(ValueError, "block probe"):
                probe(None, None, None, None, None, block_probe=True, **options)
        for options in ({"m18": False}, {"m18": True, "disk_probe": True}):
            with self.assertRaisesRegex(ValueError, "block tracing"):
                trace_points(block_probe=True, **options)

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("cc"), "requires Linux cc")
    def test_trace_rejects_reordering_despite_identical_counts(self):
        # Replay instruction events through the plugin. Unused QEMU entry
        # points are removed by the linker in this standalone host test.
        points = trace_points(True, block_probe=True)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "targets.h").write_text("".join(f'{{"{name}", 0, 0}},\n' for name in points))
            source = root / "events.c"
            source.write_text(r"""
#include "umi26_tcg_m17.c"
int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    unsigned events[] = {BEGIN, BLOCK_ADD, BLOCK_ADD, SWITCH, WORK, BLOCK_SUBMIT,
                         BLOCK_STRATEGY, BLOCK_BIODONE, BLOCK_DONE, HANDOFF, WORK,
                         BLOCK_CHECK, BLOCK_REMOVE, EXIT};
    unsigned i = argv[1][0] - '0';
    unsigned pairs[][2] = {{0, 0}, {6, 7}, {8, 10}, {11, 12}, {2, 5}, {7, 8}};
    unsigned a = pairs[i][0], b = pairs[i][1], saved = events[a];
    events[a] = events[b];
    events[b] = saved;
    for (unsigned j = 0; j < sizeof(events) / sizeof(events[0]); ++j)
        observe(7, &points[events[j]]);
    return (missed != 0) != (i != 0);
}
""")
            exe = root / "events"
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2", "-ffunction-sections",
                            "-Wl,--gc-sections", "-I", root, "-I", Path(__file__).resolve().parent,
                            "-DTRACE_M18=1", "-DTRACE_BLOCK=1", source, "-o", exe], check=True)
            for i in range(6):
                with self.subTest(sequence=i):
                    subprocess.run([exe, str(i)], check=True, timeout=5)
