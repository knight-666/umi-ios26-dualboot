import tempfile
import unittest
from pathlib import Path

from tools.audit import BLOCK, ROOT_MIN, ROOT_MAX, STATE_BLOCK, USB_LIMIT, assess, boot_layout, compare_kernel


class LayoutTests(unittest.TestCase):
    def test_invalid(self):
        for size in (-1, 0, False, 1.5):
            with self.assertRaises(ValueError):
                assess(size)

    def test_umi_menu_limits(self):
        for block, accepted in ((ROOT_MIN-1, False), (ROOT_MIN, True),
                                (ROOT_MAX, True), (ROOT_MAX+1, False)):
            self.assertEqual(assess(block * BLOCK)["within_umi_menu_size_range"], accepted)
        self.assertFalse(assess(ROOT_MIN * BLOCK + 1)["within_umi_menu_size_range"])

    def test_usb_is_independent(self):
        self.assertEqual(assess(USB_LIMIT)["usb_single_transfer_excess_bytes"], 0)
        self.assertEqual(assess(USB_LIMIT + 1)["usb_single_transfer_excess_bytes"], 1)
        cas = assess(4_629_692_416)
        self.assertEqual(cas["usb_single_transfer_excess_bytes"], 334_725_121)
        self.assertTrue(cas["within_umi_menu_size_range"])
        self.assertFalse(cas["overlaps_old_slots_if_placed_at_zero"])

    def test_state_half_open(self):
        key = "overlaps_old_state_if_placed_at_zero"
        self.assertFalse(assess(STATE_BLOCK * BLOCK)[key])
        self.assertTrue(assess(STATE_BLOCK * BLOCK + 1)[key])

    def test_larger_system(self):
        example = assess(10 * 2**30)
        self.assertTrue(example["overlaps_old_slots_if_placed_at_zero"])
        self.assertTrue(example["overlaps_old_state_if_placed_at_zero"])
        self.assertFalse(example["overlaps_upstream_12gib_data_if_placed_at_zero"])
        self.assertFalse(example["within_umi_menu_size_range"])
        intermediate = assess(13 * 2**30)
        self.assertTrue(intermediate["overlaps_upstream_12gib_data_if_placed_at_zero"])
        self.assertFalse(intermediate["exceeds_lmi_system_limit"])
        self.assertFalse(assess(16 * 2**30)["exceeds_lmi_system_limit"])
        self.assertTrue(assess(16 * 2**30 + 1)["exceeds_lmi_system_limit"])

    def test_c_alignment(self):
        source = """#define BOOT_LINE_LENGTH 608
        struct boot_args { uint16_t version; char commandLine[BOOT_LINE_LENGTH];
                           uint64_t bootFlags; uint64_t memSizeActual; };"""
        a = boot_layout(source)
        b = boot_layout(source.replace("608", "1024"))
        self.assertEqual(a["flags"], 616)
        self.assertEqual(b["actual_memory"] - a["actual_memory"], 416)

    def test_comparison_normalizes_only_crlf(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = [Path(tmp) / name for name in ("lmi", "cas")]
            for root in (left, right):
                (root / "kernel").mkdir(parents=True)
            (left / "kernel/a").write_bytes(b"a\r\n")
            (right / "kernel/a").write_bytes(b"a\n")
            (left / "kernel/b").write_bytes(b"b")
            (right / "kernel/b").write_bytes(b"b ")
            diff = compare_kernel(left, right)
            self.assertEqual(diff["changed"], ["b"])
            self.assertEqual(diff["same_after_eol"], 1)
