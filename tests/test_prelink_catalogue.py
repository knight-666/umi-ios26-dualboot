"""Codeless catalogue diagnostics must not conflate collection and entry results."""
import plistlib
import struct
import unittest
from unittest.mock import Mock

from tools import probe_prelink_catalogue as p


def fixture(case):
    value = p.CASES[case]
    segments = [b"__PRELINK_INFO", b"__PRELINK_TEXT", b"__PRELINK_DATA",
                b"__PLK_TEXT_EXEC", b"__PLK_DATA_CONST", b"__PLK_LLVM_COV", b"__PLK_LINKEDIT"]
    data = bytearray(16384)
    struct.pack_into("<I", data, 16, len(segments))
    offset = 32
    for i, name in enumerate(segments):
        size = 16384 if i == 0 and value else 0
        count = int(i == 0)
        length = 72 + count * 80
        struct.pack_into("<II16s4Q3I", data, offset, 25, length, name, 0, size, 16384, size, 3, 3, count)
        if count:
            struct.pack_into("<16s16sQQI", data, offset+72, b"__info", name, 0, len(value), 16384)
        offset += length
    return data + value.ljust(16384 if value else 0, b"\0")


class CatalogueTests(unittest.TestCase):
    def test_metadata_only(self):
        for case in p.CASES:
            image = fixture(case)
            p.check_catalogue(image, case)
            for wrong in p.CASES.keys() - {case}:
                with self.assertRaises(ValueError):
                    p.check_catalogue(image, wrong)
        valid, invalid = [plistlib.loads(b"<plist>" + p.CASES[key][:-1] + b"</plist>")
                          for key in ("codeless", "missing-id")]
        self.assertEqual(valid["_PrelinkKCID"], p.KCID)
        good, = valid["_PrelinkInfoDictionary"]
        bad, = invalid["_PrelinkInfoDictionary"]
        self.assertFalse(good["CFBundleIdentifier"].startswith("com.apple."))
        self.assertEqual(set(good), {"CFBundleIdentifier", "CFBundlePackageType",
                                    "CFBundleVersion", "_PrelinkBundlePath"})
        self.assertEqual(good.pop("CFBundleIdentifier"), bad.pop("XXBundleIdentifier"))
        self.assertEqual(good, bad)

    def test_no_payload_or_executable_catalogue(self):
        for offset in (-1, 32+56, 32+60, 32+152+32, 32+152+48, 32+72+48, 16384):
            image = fixture("codeless")
            image[offset] ^= 4
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                p.check_catalogue(image, "codeless")

    def test_evidence(self):
        for case in p.CASES:
            path = p.sequence(case)
            self.assertEqual(tuple(n for n in path if n in p.boot.POINTS), p.boot.EXPECTED)
            self.assertEqual(path.count(p.REGISTER), int(case == "codeless"))
            self.assertEqual(path.count(p.BOOTER), int(case == "baseline"))
            self.assertEqual(path.count(p.PRELINK), int(case != "baseline"))
            self.assertEqual(path.count(p.SCAN), 1)
            self.assertEqual(path.count(p.COPY), 2)
            self.assertLess(path.index(p.SCAN), path.index("_trust_cache_runtime_init"))
            self.assertNotIn("_bsd_init", path)
        with self.assertRaises(ValueError):
            p.sequence("external")

    def test_returns_are_independent(self):
        for case in ("codeless", "missing-id"):
            for name in p.RETURNS:
                correct = int(case == "codeless" or name not in (p.INFO, p.INIT))
                for result, address in ((correct, 128), (1-correct, 128), (correct, 132)):
                    guest = Mock()
                    guest.packet.return_value = "OK"
                    guest.reg.side_effect = {32: address, 0: result}.__getitem__
                    monitor = p.Monitor(case)
                    monitor.pending.append((name, 128))
                    if (result, address) == (correct, 128):
                        monitor.returned(guest, "return " + name)
                        guest.packet.assert_called_once_with("z1,80,4")
                    else:
                        with self.assertRaises(ValueError):
                            monitor.returned(guest, "return " + name)

    def test_security_phase_and_slots(self):
        syms = {key: i * 32 for i, key in enumerate((*p.SLOTS, "_amfi", "_img4if", p.CALLBACK), 1)}
        for bad in (None, *p.SLOTS, "_amfi", "_img4if"):
            guest = Mock()
            values = {syms["_load_security_extensions_function"]: syms[p.CALLBACK],
                      syms["_kernelcache_uuid_valid"]: 1,
                      syms["_kernelcache_uuid"]: int.from_bytes(p.KCID, "little")}
            if bad:
                values[syms[bad]] = values.get(syms[bad], 0) ^ 1
            guest.read.side_effect = lambda address, n: values.get(address, 0).to_bytes(n, "little")
            monitor = p.Monitor("codeless")
            monitor.active = True
            if bad:
                with self.assertRaises(ValueError):
                    monitor.check(guest, syms, p.SCAN, {})
            else:
                monitor.check(guest, syms, p.SCAN, {})
                with self.assertRaises(ValueError):
                    monitor.check(guest, syms, "_panic", {})
