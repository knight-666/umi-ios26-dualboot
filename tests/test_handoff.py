"""Cross-check both M11 wire images against the existing guest tree encoder."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from tools.ram_guest_tree import node


def reference(paired):
    base, virt, window, token = 0x100000000, 0xfffffff004000000, 0x80000000, 0x41234567
    dist, rd = (0x07f00000, 0x07fa0000) if paired else (0x17900000, 0x17960000)
    chosen = node("chosen", {"run-token": (token,), "darwin-board": "umi", "hakios-board": "umi",
                             "psci-method": "hvc" if paired else "smc",
                             "dram-base": (base,), "dram-size": (window,)})
    cpu = node("cpu0", {"reg": 7 if paired else 0x700, "cpu-id": 0, "state": "running",
                        "timebase-frequency": (19200000,), "fixed-frequency": (19200000,)})
    gic = node("gic", {"compatible": "arm,gic-v3", "reg": (dist, 0x10000, rd, 0x100000)})
    bus = node("arm-io", {"ranges": (0, 0x100000, 0x3ff00000)}, gic)
    tree = node("device-tree", {}, chosen, node("cpus", {}, cpu), bus)
    raw = bytearray(0x14000)
    raw[:len(tree)] = tree
    usable = window - 0x100000
    struct.pack_into("<HHIQQQQ", raw, 0x10000, 2, 2, 0, virt, base, usable, 0x140054000)
    struct.pack_into("<6Q", raw, 0x10028, 0x9c000000, 0, 4320, 1080, 2340, 32)
    struct.pack_into("<QI1024s", raw, 0x10060, virt + 0x40040000, len(tree), b"bootcpu=7 cpus=1")
    struct.pack_into("<QQ", raw, 0x10470, 0, usable)
    return raw


class HandoffTest(unittest.TestCase):
    def test_fixed_secondary_offsets(self):
        for paired in (False, True):
            raw = reference(paired)
            self.assertEqual(struct.unpack_from("<QI", raw, 0x10060), (0xfffffff044040000, 952))
            self.assertEqual(raw[0x1006c:0x1007d], b"bootcpu=7 cpus=1\0")
            self.assertEqual(struct.unpack_from("<Q", raw, 144)[0], 0x41234567)
            self.assertEqual(raw[188:192], b"umi\0")
            self.assertEqual(raw[228:232], b"umi\0")
            self.assertEqual(raw[268:272], b"hvc\0" if paired else b"smc\0")
            self.assertEqual(struct.unpack_from("<I", raw, 500)[0], 7 if paired else 0x700)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_handoff_bytes_and_corruption(self):
        src = Path(__file__).with_name("umi26_handoff.c")
        with tempfile.TemporaryDirectory() as tmp:
            exe, wire = Path(tmp) / "wire.exe", Path(tmp) / "fixture.bin"
            for paired in (False, True):
                with self.subTest(paired=paired):
                    flags = ["-DUMI26_M9_VIRT"] if paired else []
                    subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                                    *flags, "-I", src.parents[1] / "kernel", src, "-o", exe],
                                   check=True)
                    wire.write_bytes(reference(paired))
                    subprocess.run([exe, wire], check=True, timeout=5)
