"""Check UMI candidate selection separately from the isolated XNU receiver test."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from tools import audit_trust_link as audit
from tools import probe_umi_registrars as probe
from tools import trust_arch as arch


def obj(sub=0, platform=2, version=0x1a0000, extra=b""):
    command = struct.pack("<6I", 0x32, 24, platform, version, 0, 0)
    return struct.pack("<8I", 0xfeedfacf, arch.ARM64, sub, 1, 1+bool(extra),
                       24+len(extra), 0, 0) + command + extra


def fat(wide=False):
    first, second = obj(0x80000002), obj()
    result = bytearray(256+len(second))
    struct.pack_into(">II", result, 0, 0xcafebabf if wide else 0xcafebabe, 2)
    for i, (sub, start, data) in enumerate(((0x80000002, 128, first), (0, 256, second))):
        if wide:
            struct.pack_into(">IIQQII", result, 8+i*32, arch.ARM64, sub, start, len(data), 7, 0)
        else:
            struct.pack_into(">5I", result, 8+i*20, arch.ARM64, sub, start, len(data), 7)
        result[start:start+len(data)] = data
    return result


class ArchitectureTests(unittest.TestCase):
    def test_exact_slice(self):
        self.assertEqual(arch.select(obj())[0], obj())
        for wide in (False, True):
            selected, meta = arch.select(fat(wide))
            self.assertEqual(selected, obj())
            self.assertEqual(meta["minimum_ios"], "26.0.0")
            self.assertTrue(meta["also_has_arm64e"])
            self.assertEqual(meta["slices"], 2)

    def test_no_fallback(self):
        for data in [obj(2), obj(0x80000002), obj(1), obj(platform=1), obj(platform=7),
                     obj(version=0x1a0603), obj(version=0), obj()[:-1],
                     obj(extra=obj()[32:]), obj(extra=struct.pack("<II", 0x80000034, 8))]:
            with self.assertRaises(ValueError):
                arch.select(data)

    def test_slice_ranges_and_identity(self):
        for pos, value in ((4, 0), (4, 33), (32, 0x80000002), (36, 128), (36, 16),
                           (40, 70), (44, 64), (44, 9), (12, 2)):
            data = fat()
            struct.pack_into(">I", data, pos, value)
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                arch.select(data)
        data = fat(True)
        data[39] = 1
        with self.assertRaises(ValueError):
            arch.select(data)

    def test_authenticated_relocations(self):
        segment = bytearray(152)
        struct.pack_into("<II", segment, 0, 25, len(segment))
        struct.pack_into("<I", segment, 64, 1)
        struct.pack_into("<II", segment, 72+56, 208, 1)
        base = obj(extra=segment)
        arch.select(base + bytes(8))
        for tail in (b"", bytes(7), bytes(7)+b"\xb0", bytes(7)+b"\xf0"):
            with self.assertRaises(ValueError):
                arch.select(base + tail)
        segment[72:78] = b"__auth"
        with self.assertRaisesRegex(ValueError, "authenticated section"):
            arch.select(obj(extra=segment) + bytes(8))
        table = bytearray(80)
        struct.pack_into("<II", table, 0, 11, 80)
        struct.pack_into("<II", table, 64, 136, 1)
        with self.assertRaisesRegex(ValueError, "authenticated pointer"):
            arch.select(obj(extra=table) + bytes(7) + b"\xb0")

    @unittest.skipUnless(os.getenv("UMI26_RECEIVER_TREE"), "requires local LLVM cross toolchain")
    def test_real_universal_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            ios, other, fatfile = (directory / name for name in ("plain.o", "other.o", "both.o"))
            for target, proc, path in (("arm64-apple-ios26.0", "ordinary", ios),
                                       ("arm64e-apple-ios26.0", "different", other)):
                subprocess.run(["clang", "-target", target, "-c", "-x", "c", "-",
                                "-o", path], check=True, text=True,
                               input=f"extern int {proc}(void); int example(void){{return {proc}();}}")
            subprocess.run(["llvm-lipo", "-create", other, ios, "-output", fatfile], check=True)
            before = fatfile.read_bytes()
            self.assertEqual(arch.select(before)[0], ios.read_bytes())
            result = audit.inspect_candidate("llvm-nm", fatfile, "image4", {"_ordinary"}, set(), set())
            self.assertEqual(result["external_imports"], 1)
            self.assertEqual(result["outside_requested_kpi"], 0)
            self.assertFalse(result["imports_registrar"])
            self.assertEqual(fatfile.read_bytes(), before)
            part = directory / "support.o"
            subprocess.run(["clang", "-target", "arm64-apple-ios26.0", "-c", "-x", "c", "-",
                            "-o", part], check=True, text=True, input="int ordinary(void) {return 3;}")
            group = audit.inspect_candidate("llvm-nm", fatfile, "image4", set(), set(), set(), [part])
            self.assertEqual(group["absent_from_partial_core"], 1)
            self.assertEqual(group["group_not_linked"]["absent_from_partial_core"], 0)
            self.assertEqual(group["group_not_linked"]["internal_names"], 1)
            with self.assertRaisesRegex(ValueError, "ambiguous group"):
                audit.inspect_candidate("llvm-nm", ios, "amfi", set(), set(), set(), [ios])
            with self.assertRaisesRegex(ValueError, "ARM64e"):
                audit.inspect_candidate("llvm-nm", other, "amfi", set(), set(), set())

    @unittest.skipUnless(os.getenv("UMI26_RECEIVER_TREE"), "requires local receiver objects")
    def test_receiver_orders(self):
        self.assertEqual(probe.run(Path(os.environ["UMI26_RECEIVER_TREE"]),
                                   os.environ["UMI26_RECEIVER_LD"], "llvm-nm"), 3)

    def test_no_kernel_or_legacy_input_to_unit(self):
        for data in (obj(), bytes(3*probe.PAGE), bytes(4*probe.PAGE)):
            with self.assertRaises(ValueError):
                probe.layout(data, [])
