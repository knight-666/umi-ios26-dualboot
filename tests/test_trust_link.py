"""Static link audit tests. Synthetic records are metadata only."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tools import audit_trust_link as audit


def macho_header(kind=1, subtype=0, count=1, length=8):
    return struct.pack("<8I", 0xfeedfacf, 0x100000c, subtype, kind, count, length, 0, 0)


def segment(name, span=0, size=0, section=b"__info", section_size=0):
    return (struct.pack("<II16s4Q4I", 0x19, 152, name, 0, span, 0, size, 1, 1, 1, 0) +
            struct.pack("<16s16sQQ8I", section, name, 0, section_size, *([0] * 8)))


def placeholders(**kwargs):
    parts = (segment(b"__PRELINK_TEXT"), segment(b"__PRELINK_DATA"),
             segment(b"__PRELINK_INFO", **kwargs))
    return macho_header(2, count=3, length=456) + b"".join(parts)


class TrustLinkTests(unittest.TestCase):
    def test_target_arch_and_kind(self):
        with tempfile.TemporaryDirectory() as where:
            path = Path(where) / "meta"
            for subtype, kind in [(0, 1), (0, 11), (2, 1), (0x80000002, 11), (0, 2)]:
                path.write_bytes(macho_header(kind, subtype) + bytes(8))
                if subtype == 0 and kind in (1, 11):
                    self.assertEqual(audit.header(path, {1, 11}), kind)
                else:
                    with self.assertRaises(ValueError):
                        audit.header(path, {1, 11})
            path.write_bytes(macho_header())
            with self.assertRaisesRegex(ValueError, "load command"):
                audit.header(path, {1})

    def test_empty_prelinks_must_be_empty_in_memory_and_on_disk(self):
        self.assertEqual(audit.empty_prelinks(placeholders()), 3)
        for options in ({"span": 4096}, {"size": 8}, {"section_size": 1},
                        {"section": b"__kmod_start"}, {"section": b"__kmod_info"}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "prelink"):
                audit.empty_prelinks(placeholders(**options))

    def test_missing_duplicate_and_mismatched_segments(self):
        data = placeholders()
        for damaged in (data.replace(b"__PRELINK_TEXT", b"__PRELINK_DATA"),
                        data.replace(b"__PRELINK_INFO", b"__UNKNOWN_INFO"),
                        data.replace(b"__PRELINK_INFO", b"__UNKNOWN_INFO", 1)):
            with self.assertRaises(ValueError):
                audit.empty_prelinks(damaged)

    def test_separate_local_and_public_symbols(self):
        lines = ["__start S 4000 0", "_img4_interface_register s 8000 0", "_img4if b c000 0"]
        needed = {"__start", "_img4_interface_register", "_img4if"}
        with patch.object(audit, "nm_lines", return_value=lines):
            values, public = audit.symbols("nm", Path("test"), needed)
            self.assertEqual(set(values), needed)
            self.assertEqual(public, {"__start"})
        for bad in (lines[:-1], lines + [lines[1]], lines[:-1] + ["_img4if U 0 0"]):
            with patch.object(audit, "nm_lines", return_value=bad), self.assertRaises(ValueError):
                audit.symbols("nm", Path("test"), needed)

    def test_manifest_batches_and_filenames(self):
        with patch.object(audit, "nm_lines", side_effect=[
                ["/local/a.o:", "_amfi", "/local/b.o:", "_amfi", "_img4if", ""],
                ["_register_and_init_prng"]]) as read:
            result = audit.imports("nm", list(range(65)))
        self.assertEqual(read.call_count, 2)
        self.assertEqual(result, {"_amfi": 2, "_img4if": 1, "_register_and_init_prng": 1})

    def test_registrar_definition_is_not_an_import(self):
        reg = audit.REGISTERS["amfi"]
        with patch.object(audit, "header", return_value=1), patch.object(
                audit, "nm_lines", side_effect=[["_panic"], [reg, "_amfi"]]):
            result = audit.candidate("nm", Path("test"), "amfi", {"_panic"}, {reg, "_amfi"}, set())
        self.assertTrue(result["defines_registrar"])
        self.assertFalse(result["imports_registrar"])
        self.assertEqual(result["overlapping_core_definitions"], 2)

    def test_candidate_dependency_buckets_are_distinct(self):
        reg = audit.REGISTERS["image4"]
        with patch.object(audit, "header", return_value=11), patch.object(
                audit, "nm_lines", side_effect=[[reg, "_missing", "_library"], []]):
            result = audit.candidate("nm", Path("test"), "image4", {reg, "_missing"}, {reg}, {"_missing"})
        self.assertFalse(result["defines_registrar"])
        self.assertTrue(result["imports_registrar"])
        self.assertEqual(result["outside_requested_kpi"], 1)
        self.assertEqual(result["among_unresolved_kpi"], 1)
        self.assertEqual(result["absent_from_partial_core"], 2)
        self.assertNotIn("ready", result)

    def test_inconsistent_link_diagnostics_stop_audit(self):
        with tempfile.TemporaryDirectory() as where:
            root = Path(where)
            kpi = root / "all-kpi.exp"
            kpi.write_text("\n".join([*audit.REGISTERS.values(), "_load_trust_cache", "_other"]))
            pending = {"_other": (True, [])}
            direct = {"_other": (True, ["caller.o"])}
            trust = {"_load_trust_cache": (True, [])}
            for reports in ([pending, trust], [trust, trust], [direct, direct]):
                with patch.object(audit, "unresolved", side_effect=reports), self.assertRaises(ValueError):
                    audit.audit(root, kpi)
